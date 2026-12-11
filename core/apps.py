from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = 'core'

    def ready(self):
        from django.db.models.signals import post_save, post_delete, m2m_changed
        from .models import (
            Banner,
            Category,
            SubCategory,
            Product,
            ProductColor,
            ProductVariant,
            Material,
            ProductMaterial,
            ProductRating,
            CustomerReview,
        )
        from .views import invalidate_storefront_cache

        def _clear_cache(**kwargs):
            invalidate_storefront_cache()

        for model in (
            Banner,
            Category,
            SubCategory,
            Product,
            ProductColor,
            ProductVariant,
            Material,
            ProductMaterial,
            ProductRating,
            CustomerReview,
        ):
            post_save.connect(_clear_cache, sender=model, weak=False, dispatch_uid=f'core_cache_save_{model.__name__}')
            post_delete.connect(_clear_cache, sender=model, weak=False, dispatch_uid=f'core_cache_del_{model.__name__}')

        m2m_changed.connect(_clear_cache, sender=Product.categories.through, weak=False, dispatch_uid='core_cache_m2m_cat')
        m2m_changed.connect(_clear_cache, sender=Product.subcategories.through, weak=False, dispatch_uid='core_cache_m2m_subcat')
