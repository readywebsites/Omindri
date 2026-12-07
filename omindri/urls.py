from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.views.static import serve
from django.views.generic import TemplateView
import os
import re

uploaded_img_dir = str(settings.MEDIA_ROOT)
static_root_dir = str(settings.STATIC_ROOT)
react_dist_dir = str(settings.REACT_DIST_DIR)
react_dist_assets = os.path.join(react_dist_dir, 'assets')
react_dist_images = os.path.join(react_dist_dir, 'images')

_HASHED_ASSET_RE = re.compile(r'^[^/]+-[A-Za-z0-9_-]{6,}\.(?:js|css|woff2?)$')


def cached_static_serve(request, path, document_root=None, immutable_hashed=False, max_age=2592000):
    response = serve(request, path, document_root=document_root)
    if response.status_code in (200, 304):
        if immutable_hashed and _HASHED_ASSET_RE.match(path or ''):
            response['Cache-Control'] = 'public, max-age=31536000, immutable'
        else:
            response['Cache-Control'] = f'public, max-age={max_age}, stale-while-revalidate=86400'
    return response


class ReactIndexView(TemplateView):
    template_name = 'index.html'

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        response['Cache-Control'] = 'no-cache, must-revalidate'
        return response


serve_react = ReactIndexView.as_view()

urlpatterns = [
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
