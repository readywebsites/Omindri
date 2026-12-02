"""
Shiprocket Shipping & Logistics API v2 Service for Omindri.

Uses Python standard library HTTP (urllib.request) so no extra third-party
packages are required on local or live production servers.
"""

from decimal import Decimal
import hmac
import json
import logging
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)

# In-memory JWT token cache (Shiprocket tokens stay valid for 240h / 10 days)
_TOKEN_LOCK = threading.Lock()
_TOKEN_CACHE = {
    'cache_key': None,
    'token': None,
    'expires_at': 0.0,
}
_TOKEN_TTL_SECONDS = 9 * 24 * 60 * 60  # refresh proactively after 9 days

_PLACEHOLDER_VALUES = {
    '',
    'your-shiprocket-api-user@example.com',
    'your-shiprocket-api-password',
    'replace-with-random-shiprocket-webhook-token',
}


class ShiprocketError(Exception):
    """Raised when Shiprocket API returns an error or cannot be reached."""

    def __init__(self, message, status_code=None, payload=None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


def clear_token_cache():
    """Reset cached Shiprocket auth token (useful on credential change or in tests)."""
    with _TOKEN_LOCK:
        _TOKEN_CACHE['cache_key'] = None
        _TOKEN_CACHE['token'] = None
        _TOKEN_CACHE['expires_at'] = 0.0


def _setting(name, default=''):
    return getattr(settings, name, default)


def is_shiprocket_configured():
    email = str(_setting('SHIPROCKET_EMAIL', '')).strip()
    password = str(_setting('SHIPROCKET_PASSWORD', '')).strip()
    return (
        email.lower() not in _PLACEHOLDER_VALUES
        and password not in _PLACEHOLDER_VALUES
        and bool(email)
        and bool(password)
    )


def get_shiprocket_config_status():
    email = str(_setting('SHIPROCKET_EMAIL', '')).strip()
    password = str(_setting('SHIPROCKET_PASSWORD', '')).strip()
    pickup_location = str(_setting('SHIPROCKET_PICKUP_LOCATION', 'Primary')).strip()
    pickup_pincode = str(_setting('SHIPROCKET_PICKUP_PINCODE', '')).strip()
    webhook_token = str(_setting('SHIPROCKET_WEBHOOK_TOKEN', '')).strip()

    missing = []
    if not email or email.lower() in _PLACEHOLDER_VALUES:
        missing.append('SHIPROCKET_EMAIL')
    if not password or password in _PLACEHOLDER_VALUES:
        missing.append('SHIPROCKET_PASSWORD')
    if not pickup_location:
        missing.append('SHIPROCKET_PICKUP_LOCATION')
    if not pickup_pincode:
        missing.append('SHIPROCKET_PICKUP_PINCODE')

    return {
        'configured': is_shiprocket_configured(),
        'pickup_location': pickup_location,
        'pickup_pincode': pickup_pincode,
        'auto_sync': bool(_setting('SHIPROCKET_AUTO_SYNC', True)),
        'auto_assign_awb': bool(_setting('SHIPROCKET_AUTO_ASSIGN_AWB', False)),
        'webhook_protected': bool(webhook_token and webhook_token not in _PLACEHOLDER_VALUES),
        'missing_fields': missing,
    }


def _extract_error_message(payload, fallback='Shiprocket API request failed'):
    if isinstance(payload, dict):
        # Nested validation errors dict e.g. {"message": "...", "errors": {"billing_pincode": ["..."]}}
        errors = payload.get('errors')
        if isinstance(errors, dict) and errors:
            parts = []
            for key, val in errors.items():
                if isinstance(val, list):
                    parts.append(f"{key}: {', '.join(str(v) for v in val)}")
                else:
                    parts.append(f"{key}: {val}")
            if parts:
                prefix = str(payload.get('message') or '').strip()
                detail = '; '.join(parts)
                return f"{prefix} ({detail})" if prefix else detail
        for k in ('message', 'error', 'detail'):
            if payload.get(k):
                return str(payload[k])
        nested = payload.get('response')
        if isinstance(nested, dict) and nested.get('data'):
            inner = nested['data']
            if isinstance(inner, dict) and inner.get('awb_assign_error'):
                return str(inner['awb_assign_error'])
    return fallback


def _http_json(method, url, payload=None, headers=None, timeout=None):
    req_headers = {
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        'User-Agent': 'Omindri-Shiprocket-Integration/1.0',
    }
    if headers:
        req_headers.update(headers)

    body_bytes = None
    if payload is not None:
        body_bytes = json.dumps(payload).encode('utf-8')

    req = Request(url, data=body_bytes, headers=req_headers, method=method.upper())
    req_timeout = int(timeout or _setting('SHIPROCKET_TIMEOUT', 20))

    try:
        with urlopen(req, timeout=req_timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
            data = json.loads(raw) if raw.strip() else {}
            return resp.status, data
    except HTTPError as err:
        raw_err = ''
        try:
            raw_err = err.read().decode('utf-8', errors='replace')
        except Exception:
            pass
        try:
            err_payload = json.loads(raw_err) if raw_err.strip() else {}
        except Exception:
            err_payload = {'message': raw_err or str(err)}
        msg = _extract_error_message(err_payload, fallback=f"Shiprocket HTTP {err.code}")
        raise ShiprocketError(msg, status_code=err.code, payload=err_payload) from err
    except URLError as err:
        raise ShiprocketError(f"Could not reach Shiprocket API: {err.reason}") from err
    except TimeoutError as err:
        raise ShiprocketError("Shiprocket API request timed out.") from err


def authenticate(force_refresh=False):
    """Authenticate with Shiprocket API v2 and return a cached JWT bearer token."""
    if not is_shiprocket_configured():
        raise ShiprocketError(
            'Shiprocket is not configured yet. Please add SHIPROCKET_EMAIL and SHIPROCKET_PASSWORD in backend/.env.'
        )

    base_url = str(_setting('SHIPROCKET_BASE_URL', 'https://apiv2.shiprocket.in/v1/external')).rstrip('/')
    email = str(_setting('SHIPROCKET_EMAIL', '')).strip()
    password = str(_setting('SHIPROCKET_PASSWORD', '')).strip()
    cache_key = f"{base_url}|{email}"

    now = time.time()
    with _TOKEN_LOCK:
        if (
            not force_refresh
            and _TOKEN_CACHE['cache_key'] == cache_key
            and _TOKEN_CACHE['token']
            and _TOKEN_CACHE['expires_at'] > now
        ):
            return _TOKEN_CACHE['token']

    status_code, data = _http_json(
        'POST',
        f"{base_url}/auth/login",
        payload={'email': email, 'password': password},
    )
    token = str(data.get('token') or '').strip()
    if not token:
        raise ShiprocketError(
            _extract_error_message(data, fallback='Shiprocket login did not return an auth token.'),
            status_code=status_code,
            payload=data,
        )

    with _TOKEN_LOCK:
        _TOKEN_CACHE['cache_key'] = cache_key
        _TOKEN_CACHE['token'] = token
        _TOKEN_CACHE['expires_at'] = time.time() + _TOKEN_TTL_SECONDS

    return token


def shiprocket_request(method, endpoint, payload=None, params=None):
    """Execute an authenticated request against Shiprocket API v2 with automatic 401 token retry."""
    base_url = str(_setting('SHIPROCKET_BASE_URL', 'https://apiv2.shiprocket.in/v1/external')).rstrip('/')
    path = endpoint if endpoint.startswith('/') else f"/{endpoint}"
    url = f"{base_url}{path}"
    if params:
        clean_params = {k: v for k, v in params.items() if v is not None and str(v) != ''}
        if clean_params:
            url = f"{url}?{urlencode(clean_params)}"

    token = authenticate(force_refresh=False)
    try:
        _, data = _http_json(method, url, payload=payload, headers={'Authorization': f'Bearer {token}'})
        return data
    except ShiprocketError as err:
        if err.status_code == 401:
            token = authenticate(force_refresh=True)
            _, data = _http_json(method, url, payload=payload, headers={'Authorization': f'Bearer {token}'})
            return data
        raise


def get_pickup_locations():
    """Fetch configured pickup warehouses from the Shiprocket account."""
    data = shiprocket_request('GET', '/settings/company/pickup')
    shipping_addresses = (
        data.get('data', {}).get('shipping_address', [])
        if isinstance(data, dict)
        else []
    )
    return [
        {
            'id': item.get('id'),
            'pickup_location': item.get('pickup_location', ''),
            'name': item.get('name', ''),
            'phone': item.get('phone', ''),
            'city': item.get('city', ''),
            'state': item.get('state', ''),
            'pin_code': str(item.get('pin_code') or ''),
            'address': item.get('address', ''),
            'is_primary_location': bool(item.get('is_primary_location')),
        }
        for item in shipping_addresses
        if isinstance(item, dict)
    ]


def check_serviceability(delivery_pincode, weight=None, cod=True, pickup_pincode=None):
    """Check courier availability, COD support, and estimated delivery date for a 6-digit pincode."""
    clean_dest = re.sub(r'\D', '', str(delivery_pincode or ''))
    if len(clean_dest) != 6:
        raise ShiprocketError('Please enter a valid 6-digit Indian pincode.')

    if not is_shiprocket_configured():
        return {
            'configured': False,
            'serviceable': True,
            'delivery_pincode': clean_dest,
            'cod_available': True,
            'estimated_delivery_days': '3-5',
            'etd': '',
            'courier_name': 'Express Delivery',
            'recommended_courier': None,
            'couriers': [],
            'message': 'Standard Pan-India shipping available (connect Shiprocket credentials for live courier ETD).',
        }

    src_pin = re.sub(r'\D', '', str(pickup_pincode or _setting('SHIPROCKET_PICKUP_PINCODE', '')))
    if len(src_pin) != 6:
        # Attempt to auto-discover primary pickup pincode from Shiprocket if not set in .env
        try:
            locations = get_pickup_locations()
            preferred_name = str(_setting('SHIPROCKET_PICKUP_LOCATION', 'Primary')).strip().lower()
            matched = next(
                (loc for loc in locations if loc['pickup_location'].strip().lower() == preferred_name),
                None,
            ) or next((loc for loc in locations if loc['is_primary_location']), None) or (locations[0] if locations else None)
            if matched and len(re.sub(r'\D', '', matched['pin_code'])) == 6:
                src_pin = re.sub(r'\D', '', matched['pin_code'])
        except Exception:
            pass

    if len(src_pin) != 6:
        return {
            'configured': True,
            'serviceable': True,
            'delivery_pincode': clean_dest,
            'cod_available': True,
            'estimated_delivery_days': '3-5',
            'etd': '',
            'courier_name': 'Shiprocket Express',
            'recommended_courier': None,
            'couriers': [],
            'message': 'Set SHIPROCKET_PICKUP_PINCODE in backend/.env for exact courier ETD checks.',
        }

    wt = float(weight or _setting('SHIPROCKET_DEFAULT_WEIGHT_KG', 0.3) or 0.3)
    wt = max(0.05, wt)

    data = shiprocket_request(
        'GET',
        '/courier/serviceability/',
        params={
            'pickup_postcode': src_pin,
            'delivery_postcode': clean_dest,
            'cod': 1 if cod else 0,
            'weight': f"{wt:.2f}",
        },
    )

    inner = data.get('data') if isinstance(data, dict) else {}
    companies = inner.get('available_courier_companies') if isinstance(inner, dict) else []
    if not isinstance(companies, list):
        companies = []

    rec_id = inner.get('recommended_courier_company_id') if isinstance(inner, dict) else None
    formatted = []
    for c in companies:
        if not isinstance(c, dict):
            continue
        formatted.append({
            'courier_company_id': c.get('courier_company_id'),
            'courier_name': c.get('courier_name') or 'Courier Partner',
            'rate': float(c.get('rate') or c.get('freight_charge') or 0),
            'etd': str(c.get('etd') or '').strip(),
            'estimated_delivery_days': str(c.get('estimated_delivery_days') or '').strip(),
            'cod': bool(c.get('cod')),
            'rating': float(c.get('rating') or 0),
            'is_surface': bool(c.get('is_surface')),
        })

    # Pick Shiprocket recommended courier, else fastest/cheapest
    recommended = next(
        (c for c in formatted if rec_id and str(c['courier_company_id']) == str(rec_id)),
        None,
    )
    if not recommended and formatted:
        recommended = sorted(formatted, key=lambda item: (item['rate'], item['courier_name']))[0]

    serviceable = len(formatted) > 0
    cod_available = any(c['cod'] for c in formatted) if serviceable else False

    return {
        'configured': True,
        'serviceable': serviceable,
        'pickup_pincode': src_pin,
        'delivery_pincode': clean_dest,
        'cod_available': cod_available,
        'estimated_delivery_days': recommended['estimated_delivery_days'] if recommended else '',
        'etd': recommended['etd'] if recommended else '',
        'courier_name': recommended['courier_name'] if recommended else '',
        'recommended_courier': recommended,
        'couriers': formatted[:5],
        'message': (
            f"Delivery available via {recommended['courier_name']}"
            + (f" (Est. {recommended['etd']})" if recommended and recommended['etd'] else '')
            if serviceable and recommended
            else 'Sorry, this pincode is currently not serviceable by our courier partners.'
        ),
    }


def _extract_address_components(order):
    """Return structured (line1, line2, city, state, pincode, country) with smart fallback parsing."""
    line1 = (order.shipping_address_line1 or '').strip()
    line2 = (order.shipping_address_line2 or '').strip()
    city = (order.shipping_city or '').strip()
    state = (order.shipping_state or '').strip()
    pincode = re.sub(r'\D', '', order.shipping_pincode or '')[:6]
    country = (order.shipping_country or 'India').strip() or 'India'

    raw_addr = (order.address or '').strip()

    if not pincode and raw_addr:
        pin_match = re.search(r'\b(\d{6})\b', raw_addr)
        if pin_match:
            pincode = pin_match.group(1)

    if not line1 or not city or not state:
        # Remove trailing "- 123456" or pincode from raw_addr for cleaner token splitting
        cleaned = re.sub(r'[-,\s]*\b\d{6}\b\s*$', '', raw_addr).strip(' ,-')
        parts = [p.strip() for p in cleaned.split(',') if p.strip()]
        if not state and len(parts) >= 2:
            state = parts[-1]
        if not city and len(parts) >= 3:
            city = parts[-2]
        elif not city and len(parts) == 2:
            city = parts[-1]
        if not line1:
            addr_parts = parts[:-2] if len(parts) >= 3 else parts[:1]
            line1 = ', '.join(addr_parts) or raw_addr or 'India'
        if not line2 and len(parts) >= 4:
            line2 = parts[-3]

    # Shiprocket requires billing_address length >= 3 and <= 190
    if len(line1) < 3:
        line1 = raw_addr[:180] if len(raw_addr) >= 3 else f"{line1} Address".strip()

    return (
        line1[:190],
        line2[:190],
        (city or 'Budaun')[:50],
        (state or 'Uttar Pradesh')[:50],
        pincode,
        country[:50],
    )


def _split_customer_name(full_name):
    cleaned = re.sub(r'\s+', ' ', str(full_name or '').strip())
    if not cleaned:
        return 'Customer', ''
    parts = cleaned.split(' ', 1)
    first = parts[0][:50]
    last = parts[1][:50] if len(parts) > 1 else ''
    return first, last


def _clean_indian_phone(phone_raw):
    digits = re.sub(r'\D', '', str(phone_raw or ''))
    if len(digits) >= 10:
        return digits[-10:]
    return digits


def build_shiprocket_order_payload(order):
    """Build an official Shiprocket /orders/create/adhoc request payload from an Order."""
    line1, line2, city, state, pincode, country = _extract_address_components(order)
    if len(pincode) != 6:
        raise ShiprocketError(
            f"Order #{order.id} is missing a valid 6-digit delivery pincode. Please update Shipping Pincode on the order."
        )

    phone = _clean_indian_phone(order.number)
    if len(phone) != 10:
        raise ShiprocketError(
            f"Order #{order.id} is missing a valid 10-digit mobile number ({order.number})."
        )

    first_name, last_name = _split_customer_name(order.name)
    prefix = str(_setting('SHIPROCKET_ORDER_PREFIX', 'OMN-')).strip() or 'OMN-'
    channel_order_id = (order.shiprocket_channel_order_id or f"{prefix}{order.id}").strip()

    local_dt = timezone.localtime(order.placed_on) if order.placed_on else timezone.localtime(timezone.now())
    order_date = local_dt.strftime('%Y-%m-%d %H:%M')

    method_low = (order.method or '').lower()
    payment_method = 'COD' if ('cash' in method_low or 'cod' in method_low) else 'Prepaid'

    # Build Shiprocket order_items
    from .models import Product  # avoid circular import

    db_items = list(order.items.all())
    product_hsn_map = {}
    prod_ids = [it.product_id for it in db_items if it.product_id]
    if prod_ids:
        for prod in Product.objects.filter(id__in=prod_ids).only('id', 'hsn_code'):
            if prod.hsn_code:
                product_hsn_map[prod.id] = re.sub(r'\D', '', str(prod.hsn_code))[:8]

    order_items = []
    items_subtotal = Decimal('0.00')
    for idx, it in enumerate(db_items, start=1):
        units = max(1, int(it.quantity or 1))
        unit_price = Decimal(str(it.price or 0)).quantize(Decimal('0.01'))
        items_subtotal += unit_price * units
        item_name = it.product_name
        if it.variant_text and it.variant_text.lower() != 'standard':
            item_name = f"{item_name} ({it.variant_text})"
        sku_base = f"OMN-P{it.product_id}" if it.product_id else f"OMN-I{order.id}-{idx}"
        item_entry = {
            'name': item_name[:120],
            'sku': sku_base[:50],
            'units': units,
            'selling_price': float(unit_price),
            'discount': 0,
            'tax': 0,
        }
        hsn = product_hsn_map.get(it.product_id, '')
        if hsn:
            item_entry['hsn'] = hsn
        order_items.append(item_entry)

    if not order_items:
        fallback_price = Decimal(str(order.total_price or 0)).quantize(Decimal('0.01'))
        items_subtotal = fallback_price
        order_items.append({
            'name': (order.total_products or f"Omindri Order #{order.id}")[:120],
            'sku': f"OMN-ORD-{order.id}",
            'units': 1,
            'selling_price': float(fallback_price),
            'discount': 0,
            'tax': 0,
        })

    # Reconcile shipping_charges so sub_total + shipping_charges matches order.total_price
    shipping_charges = Decimal(str(order.shipping_fee or 0)).quantize(Decimal('0.01'))
    total_price = Decimal(str(order.total_price or 0)).quantize(Decimal('0.01'))
    if shipping_charges <= 0 and total_price > items_subtotal:
        shipping_charges = (total_price - items_subtotal).quantize(Decimal('0.01'))

    weight = float(order.package_weight or _setting('SHIPROCKET_DEFAULT_WEIGHT_KG', 0.3) or 0.3)
    length = float(order.package_length or _setting('SHIPROCKET_DEFAULT_LENGTH_CM', 15) or 15)
    breadth = float(order.package_breadth or _setting('SHIPROCKET_DEFAULT_BREADTH_CM', 12) or 12)
    height = float(order.package_height or _setting('SHIPROCKET_DEFAULT_HEIGHT_CM', 6) or 6)

    payload = {
        'order_id': channel_order_id,
        'order_date': order_date,
        'pickup_location': str(_setting('SHIPROCKET_PICKUP_LOCATION', 'Primary')).strip() or 'Primary',
        'billing_customer_name': first_name,
        'billing_last_name': last_name,
        'billing_address': line1,
        'billing_address_2': line2,
        'billing_city': city,
        'billing_pincode': pincode,
        'billing_state': state,
        'billing_country': country,
        'billing_email': (order.email or 'support@omindri.com').strip(),
        'billing_phone': phone,
        'shipping_is_billing': True,
        'order_items': order_items,
        'payment_method': payment_method,
        'shipping_charges': float(shipping_charges),
        'giftwrap_charges': 0,
        'transaction_charges': 0,
        'total_discount': 0,
        'sub_total': float(items_subtotal),
        'length': max(0.5, round(length, 2)),
        'breadth': max(0.5, round(breadth, 2)),
        'height': max(0.5, round(height, 2)),
        'weight': max(0.05, round(weight, 3)),
    }

    channel_id = str(_setting('SHIPROCKET_CHANNEL_ID', '')).strip()
    if channel_id:
        payload['channel_id'] = channel_id

    return payload


def map_shiprocket_status_to_order_status(sr_status, sr_status_id=None):
    """Map Shiprocket shipment statuses to Omindri Order.payment_status choices."""
    raw = str(sr_status or '').strip().upper()
    try:
        code = int(sr_status_id) if sr_status_id is not None and str(sr_status_id).isdigit() else None
    except (ValueError, TypeError):
        code = None

    # Shiprocket numeric shipment_status_id mapping
    if code in (7,):
        return 'delivered'
    if code in (17,):
        return 'out_for_delivery'
    if code in (6, 18, 19, 20, 42):
        return 'shipped'
    if code in (1, 2, 3, 4, 5, 13):
        return 'packed'
    if code in (8, 9, 10, 14, 15, 16):
        return 'cancelled'

    if not raw:
        return None
    if 'DELIVERED' in raw and 'UNDELIVERED' not in raw and 'RTO' not in raw:
        return 'delivered'
    if 'OUT FOR DELIVERY' in raw or 'OFD' == raw:
        return 'out_for_delivery'
    if any(tok in raw for tok in ('IN TRANSIT', 'SHIPPED', 'PICKED UP', 'DISPATCHED', 'REACHED AT DESTINATION')):
        return 'shipped'
    if any(tok in raw for tok in ('AWB ASSIGNED', 'LABEL GENERATED', 'PICKUP SCHEDULED', 'PICKUP QUEUED', 'READY TO SHIP', 'MANIFEST')):
        return 'packed'
    if any(tok in raw for tok in ('CANCEL', 'RTO DELIVERED')):
        return 'cancelled'
    if raw in ('NEW', 'PROCESSING'):
        return 'confirmed'
    return None


def create_shiprocket_order(order, auto_assign_awb=None):
    """Push an Omindri Order to Shiprocket via /orders/create/adhoc."""
    if order.shiprocket_order_id:
        return {
            'already_synced': True,
            'shiprocket_order_id': order.shiprocket_order_id,
            'shipment_id': order.shiprocket_shipment_id,
            'awb_code': order.shiprocket_awb_code,
            'status': order.shiprocket_status,
        }

    payload = build_shiprocket_order_payload(order)
    try:
        data = shiprocket_request('POST', '/orders/create/adhoc', payload=payload)
    except ShiprocketError as err:
        order.shiprocket_last_error = str(err)
        order.save(update_fields=['shiprocket_last_error'])
        raise

    sr_order_id = str(data.get('order_id') or '').strip()
    sr_shipment_id = str(data.get('shipment_id') or '').strip()
    if not sr_order_id and not sr_shipment_id:
        msg = _extract_error_message(data, fallback='Shiprocket did not return an order_id or shipment_id.')
        order.shiprocket_last_error = msg
        order.save(update_fields=['shiprocket_last_error'])
        raise ShiprocketError(msg, payload=data)

    order.shiprocket_order_id = sr_order_id
    order.shiprocket_channel_order_id = payload['order_id']
    order.shiprocket_shipment_id = sr_shipment_id
    order.shiprocket_status = str(data.get('status') or 'NEW').strip()
    if data.get('awb_code'):
        order.shiprocket_awb_code = str(data.get('awb_code')).strip()
        order.shiprocket_tracking_url = f"https://shiprocket.co/tracking/{order.shiprocket_awb_code}"
    if data.get('courier_company_id'):
        order.shiprocket_courier_id = str(data.get('courier_company_id')).strip()
    if data.get('courier_name'):
        order.shiprocket_courier_name = str(data.get('courier_name')).strip()
    order.shiprocket_last_error = ''
    order.shiprocket_synced_at = timezone.now()

    update_fields = [
        'shiprocket_order_id',
        'shiprocket_channel_order_id',
        'shiprocket_shipment_id',
        'shiprocket_status',
        'shiprocket_awb_code',
        'shiprocket_courier_id',
        'shiprocket_courier_name',
        'shiprocket_tracking_url',
        'shiprocket_last_error',
        'shiprocket_synced_at',
    ]
    order.save(update_fields=update_fields)

    should_assign = _setting('SHIPROCKET_AUTO_ASSIGN_AWB', False) if auto_assign_awb is None else bool(auto_assign_awb)
    if should_assign and order.shiprocket_shipment_id and not order.shiprocket_awb_code:
        try:
            assign_awb(order)
        except ShiprocketError as awb_err:
            logger.warning('Shiprocket order #%s created, but auto AWB assignment failed: %s', order.id, awb_err)

    return {
        'already_synced': False,
        'shiprocket_order_id': order.shiprocket_order_id,
        'shipment_id': order.shiprocket_shipment_id,
        'awb_code': order.shiprocket_awb_code,
        'courier_name': order.shiprocket_courier_name,
        'status': order.shiprocket_status,
    }


def safe_sync_order_to_shiprocket(order):
    """Best-effort auto-sync wrapper that never breaks customer checkout or PayU callbacks."""
    if not _setting('SHIPROCKET_AUTO_SYNC', True):
        return {'synced': False, 'skipped': True, 'reason': 'SHIPROCKET_AUTO_SYNC is disabled'}
    if not is_shiprocket_configured():
        return {'synced': False, 'skipped': True, 'reason': 'Shiprocket credentials not configured'}
    try:
        res = create_shiprocket_order(order)
        return {'synced': True, **res}
    except Exception as exc:
        logger.warning('Auto-sync to Shiprocket failed for Order #%s: %s', order.id, exc)
        try:
            order.shiprocket_last_error = str(exc)
            order.save(update_fields=['shiprocket_last_error'])
        except Exception:
            pass
        return {'synced': False, 'error': str(exc)}


def assign_awb(order, courier_id=None):
    """Assign courier AWB tracking code to an existing Shiprocket shipment."""
    if not order.shiprocket_shipment_id:
        raise ShiprocketError('Order is not synced to Shiprocket yet. Push the order to Shiprocket first.')

    payload = {'shipment_id': int(order.shiprocket_shipment_id)}
    if courier_id:
        payload['courier_id'] = int(courier_id)

    try:
        data = shiprocket_request('POST', '/courier/assign/awb', payload=payload)
    except ShiprocketError as err:
        order.shiprocket_last_error = str(err)
        order.save(update_fields=['shiprocket_last_error'])
        raise

    if data.get('awb_assign_status') == 0:
        msg = _extract_error_message(data, fallback='Shiprocket could not assign AWB for this shipment.')
        order.shiprocket_last_error = msg
        order.save(update_fields=['shiprocket_last_error'])
        raise ShiprocketError(msg, payload=data)

    resp_data = data.get('response', {}).get('data', {}) if isinstance(data.get('response'), dict) else {}
    awb = str(resp_data.get('awb_code') or data.get('awb_code') or '').strip()
    if not awb:
        msg = _extract_error_message(data, fallback='AWB code was not returned by Shiprocket.')
        order.shiprocket_last_error = msg
        order.save(update_fields=['shiprocket_last_error'])
        raise ShiprocketError(msg, payload=data)

    order.shiprocket_awb_code = awb
    order.shiprocket_courier_id = str(resp_data.get('courier_company_id') or order.shiprocket_courier_id or '')
    order.shiprocket_courier_name = str(resp_data.get('courier_name') or order.shiprocket_courier_name or '')
    order.shiprocket_tracking_url = f"https://shiprocket.co/tracking/{awb}"
    order.shiprocket_status = 'AWB ASSIGNED'
    if resp_data.get('pickup_scheduled_date'):
        order.shiprocket_pickup_scheduled_date = str(resp_data['pickup_scheduled_date'])
    if resp_data.get('estimated_delivery_date'):
        order.shiprocket_etd = str(resp_data['estimated_delivery_date'])
    order.shiprocket_last_error = ''
    order.shiprocket_synced_at = timezone.now()

    update_fields = [
        'shiprocket_awb_code',
        'shiprocket_courier_id',
        'shiprocket_courier_name',
        'shiprocket_tracking_url',
        'shiprocket_status',
        'shiprocket_pickup_scheduled_date',
        'shiprocket_etd',
        'shiprocket_last_error',
        'shiprocket_synced_at',
    ]
    if order.payment_status in ('pending', 'confirmed', 'processing', ''):
        order.payment_status = 'packed'
        update_fields.append('payment_status')
    order.save(update_fields=update_fields)

    return {
        'awb_code': order.shiprocket_awb_code,
        'courier_name': order.shiprocket_courier_name,
        'tracking_url': order.shiprocket_tracking_url,
    }


def request_pickup(order):
    """Schedule courier pickup for an order shipment in Shiprocket."""
    if not order.shiprocket_shipment_id:
        raise ShiprocketError('Order does not have a Shiprocket shipment ID yet.')

    try:
        data = shiprocket_request(
            'POST',
            '/courier/generate/pickup',
            payload={'shipment_id': [int(order.shiprocket_shipment_id)]},
        )
    except ShiprocketError as err:
        order.shiprocket_last_error = str(err)
        order.save(update_fields=['shiprocket_last_error'])
        raise

    resp = data.get('response', {}) if isinstance(data.get('response'), dict) else {}
    scheduled = str(resp.get('pickup_scheduled_date') or data.get('pickup_scheduled_date') or '').strip()
    order.shiprocket_pickup_scheduled_date = scheduled or order.shiprocket_pickup_scheduled_date or 'Scheduled'
    order.shiprocket_status = 'PICKUP SCHEDULED'
    order.shiprocket_last_error = ''
    order.shiprocket_synced_at = timezone.now()
    order.save(update_fields=[
        'shiprocket_pickup_scheduled_date',
        'shiprocket_status',
        'shiprocket_last_error',
        'shiprocket_synced_at',
    ])
    return {'pickup_scheduled_date': order.shiprocket_pickup_scheduled_date, 'raw': data}


def generate_label(order):
    """Generate downloadable shipping label PDF URL from Shiprocket."""
    if not order.shiprocket_shipment_id:
        raise ShiprocketError('Order does not have a Shiprocket shipment ID yet.')

    try:
        data = shiprocket_request(
            'POST',
            '/courier/generate/label',
            payload={'shipment_id': [int(order.shiprocket_shipment_id)]},
        )
    except ShiprocketError as err:
        order.shiprocket_last_error = str(err)
        order.save(update_fields=['shiprocket_last_error'])
        raise

    label_url = str(data.get('label_url') or '').strip()
    if not label_url:
        msg = _extract_error_message(data, fallback='Shiprocket did not return a label PDF URL.')
        order.shiprocket_last_error = msg
        order.save(update_fields=['shiprocket_last_error'])
        raise ShiprocketError(msg, payload=data)

    order.shiprocket_label_url = label_url
    order.shiprocket_last_error = ''
    order.shiprocket_synced_at = timezone.now()
    order.save(update_fields=['shiprocket_label_url', 'shiprocket_last_error', 'shiprocket_synced_at'])
    return {'label_url': label_url}


def generate_invoice(order):
    """Generate downloadable tax invoice PDF URL from Shiprocket."""
    if not order.shiprocket_order_id:
        raise ShiprocketError('Order does not have a Shiprocket order ID yet.')

    try:
        data = shiprocket_request(
            'POST',
            '/orders/print/invoice',
            payload={'ids': [int(order.shiprocket_order_id)]},
        )
    except ShiprocketError as err:
        order.shiprocket_last_error = str(err)
        order.save(update_fields=['shiprocket_last_error'])
        raise

    invoice_url = str(data.get('invoice_url') or '').strip()
    if not invoice_url:
        msg = _extract_error_message(data, fallback='Shiprocket did not return an invoice PDF URL.')
        order.shiprocket_last_error = msg
        order.save(update_fields=['shiprocket_last_error'])
        raise ShiprocketError(msg, payload=data)

    order.shiprocket_invoice_url = invoice_url
    order.shiprocket_last_error = ''
    order.shiprocket_synced_at = timezone.now()
    order.save(update_fields=['shiprocket_invoice_url', 'shiprocket_last_error', 'shiprocket_synced_at'])
    return {'invoice_url': invoice_url}


def _normalize_tracking_activities(activities):
    if not isinstance(activities, list):
        return []
    normalized = []
    for item in activities:
        if not isinstance(item, dict):
            continue
        normalized.append({
            'date': str(item.get('date') or item.get('sr-status-label-date') or '').strip(),
            'status': str(item.get('status') or item.get('sr-status-label') or '').strip(),
            'activity': str(item.get('activity') or item.get('status') or '').strip(),
            'location': str(item.get('location') or '').strip(),
        })
    return normalized


def fetch_tracking(order):
    """Fetch live shipment tracking scans and status from Shiprocket and update Order."""
    if order.shiprocket_awb_code:
        data = shiprocket_request('GET', f"/courier/track/awb/{order.shiprocket_awb_code}")
    elif order.shiprocket_shipment_id:
        data = shiprocket_request('GET', f"/courier/track/shipment/{order.shiprocket_shipment_id}")
    else:
        raise ShiprocketError('Order has no Shiprocket AWB or Shipment ID to track.')

    tracking_data = data.get('tracking_data') if isinstance(data, dict) else {}
    if not isinstance(tracking_data, dict):
        # Some Shiprocket endpoints wrap under the shipment_id key
        if isinstance(data, dict) and order.shiprocket_shipment_id in data:
            nested = data[order.shiprocket_shipment_id]
            tracking_data = nested.get('tracking_data', {}) if isinstance(nested, dict) else {}
        else:
            tracking_data = {}

    tracks = tracking_data.get('shipment_track') or []
    track_info = tracks[0] if isinstance(tracks, list) and tracks and isinstance(tracks[0], dict) else {}
    activities = _normalize_tracking_activities(tracking_data.get('shipment_track_activities') or [])

    current_status = str(
        track_info.get('current_status')
        or tracking_data.get('shipment_status')
        or order.shiprocket_status
        or ''
    ).strip()
    status_id = tracking_data.get('shipment_status')

    update_fields = []
    if current_status:
        order.shiprocket_status = current_status
        update_fields.append('shiprocket_status')

    awb = str(track_info.get('awb_code') or '').strip()
    if awb and awb != order.shiprocket_awb_code:
        order.shiprocket_awb_code = awb
        update_fields.append('shiprocket_awb_code')

    courier_name = str(track_info.get('courier_name') or '').strip()
    if courier_name:
        order.shiprocket_courier_name = courier_name
        update_fields.append('shiprocket_courier_name')

    track_url = str(tracking_data.get('track_url') or '').strip()
    if track_url:
        order.shiprocket_tracking_url = track_url
        update_fields.append('shiprocket_tracking_url')
    elif order.shiprocket_awb_code and not order.shiprocket_tracking_url:
        order.shiprocket_tracking_url = f"https://shiprocket.co/tracking/{order.shiprocket_awb_code}"
        update_fields.append('shiprocket_tracking_url')

    etd = str(tracking_data.get('etd') or track_info.get('edd') or '').strip()
    if etd:
        order.shiprocket_etd = etd
        update_fields.append('shiprocket_etd')

    if activities:
        order.shiprocket_tracking_data = activities
        update_fields.append('shiprocket_tracking_data')

    mapped = map_shiprocket_status_to_order_status(current_status, sr_status_id=status_id)
    if mapped and order.payment_status != 'refunded':
        order.payment_status = mapped
        update_fields.append('payment_status')

    order.shiprocket_last_error = ''
    order.shiprocket_synced_at = timezone.now()
    update_fields.extend(['shiprocket_last_error', 'shiprocket_synced_at'])
    order.save(update_fields=list(dict.fromkeys(update_fields)))

    return order.get_shipping_summary()


def cancel_shiprocket_order(order):
    """Cancel an order on Shiprocket."""
    if not order.shiprocket_order_id:
        raise ShiprocketError('Order does not have a Shiprocket order ID.')

    try:
        data = shiprocket_request(
            'POST',
            '/orders/cancel',
            payload={'ids': [int(order.shiprocket_order_id)]},
        )
    except ShiprocketError as err:
        order.shiprocket_last_error = str(err)
        order.save(update_fields=['shiprocket_last_error'])
        raise

    order.shiprocket_status = 'CANCELED'
    order.payment_status = 'cancelled'
    order.shiprocket_last_error = ''
    order.shiprocket_synced_at = timezone.now()
    order.save(update_fields=[
        'shiprocket_status',
        'payment_status',
        'shiprocket_last_error',
        'shiprocket_synced_at',
    ])
    return {'cancelled': True, 'raw': data}


def verify_webhook_token(headers):
    """Validate Shiprocket x-api-key header when SHIPROCKET_WEBHOOK_TOKEN is configured."""
    expected = str(_setting('SHIPROCKET_WEBHOOK_TOKEN', '')).strip()
    if not expected or expected in _PLACEHOLDER_VALUES:
        return True

    received = ''
    if headers:
        received = (
            headers.get('X-Api-Key')
            or headers.get('x-api-key')
            or headers.get('X-Shiprocket-Token')
            or headers.get('Authorization')
            or ''
        ).strip()
        if received.lower().startswith('bearer '):
            received = received[7:].strip()

    if not received:
        return False
    return hmac.compare_digest(expected, received)


def process_shiprocket_webhook(payload, headers=None):
    """
    Process a Shiprocket tracking status webhook event and update the matching Order.
    Returns (order, updated_bool, status_code, message).
    """
    if not verify_webhook_token(headers):
        return None, False, 403, 'Invalid Shiprocket webhook token (x-api-key mismatch).'

    if not isinstance(payload, dict) or not payload:
        return None, False, 400, 'Empty webhook payload.'

    from .models import Order

    awb = str(payload.get('awb') or payload.get('awb_code') or '').strip()
    sr_order_id = str(payload.get('sr_order_id') or '').strip()
    channel_order_id = str(payload.get('order_id') or '').strip()
    shipment_id = str(payload.get('shipment_id') or '').strip()

    q = Q()
    if awb:
        q |= Q(shiprocket_awb_code=awb)
    if sr_order_id:
        q |= Q(shiprocket_order_id=sr_order_id)
    if shipment_id:
        q |= Q(shiprocket_shipment_id=shipment_id)
    if channel_order_id:
        q |= Q(shiprocket_channel_order_id=channel_order_id)
        digits_match = re.search(r'(\d+)$', channel_order_id)
        if digits_match:
            q |= Q(id=int(digits_match.group(1)))

    order = Order.objects.filter(q).first() if q else None
    if not order:
        # Return 200 for Shiprocket webhook verification pings that use dummy IDs
        return None, False, 200, 'Webhook received (no matching local order found).'

    current_status = str(
        payload.get('current_status')
        or payload.get('shipment_status')
        or ''
    ).strip()
    status_id = payload.get('current_status_id') or payload.get('shipment_status_id')
    courier_name = str(payload.get('courier_name') or '').strip()
    etd = str(payload.get('etd') or '').strip()
    track_url = str(payload.get('tracking_url') or payload.get('track_url') or '').strip()
    scans = _normalize_tracking_activities(payload.get('scans') or [])

    update_fields = []
    if awb:
        order.shiprocket_awb_code = awb
        update_fields.append('shiprocket_awb_code')
    if sr_order_id and not order.shiprocket_order_id:
        order.shiprocket_order_id = sr_order_id
        update_fields.append('shiprocket_order_id')
    if shipment_id and not order.shiprocket_shipment_id:
        order.shiprocket_shipment_id = shipment_id
        update_fields.append('shiprocket_shipment_id')
    if courier_name:
        order.shiprocket_courier_name = courier_name
        update_fields.append('shiprocket_courier_name')
    if current_status:
        order.shiprocket_status = current_status
        update_fields.append('shiprocket_status')
    if etd:
        order.shiprocket_etd = etd
        update_fields.append('shiprocket_etd')
    if track_url:
        order.shiprocket_tracking_url = track_url
        update_fields.append('shiprocket_tracking_url')
    elif awb and not order.shiprocket_tracking_url:
        order.shiprocket_tracking_url = f"https://shiprocket.co/tracking/{awb}"
        update_fields.append('shiprocket_tracking_url')
    if scans:
        order.shiprocket_tracking_data = scans
        update_fields.append('shiprocket_tracking_data')

    mapped = map_shiprocket_status_to_order_status(current_status, sr_status_id=status_id)
    if mapped and order.payment_status != 'refunded':
        order.payment_status = mapped
        update_fields.append('payment_status')

    order.shiprocket_last_error = ''
    order.shiprocket_synced_at = timezone.now()
    update_fields.extend(['shiprocket_last_error', 'shiprocket_synced_at'])
    order.save(update_fields=list(dict.fromkeys(update_fields)))

    return order, True, 200, f"Order #{order.id} updated from Shiprocket webhook ({current_status or 'OK'})."
