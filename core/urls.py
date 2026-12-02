from django.urls import path
from . import views

urlpatterns = [
    # Test API
    path('test_api.php', views.test_api_view, name='test_api_php'),
    path('test_api', views.test_api_view, name='test_api'),

    # Bootstrap
    path('bootstrap.php', views.bootstrap_view, name='bootstrap_php'),
    path('bootstrap', views.bootstrap_view, name='bootstrap'),

    # Products & Catalog
    path('store_products.php', views.store_products_view, name='store_products_php'),
    path('store_products', views.store_products_view, name='store_products'),
    path('products.php', views.store_products_view, name='products_php'),
    path('products', views.store_products_view, name='products'),

    # Reviews
    path('store_reviews.php', views.store_reviews_view, name='store_reviews_php'),
    path('store_reviews', views.store_reviews_view, name='store_reviews'),

    # Categories
    path('store_categories.php', views.store_categories_view, name='store_categories_php'),
    path('store_categories', views.store_categories_view, name='store_categories'),

    # Banners
    path('store_banners.php', views.store_banners_view, name='store_banners_php'),
    path('store_banners', views.store_banners_view, name='store_banners'),

    # Auth
    path('store_auth.php', views.store_auth_view, name='store_auth_php'),
    path('store_auth', views.store_auth_view, name='store_auth'),

    # Cart
    path('store_cart.php', views.store_cart_view, name='store_cart_php'),
    path('store_cart', views.store_cart_view, name='store_cart'),

    # Orders
    path('store_orders.php', views.store_orders_view, name='store_orders_php'),
    path('store_orders', views.store_orders_view, name='store_orders'),

    # PayU India Payment Gateway Callbacks
    path('payu/success/', views.payu_success_view, name='payu_success'),
    path('payu/success', views.payu_success_view, name='payu_success_noslash'),
    path('payu/failure/', views.payu_failure_view, name='payu_failure'),
    path('payu/failure', views.payu_failure_view, name='payu_failure_noslash'),
    path('payu/webhook/', views.payu_webhook_view, name='payu_webhook'),
    path('payu/webhook', views.payu_webhook_view, name='payu_webhook_noslash'),

    # Shiprocket Shipping & Logistics Integration
    path('shiprocket/serviceability/', views.shiprocket_serviceability_view, name='shiprocket_serviceability'),
    path('shiprocket/serviceability', views.shiprocket_serviceability_view, name='shiprocket_serviceability_noslash'),
    path('shiprocket/webhook/', views.shiprocket_webhook_view, name='shiprocket_webhook'),
    path('shiprocket/webhook', views.shiprocket_webhook_view, name='shiprocket_webhook_noslash'),
    path('shiprocket/status/', views.shiprocket_status_view, name='shiprocket_status'),
    path('shiprocket/status', views.shiprocket_status_view, name='shiprocket_status_noslash'),

    # Wishlist
    path('store_wishlist.php', views.store_wishlist_view, name='store_wishlist_php'),
    path('store_wishlist', views.store_wishlist_view, name='store_wishlist'),

    # Search
    path('store_search.php', views.store_search_view, name='store_search_php'),
    path('store_search', views.store_search_view, name='store_search'),

    # Stone verification
    path('verify_stone.php', views.verify_stone_view, name='verify_stone_php'),
    path('verify_stone', views.verify_stone_view, name='verify_stone'),

    # Contact
    path('contact.php', views.contact_view, name='contact_php'),
    path('contact', views.contact_view, name='contact'),

    # Blogs
    path('store_blogs.php', views.store_blogs_view, name='store_blogs_php'),
    path('store_blogs', views.store_blogs_view, name='store_blogs'),
]
