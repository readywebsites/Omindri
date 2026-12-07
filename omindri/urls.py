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
])


def robots_txt_view(request):
    response = HttpResponse(_ROBOTS_TXT_CONTENT, content_type='text/plain; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=86400'
    return response


serve_react = ReactIndexView.as_view()

urlpatterns = [
    path('robots.txt', robots_txt_view),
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
