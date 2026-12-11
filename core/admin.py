from django.contrib import admin, messages
from django import forms
from django.db import models
from django.http import HttpResponseRedirect
from django.urls import path, reverse
from django.utils.html import format_html, mark_safe
from django.utils.translation import gettext_lazy as _

from .models import (
    Category, SubCategory, Banner, Product, ProductColor, ProductVariant,
    Material, ProductMaterial, ProductRating, ProductReview, CustomerReview,
    UserAccount, CartItem, WishlistItem, Order, OrderItem, Address,
    StoneAuthenticity, ContactMessage, Blog
)
from .shiprocket import (
    ShiprocketError,
    assign_awb,
    cancel_shiprocket_order,
    create_shiprocket_order,
    fetch_tracking,
    generate_invoice,
    generate_label,
    is_shiprocket_configured,
    request_pickup,
)
from .admin_widgets import (
    SimpleCategorySubcategoryWidget,
    ImagePreviewClearableFileInput,
    VideoPreviewClearableFileInput,
    IMAGE_WIDGET_ASSETS_HTML,
    RichTextEditorWidget,
    RICH_TEXT_EDITOR_ASSETS_HTML,
)

# ==============================================================================
# DROPDOWN LIST FILTERS (For Product List Page)
# ==============================================================================

class CategoryDropdownFilter(admin.SimpleListFilter):
    title = _('Category')
    parameter_name = 'cat_filter'
    template = 'admin/dropdown_filter.html'

    def lookups(self, request, model_admin):
        cats = Category.objects.all().order_by('categoriename')
        return [(str(c.id), c.categoriename) for c in cats]

    def queryset(self, request, queryset):
        val = self.value()
        if val:
            try:
                cat = Category.objects.get(id=val)
                return queryset.filter(
                    models.Q(categories=cat) |
                    models.Q(category_id__contains=str(val)) |
                    models.Q(category__icontains=cat.categoriename)
                ).distinct()
            except Category.DoesNotExist:
                return queryset
        return queryset


class SubCategoryDropdownFilter(admin.SimpleListFilter):
    title = _('Subcategory')
    parameter_name = 'subcat_filter'
    template = 'admin/dropdown_filter.html'

    def lookups(self, request, model_admin):
        subcats = SubCategory.objects.all().select_related('category').order_by('category__categoriename', 'subcategory')
        return [(str(s.id), f"{s.category.categoriename} → {s.subcategory}") for s in subcats]

    def queryset(self, request, queryset):
        val = self.value()
        if val:
            try:
                sub = SubCategory.objects.get(id=val)
                return queryset.filter(
                    models.Q(subcategories=sub) |
                    models.Q(subcategory__icontains=sub.subcategory)
                ).distinct()
            except SubCategory.DoesNotExist:
                return queryset
        return queryset


class ProductTypeDropdownFilter(admin.SimpleListFilter):
    title = _('Product Type')
    parameter_name = 'ptype_filter'
    template = 'admin/dropdown_filter.html'

    def lookups(self, request, model_admin):
        return [
            ('Trending', 'Trending'),
            ('New', 'New Arrivals'),
            ('Popular', 'Popular'),
            ('Featured', 'Featured'),
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if val:
            return queryset.filter(product_type__iexact=val)
        return queryset


class StatusDropdownFilter(admin.SimpleListFilter):
    title = _('Status')
    parameter_name = 'status_filter'
    template = 'admin/dropdown_filter.html'

    def lookups(self, request, model_admin):
        return [
            ('active', 'Active'),
            ('inactive', 'Inactive'),
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if val:
            return queryset.filter(status__iexact=val)
        return queryset


# ==============================================================================
# PRODUCT ADMIN FORM
# ==============================================================================

BUY_PURPOSE_CHOICES = [
    ('Wealth', 'Wealth (धन)'),
    ('Health', 'Health (स्वास्थ्य)'),
    ('Peace', 'Peace (शांति)'),
    ('Love', 'Love & Relationships (प्रेम)'),
    ('Protection', 'Protection / Nazar Raksha (सुरक्षा)'),
    ('Balance', 'Chakra Balance (संतुलन)'),
    ('Courage', 'Courage (साहस)'),
    ('Luck', 'Good Luck (सौभाग्य)'),
    ('Confidence', 'Confidence (आत्मविश्वास)'),
    ('Wisdom', 'Wisdom (ज्ञान)'),
]

PRODUCT_TYPE_CHOICES = [
    ('', '-- Select Product Type --'),
    ('New', 'New Arrivals'),
    ('Trending', 'Trending'),
    ('Popular', 'Popular'),
    ('Featured', 'Featured'),
]

STATUS_CHOICES = [
    ('active', 'Active (Visible on website)'),
    ('inactive', 'Inactive (Hidden)'),
]

class ProductAdminForm(forms.ModelForm):
    product_type = forms.ChoiceField(
        choices=PRODUCT_TYPE_CHOICES,
        required=False,
        widget=forms.Select(attrs={'style': 'width: 250px; padding: 6px; border-radius: 4px;'})
    )
    status = forms.ChoiceField(
        choices=STATUS_CHOICES,
        initial='active',
        widget=forms.Select(attrs={'style': 'width: 250px; padding: 6px; border-radius: 4px;'})
    )
    category_selector = forms.CharField(
        label="Category & Subcategory",
        required=False,
        widget=SimpleCategorySubcategoryWidget,
        help_text="Select one category first; its subcategories will then appear in the second box."
    )
    buy_purposes = forms.MultipleChoiceField(
        label="Spiritual / Buy Purpose(s)",
        choices=BUY_PURPOSE_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={'style': 'margin-right: 6px; cursor: pointer;'}),
        help_text="Check the spiritual benefits or astrological intentions for this product."
    )

    class Meta:
        model = Product
        fields = '__all__'
        widgets = {
            'productname': forms.TextInput(attrs={'style': 'width: 100%; font-size: 15px; font-weight: 600; padding: 8px;'}),
            'productshortdescription': RichTextEditorWidget(
                min_height=260,
                placeholder='Write a concise short product summary...',
            ),
            'productlongdescription': RichTextEditorWidget(
                min_height=440,
                placeholder='Write detailed product description with headings, bold text, tables, and bullet points...',
            ),
            'metakeyword': forms.Textarea(attrs={'rows': 2, 'style': 'width: 100%; box-sizing: border-box;'}),
            'metadescription': forms.Textarea(attrs={'rows': 2, 'style': 'width: 100%; box-sizing: border-box;'}),
            'certificate_image': ImagePreviewClearableFileInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            cat_ids = list(self.instance.categories.values_list('id', flat=True))
            subcat_ids = list(self.instance.subcategories.values_list('id', flat=True))
            self.fields['category_selector'].initial = {
                'category_ids': cat_ids,
                'subcategory_ids': subcat_ids
            }
            if self.instance.buy_purpose:
                existing_purposes = [p.strip() for p in self.instance.buy_purpose.replace(';', ',').split(',') if p.strip()]
                self.fields['buy_purposes'].initial = existing_purposes
        else:
            self.fields['category_selector'].initial = {
                'category_ids': [],
                'subcategory_ids': []
            }

    def clean(self):
        cleaned_data = super().clean()

        def _get_list(data, key):
            if hasattr(data, 'getlist'):
                return data.getlist(key)
            val = data.get(key, [])
            if isinstance(val, (list, tuple, set)):
                return list(val)
            if val:
                return [val]
            return []

        matrix_cat_ids = _get_list(self.data, 'matrix_categories')
        matrix_subcat_ids = _get_list(self.data, 'matrix_subcategories')

        selected_cat = None
        for cid_str in matrix_cat_ids:
            if str(cid_str).isdigit():
                try:
                    selected_cat = Category.objects.get(id=int(cid_str))
                    break
                except Category.DoesNotExist:
                    pass

        selected_subcat = None
        if selected_cat is not None:
            for sid_str in matrix_subcat_ids:
                if str(sid_str).isdigit():
                    try:
                        sub = SubCategory.objects.get(id=int(sid_str), category=selected_cat)
                        selected_subcat = sub
                        break
                    except SubCategory.DoesNotExist:
                        pass

        cleaned_data['selected_cats'] = [selected_cat] if selected_cat else []
        cleaned_data['selected_subcats'] = [selected_subcat] if selected_subcat else []

        purposes = cleaned_data.get('buy_purposes', [])
        if purposes:
            cleaned_data['buy_purpose'] = ", ".join(purposes)

        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        selected_cats = self.cleaned_data.get('selected_cats', [])
        selected_subcats = self.cleaned_data.get('selected_subcats', [])

        if selected_cats:
            instance.category_id = ",".join(str(c.id) for c in selected_cats)
            instance.category = ", ".join(c.categoriename for c in selected_cats)
        else:
            instance.category_id = ''
            instance.category = ''

        if selected_subcats:
            instance.subcategory = ", ".join(s.subcategory for s in selected_subcats)
        else:
            instance.subcategory = ''

        purposes = self.cleaned_data.get('buy_purposes')
        if purposes:
            instance.buy_purpose = ", ".join(purposes)

        if commit:
            instance.save()
            instance.categories.set(selected_cats)
            instance.subcategories.set(selected_subcats)
        return instance


# ==============================================================================
# INLINES
# ==============================================================================

class ProductVariantInline(admin.TabularInline):
    model = ProductVariant
    extra = 1
    fields = ['weight_unit', 'saleprice', 'mrp', 'quantity']
    verbose_name = "Price / Size Variant"
    verbose_name_plural = "💰 Pricing & Stock Variants"


class ProductMaterialInlineForm(forms.ModelForm):
    class Meta:
        model = ProductMaterial
        fields = ['material', 'saleprice', 'mrp', 'sizes', 'quantity', 'sort_order']
        widgets = {
            'sizes': forms.TextInput(attrs={
                'placeholder': 'S (13.6 cm), M (15.3 cm), L (17.0 cm), XL (18.6 cm)',
                'style': 'width: 340px; padding: 5px 8px;',
            }),
        }


class ProductMaterialInline(admin.TabularInline):
    model = ProductMaterial
    form = ProductMaterialInlineForm
    extra = 0
    fields = ['material', 'saleprice', 'mrp', 'sizes', 'quantity', 'sort_order']
    verbose_name = "Product Material"
    verbose_name_plural = "🧱 Materials, Material Pricing & Sizes (Bracelets / Material Builds)"


class ProductColorInlineForm(forms.ModelForm):
    class Meta:
        model = ProductColor
        fields = [
            'color_name', 'main_image',
            'gallery1', 'gallery2', 'gallery3',
            'gallery4', 'gallery5', 'gallery6',
            'video',
        ]
        widgets = {
            'color_name': forms.TextInput(attrs={
                'placeholder': 'e.g. Default, Magnet Lock, Elastic (optional)',
                'style': 'width: 320px; padding: 6px 8px;',
            }),
            'main_image': ImagePreviewClearableFileInput(),
            'gallery1': ImagePreviewClearableFileInput(),
            'gallery2': ImagePreviewClearableFileInput(),
            'gallery3': ImagePreviewClearableFileInput(),
            'gallery4': ImagePreviewClearableFileInput(),
            'gallery5': ImagePreviewClearableFileInput(),
            'gallery6': ImagePreviewClearableFileInput(),
            'video': VideoPreviewClearableFileInput(),
        }


class ProductColorInline(admin.StackedInline):
    model = ProductColor
    form = ProductColorInlineForm
    extra = 1
    fields = [
        'color_name',
        'main_image',
        ('gallery1', 'gallery2'),
        ('gallery3', 'gallery4'),
        ('gallery5', 'gallery6'),
        'video',
    ]
    verbose_name = "Product Image Set"
    verbose_name_plural = "🖼️ Product Images & Gallery (Upload / Add / Replace)"

    def get_extra(self, request, obj=None, **kwargs):
        if obj is None or not obj.colors.exists():
            return 1
        return 0


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0


# ==============================================================================
# PRODUCT ADMIN
# ==============================================================================

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    form = ProductAdminForm
    list_display = [
        'id', 'image_thumbnail', 'productname', 'categories_badge',
        'subcategories_badge', 'price_display', 'product_type', 'status'
    ]
    list_filter = [
        CategoryDropdownFilter,
        SubCategoryDropdownFilter,
        ProductTypeDropdownFilter,
        StatusDropdownFilter,
    ]
    search_fields = ['id', 'productname', 'category', 'subcategory']
    inlines = [ProductColorInline, ProductMaterialInline, ProductVariantInline]
    list_per_page = 25
    readonly_fields = [
        'product_images_overview',
        'category_id_display',
        'category_string_display',
        'subcategory_string_display',
    ]

    fieldsets = (
        ("1. Product Basic Information", {
            'fields': (
                'productname',
                ('product_type', 'status'),
                'product_images_overview',
            )
        }),
        ("2. Category & Subcategory", {
            'fields': (
                'category_selector',
            )
        }),
        ("3. Product Descriptions & Intentions", {
            'fields': (
                'buy_purposes',
                'productshortdescription',
                'productlongdescription',
            )
        }),
        ("4. Advanced & SEO Settings (Optional)", {
            'classes': ('collapse',),
            'description': "Optional SEO meta tags, HSN code, variant labels, and synchronized database keys.",
            'fields': (
                ('variant_label_1', 'variant_label_2'),
                ('hsn_code', 'production_price', 'expiry_date'),
                'metatitle',
                'metakeyword',
                'metadescription',
                'certificate_image',
                ('category_string_display', 'subcategory_string_display', 'category_id_display'),
            )
        }),
    )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        selected_cats = form.cleaned_data.get('selected_cats')
        selected_subcats = form.cleaned_data.get('selected_subcats')
        if selected_cats is not None:
            form.instance.categories.set(selected_cats)
            form.instance.category_id = ",".join(str(c.id) for c in selected_cats)
            form.instance.category = ", ".join(c.categoriename for c in selected_cats)
        if selected_subcats is not None:
            form.instance.subcategories.set(selected_subcats)
            form.instance.subcategory = ", ".join(s.subcategory for s in selected_subcats)
        form.instance.save()

    @admin.display(description='Product Images')
    def product_images_overview(self, obj):
        thumbs = []
        if obj and obj.pk:
            for c in obj.colors.all():
                for field_name in ('main_image', 'gallery1', 'gallery2', 'gallery3', 'gallery4', 'gallery5', 'gallery6'):
                    f = getattr(c, field_name, None)
                    if f:
                        label = 'Main' if field_name == 'main_image' else field_name.replace('gallery', 'G')
                        thumbs.append(
                            format_html(
                                '<a href="{}" target="_blank" rel="noopener" style="display:inline-flex;flex-direction:column;align-items:center;gap:2px;text-decoration:none;">'
                                '<img src="{}" style="width:54px;height:54px;object-fit:cover;border-radius:6px;border:1px solid #cbd5e1;" />'
                                '<span style="font-size:10px;color:#64748b;font-weight:600;">{}</span>'
                                '</a>',
                                f.url, f.url, label
                            )
                        )
        thumbs_html = mark_safe("".join(thumbs)) if thumbs else mark_safe(
            '<span style="font-size:12px;color:#64748b;">No images uploaded yet. Use the <strong>Product Images &amp; Gallery</strong> section below to upload images.</span>'
        )
        return format_html(
            '{}{}'
            '<div style="display:flex;flex-wrap:wrap;align-items:center;gap:10px;">'
            '<div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">{}</div>'
            '<button type="button" onclick="var el=document.getElementById(\'colors-group\'); if(el){{el.scrollIntoView({{behavior:\'smooth\',block:\'start\'}});}}" '
            'style="padding:6px 12px;border-radius:6px;border:1px solid #417690;background:#417690;color:#fff;font-size:12px;font-weight:600;cursor:pointer;">'
            'Add / Replace Images ↓</button>'
            '</div>',
            mark_safe(IMAGE_WIDGET_ASSETS_HTML),
            mark_safe(RICH_TEXT_EDITOR_ASSETS_HTML),
            thumbs_html,
        )

    @admin.display(description='Image')
    def image_thumbnail(self, obj):
        for color in obj.colors.all():
            for field_name in ('main_image', 'gallery1', 'gallery2', 'gallery3', 'gallery4', 'gallery5', 'gallery6'):
                img_file = getattr(color, field_name, None)
                if img_file:
                    return format_html(
                        '<img src="{}" style="width: 45px; height: 45px; object-fit: cover; border-radius: 6px; border: 1px solid #ddd;" />',
                        img_file.url
                    )
        return "-"

    @admin.display(description='Price (Rs.)')
    def price_display(self, obj):
        pm = obj.product_materials.first()
        if pm:
            return f"Rs. {pm.saleprice}"
        v = obj.variants.first()
        if v:
            return f"Rs. {v.saleprice}"
        return "-"

    @admin.display(description='Categories')
    def categories_badge(self, obj):
        cats = list(obj.categories.all())
        if not cats and obj.category:
            names = [c.strip() for c in obj.category.split(',') if c.strip()]
        else:
            names = [c.categoriename for c in cats]
        if not names:
            return "-"
        badges = [
            f'<span style="background: #eef2ff; color: #4338ca; border: 1px solid #c7d2fe; padding: 2px 7px; border-radius: 4px; font-size: 11px; font-weight: 600; display: inline-block; margin: 1px 2px;">{name}</span>'
            for name in names
        ]
        return mark_safe("".join(badges))

    @admin.display(description='Subcategories')
    def subcategories_badge(self, obj):
        subcats = list(obj.subcategories.all())
        if not subcats and obj.subcategory:
            names = [s.strip() for s in obj.subcategory.split(',') if s.strip()]
        else:
            names = [s.subcategory for s in subcats]
        if not names:
            return "-"
        badges = [
            f'<span style="background: #f1f5f9; color: #334155; border: 1px solid #e2e8f0; padding: 2px 6px; border-radius: 4px; font-size: 11px; display: inline-block; margin: 1px 2px;">{name}</span>'
            for name in names[:3]
        ]
        if len(names) > 3:
            badges.append(f'<span style="color: #64748b; font-size: 11px; margin-left: 2px;">+{len(names)-3} more</span>')
        return mark_safe("".join(badges))

    @admin.display(description='Stored Category Names')
    def category_string_display(self, obj):
        return obj.category or "-"

    @admin.display(description='Stored Subcategory Names')
    def subcategory_string_display(self, obj):
        return obj.subcategory or "-"

    @admin.display(description='Stored Category IDs')
    def category_id_display(self, obj):
        return obj.category_id or "-"


# ==============================================================================
# OTHER MODEL ADMINS
# ==============================================================================

@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['id', 'category_thumbnail', 'banner_preview', 'categoriename', 'products_count', 'status']
    list_display_links = ['id', 'category_thumbnail', 'categoriename']
    search_fields = ['categoriename']
    fields = ['categoriename', 'images', 'banner_image', 'banner_preview', 'status']
    readonly_fields = ['banner_preview']

    @admin.display(description='Products')
    def products_count(self, obj):
        count = obj.products.count()
        return format_html('<span style="background: #faf4e8; color: #8e6a30; font-weight: 600; padding: 2px 8px; border-radius: 12px; font-size: 12px; border: 1px solid #e2d4bc;">{}</span>', count)

    @admin.display(description='Image')
    def category_thumbnail(self, obj):
        if obj.images:
            url = f"/uploaded_img/catelog/{obj.images}" if obj.images.startswith('catelog_') else f"/uploaded_img/{obj.images}"
            return format_html(
                '<img src="{}" style="width: 50px; height: 50px; object-fit: cover; border-radius: 6px; border: 1px solid #ddd;" />',
                url
            )
        return "-"

    @admin.display(description='Banner Image Preview')
    def banner_preview(self, obj):
        if obj.banner_image:
            return format_html(
                '<img src="/uploaded_img/{}" style="width: 160px; height: 48px; object-fit: cover; border-radius: 6px; border: 1px solid #d4bd8e;" />',
                obj.banner_image.name
            )
        return "-"


@admin.register(SubCategory)
class SubCategoryAdmin(admin.ModelAdmin):
    list_display = ['id', 'subcategory_thumbnail', 'subcategory', 'category', 'products_count']
    list_filter = [CategoryDropdownFilter]
    search_fields = ['subcategory', 'category__categoriename']

    @admin.display(description='Products')
    def products_count(self, obj):
        count = obj.products.count()
        return format_html('<span style="background: #f0fdf4; color: #166534; font-weight: 600; padding: 2px 8px; border-radius: 12px; font-size: 12px;">{}</span>', count)

    @admin.display(description='Image')
    def subcategory_thumbnail(self, obj):
        if obj.image:
            url = f"/uploaded_img/subcategory/{obj.image}" if obj.image.startswith('subcat_') else f"/uploaded_img/{obj.image}"
            return format_html(
                '<img src="{}" style="width: 45px; height: 45px; object-fit: cover; border-radius: 6px; border: 1px solid #ddd;" />',
                url
            )
        return "-"


class MaterialAdminForm(forms.ModelForm):
    class Meta:
        model = Material
        fields = ['name', 'subtitle', 'image']
        widgets = {
            'name': forms.TextInput(attrs={
                'placeholder': 'e.g. MagSnap 4, Korean Elastic',
                'style': 'width: 320px; padding: 6px 8px;',
            }),
            'subtitle': forms.TextInput(attrs={
                'placeholder': 'e.g. Z lock • SteelCore inside (optional)',
                'style': 'width: 420px; padding: 6px 8px;',
            }),
            'image': ImagePreviewClearableFileInput(),
        }


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    form = MaterialAdminForm
    list_display = ['id', 'material_thumbnail', 'name', 'subtitle', 'products_count']
    list_display_links = ['id', 'material_thumbnail', 'name']
    search_fields = ['name', 'subtitle']
    fields = ['name', 'subtitle', 'image']

    @admin.display(description='Image')
    def material_thumbnail(self, obj):
        if obj.image:
            return format_html(
                '<img src="{}" style="width: 56px; height: 42px; object-fit: contain; border-radius: 6px; border: 1px solid #ddd; background: #fffdf9;" />',
                obj.image.url,
            )
        return "-"

    @admin.display(description='Products')
    def products_count(self, obj):
        count = obj.product_links.count()
        return format_html(
            '<span style="background: #faf4e8; color: #8e6a30; font-weight: 600; padding: 2px 8px; border-radius: 12px; font-size: 12px; border: 1px solid #e2d4bc;">{}</span>',
            count,
        )


@admin.register(Banner)
class BannerAdmin(admin.ModelAdmin):
    list_display = [
        'position',
        'banner_thumbnail',
        'display_title',
        'sub_title',
        'badge1_summary',
        'badge2_summary',
        'devicetype',
        'status',
    ]
    list_display_links = ['banner_thumbnail', 'display_title']
    list_editable = ['position', 'status']
    list_filter = ['devicetype', 'status']
    search_fields = ['title', 'sub_title', 'description', 'category_name', 'offername']
    ordering = ['position', 'id']

    fieldsets = (
        ('1. Main Banner Information', {
            'description': 'Configure the main hero banner visual and typography displayed on the website.',
            'fields': (
                'banner_image',
                'images',
                'title',
                'sub_title',
                'description',
                'link',
            )
        }),
        ('2. Right Metadata Badges', {
            'description': 'Configure the two metadata spec/status badges shown on the right side of the banner.',
            'fields': (
                ('status_label', 'status_circle_number', 'status_name'),
                ('badge2_title', 'badge2_subtitle'),
            )
        }),
        ('3. Shuffling & Display Settings', {
            'description': 'Set "Position" to order or shuffle banners (1, 2, 3...). Lower numbers appear first on the frontend.',
            'fields': (
                'position',
                'devicetype',
                'status',
            )
        }),
    )

    @admin.display(description='Banner Preview')
    def banner_thumbnail(self, obj):
        img_src = ''
        if obj.banner_image:
            img_src = f"/uploaded_img/{obj.banner_image.name}"
        elif obj.images:
            clean_name = obj.images.replace('banner/', '')
            img_src = f"/uploaded_img/banner/{clean_name}"

        if img_src:
            return format_html(
                '<img src="{}" style="width: 130px; height: 50px; object-fit: cover; border-radius: 6px; border: 1px solid #d4bd8e; box-shadow: 0 2px 6px rgba(0,0,0,0.1);" />',
                img_src
            )
        return "-"

    @admin.display(description='Title')
    def display_title(self, obj):
        t = obj.title or obj.category_name or f"Banner #{obj.id}"
        return format_html('<strong>{}</strong>', t)

    @admin.display(description='Badge 1: Status')
    def badge1_summary(self, obj):
        circle = obj.status_circle_number or '528'
        name = obj.status_name or 'Consecrated'
        return format_html(
            '<span style="display: inline-flex; align-items: center; gap: 6px;">'
            '<span style="background: #153c32; color: #e5b25d; border-radius: 9999px; padding: 2px 7px; font-weight: bold; font-size: 11px;">({})</span>'
            '<span style="font-size: 12px; color: #153c32;">{}</span>'
            '</span>',
            circle, name
        )

    @admin.display(description='Badge 2: Speciality')
    def badge2_summary(self, obj):
        t = obj.badge2_title or 'CERTIFIED'
        st = obj.badge2_subtitle or 'Vedic Lab'
        return format_html(
            '<div style="font-size: 11px; line-height: 1.3;">'
            '<strong style="color: #8c6e38; text-transform: uppercase;">{}</strong><br/>'
            '<span style="color: #4a5e57;">{}</span>'
            '</div>',
            t, st
        )


@admin.register(ProductReview)
class ProductReviewAdmin(admin.ModelAdmin):
    """
    Level 1: Clean list showing product image, product name, and review count.
    Clicking any product opens Level 2: the list of customer names who reviewed that product.
    """
    list_display = ['product_thumbnail', 'product_title', 'reviews_count']
    list_display_links = ['product_thumbnail', 'product_title', 'reviews_count']
    search_fields = ['product__productname']
    ordering = ['-updated_at', '-id']

    def has_add_permission(self, request):
        return False

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related('product')
            .prefetch_related('product__colors')
            .annotate(_reviews_count=models.Count('reviews'))
        )

    def change_view(self, request, object_id, form_url='', extra_context=None):
        url = f"{reverse('admin:core_customerreview_changelist')}?product_review__id__exact={object_id}"
        return HttpResponseRedirect(url)

    @admin.display(description='Image')
    def product_thumbnail(self, obj):
        if obj and obj.product:
            for color in obj.product.colors.all():
                for field_name in ('main_image', 'gallery1', 'gallery2'):
                    img_file = getattr(color, field_name, None)
                    if img_file:
                        return format_html(
                            '<img src="{}" style="width: 48px; height: 48px; object-fit: cover; border-radius: 6px; border: 1px solid #ddd;" />',
                            img_file.url,
                        )
        return '-'

    @admin.display(description='Product Name', ordering='product__productname')
    def product_title(self, obj):
        return format_html('<strong>{}</strong>', obj.product.productname)

    @admin.display(description='Reviews', ordering='_reviews_count')
    def reviews_count(self, obj):
        count = getattr(obj, '_reviews_count', obj.reviews.count())
        label = 'Review' if count == 1 else 'Reviews'
        return format_html(
            '<span style="display:inline-block;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:700;background:rgba(185,149,85,0.18);border:1px solid rgba(185,149,85,0.45);color:#d4a654;">{} {}</span>',
            count,
            label,
        )


@admin.register(CustomerReview)
class CustomerReviewAdmin(admin.ModelAdmin):
    """
    Level 2 (filtered by product): Clean list of customer names who posted reviews for that product.
    Level 3 (clicking customer name): Full detailed review view.
    Hidden from the top-level Admin sidebar so only 'Product Reviews' is shown.
    """
    list_display = ['customer_name']
    list_display_links = ['customer_name']
    search_fields = ['user_name', 'review']
    ordering = ['-created_at', '-id']
    readonly_fields = ['product_link_header', 'rating_stars_preview', 'created_at']
    fields = ['product_link_header', 'user_name', 'rating', 'rating_stars_preview', 'review', 'created_at']

    def get_model_perms(self, request):
        # Hide from the main admin index/sidebar while keeping full drill-down access
        return {}

    def has_add_permission(self, request):
        return False

    def lookup_allowed(self, lookup, value, request=None):
        if lookup in ('product_review__id__exact', 'product_review', 'product__id__exact'):
            return True
        if request is not None:
            return super().lookup_allowed(lookup, value, request)
        return super().lookup_allowed(lookup, value)

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related('product', 'product_review')
            .prefetch_related('product__colors')
        )

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        pr_id = request.GET.get('product_review__id__exact')
        if pr_id and str(pr_id).isdigit():
            pr = ProductReview.objects.select_related('product').filter(pk=int(pr_id)).first()
            if pr:
                extra_context['title'] = f"Customers who reviewed: {pr.product.productname}"
        return super().changelist_view(request, extra_context=extra_context)

    def change_view(self, request, object_id, form_url='', extra_context=None):
        extra_context = extra_context or {}
        obj = self.get_object(request, object_id)
        if obj:
            extra_context['title'] = f"Review by {obj.user_name}"
        return super().change_view(request, object_id, form_url=form_url, extra_context=extra_context)

    def response_post_save_change(self, request, obj):
        if obj and obj.product_review_id:
            url = f"{reverse('admin:core_customerreview_changelist')}?product_review__id__exact={obj.product_review_id}"
            return HttpResponseRedirect(url)
        return HttpResponseRedirect(reverse('admin:core_productreview_changelist'))

    def delete_model(self, request, obj):
        pr_id = obj.product_review_id
        super().delete_model(request, obj)
        if pr_id and not CustomerReview.objects.filter(product_review_id=pr_id).exists():
            ProductReview.objects.filter(pk=pr_id).delete()

    def response_delete(self, request, obj_display, obj_id):
        return HttpResponseRedirect(reverse('admin:core_productreview_changelist'))

    @admin.display(description='Customer Name', ordering='user_name')
    def customer_name(self, obj):
        return format_html('<strong>{}</strong>', obj.user_name)

    @admin.display(description='Product')
    def product_link_header(self, obj):
        if not obj or not obj.product:
            return '-'
        back_to_customers = f"{reverse('admin:core_customerreview_changelist')}?product_review__id__exact={obj.product_review_id}"
        back_to_products = reverse('admin:core_productreview_changelist')
        thumb = ''
        for color in obj.product.colors.all():
            for field_name in ('main_image', 'gallery1', 'gallery2'):
                img_file = getattr(color, field_name, None)
                if img_file:
                    thumb = f'<img src="{img_file.url}" style="width:42px;height:42px;object-fit:cover;border-radius:6px;border:1px solid #ddd;" />'
                    break
            if thumb:
                break
        return format_html(
            '<div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">'
            '{}'
            '<div>'
            '<div style="font-size:14px;font-weight:700;color:#1e293b;">{}</div>'
            '<div style="margin-top:4px;display:flex;gap:12px;font-size:12px;">'
            '<a href="{}">← Back to Customers List</a>'
            '<a href="{}">All Product Reviews</a>'
            '</div>'
            '</div>'
            '</div>',
            mark_safe(thumb),
            obj.product.productname,
            back_to_customers,
            back_to_products,
        )

    @admin.display(description='Stars')
    def rating_stars_preview(self, obj):
        if not obj:
            return '-'
        stars = '★' * obj.rating + '☆' * (5 - obj.rating)
        return format_html('<span style="color:#d97706;font-size:16px;font-weight:700;">{} ({}/5)</span>', stars, obj.rating)


@admin.register(ProductRating)
class ProductRatingAdmin(admin.ModelAdmin):
    list_display = ['id', 'product', 'user_name', 'rating_stars', 'review_snippet', 'created_at']
    list_filter = ['rating', 'created_at']
    search_fields = ['product__productname', 'user_name', 'review']
    readonly_fields = ['created_at']

    @admin.display(description='Rating')
    def rating_stars(self, obj):
        stars = '★' * obj.rating + '☆' * (5 - obj.rating)
        return format_html('<span style="color: #f59e0b; font-weight: bold; font-size: 13px;">{}</span>', stars)

    @admin.display(description='Review')
    def review_snippet(self, obj):
        return (obj.review[:60] + '...') if len(obj.review) > 60 else obj.review


class OrderAdminForm(forms.ModelForm):
    payment_status = forms.ChoiceField(
        label='Order Status',
        choices=Order.ORDER_STATUS_CHOICES,
        widget=forms.Select(attrs={'style': 'min-width: 190px; padding: 5px 8px; border-radius: 5px; font-weight: 600;'}),
    )

    class Meta:
        model = Order
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = (getattr(self.instance, 'payment_status', '') or '').strip()
        choice_keys = [k for k, _ in self.fields['payment_status'].choices]
        if current and current not in choice_keys:
            self.fields['payment_status'].choices = [(current, current.replace('_', ' ').title())] + list(
                self.fields['payment_status'].choices
            )
        # Keep parcel & shipping numeric fields optional so partial updates still save cleanly
        for opt_field in ('shipping_fee', 'package_weight', 'package_length', 'package_breadth', 'package_height'):
            if opt_field in self.fields:
                self.fields[opt_field].required = False

    def clean(self):
        cleaned = super().clean()
        defaults = {
            'shipping_fee': getattr(self.instance, 'shipping_fee', 0) or 0,
            'package_weight': getattr(self.instance, 'package_weight', 0.3) or 0.3,
            'package_length': getattr(self.instance, 'package_length', 15) or 15,
            'package_breadth': getattr(self.instance, 'package_breadth', 12) or 12,
            'package_height': getattr(self.instance, 'package_height', 6) or 6,
        }
        for key, fallback in defaults.items():
            if key in self.fields and cleaned.get(key) is None:
                cleaned[key] = fallback
        return cleaned


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    form = OrderAdminForm
    list_display = [
        'id', 'name', 'email', 'number', 'method', 'total_price',
        'payment_status', 'shiprocket_badge', 'placed_on',
    ]
    list_display_links = ['id', 'name']
    list_editable = ['payment_status']
    list_filter = ['payment_status', 'method', 'shiprocket_status', 'placed_on']
    search_fields = [
        'id', 'name', 'number', 'email', 'address',
        'shipping_pincode', 'shipping_city',
        'shiprocket_order_id', 'shiprocket_shipment_id', 'shiprocket_awb_code',
    ]
    readonly_fields = ['placed_on', 'shiprocket_actions_panel', 'shiprocket_synced_at']
    inlines = [OrderItemInline]
    actions = [
        'action_sync_to_shiprocket',
        'action_assign_shiprocket_awb',
        'action_request_shiprocket_pickup',
        'action_generate_shiprocket_label',
        'action_generate_shiprocket_invoice',
        'action_refresh_shiprocket_tracking',
        'action_cancel_shiprocket_order',
    ]

    fieldsets = (
        ('1. Order & Customer Information', {
            'fields': (
                ('user_id', 'placed_on'),
                ('name', 'number', 'email'),
                ('method', 'payment_status'),
                ('total_products', 'total_price', 'shipping_fee'),
                'address',
            ),
        }),
        ('2. Structured Shipping Address & Parcel Specs', {
            'description': 'Used when creating shipments in Shiprocket. Edit weight/dimensions before pushing if needed.',
            'fields': (
                ('shipping_address_line1', 'shipping_address_line2'),
                ('shipping_city', 'shipping_state', 'shipping_pincode', 'shipping_country'),
                ('package_weight', 'package_length', 'package_breadth', 'package_height'),
            ),
        }),
        ('3. Shiprocket Shipping & Live Tracking', {
            'fields': (
                'shiprocket_actions_panel',
                ('shiprocket_order_id', 'shiprocket_channel_order_id', 'shiprocket_shipment_id'),
                ('shiprocket_awb_code', 'shiprocket_courier_name', 'shiprocket_courier_id'),
                ('shiprocket_status', 'shiprocket_etd', 'shiprocket_pickup_scheduled_date'),
                ('shiprocket_tracking_url', 'shiprocket_label_url', 'shiprocket_invoice_url'),
                'shiprocket_last_error',
                'shiprocket_synced_at',
            ),
        }),
    )

    def get_changelist_form(self, request, **kwargs):
        return OrderAdminForm

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                '<int:order_id>/shiprocket/<str:sr_action>/',
                self.admin_site.admin_view(self.process_shiprocket_action_view),
                name='core_order_shiprocket_action',
            ),
        ]
        return custom_urls + urls

    def process_shiprocket_action_view(self, request, order_id, sr_action):
        order = Order.objects.filter(pk=order_id).first()
        if not order:
            self.message_user(request, f"Order #{order_id} not found.", level=messages.ERROR)
            return HttpResponseRedirect(reverse('admin:core_order_changelist'))

        change_url = reverse('admin:core_order_change', args=[order.pk])
        try:
            if sr_action == 'sync':
                res = create_shiprocket_order(order)
                if res.get('already_synced'):
                    self.message_user(request, f"Order #{order.id} is already synced (SR Order #{res['shiprocket_order_id']}).", level=messages.INFO)
                else:
                    self.message_user(request, f"Order #{order.id} pushed to Shiprocket (SR Order #{res['shiprocket_order_id']}, Shipment #{res['shipment_id']}).", level=messages.SUCCESS)
            elif sr_action == 'assign_awb':
                res = assign_awb(order)
                self.message_user(request, f"AWB {res['awb_code']} assigned via {res['courier_name'] or 'Courier'}.", level=messages.SUCCESS)
            elif sr_action == 'pickup':
                res = request_pickup(order)
                self.message_user(request, f"Pickup requested ({res['pickup_scheduled_date']}).", level=messages.SUCCESS)
            elif sr_action == 'label':
                res = generate_label(order)
                self.message_user(request, f"Shipping label generated: {res['label_url']}", level=messages.SUCCESS)
            elif sr_action == 'invoice':
                res = generate_invoice(order)
                self.message_user(request, f"Invoice PDF generated: {res['invoice_url']}", level=messages.SUCCESS)
            elif sr_action == 'track':
                res = fetch_tracking(order)
                self.message_user(request, f"Live tracking refreshed. Status: {res.get('shiprocket_status') or 'Updated'}.", level=messages.SUCCESS)
            elif sr_action == 'cancel':
                cancel_shiprocket_order(order)
                self.message_user(request, f"Order #{order.id} cancelled on Shiprocket.", level=messages.WARNING)
            else:
                self.message_user(request, f"Unknown Shiprocket action: {sr_action}", level=messages.ERROR)
        except ShiprocketError as err:
            self.message_user(request, f"Shiprocket error: {err}", level=messages.ERROR)
        except Exception as err:
            self.message_user(request, f"Unexpected Shiprocket error: {err}", level=messages.ERROR)

        return HttpResponseRedirect(change_url)

    @admin.display(description='Shiprocket')
    def shiprocket_badge(self, obj):
        if obj.shiprocket_awb_code:
            label = obj.shiprocket_status or 'AWB Assigned'
            courier = f" • {obj.shiprocket_courier_name}" if obj.shiprocket_courier_name else ''
            return format_html(
                '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#ecfdf5;color:#065f46;border:1px solid #a7f3d0;">'
                'AWB: {}</span><div style="font-size:10px;color:#475569;margin-top:2px;">{}{}</div>',
                obj.shiprocket_awb_code, label, courier,
            )
        if obj.shiprocket_order_id:
            return format_html(
                '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;">'
                'SR #{}</span><div style="font-size:10px;color:#475569;margin-top:2px;">{}</div>',
                obj.shiprocket_order_id, obj.shiprocket_status or 'Synced (No AWB)',
            )
        if obj.shiprocket_last_error:
            return format_html(
                '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:#fef2f2;color:#b91c1c;border:1px solid #fecaca;" title="{}">Sync Error</span>',
                obj.shiprocket_last_error[:180],
            )
        return mark_safe(
            '<span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;background:#f8fafc;color:#64748b;border:1px solid #e2e8f0;">Not Synced</span>'
        )

    @admin.display(description='Shiprocket Actions')
    def shiprocket_actions_panel(self, obj):
        if not obj or not obj.pk:
            return 'Save the order first to manage Shiprocket shipments.'

        configured = is_shiprocket_configured()
        notice_html = ''
        if not configured:
            notice_html = (
                '<div style="margin-bottom:10px;padding:8px 12px;border-radius:6px;background:#fffbeb;border:1px solid #fde68a;color:#92400e;font-size:12px;">'
                '<strong>Shiprocket credentials not configured yet.</strong> Add <code>SHIPROCKET_EMAIL</code>, '
                '<code>SHIPROCKET_PASSWORD</code>, and <code>SHIPROCKET_PICKUP_LOCATION</code> in <code>backend/.env</code> and restart Django.'
                '</div>'
            )

        btn_style = (
            'display:inline-block;padding:6px 12px;border-radius:6px;font-size:12px;font-weight:600;'
            'text-decoration:none;margin-right:8px;margin-bottom:6px;border:1px solid #cbd5e1;background:#ffffff;color:#1e293b;'
        )
        primary_style = (
            'display:inline-block;padding:6px 12px;border-radius:6px;font-size:12px;font-weight:600;'
            'text-decoration:none;margin-right:8px;margin-bottom:6px;border:1px solid #417690;background:#417690;color:#ffffff;'
        )
        danger_style = (
            'display:inline-block;padding:6px 12px;border-radius:6px;font-size:12px;font-weight:600;'
            'text-decoration:none;margin-right:8px;margin-bottom:6px;border:1px solid #dc2626;background:#fef2f2;color:#b91c1c;'
        )

        def action_url(act):
            return reverse('admin:core_order_shiprocket_action', args=[obj.pk, act])

        buttons = []
        if not obj.shiprocket_order_id:
            buttons.append(format_html('<a href="{}" style="{}">1. Push Order to Shiprocket</a>', action_url('sync'), primary_style))
        else:
            if not obj.shiprocket_awb_code:
                buttons.append(format_html('<a href="{}" style="{}">2. Assign Best Courier AWB</a>', action_url('assign_awb'), primary_style))
            buttons.append(format_html('<a href="{}" style="{}">Request Pickup</a>', action_url('pickup'), btn_style))
            buttons.append(format_html('<a href="{}" style="{}">Generate Label PDF</a>', action_url('label'), btn_style))
            buttons.append(format_html('<a href="{}" style="{}">Generate Invoice PDF</a>', action_url('invoice'), btn_style))
            buttons.append(format_html('<a href="{}" style="{}">Refresh Live Tracking</a>', action_url('track'), btn_style))
            if obj.shiprocket_label_url:
                buttons.append(format_html('<a href="{}" target="_blank" rel="noopener" style="{}">Download Label ↗</a>', obj.shiprocket_label_url, btn_style))
            if obj.shiprocket_invoice_url:
                buttons.append(format_html('<a href="{}" target="_blank" rel="noopener" style="{}">Download Invoice ↗</a>', obj.shiprocket_invoice_url, btn_style))
            track_url = obj.shiprocket_tracking_url or (f"https://shiprocket.co/tracking/{obj.shiprocket_awb_code}" if obj.shiprocket_awb_code else '')
            if track_url:
                buttons.append(format_html('<a href="{}" target="_blank" rel="noopener" style="{}">Open Courier Tracking ↗</a>', track_url, btn_style))
            if (obj.shiprocket_status or '').upper() != 'CANCELED':
                buttons.append(format_html('<a href="{}" style="{}">Cancel on Shiprocket</a>', action_url('cancel'), danger_style))

        return format_html(
            '{}<div style="display:flex;flex-wrap:wrap;align-items:center;">{}</div>',
            mark_safe(notice_html),
            mark_safe(''.join(buttons)),
        )

    def _run_bulk_shiprocket_action(self, request, queryset, fn, verb):
        ok = 0
        errors = []
        for order in queryset:
            try:
                fn(order)
                ok += 1
            except Exception as err:
                errors.append(f"Order #{order.id}: {err}")
        if ok:
            self.message_user(request, f"Successfully {verb} {ok} order(s) on Shiprocket.", level=messages.SUCCESS)
        for err_msg in errors[:5]:
            self.message_user(request, err_msg, level=messages.ERROR)

    @admin.action(description='Shiprocket: 1. Push selected orders to Shiprocket')
    def action_sync_to_shiprocket(self, request, queryset):
        self._run_bulk_shiprocket_action(request, queryset, create_shiprocket_order, 'synced')

    @admin.action(description='Shiprocket: 2. Assign AWB (Auto-select best courier)')
    def action_assign_shiprocket_awb(self, request, queryset):
        self._run_bulk_shiprocket_action(request, queryset, assign_awb, 'assigned AWB for')

    @admin.action(description='Shiprocket: 3. Request courier pickup')
    def action_request_shiprocket_pickup(self, request, queryset):
        self._run_bulk_shiprocket_action(request, queryset, request_pickup, 'scheduled pickup for')

    @admin.action(description='Shiprocket: Generate shipping label PDF')
    def action_generate_shiprocket_label(self, request, queryset):
        self._run_bulk_shiprocket_action(request, queryset, generate_label, 'generated label for')

    @admin.action(description='Shiprocket: Generate invoice PDF')
    def action_generate_shiprocket_invoice(self, request, queryset):
        self._run_bulk_shiprocket_action(request, queryset, generate_invoice, 'generated invoice for')

    @admin.action(description='Shiprocket: Refresh live tracking status')
    def action_refresh_shiprocket_tracking(self, request, queryset):
        self._run_bulk_shiprocket_action(request, queryset, fetch_tracking, 'refreshed tracking for')

    @admin.action(description='Shiprocket: Cancel selected shipments/orders')
    def action_cancel_shiprocket_order(self, request, queryset):
        self._run_bulk_shiprocket_action(request, queryset, cancel_shiprocket_order, 'cancelled')


@admin.register(UserAccount)
class UserAccountAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'name', 'email', 'is_email_verified', 'number',
        'cart_items_count', 'wishlist_items_count', 'orders_count', 'created_at',
    ]
    list_filter = ['is_email_verified', 'created_at']
    search_fields = ['name', 'email', 'number']
    readonly_fields = ['saved_cart_items_view', 'saved_wishlist_items_view', 'created_at']

    @admin.display(description='Cart Items')
    def cart_items_count(self, obj):
        return CartItem.objects.filter(user_email__iexact=obj.email).count()

    @admin.display(description='Wishlist Items')
    def wishlist_items_count(self, obj):
        return WishlistItem.objects.filter(user_email__iexact=obj.email).count()

    @admin.display(description='Orders')
    def orders_count(self, obj):
        return Order.objects.filter(models.Q(user_id=str(obj.id)) | models.Q(email__iexact=obj.email)).count()

    @admin.display(description='Saved Cart (Synced by Email)')
    def saved_cart_items_view(self, obj):
        if not obj or not obj.email:
            return "-"
        items = list(CartItem.objects.filter(user_email__iexact=obj.email))
        if not items:
            return "No saved cart items."
        rows = [
            format_html(
                '<li style="margin-bottom:4px;"><strong>{}</strong> ({}) × {} — ₹{}</li>',
                it.productname, it.variant_text or 'Standard', it.quantity, it.saleprice,
            )
            for it in items
        ]
        return format_html('<ul style="margin:0;padding-left:18px;">{}</ul>', mark_safe("".join(rows)))

    @admin.display(description='Saved Wishlist (Synced by Email)')
    def saved_wishlist_items_view(self, obj):
        if not obj or not obj.email:
            return "-"
        items = list(WishlistItem.objects.filter(user_email__iexact=obj.email))
        if not items:
            return "No saved wishlist items."
        rows = [
            format_html(
                '<li style="margin-bottom:4px;"><strong>{}</strong> — ₹{}</li>',
                it.productname, it.saleprice,
            )
            for it in items
        ]
        return format_html('<ul style="margin:0;padding-left:18px;">{}</ul>', mark_safe("".join(rows)))


@admin.register(StoneAuthenticity)
class StoneAuthenticityAdmin(admin.ModelAdmin):
    list_display = ['product_name', 'batch_number', 'certificate_number', 'lab_name', 'authenticity_grade']
    search_fields = ['product_name', 'batch_number', 'certificate_number']


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ['name', 'email', 'phone', 'subject', 'created_at']
    search_fields = ['name', 'email', 'subject', 'message']


@admin.register(Blog)
class BlogAdmin(admin.ModelAdmin):
    list_display = ['id', 'cover_preview', 'title', 'category', 'read_time', 'is_featured', 'status', 'created_at']
    list_display_links = ['id', 'cover_preview', 'title']
    list_editable = ['status', 'is_featured']
    list_filter = ['status', 'category', 'is_featured']
    search_fields = ['title', 'category', 'excerpt', 'content']
    prepopulated_fields = {'slug': ('title',)}
    readonly_fields = ['cover_preview', 'created_at', 'updated_at']
    fieldsets = (
        ('1. Article Header', {
            'fields': ('title', 'slug', 'category', 'author', 'read_time', 'is_featured', 'status'),
        }),
        ('2. Cover Image', {
            'fields': ('cover_image', 'image', 'cover_preview'),
        }),
        ('3. Minimal Content', {
            'fields': ('excerpt', 'content'),
        }),
    )

    @admin.display(description='Cover')
    def cover_preview(self, obj):
        if obj.cover_image:
            url = f"/uploaded_img/{obj.cover_image.name}"
        elif obj.image:
            url = obj.image if obj.image.startswith('/') or obj.image.startswith('http') else f"/uploaded_img/{obj.image}"
        else:
            return "-"
        return format_html(
            '<img src="{}" style="width: 110px; height: 56px; object-fit: cover; border-radius: 6px; border: 1px solid #d4bd8e;" />',
            url,
        )


@admin.register(CartItem)
class CartItemAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'item_thumbnail', 'productname', 'variant_text', 'quantity', 'saleprice']
    list_filter = ['user_email']
    search_fields = ['user_email', 'user_id', 'productname']

    @admin.display(description='Image')
    def item_thumbnail(self, obj):
        if obj.main_images:
            return format_html(
                '<img src="/uploaded_img/{}" style="width: 40px; height: 40px; object-fit: cover; border-radius: 6px; border: 1px solid #ddd;" />',
                obj.main_images,
            )
        return "-"


@admin.register(WishlistItem)
class WishlistItemAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'item_thumbnail', 'productname', 'saleprice']
    list_filter = ['user_email']
    search_fields = ['user_email', 'user_id', 'productname']

    @admin.display(description='Image')
    def item_thumbnail(self, obj):
        if obj.main_image:
            return format_html(
                '<img src="/uploaded_img/{}" style="width: 40px; height: 40px; object-fit: cover; border-radius: 6px; border: 1px solid #ddd;" />',
                obj.main_image,
            )
        return "-"


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ['id', 'user_email', 'address_type', 'city', 'state', 'pincode']
    list_filter = ['address_type', 'state']
    search_fields = ['user_email', 'city', 'state', 'pincode']
