import hashlib
import re
import shutil
import tempfile
from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import (
    Address,
    Banner,
    Blog,
    CartItem,
    Category,
    EmailOTP,
    Order,
    Product,
    ProductColor,
    ProductRating,
    ProductVariant,
    StoneAuthenticity,
    SubCategory,
    UserAccount,
    WishlistItem,
)


class ProductAdminImageUploadTests(TestCase):
    def setUp(self):
        self.temp_media = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.temp_media)
        self.override.enable()

        self.admin_user = User.objects.create_superuser(
            username='testadmin',
            email='admin@omindri.com',
            password='testpassword123',
        )
        self.client.force_login(self.admin_user)

        self.product = Product.objects.create(
            productname='Test Rudraksha Mala',
            category='Mala',
            productshortdescription='Authentic sacred mala handcrafted with natural beads.',
            productlongdescription=(
                '<p>Handcrafted <strong>Nepali Rudraksha</strong> mala.</p>'
                '<h2>Key Highlights</h2>'
                '<ul><li>Lab certified</li><li>Vedic consecrated</li></ul>'
            ),
            status='active',
        )
        self.color = ProductColor.objects.create(
            product=self.product,
            color_name='Default',
            main_image='legacy_main.webp',
            gallery1='legacy_g1.webp',
            gallery4='legacy_g4.webp',
        )
        ProductVariant.objects.create(
            product=self.product,
            weight_unit='108 Beads',
            mrp='1500.00',
            saleprice='999.00',
            quantity=10,
        )

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.temp_media, ignore_errors=True)

    def _dummy_image(self, name='test.png'):
        # Valid 1x1 transparent PNG bytes
        png_bytes = (
            b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
            b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
            b'\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
        )
        return SimpleUploadedFile(name, png_bytes, content_type='image/png')

    def test_product_change_page_renders_image_upload_widgets(self):
        url = reverse('admin:core_product_change', args=[self.product.pk])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('enctype="multipart/form-data"', html)
        self.assertIn('name="colors-0-main_image"', html)
        self.assertIn('name="colors-0-gallery4"', html)
        self.assertIn('name="colors-0-gallery6"', html)
        self.assertIn('legacy_main.webp', html)
        self.assertIn('colors-0-main_image-clear', html)
        self.assertIn('Add / Replace Images', html)

    def test_product_add_page_renders_empty_image_upload_inline(self):
        url = reverse('admin:core_product_add')
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('enctype="multipart/form-data"', html)
        self.assertIn('name="colors-0-main_image"', html)
        self.assertIn('name="colors-0-gallery1"', html)

    def test_replace_and_clear_product_images_via_admin(self):
        url = reverse('admin:core_product_change', args=[self.product.pk])
        post_data = {
            'productname': self.product.productname,
            'product_type': '',
            'status': 'active',
            'variant_label_1': 'Bead Size / Variant',
            'variant_label_2': 'Color / Metal',
            'colors-TOTAL_FORMS': '1',
            'colors-INITIAL_FORMS': '1',
            'colors-MIN_NUM_FORMS': '0',
            'colors-MAX_NUM_FORMS': '1000',
            'colors-0-id': str(self.color.pk),
            'colors-0-product': str(self.product.pk),
            'colors-0-color_name': 'Default',
            'colors-0-main_image': self._dummy_image('replaced_main.png'),
            'colors-0-gallery1-clear': 'on',
            'colors-0-gallery2': self._dummy_image('added_gallery2.png'),
            'variants-TOTAL_FORMS': '1',
            'variants-INITIAL_FORMS': '1',
            'variants-MIN_NUM_FORMS': '0',
            'variants-MAX_NUM_FORMS': '1000',
            'variants-0-id': str(self.product.variants.first().pk),
            'variants-0-product': str(self.product.pk),
            'variants-0-weight_unit': '108 Beads',
            'variants-0-saleprice': '999.00',
            'variants-0-mrp': '1500.00',
            'variants-0-quantity': '10',
        }
        resp = self.client.post(url, post_data)
        self.assertEqual(resp.status_code, 302)

        self.color.refresh_from_db()
        self.assertTrue(self.color.main_image.name.startswith('products/replaced_main'))
        self.assertEqual(self.color.gallery1.name, '')
        self.assertTrue(self.color.gallery2.name.startswith('products/added_gallery2'))
        self.assertEqual(self.color.gallery4.name, 'legacy_g4.webp')

    def test_api_endpoints_serialize_filefield_product_images(self):
        # Detail API
        detail_resp = self.client.get(f'/api/store_products.php?id={self.product.pk}')
        self.assertEqual(detail_resp.status_code, 200)
        detail_json = detail_resp.json()
        self.assertTrue(detail_json['success'])
        self.assertEqual(detail_json['product']['main_image'], 'legacy_main.webp')
        self.assertEqual(
            detail_json['product']['gallery'],
            ['legacy_main.webp', 'legacy_g1.webp', 'legacy_g4.webp'],
        )

        # List API
        list_resp = self.client.get('/api/store_products.php')
        self.assertEqual(list_resp.status_code, 200)
        list_json = list_resp.json()
        self.assertTrue(list_json['success'])
        self.assertEqual(list_json['products'][0]['main_image'], 'legacy_main.webp')

        # Cart & Wishlist APIs (logged-in user persists by email; guest stays session-only)
        user = UserAccount.objects.create(
            name='Test Seeker',
            email='seeker@omindri.com',
            is_email_verified=True,
        )
        session = self.client.session
        session['user_id'] = user.id
        session['user_email'] = user.email
        session.save()

        cart_resp = self.client.post(
            '/api/store_cart.php',
            {'action': 'add', 'pid': self.product.pk, 'quantity': 1},
            content_type='application/json',
        )
        self.assertEqual(cart_resp.status_code, 200)
        self.assertTrue(cart_resp.json()['saved_to_account'])
        self.assertEqual(cart_resp.json()['cart']['items'][0]['main_images'], 'legacy_main.webp')

        wish_resp = self.client.post(
            '/api/store_wishlist.php',
            {'action': 'add', 'pid': self.product.pk},
            content_type='application/json',
        )
        self.assertEqual(wish_resp.status_code, 200)
        self.assertTrue(wish_resp.json()['saved_to_account'])
        self.assertEqual(wish_resp.json()['wishlist'][0]['main_image'], 'legacy_main.webp')

    def test_rich_text_editor_renders_and_preserves_html_descriptions(self):
        url = reverse('admin:core_product_change', args=[self.product.pk])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('omindri-tinymce-field', html)
        self.assertIn('data-omindri-tinymce="1"', html)
        self.assertIn('tinymce@7/tinymce.min.js', html)
        self.assertIn('name="productshortdescription"', html)
        self.assertIn('name="productlongdescription"', html)
        self.assertIn('&lt;h2&gt;Key Highlights&lt;/h2&gt;', html)

        # Save product keeping original descriptions untouched -> exact byte-for-byte preservation
        original_short = self.product.productshortdescription
        original_long = self.product.productlongdescription
        post_data = {
            'productname': self.product.productname,
            'product_type': '',
            'status': 'active',
            'productshortdescription': original_short,
            'productlongdescription': original_long,
            'variant_label_1': 'Bead Size / Variant',
            'variant_label_2': 'Color / Metal',
            'colors-TOTAL_FORMS': '1',
            'colors-INITIAL_FORMS': '1',
            'colors-MIN_NUM_FORMS': '0',
            'colors-MAX_NUM_FORMS': '1000',
            'colors-0-id': str(self.color.pk),
            'colors-0-product': str(self.product.pk),
            'colors-0-color_name': 'Default',
            'variants-TOTAL_FORMS': '1',
            'variants-INITIAL_FORMS': '1',
            'variants-MIN_NUM_FORMS': '0',
            'variants-MAX_NUM_FORMS': '1000',
            'variants-0-id': str(self.product.variants.first().pk),
            'variants-0-product': str(self.product.pk),
            'variants-0-weight_unit': '108 Beads',
            'variants-0-saleprice': '999.00',
            'variants-0-mrp': '1500.00',
            'variants-0-quantity': '10',
        }
        save_resp = self.client.post(url, post_data)
        self.assertEqual(save_resp.status_code, 302)

        self.product.refresh_from_db()
        self.assertEqual(self.product.productshortdescription, original_short)
        self.assertEqual(self.product.productlongdescription, original_long)

    def test_single_category_and_dependent_subcategory_selector(self):
        cat_a = Category.objects.create(categoriename='Rudraksha')
        cat_b = Category.objects.create(categoriename='Mala')
        sub_a = SubCategory.objects.create(category=cat_a, subcategory='Nepali Rudraksha')
        sub_b = SubCategory.objects.create(category=cat_b, subcategory='Jaap Mala')

        # Add page: no category selected -> subcategory dropdown disabled and hides subcategory options
        add_resp = self.client.get(reverse('admin:core_product_add'))
        self.assertEqual(add_resp.status_code, 200)
        add_html = add_resp.content.decode('utf-8')
        self.assertIn('id="omindri-category-select"', add_html)
        self.assertIn('id="omindri-subcategory-select"', add_html)
        sub_select_add = add_html.split('id="omindri-subcategory-select"', 1)[1].split('</select>', 1)[0]
        self.assertIn('disabled="disabled"', sub_select_add)
        self.assertIn('-- Select a category first --', sub_select_add)
        self.assertNotIn('Nepali Rudraksha', sub_select_add)
        self.assertNotIn('Jaap Mala', sub_select_add)

        # Save product with single category + matching subcategory (mismatched extra values ignored)
        url = reverse('admin:core_product_change', args=[self.product.pk])
        post_data = {
            'productname': self.product.productname,
            'product_type': '',
            'status': 'active',
            'matrix_categories': [str(cat_a.id), str(cat_b.id)],
            'matrix_subcategories': [str(sub_b.id), str(sub_a.id)],
            'productshortdescription': self.product.productshortdescription,
            'productlongdescription': self.product.productlongdescription,
            'variant_label_1': 'Bead Size / Variant',
            'variant_label_2': 'Color / Metal',
            'colors-TOTAL_FORMS': '1',
            'colors-INITIAL_FORMS': '1',
            'colors-MIN_NUM_FORMS': '0',
            'colors-MAX_NUM_FORMS': '1000',
            'colors-0-id': str(self.color.pk),
            'colors-0-product': str(self.product.pk),
            'colors-0-color_name': 'Default',
            'variants-TOTAL_FORMS': '1',
            'variants-INITIAL_FORMS': '1',
            'variants-MIN_NUM_FORMS': '0',
            'variants-MAX_NUM_FORMS': '1000',
            'variants-0-id': str(self.product.variants.first().pk),
            'variants-0-product': str(self.product.pk),
            'variants-0-weight_unit': '108 Beads',
            'variants-0-saleprice': '999.00',
            'variants-0-mrp': '1500.00',
            'variants-0-quantity': '10',
        }
        save_resp = self.client.post(url, post_data)
        self.assertEqual(save_resp.status_code, 302)

        self.product.refresh_from_db()
        self.assertEqual(list(self.product.categories.values_list('id', flat=True)), [cat_a.id])
        self.assertEqual(list(self.product.subcategories.values_list('id', flat=True)), [sub_a.id])
        self.assertEqual(self.product.category, 'Rudraksha')
        self.assertEqual(self.product.subcategory, 'Nepali Rudraksha')

        # Change page now shows only cat_a's subcategories, not cat_b's
        change_html = self.client.get(url).content.decode('utf-8')
        sub_select_change = change_html.split('id="omindri-subcategory-select"', 1)[1].split('</select>', 1)[0]
        self.assertIn(f'<option value="{sub_a.id}" selected="selected">Nepali Rudraksha</option>', sub_select_change)
        self.assertNotIn('Jaap Mala', sub_select_change)


class EmailOTPLoginTests(TestCase):
    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST_USER='',
        EMAIL_HOST_PASSWORD='',
    )
    def test_send_otp_fails_clearly_when_smtp_credentials_missing(self):
        resp = self.client.post(
            '/api/store_auth.php',
            {'action': 'send_otp', 'email': 'seeker@example.com'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 503)
        self.assertFalse(resp.json()['success'])
        self.assertIn('.env', resp.json()['error'])

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        DEFAULT_FROM_EMAIL='Omindri <test@gmail.com>',
    )
    def test_email_otp_full_login_flow_and_cooldown_and_invalid_code(self):
        email = 'devotee@example.com'

        # 1. Send OTP
        send_resp = self.client.post(
            '/api/store_auth.php',
            {'action': 'send_otp', 'email': email},
            content_type='application/json',
        )
        self.assertEqual(send_resp.status_code, 200)
        send_data = send_resp.json()
        self.assertTrue(send_data['success'])
        self.assertFalse(send_data['is_existing_user'])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [email])

        # Extract 6-digit OTP from sent email
        match = re.search(r'\b(\d{6})\b', mail.outbox[0].body)
        self.assertIsNotNone(match)
        otp_code = match.group(1)

        # 2. Immediate resend blocked by 30s cooldown
        resend_resp = self.client.post(
            '/api/store_auth.php',
            {'action': 'send_otp', 'email': email},
            content_type='application/json',
        )
        self.assertEqual(resend_resp.status_code, 429)

        # 3. Wrong OTP rejected
        wrong_code = '000000' if otp_code != '000000' else '999999'
        bad_resp = self.client.post(
            '/api/store_auth.php',
            {'action': 'verify_otp', 'email': email, 'otp': wrong_code, 'name': 'Aarav'},
            content_type='application/json',
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertEqual(EmailOTP.objects.get(email=email).attempts, 1)

        # 4. Correct OTP logs in & creates verified UserAccount
        ok_resp = self.client.post(
            '/api/store_auth.php',
            {'action': 'verify_otp', 'email': email, 'otp': otp_code, 'name': 'Aarav Sharma'},
            content_type='application/json',
        )
        self.assertEqual(ok_resp.status_code, 200)
        ok_data = ok_resp.json()
        self.assertTrue(ok_data['success'])
        self.assertTrue(ok_data['authenticated'])
        self.assertEqual(ok_data['user']['email'], email)
        self.assertEqual(ok_data['user']['name'], 'Aarav Sharma')
        self.assertTrue(ok_data['user']['is_email_verified'])
        self.assertTrue(UserAccount.objects.filter(email=email, is_email_verified=True).exists())

        # 5. Session check returns authenticated user
        check_resp = self.client.get('/api/store_auth.php?action=check')
        self.assertEqual(check_resp.status_code, 200)
        self.assertTrue(check_resp.json()['authenticated'])
        self.assertEqual(check_resp.json()['user']['email'], email)

        # 6. Reusing same OTP fails
        reuse_resp = self.client.post(
            '/api/store_auth.php',
            {'action': 'verify_otp', 'email': email, 'otp': otp_code},
            content_type='application/json',
        )
        self.assertEqual(reuse_resp.status_code, 400)

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_guest_cart_wishlist_not_saved_in_db_and_logged_in_syncs_across_devices(self):
        prod = Product.objects.create(productname='Synced Pyrite Bracelet', status='active')
        ProductVariant.objects.create(product=prod, weight_unit='8mm', mrp='1200.00', saleprice='799.00', quantity=5)

        # 1. Guest (not logged in) can add to cart & wishlist, but ZERO rows saved in DB
        guest_cart_resp = self.client.post(
            '/api/store_cart.php',
            {'action': 'add', 'pid': prod.pk, 'quantity': 2},
            content_type='application/json',
        )
        self.assertEqual(guest_cart_resp.status_code, 200)
        self.assertFalse(guest_cart_resp.json()['saved_to_account'])
        self.assertEqual(guest_cart_resp.json()['cart']['total_items'], 2)
        self.assertEqual(CartItem.objects.count(), 0)

        guest_wish_resp = self.client.post(
            '/api/store_wishlist.php',
            {'action': 'add', 'pid': prod.pk},
            content_type='application/json',
        )
        self.assertEqual(guest_wish_resp.status_code, 200)
        self.assertFalse(guest_wish_resp.json()['saved_to_account'])
        self.assertEqual(guest_wish_resp.json()['count'], 1)
        self.assertEqual(WishlistItem.objects.count(), 0)

        # 2. Logged-in user on Device A adds to cart & wishlist -> saved in DB by email
        user = UserAccount.objects.create(name='Ananya', email='ananya@example.com', is_email_verified=True)
        device_a = self.client_class()
        sess_a = device_a.session
        sess_a['user_id'] = user.id
        sess_a['user_email'] = user.email
        sess_a.save()

        device_a.post('/api/store_cart.php', {'action': 'add', 'pid': prod.pk, 'quantity': 3}, content_type='application/json')
        device_a.post('/api/store_wishlist.php', {'action': 'add', 'pid': prod.pk}, content_type='application/json')

        self.assertEqual(CartItem.objects.filter(user_email='ananya@example.com').count(), 1)
        self.assertEqual(WishlistItem.objects.filter(user_email='ananya@example.com').count(), 1)

        # 3. Same email logs in on Device B (brand-new session) -> gets exact saved cart & wishlist
        device_b = self.client_class()
        sess_b = device_b.session
        sess_b['user_id'] = user.id
        sess_b['user_email'] = user.email
        sess_b.save()

        b_cart = device_b.get('/api/store_cart.php').json()
        b_wish = device_b.get('/api/store_wishlist.php').json()
        self.assertEqual(b_cart['cart']['total_items'], 3)
        self.assertEqual(b_cart['cart']['items'][0]['productname'], 'Synced Pyrite Bracelet')
        self.assertEqual(b_wish['count'], 1)
        self.assertEqual(b_wish['wishlist'][0]['productname'], 'Synced Pyrite Bracelet')


class SyncLocalDataSnapshotTests(TestCase):
    def test_import_snapshot_populates_all_catalog_data_and_resets_sequences(self):
        call_command('sync_local_data', '--import', '--replace')

        self.assertEqual(Category.objects.count(), 9)
        self.assertEqual(SubCategory.objects.count(), 30)
        self.assertEqual(Banner.objects.count(), 4)
        self.assertEqual(Product.objects.count(), 135)
        self.assertEqual(ProductColor.objects.count(), 154)
        self.assertEqual(ProductVariant.objects.count(), 241)
        self.assertEqual(ProductRating.objects.count(), 407)
        self.assertEqual(StoneAuthenticity.objects.count(), 5)
        self.assertEqual(Blog.objects.count(), 3)

        # Verify rich HTML description & M2M relationships survived intact
        p128 = Product.objects.get(pk=128)
        self.assertIn('<h2>The Natural Beauty of Genuine Tiger Eye</h2>', p128.productlongdescription)
        self.assertTrue(p128.categories.exists())
        self.assertTrue(p128.colors.exists())

        # Verify creating a brand-new product afterwards gets a fresh PK > max existing PK
        new_prod = Product.objects.create(productname='Fresh Server Product', status='active')
        self.assertGreater(new_prod.pk, 128)


class PlaceOrderClearsCartTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(productname='5 Mukhi Rudraksha', status='active')
        ProductVariant.objects.create(
            product=self.product,
            weight_unit='Standard',
            mrp='1500.00',
            saleprice='1100.00',
            quantity=10,
        )
        self.user = UserAccount.objects.create(
            name='Rohan Verma',
            email='rohan@example.com',
            is_email_verified=True,
        )

    def _login_client(self, client):
        sess = client.session
        sess['user_id'] = self.user.id
        sess['user_email'] = self.user.email
        sess.save()

    def test_logged_in_cod_and_online_orders_clear_cart(self):
        # 1. Cash on Delivery clears cart immediately upon order placement
        client = self.client_class()
        self._login_client(client)

        add_resp = client.post(
            '/api/store_cart.php',
            {'action': 'add', 'pid': self.product.pk, 'quantity': 2},
            content_type='application/json',
        )
        self.assertEqual(add_resp.status_code, 200)
        self.assertEqual(CartItem.objects.filter(user_email=self.user.email).count(), 1)

        order_resp = client.post(
            '/api/store_orders.php',
            {
                'action': 'place_order',
                'name': 'Rohan Verma',
                'number': '9876543210',
                'email': self.user.email,
                'method': 'cash on delivery',
                'address': '12 Temple Road, Budaun, UP - 243601',
            },
            content_type='application/json',
        )
        self.assertEqual(order_resp.status_code, 201)
        self.assertTrue(order_resp.json()['success'])
        self.assertTrue(order_resp.json()['cart_cleared'])
        self.assertEqual(CartItem.objects.filter(user_email=self.user.email).count(), 0)

        cart_after = client.get('/api/store_cart.php').json()
        self.assertEqual(cart_after['cart']['total_items'], 0)
        self.assertEqual(cart_after['cart']['items'], [])

    def test_guest_cod_and_online_orders_clear_session_cart(self):
        client = self.client_class()
        add_resp = client.post(
            '/api/store_cart.php',
            {'action': 'add', 'pid': self.product.pk, 'quantity': 1},
            content_type='application/json',
        )
        self.assertEqual(add_resp.status_code, 200)
        self.assertEqual(add_resp.json()['cart']['total_items'], 1)

        order_resp = client.post(
            '/api/store_orders.php',
            {
                'action': 'place_order',
                'name': 'Guest Buyer',
                'number': '9876543210',
                'email': 'guest@example.com',
                'method': 'cash on delivery',
                'address': '45 Market St, Delhi - 110001',
            },
            content_type='application/json',
        )
        self.assertEqual(order_resp.status_code, 201)
        self.assertTrue(order_resp.json()['success'])

        cart_after = client.get('/api/store_cart.php').json()
        self.assertEqual(cart_after['cart']['total_items'], 0)
        self.assertEqual(cart_after['cart']['items'], [])


class PayUPaymentIntegrationTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(productname='Siddh Pyrite Frame', status='active')
        ProductVariant.objects.create(
            product=self.product,
            weight_unit='Standard',
            mrp='1800.00',
            saleprice='1200.00',
            quantity=10,
        )
        self.user = UserAccount.objects.create(
            name='Kavita Rao',
            email='kavita@example.com',
            is_email_verified=True,
        )

    def _login_client(self, client):
        sess = client.session
        sess['user_id'] = self.user.id
        sess['user_email'] = self.user.email
        sess.save()

    @override_settings(PAYU_MERCHANT_KEY='', PAYU_MERCHANT_SALT='')
    def test_payu_returns_503_when_credentials_not_configured(self):
        client = self.client_class()
        self._login_client(client)
        client.post('/api/store_cart.php', {'action': 'add', 'pid': self.product.pk, 'quantity': 1}, content_type='application/json')

        resp = client.post(
            '/api/store_orders.php',
            {
                'action': 'place_order',
                'name': 'Kavita Rao',
                'number': '9876543210',
                'email': self.user.email,
                'method': 'online payment',
                'address': '10 Temple St, Pune - 411001',
            },
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 503)
        self.assertIn('PAYU_MERCHANT_KEY', resp.json()['error'])
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(CartItem.objects.filter(user_email=self.user.email).count(), 1)

    @override_settings(
        PAYU_MERCHANT_KEY='testkey123',
        PAYU_MERCHANT_SALT='testsalt456',
        PAYU_BASE_URL='https://test.payu.in/_payment',
    )
    def test_payu_hosted_checkout_success_confirms_order_and_clears_cart(self):
        client = self.client_class()
        self._login_client(client)
        client.post('/api/store_cart.php', {'action': 'add', 'pid': self.product.pk, 'quantity': 1}, content_type='application/json')

        # 1. Initiate PayU online payment
        init_resp = client.post(
            '/api/store_orders.php',
            {
                'action': 'place_order',
                'name': 'Kavita Rao',
                'number': '9876543210',
                'email': self.user.email,
                'method': 'online payment',
                'address': '10 Temple St, Pune - 411001',
            },
            content_type='application/json',
        )
        self.assertEqual(init_resp.status_code, 201)
        data = init_resp.json()
        self.assertTrue(data['success'])
        self.assertEqual(data['payment_gateway'], 'payu')
        self.assertEqual(data['payu_url'], 'https://test.payu.in/_payment')
        self.assertFalse(data['cart_cleared'])

        params = data['payu_params']
        order = Order.objects.get(pk=data['order_id'])
        self.assertEqual(order.payment_status, 'pending')

        # Verify forward SHA-512 hash matches PayU formula
        expected_fwd = hashlib.sha512(
            f"{params['key']}|{params['txnid']}|{params['amount']}|{params['productinfo']}|"
            f"{params['firstname']}|{params['email']}|{params['udf1']}|{params['udf2']}|"
            f"{params['udf3']}|{params['udf4']}|{params['udf5']}||||||testsalt456".encode('utf-8')
        ).hexdigest().lower()
        self.assertEqual(params['hash'], expected_fwd)

        # Cart is still preserved before payment finishes
        self.assertEqual(CartItem.objects.filter(user_email=self.user.email).count(), 1)

        # 2. Simulate PayU POST callback to surl with valid reverse SHA-512 hash
        reverse_hash = hashlib.sha512(
            f"testsalt456|success||||||{params['udf5']}|{params['udf4']}|{params['udf3']}|"
            f"{params['udf2']}|{params['udf1']}|{params['email']}|{params['firstname']}|"
            f"{params['productinfo']}|{params['amount']}|{params['txnid']}|{params['key']}".encode('utf-8')
        ).hexdigest().lower()

        cb_resp = client.post(
            '/api/payu/success/',
            {
                'status': 'success',
                'key': params['key'],
                'txnid': params['txnid'],
                'mihpayid': '403993715532098765',
                'amount': params['amount'],
                'productinfo': params['productinfo'],
                'firstname': params['firstname'],
                'email': params['email'],
                'udf1': params['udf1'],
                'udf2': params['udf2'],
                'udf3': params['udf3'],
                'udf4': params['udf4'],
                'udf5': params['udf5'],
                'hash': reverse_hash,
            },
        )
        self.assertEqual(cb_resp.status_code, 302)
        self.assertIn(f'/order-complete?order_id={order.id}&payment=success', cb_resp['Location'])

        # 3. Order is now Confirmed & cart is cleared!
        order.refresh_from_db()
        self.assertEqual(order.payment_status, 'confirmed')
        self.assertIn('403993715532098765', order.method)
        self.assertEqual(CartItem.objects.filter(user_email=self.user.email).count(), 0)

    @override_settings(
        PAYU_MERCHANT_KEY='testkey123',
        PAYU_MERCHANT_SALT='testsalt456',
        PAYU_BASE_URL='https://test.payu.in/_payment',
    )
    def test_payu_failure_or_tampered_hash_cancels_order_and_keeps_cart(self):
        client = self.client_class()
        self._login_client(client)
        client.post('/api/store_cart.php', {'action': 'add', 'pid': self.product.pk, 'quantity': 1}, content_type='application/json')

        init_resp = client.post(
            '/api/store_orders.php',
            {
                'action': 'place_order',
                'name': 'Kavita Rao',
                'number': '9876543210',
                'email': self.user.email,
                'method': 'online payment',
                'address': '10 Temple St, Pune - 411001',
            },
            content_type='application/json',
        )
        params = init_resp.json()['payu_params']
        order = Order.objects.get(pk=init_resp.json()['order_id'])

        # Simulate forged hash on surl -> must reject and preserve cart
        bad_resp = client.post(
            '/api/payu/success/',
            {
                'status': 'success',
                'key': params['key'],
                'txnid': params['txnid'],
                'amount': params['amount'],
                'productinfo': params['productinfo'],
                'firstname': params['firstname'],
                'email': params['email'],
                'udf1': params['udf1'],
                'udf2': params['udf2'],
                'hash': 'tampered_invalid_hash',
            },
        )
        self.assertEqual(bad_resp.status_code, 302)
        self.assertIn('/checkout?payment=failed', bad_resp['Location'])

        order.refresh_from_db()
        self.assertEqual(order.payment_status, 'cancelled')
        self.assertEqual(CartItem.objects.filter(user_email=self.user.email).count(), 1)


class OrderStatusAdminAndDashboardTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            username='orderadmin',
            email='admin@omindri.com',
            password='testpassword123',
        )
        self.customer = UserAccount.objects.create(
            name='Meera Joshi',
            email='meera@example.com',
            is_email_verified=True,
        )
        self.order = Order.objects.create(
            user_id=str(self.customer.id),
            name=self.customer.name,
            number='9876543210',
            email=self.customer.email,
            method='cash on delivery',
            address='21 Sacred Lane, Jaipur - 302001',
            total_products='Nepali Rudraksha (1)',
            total_price='1299.00',
            payment_status='pending',
        )

    def test_admin_order_status_dropdown_updates_and_reflects_in_dashboard_api(self):
        # 1. Admin changelist shows Order Status <select> dropdown inline
        self.client.force_login(self.admin_user)
        list_url = reverse('admin:core_order_changelist')
        list_resp = self.client.get(list_url)
        self.assertEqual(list_resp.status_code, 200)
        list_html = list_resp.content.decode('utf-8')
        self.assertIn('<select name="form-0-payment_status"', list_html)
        self.assertIn('<option value="shipped">Shipped</option>', list_html)
        self.assertIn('<option value="delivered">Delivered</option>', list_html)

        # 2. Admin updates order status directly from the changelist dropdown
        changelist_post = self.client.post(
            list_url,
            {
                'form-TOTAL_FORMS': '1',
                'form-INITIAL_FORMS': '1',
                'form-MIN_NUM_FORMS': '0',
                'form-MAX_NUM_FORMS': '1000',
                'form-0-id': str(self.order.pk),
                'form-0-payment_status': 'shipped',
                '_save': 'Save',
            },
        )
        self.assertEqual(changelist_post.status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, 'shipped')

        # 3. Admin detail page also renders the Order Status <select> dropdown and saves
        change_url = reverse('admin:core_order_change', args=[self.order.pk])
        change_resp = self.client.get(change_url)
        self.assertEqual(change_resp.status_code, 200)
        self.assertIn('<select name="payment_status"', change_resp.content.decode('utf-8'))

        detail_post = self.client.post(
            change_url,
            {
                'user_id': self.order.user_id,
                'name': self.order.name,
                'number': self.order.number,
                'email': self.order.email,
                'method': self.order.method,
                'address': self.order.address,
                'total_products': self.order.total_products,
                'total_price': str(self.order.total_price),
                'payment_status': 'out_for_delivery',
                'items-TOTAL_FORMS': '0',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
            },
        )
        self.assertEqual(detail_post.status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payment_status, 'out_for_delivery')

        # 4. Customer Account Dashboard API immediately reflects the updated status on that order
        customer_client = self.client_class()
        sess = customer_client.session
        sess['user_id'] = self.customer.id
        sess['user_email'] = self.customer.email
        sess.save()

        dash_resp = customer_client.get('/api/store_orders.php?action=get_orders')
        self.assertEqual(dash_resp.status_code, 200)
        orders_list = dash_resp.json()['orders']
        self.assertEqual(len(orders_list), 1)
        self.assertEqual(orders_list[0]['id'], self.order.pk)
        self.assertEqual(orders_list[0]['order_status'], 'out_for_delivery')
        self.assertEqual(orders_list[0]['order_status_label'], 'Out for Delivery')
        self.assertEqual(orders_list[0]['payment_status'], 'out_for_delivery')

        # 5. Track Order API also reflects the updated status
        track_resp = customer_client.get(f'/api/store_orders.php?action=track_order&order_id={self.order.pk}')
        self.assertEqual(track_resp.status_code, 200)
        tracked = track_resp.json()['order']
        self.assertEqual(tracked['order_status'], 'out_for_delivery')
        self.assertEqual(tracked['order_status_label'], 'Out for Delivery')
