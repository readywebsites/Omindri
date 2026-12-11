import json
import hashlib
import hmac
import logging
import re
import secrets
import time
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.http import JsonResponse, HttpResponse, HttpResponseRedirect
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Q, Min, Max, Avg, Count, Case, When, IntegerField
from django.db.models.functions import Coalesce
from django.core.paginator import Paginator

from .models import (
    Category, SubCategory, Banner, Product, ProductColor, ProductVariant,
    Material, ProductMaterial, parse_material_sizes,
    ProductRating, ProductReview, CustomerReview, UserAccount, EmailOTP,
    CartItem, WishlistItem, Order, OrderItem, Address, StoneAuthenticity,
    ContactMessage, Blog
)
from .shiprocket import (
    ShiprocketError,
    check_serviceability,
    fetch_tracking,
    get_shiprocket_config_status,
    is_shiprocket_configured,
    process_shiprocket_webhook,
    safe_sync_order_to_shiprocket,
)

# --------------------------------------------------------------------------
# Helper functions
# --------------------------------------------------------------------------
def parse_request_data(request):
    """Parse JSON body or POST form data."""
    if request.body:
        try:
            return json.loads(request.body.decode('utf-8'))
        except Exception:
            pass
    if request.POST:
        return request.POST.dict()
    return request.GET.dict()

def get_identifier(request):
    """Retrieve active shopping identifier (user_id or guest_id)."""
    user_id = request.session.get('user_id')
    if user_id:
        return str(user_id)
    guest_header = request.headers.get('X-Guest-Id')
    if guest_header:
        return str(guest_header)
    guest_param = request.GET.get('guest_id')
    if guest_param:
        return str(guest_param)
    if not request.session.session_key:
        request.session.create()
    return str(request.session.session_key)

def hash_password(password):
    """Hash password with sha1 (compatible with legacy PHP database)."""
    return hashlib.sha1(password.encode('utf-8')).hexdigest()

def _file_name(val):
    """Safely extract relative file path string from a FieldFile or str."""
    if not val:
        return ''
    return getattr(val, 'name', '') or str(val)


def get_product_main_image(product, colors=None):
    """Return the primary image path for a product, falling back to first gallery image."""
    color_list = colors if colors is not None else list(product.colors.all())
    for c in color_list:
        main_img = _file_name(c.main_image)
        if main_img:
            return main_img
        for i in range(1, 7):
            gal_img = _file_name(getattr(c, f'gallery{i}', None))
            if gal_img:
                return gal_img
    return ''


def get_combined_product_reviews(product):
    """
    Combine newly submitted CustomerReview entries (newest first) with
    existing pre-loaded ProductRating entries (kept untouched).
    """
    customer_revs = list(product.customer_reviews.all().order_by('-created_at', '-id'))
    legacy_revs = list(product.ratings.all().order_by('-created_at', '-id'))

    reviews_data = []
    all_scores = []

    for r in customer_revs:
        all_scores.append(r.rating)
        reviews_data.append({
            'id': f"cr-{r.id}",
            'user_name': r.user_name,
            'rating': r.rating,
            'review': r.review,
            'image': '',
            'source': 'customer',
            'created_at': r.created_at.strftime('%Y-%m-%d'),
        })

    for r in legacy_revs:
        all_scores.append(r.rating)
        reviews_data.append({
            'id': f"pr-{r.id}",
            'user_name': r.user_name,
            'rating': r.rating,
            'review': r.review,
            'image': r.image,
            'source': 'existing',
            'created_at': r.created_at.strftime('%Y-%m-%d'),
        })

    total_ratings = len(all_scores)
    avg_rating = round(sum(all_scores) / total_ratings, 1) if total_ratings else 5.0
    return reviews_data, avg_rating, total_ratings


def _save_customer_review(request, data):
    """Shared handler to persist a review grouped by product in ProductReview + CustomerReview."""
    pid_raw = data.get('pid') or data.get('product_id') or 0
    try:
        pid = int(pid_raw)
    except (TypeError, ValueError):
        pid = 0
    if not pid:
        return JsonResponse({'success': False, 'error': 'Product ID is required'}, status=400)

    product = Product.objects.filter(id=pid).first()
    if not product:
        return JsonResponse({'success': False, 'error': 'Product not found'}, status=404)

    user_name = str(data.get('user_name') or data.get('name') or '').strip()
    review_text = str(data.get('review') or data.get('comment') or '').strip()
    if not user_name:
        return JsonResponse({'success': False, 'error': 'Please enter your name.'}, status=400)
    if not review_text:
        return JsonResponse({'success': False, 'error': 'Please write your review.'}, status=400)

    try:
        rating_val = max(1, min(5, int(data.get('rating') or 5)))
    except (TypeError, ValueError):
        rating_val = 5

    user_id = request.session.get('user_id') or get_identifier(request) or 'guest'

    review_group, _ = ProductReview.objects.get_or_create(product=product)
    created = CustomerReview.objects.create(
        product_review=review_group,
        product=product,
        user_id=str(user_id),
        user_name=user_name[:255],
        rating=rating_val,
        review=review_text,
    )

    reviews_data, avg_rating, total_ratings = get_combined_product_reviews(product)
    created_payload = {
        'id': f"cr-{created.id}",
        'user_name': created.user_name,
        'rating': created.rating,
        'review': created.review,
        'image': '',
        'source': 'customer',
        'created_at': created.created_at.strftime('%Y-%m-%d'),
    }

    return JsonResponse({
        'success': True,
        'message': 'Thank you! Your review has been published.',
        'review': created_payload,
        'reviews': reviews_data,
        'rating_summary': {
            'avg_rating': avg_rating,
            'total_ratings': total_ratings,
        },
    }, status=201)


def _get_product_default_pricing(product):
    """
    Return (saleprice, mrp, discount, weight_unit) for a product.
    Prefers positive-priced ProductMaterial if configured, otherwise positive-priced ProductVariant.
    """
    materials = list(product.product_materials.all())
    pos_materials = [m for m in materials if float(m.saleprice or 0) > 0]
    if pos_materials:
        pm = pos_materials[0]
        saleprice = float(pm.saleprice)
        mrp = float(pm.mrp) if pm.mrp else saleprice
        discount = round(((mrp - saleprice) / mrp) * 100, 1) if mrp > saleprice and mrp > 0 else 0.0
        unit = pm.material.name if pm.material_id else ''
        return saleprice, mrp, discount, unit

    variants = list(product.variants.all())
    pos_variants = [v for v in variants if float(v.saleprice or 0) > 0]
    chosen_variant = pos_variants[0] if pos_variants else (variants[0] if variants else None)
    if chosen_variant:
        saleprice = float(chosen_variant.saleprice)
        mrp = float(chosen_variant.mrp) if chosen_variant.mrp else saleprice
        discount = float(chosen_variant.discount) if chosen_variant.discount else (
            round(((mrp - saleprice) / mrp) * 100, 1) if mrp > saleprice else 0.0
        )
        return saleprice, mrp, discount, chosen_variant.weight_unit

    if materials:
        pm = materials[0]
        saleprice = float(pm.saleprice)
        mrp = float(pm.mrp) if pm.mrp else saleprice
        discount = round(((mrp - saleprice) / mrp) * 100, 1) if mrp > saleprice and mrp > 0 else 0.0
        unit = pm.material.name if pm.material_id else ''
        return saleprice, mrp, discount, unit

    return 0.0, 0.0, 0.0, ''


def format_product_summary(product):
    """Format product for catalog cards and curations."""
    colors = list(product.colors.all())
    saleprice, mrp, discount, weight_unit = _get_product_default_pricing(product)

    main_img = get_product_main_image(product, colors=colors)
    image_url = f"uploaded_img/{main_img}" if main_img else ''

    # Ratings (existing + newly posted customer reviews)
    legacy_ratings = list(product.ratings.all())
    cust_ratings = list(product.customer_reviews.all())
    all_ratings = legacy_ratings + cust_ratings
    rating_count = len(all_ratings)
    avg_rating = round(sum(r.rating for r in all_ratings) / rating_count, 1) if rating_count else 5.0

    return {
        'id': product.id,
        'productname': product.productname,
        'title': product.productname,
        'category': product.category,
        'subcategory': product.subcategory,
        'product_type': product.product_type,
        'buy_purpose': product.buy_purpose or '',
        'productshortdescription': product.productshortdescription,
        'saleprice': saleprice,
        'mrp': mrp,
        'discount': discount,
        'weight_unit': weight_unit,
        'main_image': main_img,
        'image': main_img,
        'image_url': image_url,
        'avg_rating': avg_rating,
        'rating_count': rating_count or 12,
    }


def format_banner_data(b):
    """Format banner model instance for dynamic frontend consumption."""
    img = b.images or (b.banner_image.name if b.banner_image else '')
    clean_img = img.replace('banner/', '')
    img_url = f"uploaded_img/banner/{clean_img}" if clean_img else ''

    title = b.title or b.category_name or 'Sacred Offering'
    sub_title = b.sub_title or b.offername or 'SACRED OFFERING'
    description = b.description or b.top_text or ''

    # Clean single-word 3D beveled hero title
    words = [w for w in title.strip().split(' ') if w]
    first_word = ''.join(c for c in words[0].lower() if c.isalpha()) if words else 'omindri'
    hero_word = f"{first_word}." if first_word else 'omindri.'

    return {
        'id': b.id,
        'image': f"banner/{clean_img}",
        'image_url': img_url,
        'title': title,
        'sub_title': sub_title,
        'subtitle': sub_title,
        'description': description,
        'heroWord': hero_word,
        'tag': sub_title.upper(),
        'ctaText': 'Explore Sacred Items',
        'ctaLink': b.link or '/collection',
        # Badge 1: Speciality / Status (circle number + name)
        'status_label': b.status_label or 'STATUS',
        'status_circle_number': b.status_circle_number or '528',
        'badgeText': b.status_circle_number or '528',
        'status_name': b.status_name or 'Consecrated',
        'statusValue': b.status_name or 'Consecrated',
        # Badge 2: Two fields (Title and Sub Title)
        'badge2_title': b.badge2_title or 'CERTIFIED',
        'specLabel': b.badge2_title or 'CERTIFIED',
        'badge2_subtitle': b.badge2_subtitle or 'Vedic Lab Tested',
        'specValue': b.badge2_subtitle or 'Vedic Lab Tested',
        # Shuffling / Position
        'position': b.position,
        'devicetype': b.devicetype,
        'placement': b.placement,
        'status': b.status,
        'raw': {
            'id': b.id,
            'title': title,
            'sub_title': sub_title,
            'description': description,
            'status_label': b.status_label,
            'status_circle_number': b.status_circle_number,
            'status_name': b.status_name,
            'badge2_title': b.badge2_title,
            'badge2_subtitle': b.badge2_subtitle,
            'position': b.position,
            'category_name': b.category_name,
            'offername': b.offername,
            'top_text': b.top_text,
            'images': b.images,
            'link': b.link,
            'devicetype': b.devicetype,
            'placement': b.placement,
        }
    }


def format_category_data(cat):
    """Serialize Category instance with subcategories, thumbnail, and category banner image."""
    prod_count = Product.objects.filter(
        Q(categories=cat) | Q(category__icontains=cat.categoriename) | Q(category_id__contains=str(cat.id))
    ).filter(~Q(status__in=['inactive', '0', 'disabled'])).distinct().count()

    subs = []
    for sub in cat.subcategories.all():
        sub_img = sub.image or ''
        sub_url = (
            f"uploaded_img/subcategory/{sub_img}" if sub_img.startswith('subcat_')
            else (f"uploaded_img/{sub_img}" if sub_img else '')
        )
        subs.append({
            'id': sub.id,
            'name': sub.subcategory,
            'subcategory': sub.subcategory,
            'image': sub_img,
            'image_url': sub_url,
        })

    cat_img = cat.images or ''
    cat_url = (
        f"uploaded_img/catelog/{cat_img}" if cat_img.startswith('catelog_')
        else (f"uploaded_img/{cat_img}" if cat_img else '')
    )

    banner_img_name = cat.banner_image.name if cat.banner_image else ''
    banner_img_url = f"uploaded_img/{banner_img_name}" if banner_img_name else ''

    return {
        'id': cat.id,
        'name': cat.categoriename,
        'categoriename': cat.categoriename,
        'images': cat_img,
        'image': cat_url,
        'image_url': cat_url,
        'banner_image': banner_img_name,
        'banner_image_url': banner_img_url,
        'product_count': prod_count,
        'subcategories': subs,
    }


def get_recommended_products(product, limit=8):
    """Recommend active products strictly prioritized by subcategory and primary category relevance."""
    def split_tokens(val):
        return [t.strip() for t in (val or '').split(',') if t.strip()]

    prod_cats_raw = [c.categoriename.strip() for c in product.categories.all() if c.categoriename]
    for c_name in split_tokens(product.category):
        if c_name.lower() not in [x.lower() for x in prod_cats_raw]:
            prod_cats_raw.append(c_name)

    # Prefer the string field's first listed category (e.g. 'Mala' in 'Mala, Energy Stone') as primary
    first_str_cats = split_tokens(product.category)
    primary_cat = (first_str_cats[0] if first_str_cats else (prod_cats_raw[0] if prod_cats_raw else '')).lower()
    cat_set = {c.lower() for c in prod_cats_raw}

    prod_subs_raw = [s.subcategory.strip() for s in product.subcategories.all() if s.subcategory]
    for s_name in split_tokens(product.subcategory):
        if s_name.lower() not in [x.lower() for x in prod_subs_raw]:
            prod_subs_raw.append(s_name)
    sub_set = {s.lower() for s in prod_subs_raw}

    candidates = list(
        Product.objects.exclude(id=product.id)
        .filter(~Q(status__in=['inactive', '0', 'disabled']))
        .prefetch_related('variants', 'product_materials__material', 'colors', 'ratings', 'categories', 'subcategories')
        .order_by('-id')
    )

    scored = []
    fallback_pool = []
    for rp in candidates:
        rp_str_cats = split_tokens(rp.category)
        rp_cats = {c.categoriename.strip().lower() for c in rp.categories.all() if c.categoriename}
        rp_cats.update(c.lower() for c in rp_str_cats)
        rp_primary_cat = (rp_str_cats[0].lower() if rp_str_cats else (next(iter(rp_cats), '')))

        rp_subs = {s.subcategory.strip().lower() for s in rp.subcategories.all() if s.subcategory}
        rp_subs.update(s.lower() for s in split_tokens(rp.subcategory))

        sub_overlap = len(sub_set & rp_subs)
        cat_overlap = len(cat_set & rp_cats)
        has_primary_cat = 1 if (primary_cat and primary_cat in rp_cats) else 0
        exact_primary_match = 1 if (primary_cat and rp_primary_cat == primary_cat) else 0

        if sub_overlap > 0 or cat_overlap > 0:
            score = (
                1 if sub_overlap > 0 else 0,
                has_primary_cat,
                exact_primary_match,
                sub_overlap,
                cat_overlap,
                rp.id,
            )
            scored.append((score, rp))
        else:
            fallback_pool.append(rp)

    scored.sort(key=lambda pair: pair[0], reverse=True)
    picked = [rp for _, rp in scored[:limit]]

    # Only pad up to 4 items if the product's category & subcategory have fewer than 4 items total
    if len(picked) < 4:
        for rp in fallback_pool:
            if len(picked) >= 4:
                break
            picked.append(rp)

    return [format_product_summary(rp) for rp in picked]


# --------------------------------------------------------------------------
# 1. TEST API VIEW
# --------------------------------------------------------------------------
@csrf_exempt
def test_api_view(request):
    return JsonResponse({
        'success': True,
        'message': 'Omindri Django API Working Successfully',
        'status': 'healthy'
    })


STORE_BOOTSTRAP_CACHE_KEY = 'omindri:store_bootstrap:v2'
STORE_HOMEPAGE_INLINE_CACHE_KEY = 'omindri:homepage_inline:v2'
STORE_CATEGORIES_CACHE_KEY = 'omindri:store_categories:v2'
STORE_BANNERS_CACHE_KEY = 'omindri:store_banners:v2'
STORE_CACHE_TTL_SECONDS = 300


def invalidate_storefront_cache():
    cache.delete_many([
        STORE_BOOTSTRAP_CACHE_KEY,
        STORE_HOMEPAGE_INLINE_CACHE_KEY,
        STORE_CATEGORIES_CACHE_KEY,
        STORE_BANNERS_CACHE_KEY,
    ])


def get_bootstrap_payload():
    """Build or return cached storefront bootstrap payload."""
    cached_payload = cache.get(STORE_BOOTSTRAP_CACHE_KEY)
    if cached_payload is not None:
        return cached_payload

    # Categories with subcategories & product counts
    categories = Category.objects.filter(~Q(status__in=['inactive', '0', 'disabled'])).prefetch_related('subcategories').order_by('categoriename')
    categories_data = [format_category_data(cat) for cat in categories]

    # Banners (Dynamic & Shuffled by Position)
    desktop_banners = []
    mobile_banners = []
    all_banners_list = []
    all_banners = Banner.objects.filter(~Q(status__in=['inactive', '0', 'disabled'])).order_by('position', 'id')

    for b in all_banners:
        normalized = format_banner_data(b)
        all_banners_list.append(normalized)

        dev = (b.devicetype or '').lower().strip()
        if dev == 'mobile' or 'phone' in dev:
            mobile_banners.append(normalized)
        elif dev == 'desktop':
            desktop_banners.append(normalized)
        else:
            # 'All' or unset: available for both desktop and mobile
            desktop_banners.append(normalized)
            mobile_banners.append(normalized)

    # Ensure desktop & mobile have banners if any exist
    if not desktop_banners and all_banners_list:
        desktop_banners = list(all_banners_list)
    if not mobile_banners and all_banners_list:
        mobile_banners = list(all_banners_list)

    # Canonical curation IDs matching live reference and homepageCanonical.js
    canonical_trending_ids = [163, 243, 153, 262, 264, 220, 272, 168, 158, 244]
    canonical_new_arrivals_ids = [205, 193, 251, 216, 219, 206, 250, 196, 223, 202]
    canonical_rudraksha_ids = [159, 140, 158, 157, 150, 164, 153, 154, 152, 262]
    canonical_energy_stone_ids = [266, 223, 192, 217, 249, 211, 244, 225, 243, 204]
    canonical_popular_ids = [211, 246, 252, 224, 197, 245, 226, 134, 227, 190]
    canonical_gifting_ids = [195, 200, 205, 204, 199, 209, 272, 270, 207, 202]
    canonical_frame_ids = [268, 185, 209, 186, 187, 269, 227]
    canonical_jaap_mala_ids = [173, 263, 180, 182, 197, 142, 171, 145]

    active_products = list(
        Product.objects.filter(~Q(status__in=['inactive', '0', 'disabled']))
        .prefetch_related('variants', 'product_materials__material', 'colors', 'ratings', 'customer_reviews')
    )
    prod_by_id = {p.id: p for p in active_products}
    formatted_by_id = {}

    def get_summary(prod):
        summary = formatted_by_id.get(prod.id)
        if summary is None:
            summary = format_product_summary(prod)
            formatted_by_id[prod.id] = summary
        return summary

    def get_ordered(ids, limit=10):
        res = []
        for i in ids:
            if i in prod_by_id:
                res.append(get_summary(prod_by_id[i]))
        if len(res) < limit:
            for p in active_products:
                if p.id not in ids and len(res) < limit:
                    res.append(get_summary(p))
        return res[:limit]

    trending_list = get_ordered(canonical_trending_ids, 10)
    new_arrivals_list = get_ordered(canonical_new_arrivals_ids, 10)
    rudraksha_list = get_ordered(canonical_rudraksha_ids, 10)
    energy_stone_list = get_ordered(canonical_energy_stone_ids, 10)
    popular_list = get_ordered(canonical_popular_ids, 10)
    gifting_list = get_ordered(canonical_gifting_ids, 10)
    frames_list = get_ordered(canonical_frame_ids, 7)
    jaap_mala_list = get_ordered(canonical_jaap_mala_ids, 8)

    curations = {
        'trending': trending_list,
        'newArrivals': new_arrivals_list,
        'rudraksha': rudraksha_list,
        'energyStones': energy_stone_list,
        'popular': popular_list,
        'gifting': gifting_list,
        'frames': frames_list,
        'sacredFrames': frames_list,
        'jaapMala': jaap_mala_list,
        'bestsellers': popular_list,
        # Backwards-compatible keys
        'trending_products': trending_list,
        'best_sellers': popular_list,
        'sacred_rudraksha': rudraksha_list,
        'gemstones': energy_stone_list,
        'vedic_yantras_idols': frames_list,
    }

    payload = {
        'success': True,
        'data': {
            'categories': categories_data,
            'banners': {
                'desktop': desktop_banners,
                'mobile': mobile_banners,
                'all': all_banners_list,
            },
            'curations': curations,
            'store_info': {
                'name': 'Omindri',
                'phone': '+91 75992 55633',
                'email': 'support@omindri.com',
                'tagline': 'Consecrated Vedic & Sacred Rudraksha',
            }
        }
    }
    cache.set(STORE_BOOTSTRAP_CACHE_KEY, payload, STORE_CACHE_TTL_SECONDS)
    return payload


def get_homepage_inline_context():
    """
    Return a compact, cached dict with:
      - lcp_desktop_url, lcp_mobile_url (for <link rel="preload" as="image">)
      - inline_json (slim bootstrap payload for zero-waterfall first paint on '/')
    """
    cached = cache.get(STORE_HOMEPAGE_INLINE_CACHE_KEY)
    if cached is not None:
        return cached

    full = get_bootstrap_payload()
    data = full.get('data') or {}
    all_banners = (data.get('banners') or {}).get('all') or []

    def _slim_banner(b):
        return {
            'id': b.get('id'),
            'image': b.get('image'),
            'image_url': b.get('image_url'),
            'title': b.get('title'),
            'sub_title': b.get('sub_title'),
            'description': b.get('description'),
            'tag': b.get('tag'),
            'ctaText': b.get('ctaText'),
            'ctaLink': b.get('ctaLink'),
            'status_label': b.get('status_label'),
            'status_circle_number': b.get('status_circle_number'),
            'status_name': b.get('status_name'),
            'badge2_title': b.get('badge2_title'),
            'badge2_subtitle': b.get('badge2_subtitle'),
            'position': b.get('position'),
        }

    def _slim_product(p):
        return {
            'id': p.get('id'),
            'productname': p.get('productname'),
            'title': p.get('title'),
            'category': p.get('category'),
            'saleprice': p.get('saleprice'),
            'mrp': p.get('mrp'),
            'discount': p.get('discount'),
            'main_image': p.get('main_image'),
            'image_url': p.get('image_url'),
            'avg_rating': p.get('avg_rating'),
            'rating_count': p.get('rating_count'),
        }

    slim_banners = [_slim_banner(b) for b in all_banners]
    cur = data.get('curations') or {}
    slim_data = {
        'categories': [
            {'id': c.get('id'), 'name': c.get('name'), 'categoriename': c.get('categoriename')}
            for c in (data.get('categories') or [])
        ],
        'banners': {'all': slim_banners},
        'curations': {
            'trending': [_slim_product(p) for p in (cur.get('trending') or [])[:8]],
            'newArrivals': [_slim_product(p) for p in (cur.get('newArrivals') or [])[:8]],
            'rudraksha': [_slim_product(p) for p in (cur.get('rudraksha') or [])[:4]],
            'energyStones': [_slim_product(p) for p in (cur.get('energyStones') or [])[:4]],
            'jaapMala': [_slim_product(p) for p in (cur.get('jaapMala') or [])[:4]],
            'frames': [_slim_product(p) for p in (cur.get('frames') or [])[:4]],
            'gifting': [_slim_product(p) for p in (cur.get('gifting') or [])[:4]],
        },
        'store_info': data.get('store_info') or {},
    }

    first_banner = slim_banners[0] if slim_banners else None
    lcp_url = (first_banner.get('image_url') or '').lstrip('/') if first_banner else ''

    # Safe JSON for embedding inside <script type="application/json">
    safe_json = json.dumps(slim_data, separators=(',', ':')).replace('</', '<\\/')
    ctx = {
        'lcp_image_url': f'/{lcp_url}' if lcp_url else '',
        'inline_json': safe_json,
    }
    cache.set(STORE_HOMEPAGE_INLINE_CACHE_KEY, ctx, STORE_CACHE_TTL_SECONDS)
    return ctx


# --------------------------------------------------------------------------
# 2. BOOTSTRAP API VIEW
# --------------------------------------------------------------------------
@csrf_exempt
def bootstrap_view(request):
    try:
        payload = get_bootstrap_payload()
        resp = JsonResponse(payload)
        resp['Cache-Control'] = 'public, max-age=60, stale-while-revalidate=300'
        return resp
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 3B. STORE REVIEWS API VIEW (GET product reviews / POST new review)
# --------------------------------------------------------------------------
@csrf_exempt
def store_reviews_view(request):
    try:
        if request.method == 'POST':
            data = parse_request_data(request)
            return _save_customer_review(request, data)

        pid_raw = request.GET.get('pid') or request.GET.get('product_id') or request.GET.get('id') or 0
        try:
            pid = int(pid_raw)
        except (TypeError, ValueError):
            pid = 0
        if not pid:
            return JsonResponse({'success': False, 'error': 'Product ID is required'}, status=400)

        product = (
            Product.objects.filter(id=pid)
            .prefetch_related('ratings', 'customer_reviews')
            .first()
        )
        if not product:
            return JsonResponse({'success': False, 'error': 'Product not found'}, status=404)

        reviews_data, avg_rating, total_ratings = get_combined_product_reviews(product)
        return JsonResponse({
            'success': True,
            'product_id': product.id,
            'productname': product.productname,
            'reviews': reviews_data,
            'rating_summary': {
                'avg_rating': avg_rating,
                'total_ratings': total_ratings,
            },
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 3. STORE PRODUCTS API VIEW (and Products API)
# --------------------------------------------------------------------------
@csrf_exempt
def store_products_view(request):
    try:
        data = parse_request_data(request)
        action = data.get('action') or request.GET.get('action')

        # 0. Submit Rating / Review
        if request.method == 'POST' and action in ('submit_rating', 'submit_review'):
            return _save_customer_review(request, data)

        # 1. Single Product Detail (?id=<pid>)
        product_id = request.GET.get('id')
        if product_id:
            pid = int(product_id)
            product = (
                Product.objects.filter(id=pid)
                .prefetch_related(
                    'variants',
                    'product_materials__material',
                    'colors',
                    'ratings',
                    'customer_reviews',
                    'categories',
                    'subcategories',
                )
                .first()
            )
            if not product:
                return JsonResponse({'success': False, 'error': 'Product not found'}, status=404)

            # Colors & Gallery
            colors_data = []
            gallery = []
            for c in product.colors.all():
                main_img = _file_name(c.main_image)
                g1 = _file_name(c.gallery1)
                g2 = _file_name(c.gallery2)
                g3 = _file_name(c.gallery3)
                g4 = _file_name(c.gallery4)
                g5 = _file_name(c.gallery5)
                g6 = _file_name(c.gallery6)
                vid = _file_name(c.video)
                if main_img:
                    gallery.append(main_img)
                for g in (g1, g2, g3, g4, g5, g6):
                    if g:
                        gallery.append(g)
                colors_data.append({
                    'id': c.id,
                    'color_name': c.color_name,
                    'main_image': main_img,
                    'gallery1': g1,
                    'gallery2': g2,
                    'gallery3': g3,
                    'gallery4': g4,
                    'gallery5': g5,
                    'gallery6': g6,
                    'video': vid,
                })
            # Deduplicate gallery
            gallery = list(dict.fromkeys(gallery))

            # Variants
            variants_data = []
            for v in product.variants.all():
                saleprice = float(v.saleprice)
                mrp = float(v.mrp) if v.mrp else saleprice
                variants_data.append({
                    'id': v.id,
                    'saleprice': saleprice,
                    'mrp': mrp,
                    'discount': float(v.discount or 0),
                    'quantity': v.quantity,
                    'weight_unit': v.weight_unit,
                    'title': v.weight_unit or 'Standard',
                    'sku': v.sku or f"SKU-{product.id}-{v.id}",
                })

            # Materials (material-based pricing + material-specific sizes)
            materials_data = []
            for pm in product.product_materials.all():
                m_saleprice = float(pm.saleprice)
                m_mrp = float(pm.mrp) if pm.mrp else m_saleprice
                m_discount = (
                    round(((m_mrp - m_saleprice) / m_mrp) * 100, 1)
                    if m_mrp > m_saleprice and m_mrp > 0
                    else 0.0
                )
                m_img = _file_name(pm.material.image) if pm.material_id else ''
                materials_data.append({
                    'id': pm.id,
                    'material_id': pm.material_id,
                    'name': pm.material.name if pm.material_id else '',
                    'subtitle': (pm.material.subtitle or '') if pm.material_id else '',
                    'image': m_img,
                    'image_url': f"uploaded_img/{m_img}" if m_img else '',
                    'saleprice': m_saleprice,
                    'mrp': m_mrp,
                    'discount': m_discount,
                    'quantity': pm.quantity,
                    'sizes': parse_material_sizes(pm.sizes),
                })

            # Ratings & Reviews (existing + newly posted customer reviews)
            reviews_data, avg_rating, total_ratings = get_combined_product_reviews(product)

            # Dynamic category + subcategory recommended products
            related_products = get_recommended_products(product, limit=8)

            default_pricing = (
                materials_data[0]
                if materials_data
                else (variants_data[0] if variants_data else {'saleprice': 0.0, 'mrp': 0.0, 'discount': 0.0})
            )

            product_data = {
                'id': product.id,
                'productname': product.productname,
                'title': product.productname,
                'productshortdescription': product.productshortdescription,
                'productlongdescription': product.productlongdescription,
                'category': product.category,
                'category_id': product.category_id,
                'subcategory': product.subcategory,
                'categories': [{'id': c.id, 'name': c.categoriename} for c in product.categories.all()],
                'subcategories': [{'id': s.id, 'name': s.subcategory, 'category_id': s.category_id} for s in product.subcategories.all()],
                'product_type': product.product_type,
                'buy_purpose': product.buy_purpose,
                'variant_label_1': product.variant_label_1 or 'Bead Size / Variant',
                'variant_label_2': product.variant_label_2 or 'Color / Metal',
                'status': product.status,
                'colors': colors_data,
                'variants': variants_data,
                'materials': materials_data,
                'saleprice': default_pricing['saleprice'],
                'mrp': default_pricing['mrp'],
                'discount': default_pricing['discount'],
                'main_image': gallery[0] if gallery else '',
                'image': gallery[0] if gallery else '',
                'image_url': f"uploaded_img/{gallery[0]}" if gallery else '',
                'gallery': gallery,
                'avg_rating': avg_rating,
                'rating_count': total_ratings,
                'total_ratings': total_ratings,
                'rating_summary': {
                    'avg_rating': avg_rating,
                    'total_ratings': total_ratings,
                },
                'reviews': reviews_data,
                'related_products': related_products,
            }
            return JsonResponse({
                'success': True,
                'data': product_data,
                'product': product_data,
            })

        # 2. Product Catalog List with Filtering & Sorting
        qs = Product.objects.filter(~Q(status__in=['inactive', '0', 'disabled'])).prefetch_related('variants', 'product_materials__material', 'colors', 'ratings', 'customer_reviews')

        cat_raw = (request.GET.get('category') or request.GET.get('category_id') or '').strip()
        clean_slug = ''
        if cat_raw and cat_raw.lower() not in ['all', 'collection', '']:
            clean_slug = cat_raw.lower().replace('_', ' ').replace('-', ' ').strip()
            cat_obj = Category.objects.filter(
                Q(categoriename__iexact=cat_raw) |
                Q(categoriename__iexact=clean_slug) |
                Q(id=int(cat_raw) if cat_raw.isdigit() else -1)
            ).first()
            if clean_slug in ['jaap mala', 'jaap', 'jaapmala']:
                qs = qs.filter(
                    Q(subcategories__subcategory__icontains='Jaap Mala') |
                    Q(subcategory__icontains='Jaap Mala') |
                    Q(productname__icontains='Jaap Mala') |
                    Q(productname__icontains='Japa Mala') |
                    Q(product_type__icontains='Jaap Mala')
                )
            elif clean_slug in ['rudraksha', '67']:
                qs = qs.filter(Q(categories__id=67) | Q(category__icontains='Rudraksha') | Q(category_id__contains='67') | Q(productname__icontains='Rudraksha'))
            elif clean_slug in ['energy stone', 'energy', 'stone', '68']:
                qs = qs.filter(Q(categories__id=68) | Q(category__icontains='Energy Stone') | Q(category_id__contains='68') | Q(product_type__icontains='Energy Stone'))
            elif clean_slug in ['mala', '65']:
                qs = qs.filter(Q(categories__id=65) | Q(category__icontains='Mala') | Q(category_id__contains='65') | Q(product_type__icontains='Mala'))
            elif clean_slug in ['frames', 'frame', 'fram', '69']:
                qs = qs.filter(Q(categories__id=69) | Q(category__icontains='Frames') | Q(category_id__contains='69') | Q(productname__icontains='Frame'))
            elif clean_slug in ['gifting', 'gift', '70']:
                qs = qs.filter(Q(categories__id=70) | Q(category__icontains='Gifting') | Q(category_id__contains='70') | Q(productname__icontains='Gift'))
            elif clean_slug in ['idol', 'idols', '71']:
                qs = qs.filter(Q(categories__id=71) | Q(category__icontains='Idol') | Q(category_id__contains='71') | Q(productname__icontains='Idol'))
            elif clean_slug in ['rakhi', '72']:
                qs = qs.filter(Q(categories__id=72) | Q(category__icontains='Rakhi') | Q(category_id__contains='72') | Q(productname__icontains='Rakhi'))
            elif clean_slug in ['anklet', 'anklets', '73']:
                qs = qs.filter(
                    Q(categories__id=73) |
                    Q(category__icontains='Anklet') |
                    Q(subcategories__subcategory__icontains='Anklet') |
                    Q(subcategory__icontains='Anklet') |
                    Q(productname__icontains='Anklet')
                )
            elif clean_slug in ['bracelet', 'bracelets', '74']:
                qs = qs.filter(
                    Q(categories__id=74) |
                    Q(category__icontains='Bracelet') |
                    Q(subcategories__subcategory__icontains='Bracelet') |
                    Q(subcategory__icontains='Bracelet') |
                    Q(productname__icontains='Bracelet')
                )
            elif cat_obj:
                qs = qs.filter(Q(categories=cat_obj) | Q(category__icontains=cat_obj.categoriename) | Q(category_id__contains=str(cat_obj.id)))
            else:
                qs = qs.filter(Q(categories__categoriename__icontains=clean_slug) | Q(category__icontains=clean_slug) | Q(category_id__icontains=clean_slug) | Q(category__icontains=cat_raw))

        subcat = (request.GET.get('subcategory') or '').strip()
        if subcat and subcat.lower() not in ['all', 'all available idol products']:
            clean_sub = subcat.replace('_', ' ').replace('-', ' ').strip()
            qs = qs.filter(
                Q(subcategories__subcategory__icontains=clean_sub) |
                Q(subcategory__icontains=clean_sub) |
                Q(subcategory__icontains=subcat) |
                Q(metakeyword__icontains=clean_sub) |
                Q(productname__icontains=clean_sub)
            )

        ptype = (request.GET.get('type') or request.GET.get('product_type') or '').strip()
        if ptype and ptype.lower() not in ['all']:
            clean_type = ptype.lower().strip()
            qs = qs.filter(
                Q(product_type__icontains=ptype) |
                Q(product_type__icontains=clean_type) |
                Q(buy_purpose__icontains=ptype) |
                Q(metakeyword__icontains=ptype)
            )

        purpose = (request.GET.get('purpose') or request.GET.get('buy_purpose') or '').strip()
        if purpose and purpose.lower() not in ['all']:
            qs = qs.filter(Q(buy_purpose__icontains=purpose) | Q(metakeyword__icontains=purpose))

        search = (request.GET.get('search') or '').strip()
        if search:
            qs = qs.filter(
                Q(productname__icontains=search) |
                Q(productshortdescription__icontains=search) |
                Q(category__icontains=search) |
                Q(subcategory__icontains=search) |
                Q(metakeyword__icontains=search)
            )

        min_val = None
        min_price = request.GET.get('min_price')
        if min_price is not None and str(min_price).strip() != '':
            try:
                parsed_min = float(str(min_price).strip())
                if parsed_min >= 0:
                    min_val = parsed_min
            except (ValueError, TypeError):
                pass

        max_val = None
        max_price = request.GET.get('max_price')
        if max_price is not None and str(max_price).strip() != '':
            try:
                parsed_max = float(str(max_price).strip())
                if parsed_max > 0:
                    max_val = parsed_max
            except (ValueError, TypeError):
                pass

        # Deduplicate results from M2M queries
        qs = qs.distinct()

        # Sorting
        sort = request.GET.get('sort', 'newest')
        if sort in ['popular', 'popularity']:
            if clean_slug in ['energy stone', 'energy', 'stone', '68']:
                qs = qs.annotate(
                    num_ratings=Count('ratings', distinct=True),
                    cat_priority=Case(
                        When(category__iexact='Energy Stone', then=0),
                        When(subcategory__icontains='Frame', then=2),
                        default=1,
                        output_field=IntegerField(),
                    ),
                ).order_by('cat_priority', '-num_ratings', '-id')
            else:
                qs = qs.annotate(num_ratings=Count('ratings', distinct=True)).order_by('-num_ratings', '-id')
        elif sort not in ('price_low', 'price_high'):
            qs = qs.order_by('-id')

        # Evaluate accurate card display price filtering & price sorting
        if min_val is not None or max_val is not None or sort in ('price_low', 'price_high'):
            all_items = list(qs)
            priced_items = []
            for item in all_items:
                sp, _, _, _ = _get_product_default_pricing(item)
                if min_val is not None and sp < min_val:
                    continue
                if max_val is not None and sp > max_val:
                    continue
                priced_items.append((sp, item))

            if sort == 'price_low':
                priced_items.sort(key=lambda pair: (pair[0] <= 0, pair[0], -pair[1].id))
            elif sort == 'price_high':
                priced_items.sort(key=lambda pair: (-pair[0], -pair[1].id))

            filtered_objects = [pair[1] for pair in priced_items]
        else:
            filtered_objects = qs

        # Pagination
        page = int(request.GET.get('page') or 1)
        limit = int(request.GET.get('limit') or 40)
        paginator = Paginator(filtered_objects, limit)
        current_page = paginator.get_page(page)

        products_list = [format_product_summary(p) for p in current_page.object_list]

        # 4 Special products for category page side highlights
        special_qs = Product.objects.filter(~Q(status__in=['inactive', '0', 'disabled'])).prefetch_related('variants', 'product_materials__material', 'colors', 'ratings')[:4]
        special_products = [format_product_summary(sp) for sp in special_qs]

        result_payload = {
            'total': paginator.count,
            'page': page,
            'limit': limit,
            'total_pages': paginator.num_pages,
            'max_price': 50000,
            'special_products': special_products,
            'products': products_list
        }

        return JsonResponse({
            'success': True,
            'data': result_payload,
            'products': products_list,
            'total': paginator.count,
            'page': page,
            'limit': limit,
            'total_pages': paginator.num_pages,
            'special_products': special_products,
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 4. STORE CATEGORIES API VIEW
# --------------------------------------------------------------------------
@csrf_exempt
def store_categories_view(request):
    try:
        cached_payload = cache.get(STORE_CATEGORIES_CACHE_KEY)
        if cached_payload is not None:
            resp = JsonResponse(cached_payload)
            resp['Cache-Control'] = 'public, max-age=60, stale-while-revalidate=300'
            return resp

        categories = Category.objects.filter(~Q(status__in=['inactive', '0', 'disabled'])).prefetch_related('subcategories').order_by('categoriename')
        categories_data = [format_category_data(cat) for cat in categories]

        payload = {'success': True, 'categories': categories_data}
        cache.set(STORE_CATEGORIES_CACHE_KEY, payload, STORE_CACHE_TTL_SECONDS)
        resp = JsonResponse(payload)
        resp['Cache-Control'] = 'public, max-age=60, stale-while-revalidate=300'
        return resp
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 5. STORE BANNERS API VIEW
# --------------------------------------------------------------------------
@csrf_exempt
def store_banners_view(request):
    try:
        cached_payload = cache.get(STORE_BANNERS_CACHE_KEY)
        if cached_payload is not None:
            resp = JsonResponse(cached_payload)
            resp['Cache-Control'] = 'public, max-age=60, stale-while-revalidate=300'
            return resp

        desktop_banners = []
        mobile_banners = []
        all_banners_list = []

        banners = Banner.objects.filter(~Q(status__in=['inactive', '0', 'disabled'])).order_by('position', 'id')
        for b in banners:
            normalized = format_banner_data(b)
            all_banners_list.append(normalized)

            dev = (b.devicetype or '').lower().strip()
            if dev == 'mobile' or 'phone' in dev:
                mobile_banners.append(normalized)
            elif dev == 'desktop':
                desktop_banners.append(normalized)
            else:
                desktop_banners.append(normalized)
                mobile_banners.append(normalized)

        if not desktop_banners and all_banners_list:
            desktop_banners = list(all_banners_list)
        if not mobile_banners and all_banners_list:
            mobile_banners = list(all_banners_list)

        payload = {
            'success': True,
            'banners': {
                'desktop': desktop_banners,
                'mobile': mobile_banners,
                'all': all_banners_list
            }
        }
        cache.set(STORE_BANNERS_CACHE_KEY, payload, STORE_CACHE_TTL_SECONDS)
        resp = JsonResponse(payload)
        resp['Cache-Control'] = 'public, max-age=60, stale-while-revalidate=300'
        return resp
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 6. STORE AUTH API VIEW (Email-Only OTP Verification via Google SMTP)
# --------------------------------------------------------------------------
OTP_EXPIRY_MINUTES = 10
OTP_RESEND_COOLDOWN_SECONDS = 30
OTP_MAX_ATTEMPTS = 5


def _hash_email_otp(email, otp_code):
    return hmac.new(
        settings.SECRET_KEY.encode('utf-8'),
        f"{email.lower()}:{otp_code}".encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()


def _serialize_user(user):
    return {
        'id': user.id,
        'name': user.name,
        'email': user.email,
        'number': user.number or '',
        'is_email_verified': bool(user.is_email_verified),
        'accountnumber': user.accountnumber,
        'ifsccode': user.ifsccode,
        'bankname': user.bankname,
    }


def _get_logged_in_user(request):
    """Return the logged-in UserAccount from session, or None for guests."""
    user_id = request.session.get('user_id')
    if not user_id:
        return None
    return UserAccount.objects.filter(id=user_id).first()


def _build_cart_payload(items_data):
    subtotal = Decimal('0.00')
    total_mrp = Decimal('0.00')
    total_items = 0
    for item in items_data:
        qty = max(1, int(item.get('quantity') or 1))
        sp = Decimal(str(item.get('saleprice') or 0))
        mrp = Decimal(str(item.get('mrp') or 0))
        if mrp <= 0:
            mrp = sp
        subtotal += sp * qty
        total_mrp += mrp * qty
        total_items += qty

    free_threshold = Decimal('999.00')
    shipping = Decimal('70.00') if (0 < subtotal < free_threshold) else Decimal('0.00')
    savings = max(Decimal('0.00'), total_mrp - subtotal)
    final_total = subtotal + shipping

    return {
        'items': items_data,
        'total_items': total_items,
        'item_count': total_items,
        'subtotal': float(subtotal),
        'total_mrp': float(total_mrp),
        'savings': float(savings),
        'shipping': float(shipping),
        'shipping_fee': float(shipping),
        'free_shipping_threshold': float(free_threshold),
        'free_shipping_eligible': subtotal >= free_threshold,
        'total': float(final_total),
        'grand_total': float(final_total),
    }


def _send_otp_email(email, otp_code):
    subject = f"{otp_code} is your Omindri verification code"
    text_body = (
        f"Namaste,\n\n"
        f"Your Omindri email verification code is: {otp_code}\n\n"
        f"This code is valid for {OTP_EXPIRY_MINUTES} minutes. "
        f"Please do not share this code with anyone.\n\n"
        f"If you did not request this login code, you can safely ignore this email.\n\n"
        f"With blessings,\nTeam Omindri"
    )
    html_body = f"""
    <div style="font-family: Georgia, 'Times New Roman', serif; background-color: #FAF4E8; padding: 32px 16px; color: #3A2B18;">
      <div style="max-width: 520px; margin: 0 auto; background: #FFFDF9; border: 1px solid #E5D6B8; border-radius: 14px; overflow: hidden; box-shadow: 0 8px 24px rgba(110, 82, 42, 0.08);">
        <div style="background: linear-gradient(135deg, #B8904C 0%, #8E6A30 100%); padding: 22px 24px; text-align: center;">
          <h1 style="margin: 0; font-size: 24px; letter-spacing: 0.14em; color: #FFFDF9; font-weight: 600;">OMINDRI</h1>
          <p style="margin: 4px 0 0; font-family: Arial, sans-serif; font-size: 11px; letter-spacing: 0.16em; text-transform: uppercase; color: #FAF4E8;">Consecrated Vedic &amp; Sacred Rudraksha</p>
        </div>
        <div style="padding: 28px 28px 24px; font-family: Arial, sans-serif; line-height: 1.6;">
          <p style="margin: 0 0 12px; font-size: 15px; color: #3A2B18;">Namaste,</p>
          <p style="margin: 0 0 20px; font-size: 14px; color: #5C4B37;">
            Use the verification code below to sign in to your Omindri account. This code expires in <strong>{OTP_EXPIRY_MINUTES} minutes</strong>.
          </p>
          <div style="text-align: center; margin: 22px 0;">
            <span style="display: inline-block; background: #FAF4E8; border: 1.5px solid #B99555; border-radius: 10px; padding: 14px 32px; font-size: 30px; font-weight: 700; letter-spacing: 0.3em; color: #3A2B18; font-family: 'Courier New', monospace;">{otp_code}</span>
          </div>
          <p style="margin: 20px 0 0; font-size: 12px; color: #8A765C;">
            Never share this verification code with anyone. If you did not request this email, please ignore it.
          </p>
        </div>
      </div>
    </div>
    """
    msg = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[email],
    )
    msg.attach_alternative(html_body, 'text/html')
    msg.send(fail_silently=False)


@csrf_exempt
def store_auth_view(request):
    try:
        data = parse_request_data(request)
        action = (data.get('action') or request.GET.get('action') or 'check').strip()

        # 1. CHECK SESSION
        if action == 'check':
            user_id = request.session.get('user_id')
            if user_id:
                user = UserAccount.objects.filter(id=user_id).first()
                if user:
                    return JsonResponse({
                        'success': True,
                        'authenticated': True,
                        'user': _serialize_user(user),
                    })
            return JsonResponse({'success': True, 'authenticated': False, 'user': None})

        # 2. SEND EMAIL VERIFICATION OTP
        if action == 'send_otp':
            email = (data.get('email') or '').strip().lower()
            if not email:
                return JsonResponse({'success': False, 'error': 'Please enter your email address.'}, status=400)
            try:
                validate_email(email)
            except ValidationError:
                return JsonResponse({'success': False, 'error': 'Please enter a valid email address.'}, status=400)

            # Check SMTP configuration before generating OTP
            if settings.EMAIL_BACKEND == 'django.core.mail.backends.smtp.EmailBackend':
                if not settings.EMAIL_HOST_USER or not settings.EMAIL_HOST_PASSWORD:
                    return JsonResponse({
                        'success': False,
                        'error': 'Email service is not configured yet. Please add EMAIL_HOST_USER and EMAIL_HOST_PASSWORD in backend/.env.',
                    }, status=503)

            now = timezone.now()
            latest = EmailOTP.objects.filter(email=email).first()
            if latest and (now - latest.created_at).total_seconds() < OTP_RESEND_COOLDOWN_SECONDS:
                wait_sec = int(OTP_RESEND_COOLDOWN_SECONDS - (now - latest.created_at).total_seconds()) + 1
                return JsonResponse({
                    'success': False,
                    'error': f'Please wait {wait_sec} seconds before requesting a new verification code.',
                    'retry_after': wait_sec,
                }, status=429)

            otp_code = f"{secrets.randbelow(1000000):06d}"
            try:
                _send_otp_email(email, otp_code)
            except Exception as mail_err:
                logging.getLogger(__name__).exception('Failed to send OTP email to %s', email)
                return JsonResponse({
                    'success': False,
                    'error': f'Could not send verification email. Please verify your Gmail SMTP credentials in backend/.env. ({mail_err})',
                }, status=502)

            # Invalidate previous unused OTPs and store hashed OTP
            EmailOTP.objects.filter(email=email, is_used=False).update(is_used=True)
            EmailOTP.objects.create(
                email=email,
                otp_hash=_hash_email_otp(email, otp_code),
                expires_at=now + timedelta(minutes=OTP_EXPIRY_MINUTES),
            )

            existing_user = UserAccount.objects.filter(email__iexact=email).first()
            return JsonResponse({
                'success': True,
                'email': email,
                'is_existing_user': bool(existing_user),
                'expires_in_minutes': OTP_EXPIRY_MINUTES,
                'cooldown_seconds': OTP_RESEND_COOLDOWN_SECONDS,
                'message': f'A 6-digit verification code has been sent to {email}.',
            })

        # 3. VERIFY EMAIL OTP & SIGN IN / REGISTER
        if action == 'verify_otp':
            email = (data.get('email') or '').strip().lower()
            otp_code = ''.join(ch for ch in str(data.get('otp') or '') if ch.isdigit())
            name = (data.get('name') or '').strip()

            if not email or len(otp_code) != 6:
                return JsonResponse({
                    'success': False,
                    'error': 'Please enter your email and the 6-digit verification code.',
                }, status=400)

            record = EmailOTP.objects.filter(email=email, is_used=False).first()
            if not record:
                return JsonResponse({
                    'success': False,
                    'error': 'No active verification code found. Please request a new code.',
                }, status=400)

            if timezone.now() > record.expires_at:
                record.is_used = True
                record.save(update_fields=['is_used'])
                return JsonResponse({
                    'success': False,
                    'error': 'This verification code has expired. Please request a new code.',
                }, status=400)

            if record.attempts >= OTP_MAX_ATTEMPTS:
                record.is_used = True
                record.save(update_fields=['is_used'])
                return JsonResponse({
                    'success': False,
                    'error': 'Too many invalid attempts. Please request a new verification code.',
                }, status=429)

            expected_hash = _hash_email_otp(email, otp_code)
            if not hmac.compare_digest(record.otp_hash, expected_hash):
                record.attempts += 1
                if record.attempts >= OTP_MAX_ATTEMPTS:
                    record.is_used = True
                record.save(update_fields=['attempts', 'is_used'])
                remaining = max(0, OTP_MAX_ATTEMPTS - record.attempts)
                return JsonResponse({
                    'success': False,
                    'error': (
                        f'Invalid verification code. {remaining} attempt(s) remaining.'
                        if remaining > 0
                        else 'Too many invalid attempts. Please request a new verification code.'
                    ),
                }, status=400)

            # OTP Verified!
            record.is_used = True
            record.save(update_fields=['is_used'])

            user = UserAccount.objects.filter(email__iexact=email).first()
            is_new_user = False
            if user:
                updated_fields = []
                if not user.is_email_verified:
                    user.is_email_verified = True
                    updated_fields.append('is_email_verified')
                if name and (not user.name or user.name == 'Devotee'):
                    user.name = name
                    updated_fields.append('name')
                if updated_fields:
                    user.save(update_fields=updated_fields)
            else:
                is_new_user = True
                fallback_name = email.split('@')[0].replace('.', ' ').replace('_', ' ').strip().title() or 'Devotee'
                user = UserAccount.objects.create(
                    name=name or fallback_name,
                    email=email,
                    is_email_verified=True,
                )

            # Clear any temporary guest cart/wishlist from session; logged-in email loads its own DB items
            request.session.pop('guest_cart', None)
            request.session.pop('guest_wishlist', None)

            request.session['user_id'] = user.id
            request.session['user_name'] = user.name
            request.session['user_number'] = user.number or ''
            request.session['user_email'] = user.email

            return JsonResponse({
                'success': True,
                'authenticated': True,
                'is_new_user': is_new_user,
                'message': f"Welcome to Omindri, {user.name}!" if is_new_user else f"Welcome back, {user.name}!",
                'user': _serialize_user(user),
            })

        # 4. LOGOUT
        if action == 'logout':
            request.session.flush()
            return JsonResponse({'success': True, 'message': 'Logged out successfully'})

        # 5. UPDATE PROFILE
        if action == 'update_profile':
            user_id = request.session.get('user_id')
            if not user_id:
                return JsonResponse({'success': False, 'error': 'Please login first'}, status=401)

            user = UserAccount.objects.filter(id=user_id).first()
            if not user:
                return JsonResponse({'success': False, 'error': 'User not found'}, status=404)

            new_name = (data.get('name') or '').strip()
            if new_name:
                user.name = new_name
            if 'number' in data:
                raw_num = (data.get('number') or '').strip()
                user.number = raw_num or None
            if 'accountnumber' in data:
                user.accountnumber = (data.get('accountnumber') or '').strip()
            if 'ifsccode' in data:
                user.ifsccode = (data.get('ifsccode') or '').strip()
            if 'bankname' in data:
                user.bankname = (data.get('bankname') or '').strip()
            user.save()

            request.session['user_name'] = user.name
            request.session['user_number'] = user.number or ''

            return JsonResponse({
                'success': True,
                'message': 'Profile updated successfully',
                'user': _serialize_user(user),
            })

        return JsonResponse({'success': False, 'error': 'Invalid action'}, status=400)
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 7. STORE CART API VIEW
# Logged-in users: saved in DB (CartItem) keyed by email -> syncs across devices & Admin
# Guests (not logged in): temporary session-only cart -> NEVER saved in DB / Admin
# --------------------------------------------------------------------------
def _resolve_cart_selection(product, data):
    """
    Resolve (variant_id, saleprice, mrp, variant_text) for a cart item.
    Supports both Material+Size selections (price determined strictly by selected material)
    and standard ProductVariant selections.
    """
    variant_id = int(data.get('variant_id') or 0)
    product_material_id = int(data.get('product_material_id') or data.get('material_id') or 0)
    selected_size = str(data.get('size') or data.get('selected_size') or '').strip()

    pm = None
    if product_material_id:
        pm = product.product_materials.select_related('material').filter(id=product_material_id).first()
        if not pm:
            pm = product.product_materials.select_related('material').filter(material_id=product_material_id).first()
    elif not variant_id:
        pm = product.product_materials.select_related('material').first()

    if pm:
        saleprice = pm.saleprice
        mrp = pm.mrp if pm.mrp and pm.mrp > 0 else saleprice
        sizes_list = pm.parse_sizes()
        mat_name = pm.material.name if pm.material_id else 'Material'
        chosen_size = ''
        if selected_size:
            for s in sizes_list:
                if selected_size.lower() in (s['raw'].lower(), s['label'].lower()):
                    chosen_size = s['raw']
                    break
            if not chosen_size:
                chosen_size = selected_size
        elif sizes_list:
            chosen_size = sizes_list[0]['raw']

        v_text = f"{mat_name} • {chosen_size}" if chosen_size else mat_name
        return 0, saleprice, mrp, v_text[:255]

    variant = product.variants.filter(id=variant_id).first() if variant_id else None
    if not variant:
        variant = product.variants.first()

    saleprice = variant.saleprice if variant else Decimal('0.00')
    mrp = variant.mrp if variant and variant.mrp else saleprice
    v_text = variant.weight_unit if variant and variant.weight_unit else 'Standard'
    return (variant.id if variant else 0), saleprice, mrp, v_text


@csrf_exempt
def store_cart_view(request):
    try:
        data = parse_request_data(request)
        action = data.get('action') or request.GET.get('action') or 'get'
        user = _get_logged_in_user(request)

        # ---- LOGGED-IN USER (PERSISTED IN DB BY EMAIL) ----
        if user and user.email:
            email = user.email.strip().lower()

            if request.method == 'POST' and action == 'add':
                pid = int(data.get('pid') or data.get('product_id') or 0)
                qty = max(1, int(data.get('quantity') or 1))

                if not pid:
                    return JsonResponse({'success': False, 'error': 'Product ID is required'}, status=400)

                product = (
                    Product.objects.filter(id=pid)
                    .prefetch_related('variants', 'product_materials__material', 'colors')
                    .first()
                )
                if not product:
                    return JsonResponse({'success': False, 'error': 'Product not found'}, status=404)

                main_img = get_product_main_image(product)
                resolved_vid, saleprice, mrp, v_text = _resolve_cart_selection(product, data)

                existing = CartItem.objects.filter(
                    user_email__iexact=email, product=product, variant_text=v_text
                ).first()
                if existing:
                    existing.quantity += qty
                    existing.saleprice = saleprice
                    existing.mrp = mrp
                    existing.main_images = main_img
                    existing.save()
                else:
                    CartItem.objects.create(
                        user_id=email,
                        user_email=email,
                        product=product,
                        variant_id=resolved_vid,
                        productname=product.productname,
                        saleprice=saleprice,
                        mrp=mrp,
                        quantity=qty,
                        variant_text=v_text,
                        main_images=main_img,
                    )

            elif request.method == 'POST' and action == 'update':
                cart_id = int(data.get('cart_id') or 0)
                qty = int(data.get('quantity') or 0)
                if cart_id:
                    qs = CartItem.objects.filter(id=cart_id, user_email__iexact=email)
                    if qty <= 0:
                        qs.delete()
                    else:
                        qs.update(quantity=qty)

            elif request.method == 'POST' and action == 'remove':
                cart_id = int(data.get('cart_id') or 0)
                if cart_id:
                    CartItem.objects.filter(id=cart_id, user_email__iexact=email).delete()

            elif request.method == 'POST' and action == 'clear':
                CartItem.objects.filter(
                    Q(user_email__iexact=email) | Q(user_id=email) | Q(user_id=str(user.id))
                ).delete()
                request.session['guest_cart'] = []
                request.session.modified = True

            cart_items = CartItem.objects.filter(user_email__iexact=email).order_by('-id')
            items_data = []
            for item in cart_items:
                item_total = item.saleprice * item.quantity
                img = item.main_images or ''
                items_data.append({
                    'id': item.id,
                    'pid': item.product_id,
                    'product_id': item.product_id,
                    'variant_id': item.variant_id,
                    'productname': item.productname,
                    'name': item.productname,
                    'saleprice': float(item.saleprice),
                    'price': float(item.saleprice),
                    'mrp': float(item.mrp if item.mrp and item.mrp > 0 else item.saleprice),
                    'quantity': item.quantity,
                    'variant_text': item.variant_text,
                    'main_images': img,
                    'image': img,
                    'image_url': f"uploaded_img/{img}" if img else '',
                    'line_total': float(item_total),
                    'total': float(item_total),
                })

            return JsonResponse({
                'success': True,
                'saved_to_account': True,
                'user_email': email,
                'cart': _build_cart_payload(items_data),
            })

        # ---- GUEST USER (EPHEMERAL SESSION ONLY — NOT SAVED TO DB) ----
        guest_cart = list(request.session.get('guest_cart') or [])

        if request.method == 'POST' and action == 'add':
            pid = int(data.get('pid') or data.get('product_id') or 0)
            qty = max(1, int(data.get('quantity') or 1))

            if not pid:
                return JsonResponse({'success': False, 'error': 'Product ID is required'}, status=400)

            product = (
                Product.objects.filter(id=pid)
                .prefetch_related('variants', 'product_materials__material', 'colors')
                .first()
            )
            if not product:
                return JsonResponse({'success': False, 'error': 'Product not found'}, status=404)

            main_img = get_product_main_image(product)
            resolved_vid, saleprice_dec, mrp_dec, v_text = _resolve_cart_selection(product, data)
            saleprice = float(saleprice_dec)
            mrp = float(mrp_dec)

            found = False
            for item in guest_cart:
                if int(item.get('product_id') or 0) == product.id and item.get('variant_text') == v_text:
                    item['quantity'] = int(item.get('quantity') or 1) + qty
                    item['line_total'] = round(saleprice * item['quantity'], 2)
                    item['total'] = item['line_total']
                    found = True
                    break
            if not found:
                new_id = max([int(i.get('id') or 0) for i in guest_cart], default=0) + 1
                guest_cart.insert(0, {
                    'id': new_id,
                    'pid': product.id,
                    'product_id': product.id,
                    'variant_id': resolved_vid,
                    'productname': product.productname,
                    'name': product.productname,
                    'saleprice': saleprice,
                    'price': saleprice,
                    'mrp': mrp,
                    'quantity': qty,
                    'variant_text': v_text,
                    'main_images': main_img,
                    'image': main_img,
                    'image_url': f"uploaded_img/{main_img}" if main_img else '',
                    'line_total': round(saleprice * qty, 2),
                    'total': round(saleprice * qty, 2),
                })
            request.session['guest_cart'] = guest_cart

        elif request.method == 'POST' and action == 'update':
            cart_id = int(data.get('cart_id') or 0)
            qty = int(data.get('quantity') or 0)
            if cart_id:
                if qty <= 0:
                    guest_cart = [i for i in guest_cart if int(i.get('id') or 0) != cart_id]
                else:
                    for item in guest_cart:
                        if int(item.get('id') or 0) == cart_id:
                            item['quantity'] = qty
                            item['line_total'] = round(float(item.get('saleprice') or 0) * qty, 2)
                            item['total'] = item['line_total']
                            break
                request.session['guest_cart'] = guest_cart

        elif request.method == 'POST' and action == 'remove':
            cart_id = int(data.get('cart_id') or 0)
            if cart_id:
                guest_cart = [i for i in guest_cart if int(i.get('id') or 0) != cart_id]
                request.session['guest_cart'] = guest_cart

        elif request.method == 'POST' and action == 'clear':
            guest_cart = []
            request.session['guest_cart'] = []
            request.session.modified = True

        return JsonResponse({
            'success': True,
            'saved_to_account': False,
            'cart': _build_cart_payload(guest_cart),
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 8. STORE ORDERS, ADDRESSES & PAYU PAYMENT GATEWAY VIEWS
# --------------------------------------------------------------------------
def _clear_order_cart(request, user=None, email='', user_id=''):
    """Remove ordered items from DB cart (for logged-in users) and guest session cart."""
    filters = Q()
    resolved_email = (email or (user.email if user and user.email else '')).strip().lower()
    resolved_uid = str(user.id) if user else str(user_id or '').strip()

    if resolved_email:
        filters |= Q(user_email__iexact=resolved_email) | Q(user_id__iexact=resolved_email)
    if resolved_uid and resolved_uid != '0':
        filters |= Q(user_id=resolved_uid)

    if filters:
        CartItem.objects.filter(filters).delete()

    if hasattr(request, 'session'):
        request.session['guest_cart'] = []
        request.session.modified = True


def _sanitize_payu_field(value, max_len=100, default=''):
    """Strip pipe/control chars that would corrupt PayU SHA-512 hash concatenation."""
    cleaned = re.sub(r'[|\r\n\t]+', ' ', str(value or '')).strip()
    cleaned = re.sub(r'\s+', ' ', cleaned)
    return (cleaned[:max_len] if cleaned else default)


def _payu_request_hash(
    key, txnid, amount, productinfo, firstname, email, salt,
    udf1='', udf2='', udf3='', udf4='', udf5='',
):
    """Official PayU India Hosted Checkout SHA-512 request hash."""
    hash_string = (
        f"{key}|{txnid}|{amount}|{productinfo}|{firstname}|{email}|"
        f"{udf1}|{udf2}|{udf3}|{udf4}|{udf5}||||||{salt}"
    )
    return hashlib.sha512(hash_string.encode('utf-8')).hexdigest().lower()


def _payu_verify_response_hash(payload, salt):
    """Official PayU India reverse SHA-512 hash verification for surl/furl/webhook."""
    status = str(payload.get('status') or '')
    key = str(payload.get('key') or '')
    txnid = str(payload.get('txnid') or '')
    amount = str(payload.get('amount') or '')
    productinfo = str(payload.get('productinfo') or '')
    firstname = str(payload.get('firstname') or '')
    email = str(payload.get('email') or '')
    udf1 = str(payload.get('udf1') or '')
    udf2 = str(payload.get('udf2') or '')
    udf3 = str(payload.get('udf3') or '')
    udf4 = str(payload.get('udf4') or '')
    udf5 = str(payload.get('udf5') or '')
    additional_charges = str(payload.get('additionalCharges') or '').strip()
    received_hash = str(payload.get('hash') or '').strip().lower()

    if not received_hash or not salt:
        return False

    base_seq = (
        f"{salt}|{status}||||||{udf5}|{udf4}|{udf3}|{udf2}|{udf1}|"
        f"{email}|{firstname}|{productinfo}|{amount}|{txnid}|{key}"
    )
    hash_string = f"{additional_charges}|{base_seq}" if additional_charges else base_seq
    expected_hash = hashlib.sha512(hash_string.encode('utf-8')).hexdigest().lower()
    return hmac.compare_digest(expected_hash, received_hash)


def _resolve_payu_callback_base(request):
    configured = getattr(settings, 'PAYU_CALLBACK_BASE_URL', '').strip().rstrip('/')
    if configured:
        return configured
    origin = request.build_absolute_uri('/').rstrip('/')
    # Ensure live domains always receive HTTPS callbacks so HTTP->HTTPS redirects never strip PayU POST body
    if origin.startswith('http://') and not re.match(r'^http://(localhost|127\.0\.0\.1)(:\d+)?$', origin, re.IGNORECASE):
        origin = 'https://' + origin[len('http://'):]
    return origin


def _resolve_local_frontend_origin(request):
    origin = (request.headers.get('Origin') or '').strip().rstrip('/')
    if origin and re.match(r'^https?://(localhost|127\.0\.0\.1)(:\d+)?$', origin, re.IGNORECASE):
        return origin
    return ''


def _find_order_from_payu_payload(payload):
    udf1 = str(payload.get('udf1') or '').strip()
    if udf1.isdigit():
        order = Order.objects.filter(id=int(udf1)).first()
        if order:
            return order
    txnid = str(payload.get('txnid') or '').strip()
    m = re.match(r'^OMN(\d+)T', txnid, re.IGNORECASE)
    if m:
        return Order.objects.filter(id=int(m.group(1))).first()
    return None


def _process_payu_callback_payload(request, payload, is_webhook=False):
    logger = logging.getLogger(__name__)
    payu_key = getattr(settings, 'PAYU_MERCHANT_KEY', '').strip()
    payu_salt = getattr(settings, 'PAYU_MERCHANT_SALT', '').strip()

    order = _find_order_from_payu_payload(payload)
    status = str(payload.get('status') or '').strip().lower()
    txnid = str(payload.get('txnid') or '').strip()
    mihpayid = str(payload.get('mihpayid') or '').strip()
    amount_raw = str(payload.get('amount') or '').strip()
    payload_key = str(payload.get('key') or '').strip()
    udf2_email = str(payload.get('udf2') or payload.get('email') or '').strip().lower()
    udf3_origin = str(payload.get('udf3') or '').strip().rstrip('/')
    error_message = str(
        payload.get('error_Message') or payload.get('error_message') or payload.get('field9') or ''
    ).strip()

    frontend_base = (
        udf3_origin
        if re.match(r'^https?://(localhost|127\.0\.0\.1)(:\d+)?$', udf3_origin, re.IGNORECASE)
        else ''
    )

    if not order:
        logger.warning('PayU callback received for unknown order. txnid=%s udf1=%s', txnid, payload.get('udf1'))
        if is_webhook:
            return JsonResponse({'success': False, 'error': 'Order not found'}, status=404)
        qs = urlencode({'payment': 'failed', 'reason': 'Order record not found.'})
        return HttpResponseRedirect(f"{frontend_base}/checkout?{qs}")

    hash_valid = bool(payu_key and payu_salt and payload_key == payu_key and _payu_verify_response_hash(payload, payu_salt))

    amount_valid = False
    try:
        paid_amount = Decimal(amount_raw).quantize(Decimal('0.01'))
        expected_amount = order.total_price.quantize(Decimal('0.01'))
        amount_valid = (paid_amount == expected_amount)
    except (InvalidOperation, ValueError, TypeError):
        amount_valid = False

    if status == 'success' and hash_valid and amount_valid:
        if order.payment_status in ('pending', 'cancelled', ''):
            order.payment_status = 'confirmed'
        ref = mihpayid or txnid
        if ref:
            order.method = f"online payment (PayU #{ref})"[:100]
        else:
            order.method = 'online payment (PayU)'
        order.save(update_fields=['payment_status', 'method'])

        _clear_order_cart(
            request,
            user=_get_logged_in_user(request),
            email=order.email or udf2_email,
            user_id=order.user_id,
        )

        # Auto-sync verified prepaid order to Shiprocket (non-blocking / safe)
        safe_sync_order_to_shiprocket(order)

        if is_webhook:
            return JsonResponse({
                'success': True,
                'order_id': order.id,
                'order_status': order.payment_status,
                'order_status_label': order.get_order_status_label(),
            })

        qs = urlencode({'order_id': order.id, 'payment': 'success', 'txnid': txnid})
        return HttpResponseRedirect(f"{frontend_base}/order-complete?{qs}")

    # Failed, cancelled, or tampered payment
    reason = error_message or 'Payment could not be verified or was cancelled.'
    if not hash_valid:
        logger.warning('PayU callback hash verification failed for order #%s (txnid=%s)', order.id, txnid)
        reason = 'Payment verification failed. If money was debited, please contact support with your transaction ID.'
    elif not amount_valid and status == 'success':
        logger.warning('PayU callback amount mismatch for order #%s: expected=%s got=%s', order.id, order.total_price, amount_raw)
        reason = 'Payment amount verification mismatch. Please contact support.'

    if order.payment_status == 'pending':
        order.payment_status = 'cancelled'
        order.save(update_fields=['payment_status'])

    if is_webhook:
        return JsonResponse({'success': False, 'order_id': order.id, 'error': reason}, status=400)

    qs = urlencode({'payment': 'failed', 'order_id': order.id, 'reason': reason[:220]})
    return HttpResponseRedirect(f"{frontend_base}/checkout?{qs}")


@csrf_exempt
def payu_success_view(request):
    payload = request.POST.dict() if request.method == 'POST' else request.GET.dict()
    return _process_payu_callback_payload(request, payload, is_webhook=False)


@csrf_exempt
def payu_failure_view(request):
    payload = request.POST.dict() if request.method == 'POST' else request.GET.dict()
    return _process_payu_callback_payload(request, payload, is_webhook=False)


@csrf_exempt
def payu_webhook_view(request):
    payload = parse_request_data(request)
    return _process_payu_callback_payload(request, payload, is_webhook=True)


# --------------------------------------------------------------------------
# 8B. SHIPROCKET SHIPPING & TRACKING API VIEWS
# --------------------------------------------------------------------------
@csrf_exempt
def shiprocket_status_view(request):
    return JsonResponse({
        'success': True,
        'shiprocket': get_shiprocket_config_status(),
    })


@csrf_exempt
def shiprocket_serviceability_view(request):
    try:
        data = parse_request_data(request)
        pincode = (
            data.get('pincode')
            or data.get('delivery_postcode')
            or request.GET.get('pincode')
            or request.GET.get('delivery_postcode')
            or ''
        )
        cod_raw = data.get('cod') if 'cod' in data else request.GET.get('cod', '1')
        cod = str(cod_raw).strip().lower() not in ('0', 'false', 'no', 'prepaid')
        weight_raw = data.get('weight') or request.GET.get('weight')
        weight = None
        if weight_raw is not None and str(weight_raw).strip() != '':
            try:
                weight = float(weight_raw)
            except (TypeError, ValueError):
                weight = None

        result = check_serviceability(delivery_pincode=pincode, weight=weight, cod=cod)
        return JsonResponse({'success': True, **result})
    except ShiprocketError as err:
        return JsonResponse({'success': False, 'error': str(err)}, status=400)
    except Exception as err:
        return JsonResponse({'success': False, 'error': str(err)}, status=500)


@csrf_exempt
def shiprocket_webhook_view(request):
    if request.method == 'GET':
        return JsonResponse({'success': True, 'message': 'Omindri Shiprocket webhook endpoint is active.'})
    try:
        payload = parse_request_data(request)
        order, updated, status_code, message = process_shiprocket_webhook(payload, headers=request.headers)
        return JsonResponse({
            'success': status_code < 400,
            'updated': updated,
            'order_id': order.id if order else None,
            'message': message,
        }, status=status_code)
    except Exception as err:
        logging.getLogger(__name__).exception('Shiprocket webhook processing failed')
        return JsonResponse({'success': False, 'error': str(err)}, status=500)


@csrf_exempt
def store_orders_view(request):
    try:
        data = parse_request_data(request)
        action = data.get('action') or request.GET.get('action') or 'get_orders'
        user = _get_logged_in_user(request)

        # 1. PLACE ORDER
        if action == 'place_order':
            user_id = str(user.id) if user else '0'
            name = (data.get('name') or (user.name if user else '')).strip()
            number = (data.get('number') or (user.number if user and user.number else '')).strip()
            email = (data.get('email') or (user.email if user else '')).strip().lower()
            method = (data.get('method') or 'cash on delivery').strip().lower()
            address = (data.get('address') or '').strip()
            is_cod = ('cash' in method or 'cod' in method)

            if not name or not number or not address:
                return JsonResponse({'success': False, 'error': 'Name, phone number, and delivery address are required'}, status=400)

            if not is_cod:
                if not email:
                    return JsonResponse(
                        {'success': False, 'error': 'Please enter a valid email address to proceed with PayU online payment.'},
                        status=400,
                    )
                try:
                    validate_email(email)
                except ValidationError:
                    return JsonResponse({'success': False, 'error': 'Please enter a valid email address for online payment.'}, status=400)

                payu_key = getattr(settings, 'PAYU_MERCHANT_KEY', '').strip()
                payu_salt = getattr(settings, 'PAYU_MERCHANT_SALT', '').strip()
                if not payu_key or not payu_salt:
                    return JsonResponse({
                        'success': False,
                        'error': 'PayU online payment is not configured yet. Please add PAYU_MERCHANT_KEY and PAYU_MERCHANT_SALT in backend/.env.',
                    }, status=503)

            order_lines = []
            if user and user.email:
                db_cart = list(CartItem.objects.filter(user_email__iexact=user.email))
                for ci in db_cart:
                    order_lines.append({
                        'product_id': ci.product_id,
                        'product_name': ci.productname,
                        'price': ci.saleprice,
                        'quantity': ci.quantity,
                        'variant_text': ci.variant_text,
                        'product_image': ci.main_images,
                    })
            else:
                guest_cart = list(request.session.get('guest_cart') or [])
                for gc in guest_cart:
                    order_lines.append({
                        'product_id': int(gc.get('product_id') or 0),
                        'product_name': gc.get('productname') or 'Sacred Offering',
                        'price': Decimal(str(gc.get('saleprice') or 0)),
                        'quantity': max(1, int(gc.get('quantity') or 1)),
                        'variant_text': gc.get('variant_text') or '',
                        'product_image': gc.get('main_images') or '',
                    })

            if not order_lines:
                return JsonResponse({'success': False, 'error': 'Your cart is empty'}, status=400)

            subtotal = Decimal('0.00')
            prod_names = []
            for line in order_lines:
                subtotal += (line['price'] * line['quantity'])
                prod_names.append(f"{line['product_name']} ({line['quantity']})")

            shipping = Decimal('70.00') if (0 < subtotal < Decimal('999.00')) else Decimal('0.00')
            total_price = (subtotal + shipping).quantize(Decimal('0.01'))
            total_products_str = ', '.join(prod_names)

            # Structured shipping address fields for Shiprocket
            flat_no = (data.get('flat_no') or data.get('flat_house_no') or '').strip()
            street = (data.get('street') or data.get('street_society') or '').strip()
            locality = (data.get('locality') or '').strip()
            addr_line1 = (data.get('shipping_address_line1') or '').strip()
            if not addr_line1:
                addr_line1 = ', '.join(p for p in (flat_no, street) if p) or address[:190]
            addr_line2 = (data.get('shipping_address_line2') or locality or '').strip()
            ship_city = (data.get('shipping_city') or data.get('city') or '').strip()
            ship_state = (data.get('shipping_state') or data.get('state') or '').strip()
            ship_pincode = re.sub(r'\D', '', str(data.get('shipping_pincode') or data.get('pincode') or ''))[:6]
            if not ship_pincode:
                pin_match = re.search(r'\b(\d{6})\b', address)
                if pin_match:
                    ship_pincode = pin_match.group(1)
            ship_country = (data.get('shipping_country') or data.get('country') or 'India').strip() or 'India'

            default_wt = Decimal(str(getattr(settings, 'SHIPROCKET_DEFAULT_WEIGHT_KG', 0.3) or 0.3))
            default_len = Decimal(str(getattr(settings, 'SHIPROCKET_DEFAULT_LENGTH_CM', 15) or 15))
            default_brd = Decimal(str(getattr(settings, 'SHIPROCKET_DEFAULT_BREADTH_CM', 12) or 12))
            default_hgt = Decimal(str(getattr(settings, 'SHIPROCKET_DEFAULT_HEIGHT_CM', 6) or 6))

            order = Order.objects.create(
                user_id=user_id,
                name=name,
                number=number,
                email=email,
                method='cash on delivery' if is_cod else 'online payment (PayU - Pending)',
                address=address,
                total_products=total_products_str,
                total_price=total_price,
                payment_status='pending',
                shipping_address_line1=addr_line1[:255],
                shipping_address_line2=addr_line2[:255],
                shipping_city=ship_city[:100],
                shipping_state=ship_state[:100],
                shipping_pincode=ship_pincode[:20],
                shipping_country=ship_country[:100],
                shipping_fee=shipping,
                package_weight=default_wt,
                package_length=default_len,
                package_breadth=default_brd,
                package_height=default_hgt,
            )

            for line in order_lines:
                OrderItem.objects.create(
                    order=order,
                    product_id=line['product_id'],
                    product_name=line['product_name'],
                    price=line['price'],
                    quantity=line['quantity'],
                    variant_text=line['variant_text'],
                    product_image=line['product_image'],
                )

            # Cash on Delivery: confirm order creation, clear cart, and auto-sync to Shiprocket
            if is_cod:
                _clear_order_cart(request, user=user, email=email, user_id=user_id)
                safe_sync_order_to_shiprocket(order)
                return JsonResponse({
                    'success': True,
                    'order_id': order.id,
                    'method': 'cash on delivery',
                    'total_price': float(total_price),
                    'cart_cleared': True,
                    'shipping': order.get_shipping_summary(),
                    'message': 'Order placed successfully! Cash on delivery selected.'
                }, status=201)

            # Online Payment via PayU Hosted Checkout:
            # Cart stays intact until PayU confirms payment in /api/payu/success/
            payu_key = getattr(settings, 'PAYU_MERCHANT_KEY', '').strip()
            payu_salt = getattr(settings, 'PAYU_MERCHANT_SALT', '').strip()
            payu_url = getattr(settings, 'PAYU_BASE_URL', 'https://secure.payu.in/_payment').strip()

            txnid = f"OMN{order.id}T{int(time.time())}"[:25]
            amount_str = f"{total_price:.2f}"
            productinfo = _sanitize_payu_field(f"Omindri Order {order.id}", max_len=95, default='Omindri Order')
            firstname = _sanitize_payu_field(name.split(' ')[0] if name else 'Customer', max_len=60, default='Customer')
            phone_digits = re.sub(r'\D', '', number)
            payu_phone = phone_digits[-10:] if len(phone_digits) >= 10 else phone_digits

            callback_base = _resolve_payu_callback_base(request)
            surl = f"{callback_base}/api/payu/success/"
            furl = f"{callback_base}/api/payu/failure/"

            udf1 = str(order.id)
            udf2 = (user.email.strip().lower() if (user and user.email) else email)
            udf3 = _resolve_local_frontend_origin(request)
            udf4 = ''
            udf5 = ''

            hash_val = _payu_request_hash(
                key=payu_key,
                txnid=txnid,
                amount=amount_str,
                productinfo=productinfo,
                firstname=firstname,
                email=email,
                salt=payu_salt,
                udf1=udf1,
                udf2=udf2,
                udf3=udf3,
                udf4=udf4,
                udf5=udf5,
            )

            return JsonResponse({
                'success': True,
                'order_id': order.id,
                'method': 'online payment',
                'payment_gateway': 'payu',
                'total_price': float(total_price),
                'cart_cleared': False,
                'txnid': txnid,
                'payu_url': payu_url,
                'payu_params': {
                    'key': payu_key,
                    'txnid': txnid,
                    'amount': amount_str,
                    'productinfo': productinfo,
                    'firstname': firstname,
                    'email': email,
                    'phone': payu_phone,
                    'surl': surl,
                    'furl': furl,
                    'udf1': udf1,
                    'udf2': udf2,
                    'udf3': udf3,
                    'udf4': udf4,
                    'udf5': udf5,
                    'hash': hash_val,
                },
            }, status=201)

        # 2. GET USER ORDERS (by user_id OR verified email)
        if action == 'get_orders':
            if not user:
                return JsonResponse({'success': False, 'error': 'Please login to view orders'}, status=401)

            orders = Order.objects.filter(
                Q(user_id=str(user.id)) | Q(email__iexact=user.email)
            ).prefetch_related('items').order_by('-id')
            orders_data = []
            for o in orders:
                items = [{
                    'id': it.id,
                    'product_id': it.product_id,
                    'product_name': it.product_name,
                    'price': float(it.price),
                    'quantity': it.quantity,
                    'variant_text': it.variant_text,
                    'product_image': it.product_image,
                    'image_url': f"uploaded_img/{it.product_image}" if it.product_image else '',
                } for it in o.items.all()]

                shipping_info = o.get_shipping_summary()
                orders_data.append({
                    'id': o.id,
                    'user_id': o.user_id,
                    'name': o.name,
                    'number': o.number,
                    'email': o.email,
                    'method': o.method,
                    'address': o.address,
                    'total_products': o.total_products,
                    'total_price': float(o.total_price),
                    'order_status': o.payment_status,
                    'order_status_label': o.get_order_status_label(),
                    'payment_status': o.payment_status,
                    'placed_on': o.placed_on.strftime('%Y-%m-%d %H:%M:%S'),
                    'awb_code': shipping_info['awb_code'],
                    'courier_name': shipping_info['courier_name'],
                    'tracking_url': shipping_info['tracking_url'],
                    'shiprocket_status': shipping_info['shiprocket_status'],
                    'etd': shipping_info['etd'],
                    'shipping': shipping_info,
                    'items': items,
                })

            return JsonResponse({'success': True, 'orders': orders_data})

        # 3. GET SAVED ADDRESSES (for logged-in email)
        if action == 'get_addresses':
            if not user:
                return JsonResponse({'success': True, 'addresses': []})
            addrs = Address.objects.filter(
                Q(user_email__iexact=user.email) | Q(user_id=str(user.id))
            ).order_by('-id')
            return JsonResponse({
                'success': True,
                'addresses': [{
                    'id': a.id,
                    'address_type': a.address_type,
                    'flat_house_no': a.flat_house_no,
                    'street_society': a.street_society,
                    'locality': a.locality,
                    'city': a.city,
                    'state': a.state,
                    'pincode': a.pincode,
                    'landmark': a.landmark,
                    'is_default': a.is_default,
                } for a in addrs],
            })

        # 4. ADD SAVED ADDRESS
        if action == 'add_address' and request.method == 'POST':
            if not user:
                return JsonResponse({'success': False, 'error': 'Please sign in to save addresses.'}, status=401)
            addr = Address.objects.create(
                user_id=user.email.lower(),
                user_email=user.email.lower(),
                address_type=(data.get('address_type') or 'Home').strip(),
                flat_house_no=(data.get('flat_house_no') or '').strip(),
                street_society=(data.get('street_society') or '').strip(),
                locality=(data.get('locality') or '').strip(),
                city=(data.get('city') or '').strip(),
                state=(data.get('state') or '').strip(),
                pincode=(data.get('pincode') or '').strip(),
                landmark=(data.get('landmark') or '').strip(),
            )
            return JsonResponse({
                'success': True,
                'address': {
                    'id': addr.id,
                    'address_type': addr.address_type,
                    'flat_house_no': addr.flat_house_no,
                    'street_society': addr.street_society,
                    'locality': addr.locality,
                    'city': addr.city,
                    'state': addr.state,
                    'pincode': addr.pincode,
                    'landmark': addr.landmark,
                },
            }, status=201)

        # 5. DELETE SAVED ADDRESS
        if action == 'delete_address' and request.method == 'POST':
            if not user:
                return JsonResponse({'success': False, 'error': 'Please sign in first.'}, status=401)
            addr_id = int(data.get('address_id') or 0)
            if addr_id:
                Address.objects.filter(
                    Q(user_email__iexact=user.email) | Q(user_id=str(user.id)),
                    id=addr_id,
                ).delete()
            return JsonResponse({'success': True})

        # 6. TRACK ORDER (supports Order ID, OMN-<id>, or Shiprocket AWB code)
        if action == 'track_order':
            track_id = (data.get('order_id') or request.GET.get('order_id') or '').strip()
            phone = (data.get('phone') or request.GET.get('phone') or '').strip()
            force_refresh = str(data.get('refresh') or request.GET.get('refresh') or '').strip().lower() in ('1', 'true', 'yes')

            if not track_id:
                return JsonResponse({'success': False, 'error': 'Order ID or AWB number is required'}, status=400)

            order_filter = Q(shiprocket_awb_code__iexact=track_id) | Q(shiprocket_channel_order_id__iexact=track_id)
            numeric_id = ''.join(filter(str.isdigit, track_id))
            if numeric_id.isdigit():
                order_filter |= Q(id=int(numeric_id))
            if phone:
                order_filter &= Q(number__icontains=phone)

            order = Order.objects.filter(order_filter).prefetch_related('items').first()
            if not order:
                return JsonResponse({'success': False, 'error': 'Order not found. Please check your Order ID or AWB number.'}, status=404)

            # Refresh live tracking from Shiprocket when configured (throttled to every 5 min unless forced)
            if is_shiprocket_configured() and (order.shiprocket_awb_code or order.shiprocket_shipment_id):
                stale = (
                    not order.shiprocket_synced_at
                    or (timezone.now() - order.shiprocket_synced_at).total_seconds() > 300
                )
                if force_refresh or stale:
                    try:
                        fetch_tracking(order)
                    except Exception:
                        pass

            items = [{
                'product_name': it.product_name,
                'price': float(it.price),
                'quantity': it.quantity,
                'variant_text': it.variant_text,
                'image_url': f"uploaded_img/{it.product_image}" if it.product_image else '',
            } for it in order.items.all()]

            shipping_info = order.get_shipping_summary()

            return JsonResponse({
                'success': True,
                'order': {
                    'id': order.id,
                    'name': order.name,
                    'placed_on': order.placed_on.strftime('%Y-%m-%d'),
                    'order_status': order.payment_status,
                    'order_status_label': order.get_order_status_label(),
                    'payment_status': order.payment_status,
                    'method': order.method,
                    'total_price': float(order.total_price),
                    'address': order.address,
                    'awb_code': shipping_info['awb_code'],
                    'courier_name': shipping_info['courier_name'],
                    'tracking_url': shipping_info['tracking_url'],
                    'shiprocket_status': shipping_info['shiprocket_status'],
                    'etd': shipping_info['etd'],
                    'tracking_events': shipping_info['tracking_events'],
                    'shipping': shipping_info,
                    'items': items,
                }
            })

        return JsonResponse({'success': False, 'error': 'Invalid action'}, status=400)
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 9. STORE WISHLIST API VIEW
# Logged-in users: saved in DB (WishlistItem) keyed by email -> syncs across devices & Admin
# Guests (not logged in): temporary session-only wishlist -> NEVER saved in DB / Admin
# --------------------------------------------------------------------------
@csrf_exempt
def store_wishlist_view(request):
    try:
        data = parse_request_data(request)
        action = data.get('action') or request.GET.get('action') or 'get'
        pid = int(data.get('pid') or 0)
        user = _get_logged_in_user(request)

        # ---- LOGGED-IN USER (PERSISTED IN DB BY EMAIL) ----
        if user and user.email:
            email = user.email.strip().lower()

            if request.method == 'POST' and pid > 0:
                if action == 'add':
                    product = Product.objects.filter(id=pid).prefetch_related('variants', 'product_materials__material', 'colors').first()
                    if product:
                        main_img = get_product_main_image(product)
                        saleprice, _, _, _ = _get_product_default_pricing(product)
                        WishlistItem.objects.update_or_create(
                            user_id=email,
                            product=product,
                            defaults={
                                'user_email': email,
                                'productname': product.productname,
                                'saleprice': Decimal(str(saleprice)),
                                'main_image': main_img,
                            },
                        )
                elif action == 'remove':
                    WishlistItem.objects.filter(user_email__iexact=email, product_id=pid).delete()
                elif action == 'toggle':
                    existing = WishlistItem.objects.filter(user_email__iexact=email, product_id=pid).first()
                    if existing:
                        existing.delete()
                    else:
                        product = Product.objects.filter(id=pid).prefetch_related('variants', 'product_materials__material', 'colors').first()
                        if product:
                            main_img = get_product_main_image(product)
                            saleprice, _, _, _ = _get_product_default_pricing(product)
                            WishlistItem.objects.create(
                                user_id=email,
                                user_email=email,
                                product=product,
                                productname=product.productname,
                                saleprice=Decimal(str(saleprice)),
                                main_image=main_img,
                            )

            items = WishlistItem.objects.filter(user_email__iexact=email).select_related('product').order_by('-id')
            wishlist_data = []
            for w in items:
                img = w.main_image or ''
                wishlist_data.append({
                    'id': w.id,
                    'pid': w.product_id,
                    'product_id': w.product_id,
                    'productname': w.productname,
                    'saleprice': float(w.saleprice),
                    'main_image': img,
                    'image': img,
                    'image_url': f"uploaded_img/{img}" if img else '',
                })

            return JsonResponse({
                'success': True,
                'saved_to_account': True,
                'user_email': email,
                'wishlist': wishlist_data,
                'count': len(wishlist_data),
            })

        # ---- GUEST USER (EPHEMERAL SESSION ONLY — NOT SAVED TO DB) ----
        guest_wishlist = list(request.session.get('guest_wishlist') or [])

        if request.method == 'POST' and pid > 0:
            exists_idx = next(
                (idx for idx, it in enumerate(guest_wishlist) if int(it.get('pid') or it.get('product_id') or 0) == pid),
                None,
            )
            if action == 'remove' or (action == 'toggle' and exists_idx is not None):
                if exists_idx is not None:
                    guest_wishlist.pop(exists_idx)
            elif action in ('add', 'toggle') and exists_idx is None:
                product = Product.objects.filter(id=pid).prefetch_related('variants', 'product_materials__material', 'colors').first()
                if product:
                    main_img = get_product_main_image(product)
                    saleprice, _, _, _ = _get_product_default_pricing(product)
                    guest_wishlist.insert(0, {
                        'id': pid,
                        'pid': product.id,
                        'product_id': product.id,
                        'productname': product.productname,
                        'saleprice': saleprice,
                        'main_image': main_img,
                        'image': main_img,
                        'image_url': f"uploaded_img/{main_img}" if main_img else '',
                    })
            request.session['guest_wishlist'] = guest_wishlist

        return JsonResponse({
            'success': True,
            'saved_to_account': False,
            'wishlist': guest_wishlist,
            'count': len(guest_wishlist),
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 10. STORE SEARCH API VIEW
# --------------------------------------------------------------------------
@csrf_exempt
def store_search_view(request):
    try:
        q = (request.GET.get('q') or request.GET.get('search') or '').strip()
        if not q:
            return JsonResponse({'success': True, 'results': [], 'products': []})

        qs = Product.objects.filter(
            Q(productname__icontains=q) |
            Q(productshortdescription__icontains=q) |
            Q(category__icontains=q) |
            Q(subcategory__icontains=q) |
            Q(metakeyword__icontains=q)
        ).filter(~Q(status__in=['inactive', '0', 'disabled'])).prefetch_related('variants', 'product_materials__material', 'colors')[:20]

        results = [format_product_summary(p) for p in qs]

        return JsonResponse({
            'success': True,
            'query': q,
            'total': len(results),
            'results': results,
            'products': results,
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 11. VERIFY STONE API VIEW
# --------------------------------------------------------------------------
_CERT_TOKEN_SYNONYMS = {
    'shree': 'shri',
    'rudraksh': 'rudraksha',
    'natura': 'natural',
    'leb': 'lab',
    'napali': 'nepali',
    'chakras': 'chakra',
    'bracelets': 'bracelet',
    'malas': 'mala',
    'frames': 'frame',
    'yantras': 'yantra',
    'anklets': 'anklet',
    'idols': 'idol',
    'stones': 'stone',
    'crystals': 'crystal',
}

_CERT_GENERIC_TOKENS = {
    'with', 'and', 'for', 'the', 'of', 'in', 'to', 'your', 'claim', 'free',
    'har', 'ghar', 'mein', 'natural', 'stone', 'premium', 'certified', 'lab',
    'nepali', 'nepal', 'handcrafted', 'handmade', 'balance', 'original',
    'authentic', 'pure', 'raw', 'wooden', 'wood', 'real', 'pro', 'ultimate',
}

_CERT_PRODUCT_TYPES = {
    'bracelet', 'mala', 'rudraksha', 'yantra', 'frame', 'anklet',
    'rakhi', 'idol', 'pen', 'coin',
}


def _normalize_cert_tokens(text):
    raw_tokens = re.findall(r'[a-z0-9]+', (text or '').lower())
    return [_CERT_TOKEN_SYNONYMS.get(t, t) for t in raw_tokens]


def _find_matching_product_for_certificate(query_name, cert_product_name='', candidates=None):
    """Find the best matching Product record for a verified certificate product name."""
    if candidates is None:
        candidates = list(Product.objects.filter(status='active').prefetch_related('colors'))
        if not candidates:
            candidates = list(Product.objects.all().prefetch_related('colors'))
    if not candidates:
        return None

    search_names = []
    for name in (cert_product_name, query_name):
        cleaned = (name or '').strip()
        if cleaned and cleaned.lower() not in [s.lower() for s in search_names]:
            search_names.append(cleaned)

    # 1. Exact case-insensitive productname match
    for name in search_names:
        name_low = name.lower()
        for prod in candidates:
            if (prod.productname or '').strip().lower() == name_low:
                if get_product_main_image(prod):
                    return prod

    # 2. Weighted token-overlap scoring with product-type and numeric awareness
    primary_query = search_names[0] if search_names else ''
    q_tokens = _normalize_cert_tokens(primary_query)
    if not q_tokens:
        return None

    q_set = set(q_tokens)
    q_core = {t for t in q_set if t not in _CERT_GENERIC_TOKENS}
    q_types = q_set & _CERT_PRODUCT_TYPES
    q_nums = {t for t in q_set if t.isdigit()}

    best_prod = None
    best_score = 0.0

    for prod in candidates:
        if not get_product_main_image(prod):
            continue
        p_name = (prod.productname or '').strip()
        p_tokens = _normalize_cert_tokens(p_name)
        if not p_tokens:
            continue

        p_set = set(p_tokens)
        p_core = {t for t in p_set if t not in _CERT_GENERIC_TOKENS}
        p_types = p_set & _CERT_PRODUCT_TYPES
        p_nums = {t for t in p_set if t.isdigit()}

        common_core = q_core & p_core
        common_all = q_set & p_set
        if not common_core and not common_all:
            continue

        score = 0.0
        if primary_query.lower() in p_name.lower():
            score += 6.0

        score += len(common_core) * 5.0
        for num_tok in (q_nums & p_nums):
            score += 6.0
        if q_nums and p_nums and not (q_nums & p_nums):
            score -= 10.0

        matched_types = q_types & p_types
        extra_types = p_types - q_types
        missing_types = q_types - p_types
        score += len(matched_types) * 4.5
        score -= len(missing_types) * 5.0
        score -= len(extra_types) * 4.0

        score += len(common_all - common_core) * 0.6
        extra_core = p_core - q_core
        score -= len(extra_core) * 0.45

        if score > best_score:
            best_score = score
            best_prod = prod

    return best_prod if best_score >= 4.0 else None


def _serialize_certificate(cert, query_name='', product_candidates=None):
    """Serialize a StoneAuthenticity record enriched with its matched Product image."""
    matched_product = _find_matching_product_for_certificate(
        query_name or cert.product_name,
        cert.product_name,
        candidates=product_candidates,
    )
    matched_product_img = get_product_main_image(matched_product) if matched_product else ''
    raw_cert_img = (cert.certificate_image or '').strip()

    if matched_product_img:
        resolved_img = f"uploaded_img/{matched_product_img}"
    elif raw_cert_img and raw_cert_img.lower() not in ('about-1.jpg', 'about-2.jpg', 'about-3.jpg'):
        resolved_img = f"uploaded_img/{raw_cert_img}"
    else:
        resolved_img = ''

    return {
        'id': cert.id,
        'product_name': cert.product_name,
        'batch_number': cert.batch_number,
        'certificate_number': cert.certificate_number,
        'lab_name': cert.lab_name,
        'gem_origin': cert.gem_origin,
        'authenticity_grade': cert.authenticity_grade,
        'verified_date': cert.verified_date.strftime('%Y-%m-%d'),
        'certificate_image': resolved_img,
        'product_image': resolved_img,
        'matched_product_id': matched_product.id if matched_product else None,
        'matched_product_name': matched_product.productname if matched_product else cert.product_name,
    }


@csrf_exempt
def verify_stone_view(request):
    try:
        # GET: return list of all certified products for the searchable dropdown
        if request.method == 'GET' and not request.GET.get('product_name') and not request.GET.get('cert_id'):
            product_candidates = list(Product.objects.filter(status='active').prefetch_related('colors'))
            if not product_candidates:
                product_candidates = list(Product.objects.all().prefetch_related('colors'))

            certs = StoneAuthenticity.objects.all().order_by('product_name', 'id')
            items = [
                _serialize_certificate(c, product_candidates=product_candidates)
                for c in certs
            ]
            return JsonResponse({
                'success': True,
                'count': len(items),
                'certificates': items,
            })

        data = parse_request_data(request)
        cert_id = data.get('cert_id') or data.get('id')
        product_name = (data.get('product_name') or '').strip()
        batch_number = (data.get('batch_number') or '').strip()

        cert = None
        if cert_id:
            try:
                cert = StoneAuthenticity.objects.filter(id=int(cert_id)).first()
            except (TypeError, ValueError):
                cert = None

        if not cert:
            if not product_name:
                return JsonResponse({
                    'success': False,
                    'error': 'Please select a certified product to verify its certificate.'
                }, status=400)

            if batch_number:
                cert = StoneAuthenticity.objects.filter(
                    Q(product_name__icontains=product_name) & Q(batch_number__iexact=batch_number)
                ).first()
            else:
                cert = (
                    StoneAuthenticity.objects.filter(product_name__iexact=product_name).first()
                    or StoneAuthenticity.objects.filter(product_name__icontains=product_name).first()
                )

        if cert:
            cert_dict = _serialize_certificate(cert, query_name=product_name)
            return JsonResponse({
                'success': True,
                'verified': True,
                'data': cert_dict,
                'certificate': cert_dict
            })
        else:
            return JsonResponse({
                'success': False,
                'verified': False,
                'error': f"No certified record found for '{product_name}'. Please select a product from the certified products list."
            }, status=404)
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 12. CONTACT API VIEW
# --------------------------------------------------------------------------
@csrf_exempt
def contact_view(request):
    try:
        if request.method == 'POST':
            data = parse_request_data(request)
            name = (data.get('name') or '').strip()
            email = (data.get('email') or '').strip()
            phone = (data.get('phone') or '').strip()
            subject = (data.get('subject') or 'General Inquiry').strip()
            message = (data.get('message') or '').strip()

            if not name or not email or not message:
                return JsonResponse({'success': False, 'error': 'Name, email and message are required.'}, status=400)

            ContactMessage.objects.create(
                name=name,
                email=email,
                phone=phone,
                subject=subject,
                message=message
            )

            return JsonResponse({
                'success': True,
                'message': 'Thank you! Your message has been received by our support team.'
            }, status=201)

        return JsonResponse({'success': False, 'error': 'Method not allowed'}, status=405)
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


# --------------------------------------------------------------------------
# 13. BLOGS API VIEW
# --------------------------------------------------------------------------
def format_blog_data(b, include_content=False):
    """Serialize Blog instance for blog grid and detail views."""
    img_url = ''
    if b.cover_image:
        img_url = f"uploaded_img/{b.cover_image.name}"
    elif b.image:
        img_url = b.image

    payload = {
        'id': b.id,
        'title': b.title,
        'slug': b.slug,
        'category': b.category,
        'author': b.author or 'Omindri Editorial',
        'read_time': b.read_time or '3 min read',
        'image': img_url,
        'image_url': img_url,
        'excerpt': b.excerpt,
        'is_featured': b.is_featured,
        'published_date': b.created_at.strftime('%b %d, %Y') if b.created_at else '',
        'created_at': b.created_at.isoformat() if b.created_at else '',
    }
    if include_content:
        payload['content'] = b.content
    return payload


@csrf_exempt
def store_blogs_view(request):
    try:
        active_qs = Blog.objects.filter(status='active').order_by('-is_featured', '-created_at', '-id')

        slug = (request.GET.get('slug') or '').strip()
        blog_id = (request.GET.get('id') or '').strip()
        if slug or blog_id:
            post = active_qs.filter(slug=slug).first() if slug else active_qs.filter(id=int(blog_id)).first()
            if not post:
                return JsonResponse({'success': False, 'error': 'Blog article not found'}, status=404)

            related_qs = active_qs.exclude(id=post.id)
            same_cat = list(related_qs.filter(category__iexact=post.category)[:3])
            if len(same_cat) < 3:
                seen_ids = {p.id for p in same_cat}
                for extra in related_qs:
                    if extra.id not in seen_ids:
                        same_cat.append(extra)
                    if len(same_cat) >= 3:
                        break

            return JsonResponse({
                'success': True,
                'blog': format_blog_data(post, include_content=True),
                'related_blogs': [format_blog_data(r) for r in same_cat],
            })

        cat_filter = (request.GET.get('category') or '').strip()
        list_qs = active_qs.filter(category__iexact=cat_filter) if cat_filter and cat_filter.lower() != 'all' else active_qs
        categories = list(active_qs.values_list('category', flat=True).distinct())

        return JsonResponse({
            'success': True,
            'blogs': [format_blog_data(b) for b in list_qs],
            'categories': [c for c in categories if c],
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)
