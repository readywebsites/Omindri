from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.views.static import serve
from django.views.generic import TemplateView
import os

uploaded_img_dir = str(settings.MEDIA_ROOT)
static_root_dir = str(settings.STATIC_ROOT)
react_dist_dir = str(settings.REACT_DIST_DIR)
react_dist_assets = os.path.join(react_dist_dir, 'assets')
react_dist_images = os.path.join(react_dist_dir, 'images')

serve_react = TemplateView.as_view(template_name='index.html')

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('core.urls')),
    path('', include('core.urls')),  # also match without /api/ prefix
    re_path(r'^uploaded_img/(?P<path>.*)$', serve, {'document_root': uploaded_img_dir}),
    re_path(r'^static/(?P<path>.*)$', serve, {'document_root': static_root_dir}),
]

if os.path.exists(react_dist_dir):
    urlpatterns += [
        re_path(r'^assets/(?P<path>.*)$', serve, {'document_root': react_dist_assets}),
        re_path(r'^images/(?P<path>.*)$', serve, {'document_root': react_dist_images}),
        re_path(r'^(?P<path>favicon\.svg|icons\.svg)$', serve, {'document_root': react_dist_dir}),
        re_path(r'^(?!api(?:/|$)|admin(?:/|$)|uploaded_img(?:/|$)|static(?:/|$)).*$', serve_react),
    ]
