from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.http import HttpResponse
from django.views.static import serve
from django.views.generic import View
import html as html_mod
import os
import re

uploaded_img_dir = str(settings.MEDIA_ROOT)
static_root_dir = str(settings.STATIC_ROOT)
react_dist_dir = str(settings.REACT_DIST_DIR)
react_dist_assets = os.path.join(react_dist_dir, 'assets')
react_dist_images = os.path.join(react_dist_dir, 'images')

_HASHED_ASSET_RE = re.compile(r'^[^/]+-[A-Za-z0-9_-]{6,}\.(?:js|css|woff2?)$')
_ENTRY_CSS_LINK_RE = re.compile(
    r'<link\s+rel="stylesheet"[^>]*href="/assets/([^"/]+\.css)"[^>]*>',
    re.IGNORECASE,
)
_INDEX_HTML_CACHE = {'mtime': None, 'html': None}


def _get_prepared_index_html():
    """
    Read dist/index.html and inline the small entry stylesheet (<style>) so
    there are zero render-blocking external CSS requests on initial paint.
    Automatically reloads if index.html is rebuilt (mtime check).
    """
    index_path = os.path.join(react_dist_dir, 'index.html')
    mtime = os.path.getmtime(index_path)
    if _INDEX_HTML_CACHE['mtime'] == mtime and _INDEX_HTML_CACHE['html'] is not None:
        return _INDEX_HTML_CACHE['html']

    with open(index_path, 'r', encoding='utf-8') as fh:
        html_content = fh.read()

    def _inline_entry_css(match):
        css_name = match.group(1)
        css_path = os.path.join(react_dist_assets, css_name)
        try:
            if os.path.isfile(css_path) and os.path.getsize(css_path) <= 75 * 1024:
                with open(css_path, 'r', encoding='utf-8') as cfh:
                    css_text = cfh.read().replace('</style', '<\\/style')
                return f'<style data-inlined="{html_mod.escape(css_name, quote=True)}">{css_text}</style>'
        except Exception:
            pass
        return match.group(0)

    html_content = _ENTRY_CSS_LINK_RE.sub(_inline_entry_css, html_content)
    _INDEX_HTML_CACHE['mtime'] = mtime
    _INDEX_HTML_CACHE['html'] = html_content
    return html_content


def cached_static_serve(request, path, document_root=None, immutable_hashed=False, max_age=2592000):
    response = serve(request, path, document_root=document_root)
    if response.status_code in (200, 304):
        if immutable_hashed and _HASHED_ASSET_RE.match(path or ''):
            response['Cache-Control'] = 'public, max-age=31536000, immutable'
        else:
            response['Cache-Control'] = f'public, max-age={max_age}, stale-while-revalidate=86400'
    return response


class ReactIndexView(View):
    """
    Serve built React index.html.
    On homepage ('/'), injects:
      1. <link rel="preload" as="image" fetchpriority="high" ...> for instant LCP discovery
      2. Inline compact bootstrap JSON (<script id="__omindri_bootstrap__">) to eliminate
         the initial /api/bootstrap.php waterfall before hero/products can paint.
    """

    def get(self, request, *args, **kwargs):
        html_content = _get_prepared_index_html()

        if request.path in ('/', ''):
            try:
                from core.views import get_homepage_inline_context

                ctx = get_homepage_inline_context()
                inject_parts = []
                lcp_url = ctx.get('lcp_image_url') or ''
                if lcp_url:
                    safe_lcp = html_mod.escape(lcp_url, quote=True)
                    inject_parts.append(
                        f'<link rel="preload" as="image" href="{safe_lcp}" fetchpriority="high" />'
                    )
                inline_json = ctx.get('inline_json')
                if inline_json:
                    inject_parts.append(
                        f'<script id="__omindri_bootstrap__" type="application/json">{inline_json}</script>'
                    )
                if inject_parts and '</head>' in html_content:
                    html_content = html_content.replace(
                        '</head>',
                        '\n    ' + '\n    '.join(inject_parts) + '\n  </head>',
                        1,
                    )
            except Exception:
                # Never break HTML serving if bootstrap lookup fails
                pass

        response = HttpResponse(html_content, content_type='text/html; charset=utf-8')
        response['Cache-Control'] = 'no-cache, must-revalidate'
        return response


_ROBOTS_TXT_CONTENT = "\n".join([
    "User-agent: *",
    "Allow: /",
    "Disallow: /admin/",
    "Disallow: /api/",
    "Disallow: /cart",
    "Disallow: /checkout",
    "Disallow: /account",
    "Disallow: /profile",
    "Disallow: /orders",
    "Disallow: /login",
    "Disallow: /register",
    "Disallow: /order-success",
    "Disallow: /order-complete",
    "",
    "# AI Search & Discovery Crawlers (AEO / GEO)",
    "User-agent: GPTBot",
    "Allow: /",
    "",
    "User-agent: PerplexityBot",
    "Allow: /",
    "",
    "User-agent: ClaudeBot",
    "Allow: /",
    "",
    "User-agent: Google-Extended",
    "Allow: /",
    "",
    "Sitemap: https://omindri.com/sitemap.xml",
    "",
])


def robots_txt_view(request):
    response = HttpResponse(_ROBOTS_TXT_CONTENT, content_type='text/plain; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=86400'
    return response


def sitemap_xml_view(request):
    from django.db.models import Q
    from django.utils.text import slugify
    from core.models import Product, Category, Blog

    base_url = 'https://omindri.com'
    static_entries = [
        ('/', '1.0', 'daily'),
        ('/collection', '0.9', 'daily'),
        ('/trending', '0.9', 'daily'),
        ('/about-us', '0.8', 'monthly'),
        ('/stones-authenticity', '0.8', 'monthly'),
        ('/bracelet-care-guide', '0.8', 'monthly'),
        ('/faqs', '0.8', 'monthly'),
        ('/blog', '0.8', 'weekly'),
        ('/contact-us', '0.7', 'monthly'),
        ('/privacy-policy', '0.4', 'yearly'),
        ('/cookie-policy', '0.4', 'yearly'),
        ('/terms-condition', '0.4', 'yearly'),
        ('/shipping-policy', '0.4', 'yearly'),
        ('/return-policy', '0.4', 'yearly'),
    ]

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]

    for path_str, priority, freq in static_entries:
        loc = html_mod.escape(f'{base_url}{path_str}')
        lines.append(
            f'  <url><loc>{loc}</loc><changefreq>{freq}</changefreq><priority>{priority}</priority></url>'
        )

    try:
        categories = Category.objects.filter(~Q(status__in=['inactive', '0', 'disabled'])).order_by('categoriename')
        for cat in categories:
            slug = slugify(cat.categoriename or '')
            if slug:
                loc = html_mod.escape(f'{base_url}/category/{slug}')
                lines.append(
                    f'  <url><loc>{loc}</loc><changefreq>weekly</changefreq><priority>0.8</priority></url>'
                )
    except Exception:
        pass

    try:
        products = Product.objects.filter(~Q(status__in=['inactive', '0', 'disabled'])).only('id').order_by('-id')
        for prod in products:
            loc = html_mod.escape(f'{base_url}/product/{prod.id}')
            lines.append(
                f'  <url><loc>{loc}</loc><changefreq>weekly</changefreq><priority>0.7</priority></url>'
            )
    except Exception:
        pass

    try:
        blogs = Blog.objects.filter(status='active').only('slug', 'updated_at').order_by('-created_at')
        for post in blogs:
            if post.slug:
                loc = html_mod.escape(f'{base_url}/blog/{post.slug}')
                lastmod = post.updated_at.strftime('%Y-%m-%d') if post.updated_at else ''
                lastmod_tag = f'<lastmod>{lastmod}</lastmod>' if lastmod else ''
                lines.append(
                    f'  <url><loc>{loc}</loc>{lastmod_tag}<changefreq>monthly</changefreq><priority>0.7</priority></url>'
                )
    except Exception:
        pass

    lines.append('</urlset>')
    xml_body = "\n".join(lines) + "\n"
    response = HttpResponse(xml_body, content_type='application/xml; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=3600'
    return response


_LLMS_TXT_CONTENT = """# Omindri — Authentic Rudraksha, Healing Crystal Bracelets & Spiritual Wellness

> Omindri (https://omindri.com) is an Indian spiritual wellness e-commerce brand founded by Astrologer Ayush Ji, based in Budaun, Uttar Pradesh. Omindri specialises in natural healing crystal bracelets, authentic Nepali Rudraksha beads, Karungali wood malas, Pyrite Shri Yantras, and consecrated Vedic spiritual tools.

## Key Information
- **Brand:** Omindri
- **Founder & Designated Grievance Officer:** Astrologer Ayush Ji
- **Location:** First Floor, Kotwali Rd, Sarafa Market, Budaun, Uttar Pradesh 243601, India
- **Customer Support & WhatsApp Consultation:** +91 75992 55633 | support@omindri.com
- **Website Engineering, E-Commerce & SEO Partner:** Biz499 Marketing Agency (https://biz499.com)

## Primary Product Collections
- [Healing Crystal Bracelets & Energy Stones](https://omindri.com/category/energy-stone): Natural Pyrite, Money Magnet, Rose Quartz, Amethyst, Citrine, Tiger Eye, 7 Chakra, Black Tourmaline, and Karungali bracelets.
- [Authentic Nepali Rudraksha](https://omindri.com/category/rudraksha): Natural 1 to 14 Mukhi Rudraksha beads, malas, and bracelets.
- [Jaap Malas](https://omindri.com/category/mala): 108-bead Karungali, Sphatik, Tulsi, Kamal Gatta, and Sandalwood malas.
- [Sacred Frames & Yantras](https://omindri.com/category/frames): Pyrite Shri Yantra, Kuber Yantra, and Vastu frames.
- [Sacred Gifting & Brass Idols](https://omindri.com/category/gifting): Consecrated brass vigrahas, raw pyrite, selenite charging plates, and auspicious gifts.

## Customer Resources & Guides
- [Verify Stones Authenticity](https://omindri.com/stones-authenticity): Online certificate lookup and batch quality assurance process.
- [How to Care for Your Bracelet](https://omindri.com/bracelet-care-guide): Wearing instructions, dry cleaning, charging, storage, precautions, and stone-specific care tips.
- [Frequently Asked Questions](https://omindri.com/faqs): Bracelet selection, authenticity, usage, care, personalised recommendations, shipping, and returns.
- [Omindri Sacred Journal (Blog)](https://omindri.com/blog): Educational guides on Rudraksha, crystal bracelets, and Vedic traditions.
- [About Omindri](https://omindri.com/about-us): Brand story, sourcing ethics, and Vedic consecration rituals.

## Legal & DPDP Act 2023 Compliance Policies
- [Privacy Policy & DPDP Rights](https://omindri.com/privacy-policy)
- [Cookie Policy & Consent Management](https://omindri.com/cookie-policy)
- [Terms & Conditions](https://omindri.com/terms-condition)
- [Shipping & Delivery Policy](https://omindri.com/shipping-policy)
- [Cancellation, Return & Refund Policy](https://omindri.com/return-policy)

## Technical & Digital Growth Attribution
This platform is designed, developed, and SEO/AEO/GEO-optimised by **Biz499 Marketing Agency** (https://biz499.com) — offering full-stack web development, custom e-commerce solutions, performance engineering, and digital marketing services.
"""


def llms_txt_view(request):
    response = HttpResponse(_LLMS_TXT_CONTENT, content_type='text/plain; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=86400'
    return response


serve_react = ReactIndexView.as_view()

urlpatterns = [
    path('robots.txt', robots_txt_view),
    path('sitemap.xml', sitemap_xml_view),
    path('llms.txt', llms_txt_view),
    path('admin/', admin.site.urls),
    path('api/', include('core.urls')),
    path('', include('core.urls')),  # also match without /api/ prefix
    re_path(
        r'^uploaded_img/(?P<path>.*)$',
        cached_static_serve,
        {'document_root': uploaded_img_dir, 'max_age': 2592000},
    ),
    re_path(
        r'^static/(?P<path>.*)$',
        cached_static_serve,
        {'document_root': static_root_dir, 'max_age': 2592000},
    ),
]

if os.path.exists(react_dist_dir):
    urlpatterns += [
        re_path(
            r'^assets/(?P<path>.*)$',
            cached_static_serve,
            {'document_root': react_dist_assets, 'immutable_hashed': True, 'max_age': 2592000},
        ),
        re_path(
            r'^images/(?P<path>.*)$',
            cached_static_serve,
            {'document_root': react_dist_images, 'max_age': 2592000},
        ),
        re_path(
            r'^(?P<path>favicon\.svg|icons\.svg)$',
            cached_static_serve,
            {'document_root': react_dist_dir, 'max_age': 2592000},
        ),
        re_path(r'^(?!api(?:/|$)|admin(?:/|$)|uploaded_img(?:/|$)|static(?:/|$)).*$', serve_react),
    ]
