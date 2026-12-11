from django.db import models
from django.utils.text import slugify

class Category(models.Model):
    categoriename = models.CharField(max_length=255)
    images = models.CharField(max_length=255, blank=True, default='')
    banner_image = models.FileField(
        upload_to='banner/categories/',
        blank=True,
        null=True,
        verbose_name='Banner Image',
        help_text='Hero banner image displayed at the top of this category page.',
    )
    status = models.CharField(max_length=50, default='active')

    class Meta:
        db_table = 'categories'
        verbose_name_plural = 'Categories'
        ordering = ['categoriename']

    def __str__(self):
        return self.categoriename


class SubCategory(models.Model):
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name='subcategories')
    subcategory = models.CharField(max_length=255)
    image = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        db_table = 'subcategories'
        verbose_name_plural = 'Subcategories'
        ordering = ['subcategory']

    def __str__(self):
        return f"{self.subcategory} ({self.category.categoriename})"


class Banner(models.Model):
    # Main Banner Fields (Requested by User)
    banner_image = models.FileField(upload_to='banner/', blank=True, null=True, verbose_name='Banner Image')
    title = models.CharField(max_length=255, blank=True, default='', verbose_name='Title')
    sub_title = models.CharField(max_length=255, blank=True, default='', verbose_name='Sub Title')
    description = models.TextField(blank=True, default='', verbose_name='Description')

    # Two Badges on Right:
    # 1. Speciality / Status: (number for that circle) (name)
    status_label = models.CharField(max_length=100, blank=True, default='STATUS', verbose_name='Badge 1: Status Label (e.g. STATUS, SPECIALITY)')
    status_circle_number = models.CharField(max_length=50, blank=True, default='528', verbose_name='Badge 1: Circle Number (e.g. 528, 14M, 108)')
    status_name = models.CharField(max_length=100, blank=True, default='Consecrated', verbose_name='Badge 1: Status Name (e.g. Consecrated, Lab Certified)')

    # 2. Second Badge: two fields - one will be title and other will be sub title
    badge2_title = models.CharField(max_length=100, blank=True, default='CERTIFIED', verbose_name='Badge 2: Title (e.g. GEOMETRY, ORIGIN, CERTIFIED)')
    badge2_subtitle = models.CharField(max_length=100, blank=True, default='Vedic Lab Tested', verbose_name='Badge 2: Sub Title (e.g. 3D Meru Pyramidal, Himalayan Nepal)')

    # Shuffling / Position Option (Admin can set order to show which banner on what position)
    position = models.PositiveIntegerField(default=0, verbose_name='Position / Order (for shuffling)', help_text='Display position. Lower numbers appear first (e.g. 1, 2, 3...).')

    # Legacy & Support Fields
    category_name = models.CharField(max_length=255, blank=True, default='', verbose_name='Category / Legacy Title')
    offername = models.CharField(max_length=255, blank=True, default='', verbose_name='Offer / Legacy Subtitle')
    top_text = models.CharField(max_length=255, blank=True, default='', verbose_name='Top Text / Legacy Description')
    link = models.CharField(max_length=255, blank=True, default='/collection', verbose_name='Link / CTA Link')
    images = models.CharField(max_length=255, blank=True, default='', verbose_name='Image Filename / Path')
    devicetype = models.CharField(max_length=50, default='All', verbose_name='Device Type') # 'All', 'Desktop' or 'mobile'
    placement = models.CharField(max_length=50, default='first')
    status = models.CharField(max_length=50, default='active', verbose_name='Status')

    class Meta:
        db_table = 'banners'
        ordering = ['position', 'id']

    def __str__(self):
        display_title = self.title or self.category_name or self.offername or f"Banner #{self.id}"
        return f"{self.position}. {display_title} ({self.devicetype})"

    def save(self, *args, **kwargs):
        # Sync banner_image upload with images path
        if self.banner_image:
            self.images = self.banner_image.name.replace('banner/', '')

        # Sync title with legacy category_name
        if self.title and not self.category_name:
            self.category_name = self.title
        elif self.category_name and not self.title:
            self.title = self.category_name

        # Sync sub_title with legacy offername
        if self.sub_title and not self.offername:
            self.offername = self.sub_title
        elif self.offername and not self.sub_title:
            self.sub_title = self.offername

        # Sync description with legacy top_text
        if self.description and not self.top_text:
            self.top_text = self.description[:255] if len(self.description) > 255 else self.description
        elif self.top_text and not self.description:
            self.description = self.top_text

        super().save(*args, **kwargs)


class Product(models.Model):
    productname = models.CharField(max_length=255)
    category_id = models.CharField(max_length=255, blank=True, default='')
    category = models.CharField(max_length=255, blank=True, default='', db_index=True)
    subcategory = models.CharField(max_length=255, blank=True, default='')
    categories = models.ManyToManyField(Category, blank=True, related_name='products', verbose_name='Categories')
    subcategories = models.ManyToManyField(SubCategory, blank=True, related_name='products', verbose_name='Subcategories')
    product_type = models.CharField(max_length=100, blank=True, default='')
    buy_purpose = models.CharField(max_length=255, blank=True, default='')
    productshortdescription = models.TextField(blank=True, default='')
    productlongdescription = models.TextField(blank=True, default='')
    variant_label_1 = models.CharField(max_length=100, default='Bead Size / Variant')
    variant_label_2 = models.CharField(max_length=100, default='Color / Metal')
    expiry_date = models.CharField(max_length=100, blank=True, default='')
    hsn_code = models.CharField(max_length=100, blank=True, default='')
    production_price = models.CharField(max_length=100, blank=True, default='')
    metatitle = models.CharField(max_length=255, blank=True, default='')
    metakeyword = models.TextField(blank=True, default='')
    metadescription = models.TextField(blank=True, default='')
    certificate_image = models.FileField(
        upload_to='certificates/',
        max_length=255,
        blank=True,
        default='',
        verbose_name='Certificate Image',
        help_text='Upload lab authenticity certificate image (optional).',
    )
    status = models.CharField(max_length=50, default='active')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'products'
        ordering = ['-id']

    def __str__(self):
        return self.productname


class ProductColor(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='colors')
    color_name = models.CharField(
        max_length=100,
        blank=True,
        default='',
        verbose_name='Color / Style Name',
        help_text='Optional label (e.g. Default, Magnet Lock, Elastic, Gold).',
    )
    main_image = models.FileField(
        upload_to='products/',
        max_length=255,
        blank=True,
        default='',
        verbose_name='Main Product Image',
        help_text='Primary photo shown on product cards and first in the product gallery.',
    )
    gallery1 = models.FileField(upload_to='products/', max_length=255, blank=True, default='', verbose_name='Gallery Image 1')
    gallery2 = models.FileField(upload_to='products/', max_length=255, blank=True, default='', verbose_name='Gallery Image 2')
    gallery3 = models.FileField(upload_to='products/', max_length=255, blank=True, default='', verbose_name='Gallery Image 3')
    gallery4 = models.FileField(upload_to='products/', max_length=255, blank=True, default='', verbose_name='Gallery Image 4')
    gallery5 = models.FileField(upload_to='products/', max_length=255, blank=True, default='', verbose_name='Gallery Image 5')
    gallery6 = models.FileField(upload_to='products/', max_length=255, blank=True, default='', verbose_name='Gallery Image 6')
    video = models.FileField(
        upload_to='products/videos/',
        max_length=255,
        blank=True,
        default='',
        verbose_name='Product Video',
        help_text='Optional product video file.',
    )

    class Meta:
        db_table = 'product_colors'

    def __str__(self):
        return f"{self.product.productname} - {self.color_name or 'Default'}"


class ProductVariant(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='variants')
    color_id = models.IntegerField(default=0)
    weight_unit = models.CharField(max_length=100, blank=True, default='')
    quantity = models.IntegerField(default=10)
    mrp = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    saleprice = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    sku = models.CharField(max_length=100, blank=True, default='')

    class Meta:
        db_table = 'product_variants'
        ordering = ['saleprice']

    def __str__(self):
        return f"{self.product.productname} - {self.weight_unit} (Rs. {self.saleprice})"


def parse_material_sizes(sizes_text):
    """
    Parse comma-separated material sizes into structured dicts.
    Supports:
      - "S (13.6 cm), M (15.3 cm)" -> label="S", sublabel="13.6 cm"
      - "S | 13.6 cm" -> label="S", sublabel="13.6 cm"
      - "S: 13.6 cm" -> label="S", sublabel="13.6 cm"
      - "6mm, 8mm, 10mm" -> label="6mm", sublabel=""
    """
    if not sizes_text:
        return []
    parsed = []
    for raw_part in str(sizes_text).split(','):
        token = raw_part.strip()
        if not token:
            continue
        label = token
        sublabel = ''
        if '(' in token and token.endswith(')'):
            idx = token.rfind('(')
            head = token[:idx].strip()
            tail = token[idx + 1:-1].strip()
            if head:
                label = head
                sublabel = tail
        elif '|' in token:
            head, tail = token.split('|', 1)
            label = head.strip()
            sublabel = tail.strip()
        elif ':' in token:
            head, tail = token.split(':', 1)
            label = head.strip()
            sublabel = tail.strip()
        parsed.append({
            'label': label,
            'sublabel': sublabel,
            'raw': token,
        })
    return parsed


class Material(models.Model):
    name = models.CharField(max_length=150, unique=True, verbose_name='Material Name')
    subtitle = models.CharField(
        max_length=255,
        blank=True,
        default='',
        verbose_name='Subtitle / Short Spec',
        help_text='Optional tagline shown under the material name (e.g. "Z lock • SteelCore inside").',
    )
    image = models.FileField(
        upload_to='materials/',
        max_length=255,
        blank=True,
        null=True,
        verbose_name='Material Image',
        help_text='Image displayed on the material selection card on the product detail page.',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'materials'
        ordering = ['name', 'id']
        verbose_name = 'Material'
        verbose_name_plural = 'Materials'

    def __str__(self):
        return self.name


class ProductMaterial(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='product_materials')
    material = models.ForeignKey(
        Material,
        on_delete=models.CASCADE,
        related_name='product_links',
        verbose_name='Material',
    )
    saleprice = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='Sale Price (Rs.)')
    mrp = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='MRP (Rs.)')
    sizes = models.CharField(
        max_length=500,
        blank=True,
        default='',
        verbose_name='Available Sizes',
        help_text='Comma-separated sizes for this material. Put optional measurement in parentheses, e.g. "S (13.6 cm), M (15.3 cm), L (17.0 cm), XL (18.6 cm)".',
    )
    quantity = models.IntegerField(default=10, verbose_name='Stock Qty')
    sort_order = models.PositiveIntegerField(default=0, verbose_name='Order')

    class Meta:
        db_table = 'product_materials'
        ordering = ['sort_order', 'id']
        unique_together = ('product', 'material')
        verbose_name = 'Product Material'
        verbose_name_plural = '🧱 Materials, Material Pricing & Sizes'

    def parse_sizes(self):
        return parse_material_sizes(self.sizes)

    def __str__(self):
        return f"{self.product.productname} - {self.material.name} (Rs. {self.saleprice})"


class ProductRating(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='ratings')
    user_id = models.CharField(max_length=100, blank=True, default='')
    user_name = models.CharField(max_length=255, default='Devotee')
    rating = models.IntegerField(default=5)
    review = models.TextField(blank=True, default='')
    image = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'product_ratings'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user_name} ({self.rating}/5) on {self.product.productname}"


class ProductReview(models.Model):
    """
    Grouped review container per Product in Django Admin.
    When any customer posts a review for a product, that product is added here,
    and clicking it displays all reviews submitted for that product.
    """
    product = models.OneToOneField(
        Product,
        on_delete=models.CASCADE,
        related_name='review_collection',
        verbose_name='Product',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'product_reviews'
        verbose_name = 'Product Review'
        verbose_name_plural = 'Product Reviews'
        ordering = ['-updated_at', '-id']

    def __str__(self):
        count = self.reviews.count()
        return f"{self.product.productname} ({count} {'review' if count == 1 else 'reviews'})"


class CustomerReview(models.Model):
    """
    Individual user-submitted product review saved under its ProductReview group.
    """
    product_review = models.ForeignKey(
        ProductReview,
        on_delete=models.CASCADE,
        related_name='reviews',
        verbose_name='Product Review Group',
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name='customer_reviews',
        verbose_name='Product',
    )
    user_id = models.CharField(max_length=100, blank=True, default='guest')
    user_name = models.CharField(max_length=255, default='Devotee', verbose_name='Reviewer Name')
    rating = models.PositiveSmallIntegerField(default=5, verbose_name='Rating (1-5)')
    review = models.TextField(verbose_name='Review Text')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'customer_reviews'
        verbose_name = 'Customer Review'
        verbose_name_plural = 'Customer Reviews'
        ordering = ['-created_at', '-id']

    def save(self, *args, **kwargs):
        if self.product_review_id and not self.product_id:
            self.product = self.product_review.product
        elif self.product_id and not self.product_review_id:
            group, _ = ProductReview.objects.get_or_create(product=self.product)
            self.product_review = group
        self.rating = max(1, min(5, int(self.rating or 5)))
        super().save(*args, **kwargs)
        if self.product_review_id:
            ProductReview.objects.filter(pk=self.product_review_id).update(updated_at=self.created_at)

    def __str__(self):
        return f"{self.user_name} ({self.rating}/5) — {self.product.productname}"


class UserAccount(models.Model):
    name = models.CharField(max_length=255)
    number = models.CharField(max_length=50, blank=True, null=True, default=None, db_index=True)
    email = models.EmailField(max_length=255, unique=True, db_index=True)
    password = models.CharField(max_length=255, blank=True, default='')
    is_email_verified = models.BooleanField(default=False)
    accountnumber = models.CharField(max_length=100, blank=True, default='')
    ifsccode = models.CharField(max_length=100, blank=True, default='')
    bankname = models.CharField(max_length=100, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'user_accounts'

    def __str__(self):
        return f"{self.name} ({self.email})"


class EmailOTP(models.Model):
    email = models.EmailField(max_length=255, db_index=True)
    otp_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    is_used = models.BooleanField(default=False)

    class Meta:
        db_table = 'email_otps'
        ordering = ['-created_at']

    def __str__(self):
        return f"OTP for {self.email} ({'used' if self.is_used else 'active'})"


class CartItem(models.Model):
    user_id = models.CharField(max_length=100, db_index=True)
    user_email = models.EmailField(max_length=255, blank=True, default='', db_index=True)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    variant_id = models.IntegerField(default=0)
    productname = models.CharField(max_length=255)
    saleprice = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    mrp = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    quantity = models.IntegerField(default=1)
    variant_text = models.CharField(max_length=255, blank=True, default='')
    main_images = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        db_table = 'cart'
        ordering = ['-id']

    def __str__(self):
        owner = self.user_email or self.user_id
        return f"{self.productname} x {self.quantity} ({owner})"


class WishlistItem(models.Model):
    user_id = models.CharField(max_length=100, db_index=True)
    user_email = models.EmailField(max_length=255, blank=True, default='', db_index=True)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    productname = models.CharField(max_length=255)
    saleprice = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    main_image = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        db_table = 'wishlist'
        unique_together = ('user_id', 'product')

    def __str__(self):
        owner = self.user_email or self.user_id
        return f"{self.productname} ({owner})"


class Order(models.Model):
    ORDER_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('confirmed', 'Confirmed'),
        ('processing', 'Processing / Consecration'),
        ('packed', 'Packed'),
        ('shipped', 'Shipped'),
        ('out_for_delivery', 'Out for Delivery'),
        ('delivered', 'Delivered'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
        ('refunded', 'Refunded'),
    ]

    user_id = models.CharField(max_length=100, default='0', db_index=True)
    name = models.CharField(max_length=255)
    number = models.CharField(max_length=50)
    email = models.CharField(max_length=255, blank=True, default='')
    method = models.CharField(max_length=100, default='cash on delivery')
    address = models.TextField()
    total_products = models.CharField(max_length=255, blank=True, default='')
    total_price = models.DecimalField(max_digits=10, decimal_places=2)
    payment_status = models.CharField(
        max_length=50,
        choices=ORDER_STATUS_CHOICES,
        default='pending',
        verbose_name='Order Status',
    )
    placed_on = models.DateTimeField(auto_now_add=True)

    # Structured Shipping Address & Parcel Specs (for Shiprocket)
    shipping_address_line1 = models.CharField(max_length=255, blank=True, default='', verbose_name='Address Line 1')
    shipping_address_line2 = models.CharField(max_length=255, blank=True, default='', verbose_name='Address Line 2')
    shipping_city = models.CharField(max_length=100, blank=True, default='', verbose_name='City')
    shipping_state = models.CharField(max_length=100, blank=True, default='', verbose_name='State')
    shipping_pincode = models.CharField(max_length=20, blank=True, default='', db_index=True, verbose_name='Pincode')
    shipping_country = models.CharField(max_length=100, blank=True, default='India', verbose_name='Country')
    shipping_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0.00, verbose_name='Shipping Charge (Rs.)')

    package_weight = models.DecimalField(max_digits=6, decimal_places=3, default=0.300, verbose_name='Parcel Weight (kg)')
    package_length = models.DecimalField(max_digits=6, decimal_places=2, default=15.00, verbose_name='Length (cm)')
    package_breadth = models.DecimalField(max_digits=6, decimal_places=2, default=12.00, verbose_name='Breadth (cm)')
    package_height = models.DecimalField(max_digits=6, decimal_places=2, default=6.00, verbose_name='Height (cm)')

    # Shiprocket Shipment & Tracking Metadata
    shiprocket_order_id = models.CharField(max_length=100, blank=True, default='', db_index=True, verbose_name='Shiprocket Order ID')
    shiprocket_channel_order_id = models.CharField(max_length=100, blank=True, default='', db_index=True, verbose_name='Channel Order ID')
    shiprocket_shipment_id = models.CharField(max_length=100, blank=True, default='', db_index=True, verbose_name='Shipment ID')
    shiprocket_awb_code = models.CharField(max_length=100, blank=True, default='', db_index=True, verbose_name='AWB Tracking Code')
    shiprocket_courier_id = models.CharField(max_length=50, blank=True, default='', verbose_name='Courier Company ID')
    shiprocket_courier_name = models.CharField(max_length=150, blank=True, default='', verbose_name='Courier Partner')
    shiprocket_status = models.CharField(max_length=100, blank=True, default='', verbose_name='Shiprocket Status')
    shiprocket_tracking_url = models.URLField(max_length=500, blank=True, default='', verbose_name='Live Tracking URL')
    shiprocket_label_url = models.URLField(max_length=500, blank=True, default='', verbose_name='Shipping Label PDF')
    shiprocket_invoice_url = models.URLField(max_length=500, blank=True, default='', verbose_name='Invoice PDF')
    shiprocket_pickup_scheduled_date = models.CharField(max_length=100, blank=True, default='', verbose_name='Pickup Scheduled Date')
    shiprocket_etd = models.CharField(max_length=100, blank=True, default='', verbose_name='Estimated Delivery (ETD)')
    shiprocket_tracking_data = models.JSONField(default=list, blank=True, verbose_name='Tracking Scans')
    shiprocket_last_error = models.TextField(blank=True, default='', verbose_name='Last Shiprocket Error')
    shiprocket_synced_at = models.DateTimeField(null=True, blank=True, verbose_name='Last Synced At')

    class Meta:
        db_table = 'orders'
        ordering = ['-id']

    def get_order_status_label(self):
        raw = (self.payment_status or 'pending').strip()
        choice_map = dict(self.ORDER_STATUS_CHOICES)
        if raw.lower() in choice_map:
            return choice_map[raw.lower()]
        return raw.replace('_', ' ').title()

    def get_shipping_summary(self):
        return {
            'provider': 'Shiprocket',
            'synced': bool(self.shiprocket_order_id),
            'shiprocket_order_id': self.shiprocket_order_id or '',
            'channel_order_id': self.shiprocket_channel_order_id or '',
            'shipment_id': self.shiprocket_shipment_id or '',
            'awb_code': self.shiprocket_awb_code or '',
            'courier_name': self.shiprocket_courier_name or '',
            'shiprocket_status': self.shiprocket_status or '',
            'tracking_url': self.shiprocket_tracking_url or (
                f"https://shiprocket.co/tracking/{self.shiprocket_awb_code}"
                if self.shiprocket_awb_code
                else ''
            ),
            'label_url': self.shiprocket_label_url or '',
            'invoice_url': self.shiprocket_invoice_url or '',
            'pickup_scheduled_date': self.shiprocket_pickup_scheduled_date or '',
            'etd': self.shiprocket_etd or '',
            'tracking_events': self.shiprocket_tracking_data if isinstance(self.shiprocket_tracking_data, list) else [],
            'pincode': self.shipping_pincode or '',
            'city': self.shipping_city or '',
            'state': self.shipping_state or '',
            'synced_at': self.shiprocket_synced_at.strftime('%Y-%m-%d %H:%M:%S') if self.shiprocket_synced_at else '',
        }

    def __str__(self):
        return f"Order #{self.id} - {self.name} (Rs. {self.total_price})"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    product_id = models.IntegerField(default=0)
    product_name = models.CharField(max_length=255)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.IntegerField(default=1)
    variant_text = models.CharField(max_length=255, blank=True, default='')
    product_image = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        db_table = 'order_items'

    def __str__(self):
        return f"{self.product_name} x {self.quantity}"


class Address(models.Model):
    user_id = models.CharField(max_length=100, db_index=True)
    user_email = models.EmailField(max_length=255, blank=True, default='', db_index=True)
    address_type = models.CharField(max_length=50, default='Home')
    flat_house_no = models.CharField(max_length=255, blank=True, default='')
    street_society = models.CharField(max_length=255, blank=True, default='')
    locality = models.CharField(max_length=255, blank=True, default='')
    city = models.CharField(max_length=100, blank=True, default='')
    state = models.CharField(max_length=100, blank=True, default='')
    pincode = models.CharField(max_length=20, blank=True, default='')
    landmark = models.CharField(max_length=255, blank=True, default='')
    is_default = models.BooleanField(default=False)

    class Meta:
        db_table = 'addresses'

    def __str__(self):
        owner = self.user_email or self.user_id
        return f"{self.address_type} - {self.city} ({owner})"


class StoneAuthenticity(models.Model):
    product_name = models.CharField(max_length=255, db_index=True)
    batch_number = models.CharField(max_length=100, db_index=True)
    certificate_number = models.CharField(max_length=100, blank=True, default='')
    lab_name = models.CharField(max_length=255, default='Government Recognized Gemological Laboratory (GLI/IGI)')
    gem_origin = models.CharField(max_length=100, default='Nepal / Vedic Mines')
    authenticity_grade = models.CharField(max_length=100, default='AAA+ Untreated Natural')
    certificate_image = models.CharField(max_length=255, blank=True, default='')
    verified_date = models.DateField(auto_now_add=True)

    class Meta:
        db_table = 'stone_authenticity'

    def __str__(self):
        return f"{self.product_name} ({self.batch_number}) - {self.certificate_number}"


class ContactMessage(models.Model):
    name = models.CharField(max_length=255)
    email = models.CharField(max_length=255)
    phone = models.CharField(max_length=50, blank=True, default='')
    subject = models.CharField(max_length=255, blank=True, default='')
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'contact_messages'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} - {self.subject or 'Message'}"


class Blog(models.Model):
    STATUS_CHOICES = [
        ('active', 'Active (Published)'),
        ('inactive', 'Draft / Hidden'),
    ]

    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=280, unique=True, blank=True)
    category = models.CharField(max_length=100, default='Rudraksha')
    author = models.CharField(max_length=120, default='Omindri Editorial')
    read_time = models.CharField(max_length=40, default='3 min read')
    cover_image = models.FileField(
        upload_to='blog/',
        blank=True,
        null=True,
        verbose_name='Cover Image',
        help_text='Upload blog cover image.',
    )
    image = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text='Optional fallback image path (e.g. /assets/image/banners/rudraksha.webp).',
    )
    excerpt = models.TextField(
        blank=True,
        default='',
        help_text='Short 1-2 line summary shown in the blog grid.',
    )
    content = models.TextField(
        help_text='Keep paragraphs concise. Use "## Heading" on its own line for section titles and "- item" for bullets.',
    )
    is_featured = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'blogs'
        ordering = ['-created_at', '-id']

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title) or 'omindri-blog'
            candidate = base
            counter = 1
            while Blog.objects.filter(slug=candidate).exclude(pk=self.pk).exists():
                counter += 1
                candidate = f"{base}-{counter}"
            self.slug = candidate
        super().save(*args, **kwargs)
