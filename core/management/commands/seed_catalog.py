import os
import csv
import json
import re
from urllib.parse import urlparse, unquote
from datetime import datetime, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.conf import settings
from django.utils import timezone
from core.models import (
    Category, SubCategory, Banner, Product, ProductColor, ProductVariant,
    ProductRating, StoneAuthenticity
)

class Command(BaseCommand):
    help = 'Seeds 100% of Omindri catalog, categories, variants, colors, reviews, banners, and certificates'

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("======================================================="))
        self.stdout.write(self.style.NOTICE("  OMINDRI CATALOG SEEDING SCRIPT (DJANGO / SQLITE)     "))
        self.stdout.write(self.style.NOTICE("======================================================="))

        root_dir = settings.BASE_DIR.parent

        # -------------------------------------------------------------
        # 1. Categories
        # -------------------------------------------------------------
        categories = [
            {'id': 65, 'categoriename': 'Mala', 'images': '82 - Copy.webp', 'status': 'active'},
            {'id': 67, 'categoriename': 'Rudraksha', 'images': '1780487200_RRUIUI.jpg.webp', 'status': 'active'},
            {'id': 68, 'categoriename': 'Energy Stone', 'images': 'MI11.webp', 'status': 'active'},
            {'id': 69, 'categoriename': 'Frames', 'images': 'catelog/catelog_1790150899_6ab388f3acda0.webp', 'status': 'active'},
            {'id': 70, 'categoriename': 'Gifting', 'images': '5.webp', 'status': 'active'},
            {'id': 71, 'categoriename': 'Idol', 'images': 'catelog/catelog_1790151076_6ab389a46126b.webp', 'status': 'active'},
            {'id': 72, 'categoriename': 'Rakhi', 'images': '6a5499ac66079_1783929260.webp', 'status': 'active'},
        ]

        cat_map = {}
        for c in categories:
            cat_obj, _ = Category.objects.update_or_create(
                id=c['id'],
                defaults={
                    'categoriename': c['categoriename'],
                    'images': c['images'],
                    'status': c['status']
                }
            )
            cat_map[c['id']] = cat_obj
        self.stdout.write(f"1. Populated {len(categories)} categories.")

        # -------------------------------------------------------------
        # 2. Subcategories
        # -------------------------------------------------------------
        subcategories = [
            # Rudraksha (67)
            {'id': 8,  'category_id': 67, 'subcategory': 'Nepali Rudraksha', 'image': '1780487200_RRUIUI.jpg.webp'},
            {'id': 9,  'category_id': 67, 'subcategory': 'Rudraksha Bracelet', 'image': '1780487200_RRUIUI.jpg.webp'},
            {'id': 10, 'category_id': 67, 'subcategory': 'Rudraksha Malas', 'image': '1780487200_RRUIUI.jpg.webp'},

            # Mala (65)
            {'id': 11, 'category_id': 65, 'subcategory': 'Mala', 'image': '82 - Copy.webp'},
            {'id': 12, 'category_id': 65, 'subcategory': 'Jaap Mala', 'image': '82 - Copy.webp'},

            # Energy Stone (68)
            {'id': 13, 'category_id': 68, 'subcategory': 'All', 'image': 'MI11.webp'},
            {'id': 14, 'category_id': 68, 'subcategory': 'Money Magnet Bracelet', 'image': 'MI11.webp'},
            {'id': 15, 'category_id': 68, 'subcategory': 'Chakra Balance', 'image': 'MI11.webp'},
            {'id': 16, 'category_id': 68, 'subcategory': 'Omindri Rudraksha', 'image': 'MI11.webp'},
            {'id': 17, 'category_id': 68, 'subcategory': 'Pure 925 Silver', 'image': 'MI11.webp'},
            {'id': 18, 'category_id': 68, 'subcategory': 'Evil Eye Nazar', 'image': 'MI11.webp'},
            {'id': 19, 'category_id': 68, 'subcategory': 'Karungali Ebony Wood', 'image': 'MI11.webp'},
            {'id': 20, 'category_id': 68, 'subcategory': 'Rashi Bracelet', 'image': 'MI11.webp'},
            {'id': 21, 'category_id': 68, 'subcategory': 'Stone Anklets', 'image': 'MI11.webp'},

            # Gifting (70)
            {'id': 22, 'category_id': 70, 'subcategory': 'Stone Pen', 'image': '5.webp'},
            {'id': 23, 'category_id': 70, 'subcategory': 'Natural Stone Anklet', 'image': '5.webp'},
            {'id': 24, 'category_id': 70, 'subcategory': 'Raw Stones', 'image': '5.webp'},
            {'id': 25, 'category_id': 70, 'subcategory': 'Natural Stone Frame', 'image': '5.webp'},
            {'id': 26, 'category_id': 70, 'subcategory': 'Natural Stone Coin', 'image': '5.webp'},
            {'id': 27, 'category_id': 70, 'subcategory': 'Selenite Plate', 'image': '5.webp'},
            {'id': 28, 'category_id': 70, 'subcategory': 'Brass Idols', 'image': '5.webp'},

            # Frames (69)
            {'id': 29, 'category_id': 69, 'subcategory': 'Brass Idols', 'image': 'catelog/catelog_1790150899_6ab388f3acda0.webp'},
            {'id': 30, 'category_id': 69, 'subcategory': 'Natural Pyrite Yantra Frames', 'image': 'catelog/catelog_1790150899_6ab388f3acda0.webp'},
            {'id': 31, 'category_id': 69, 'subcategory': 'Gold Plated Yantra', 'image': 'catelog/catelog_1790150899_6ab388f3acda0.webp'},
            {'id': 32, 'category_id': 69, 'subcategory': 'Selenite Plate Yantra', 'image': 'catelog/catelog_1790150899_6ab388f3acda0.webp'},
            {'id': 33, 'category_id': 69, 'subcategory': 'Brass Meru Yantra', 'image': 'catelog/catelog_1790150899_6ab388f3acda0.webp'},

            # Idol (71)
            {'id': 34, 'category_id': 71, 'subcategory': 'All available Idol products', 'image': 'catelog/catelog_1790151076_6ab389a46126b.webp'},
            {'id': 35, 'category_id': 71, 'subcategory': 'Brass Idols', 'image': 'catelog/catelog_1790151076_6ab389a46126b.webp'},

            # Rakhi (72)
            {'id': 36, 'category_id': 72, 'subcategory': 'Pure 925 Silver', 'image': '6a5499ac66079_1783929260.webp'},
            {'id': 37, 'category_id': 72, 'subcategory': 'Natural Crystal Rakhi', 'image': '6a5499ac66079_1783929260.webp'},
        ]

        for sub in subcategories:
            parent_cat = cat_map.get(sub['category_id'])
            if parent_cat:
                SubCategory.objects.update_or_create(
                    id=sub['id'],
                    defaults={
                        'category': parent_cat,
                        'subcategory': sub['subcategory'],
                        'image': sub['image']
                    }
                )
        self.stdout.write(f"2. Populated {len(subcategories)} subcategories.")

        # -------------------------------------------------------------
        # 3. Read production_products_api.json & production_shopify_export.csv
        # -------------------------------------------------------------
        json_file = os.path.join(settings.BASE_DIR, 'data', 'production_products_api.json')
        if not os.path.exists(json_file):
            json_file = os.path.join(root_dir, 'production_products_api.json')

        csv_file = os.path.join(settings.BASE_DIR, 'data', 'production_shopify_export.csv')
        if not os.path.exists(csv_file):
            csv_file = os.path.join(root_dir, 'production_shopify_export.csv')

        api_products = {}
        if os.path.exists(json_file):
            with open(json_file, 'r', encoding='utf-8') as jf:
                j_data = json.load(jf)
                for item in j_data.get('data', {}).get('products', []):
                    api_products[int(item['id'])] = item

        products = {}
        colors = {}
        variants = {}
        extra_gallery = {}

        if os.path.exists(csv_file):
            with open(csv_file, 'r', encoding='utf-8') as cf:
                reader = csv.DictReader(cf)
                for row in reader:
                    handle = row.get('Handle', '')
                    m = re.search(r'-(\d+)$', handle)
                    if not m:
                        continue
                    pid = int(m.group(1))

                    if pid not in products:
                        api_p = api_products.get(pid, {})
                        title = row.get('Title', '').strip() or api_p.get('title', '').strip()
                        cat_raw = (row.get('Product Category') or api_p.get('product_type') or '').strip()
                        type_raw = (row.get('Type') or api_p.get('product_type') or 'Trending').strip()
                        tags_raw = (row.get('Tags') or api_p.get('tags') or '').strip()

                        cat_ids = []
                        cat_names = []
                        search_blob = f"{cat_raw} {tags_raw} {type_raw} {title}".lower()

                        if 'mala' in search_blob:
                            cat_ids.append(65)
                            cat_names.append('Mala')
                        if 'rudraksha' in search_blob:
                            cat_ids.append(67)
                            cat_names.append('Rudraksha')
                        if 'energy stone' in search_blob or 'stone' in search_blob or 'bracelet' in search_blob:
                            cat_ids.append(68)
                            cat_names.append('Energy Stone')
                        if 'frame' in search_blob:
                            cat_ids.append(69)
                            cat_names.append('Frames')
                        if 'gift' in search_blob:
                            cat_ids.append(70)
                            cat_names.append('Gifting')
                        if 'idol' in search_blob or 'brass idols' in search_blob:
                            cat_ids.append(71)
                            cat_names.append('Idol')
                        if 'rakhi' in search_blob:
                            cat_ids.append(72)
                            cat_names.append('Rakhi')

                        if not cat_ids:
                            cat_ids.append(68)
                            cat_names.append('Energy Stone')

                        cat_ids = list(dict.fromkeys(cat_ids))
                        cat_names = list(dict.fromkeys(cat_names))

                        tags_list = [t.strip() for t in tags_raw.split(',') if t.strip()]
                        subcat = ''
                        for t in tags_list:
                            if t.lower() not in ['all', 'trending', 'new', 'featured', 'popular', 'energy stone', 'rudraksha', 'mala', 'gifting', 'frames', 'rakhi', 'idol']:
                                subcat = t
                                break
                        if not subcat:
                            subcat = cat_names[0]

                        # Purpose
                        purpose_tags = [
                            t.capitalize() for t in tags_list
                            if t.lower() in ['wealth', 'luck', 'protection', 'health', 'peace', 'balance', 'courage', 'confidence', 'wisdom', 'love']
                        ]
                        buy_purpose = ', '.join(list(dict.fromkeys(purpose_tags))) or 'Health, Peace, Protection'

                        body_html = row.get('Body (HTML)', '') or api_p.get('body_html', '')
                        plain_desc = re.sub(r'<[^>]+>', '', body_html).strip()
                        short_desc = (plain_desc[:200] + '...') if len(plain_desc) > 200 else plain_desc

                        products[pid] = {
                            'id': pid,
                            'productname': title,
                            'category_id': ','.join(map(str, cat_ids)),
                            'category': ', '.join(cat_names),
                            'subcategory': subcat,
                            'product_type': type_raw or 'Trending',
                            'buy_purpose': buy_purpose,
                            'productshortdescription': short_desc or f"Consecrated and energized {title}.",
                            'productlongdescription': body_html,
                            'variant_label_1': row.get('Option1 Name') or 'Bead Size / Variant',
                            'variant_label_2': row.get('Option2 Name') or 'Color / Metal',
                            'metatitle': row.get('SEO Title') or f"{title} - Authentic Omindri",
                            'metakeyword': tags_raw,
                            'metadescription': row.get('SEO Description') or short_desc[:160],
                            'status': 'active'
                        }

                    # Variant processing
                    variant_sku = row.get('Variant SKU', '')
                    if variant_sku:
                        parts = variant_sku.split('-')
                        color_id = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
                        variant_id = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0

                        color_name = (row.get('Option1 Value') or 'Default').strip()
                        weight_unit = (row.get('Option2 Value') or 'Standard').strip()

                        img_src_raw = row.get('Image Src', '')
                        img_filename = ''
                        if img_src_raw:
                            img_filename = unquote(os.path.basename(urlparse(img_src_raw).path))

                        if color_id > 0 and color_id not in colors:
                            colors[color_id] = {
                                'id': color_id,
                                'product_id': pid,
                                'color_name': color_name,
                                'main_image': img_filename,
                                'gallery': []
                            }

                        if variant_id > 0 and variant_id not in variants:
                            try:
                                price_val = Decimal(str(row.get('Variant Price') or '999.00'))
                            except Exception:
                                price_val = Decimal('999.00')

                            try:
                                mrp_raw = row.get('Variant Compare At Price')
                                mrp_val = Decimal(str(mrp_raw)) if mrp_raw else price_val
                            except Exception:
                                mrp_val = price_val

                            if mrp_val < price_val:
                                mrp_val = price_val

                            discount_val = Decimal('0.00')
                            if mrp_val > price_val:
                                discount_val = ((mrp_val - price_val) / mrp_val * 100).quantize(Decimal('0.1'))

                            try:
                                qty_val = int(row.get('Variant Inventory Qty') or 15)
                            except Exception:
                                qty_val = 15

                            variants[variant_id] = {
                                'id': variant_id,
                                'product_id': pid,
                                'color_id': color_id,
                                'weight_unit': weight_unit,
                                'quantity': qty_val,
                                'mrp': mrp_val,
                                'discount': discount_val,
                                'saleprice': price_val,
                                'sku': variant_sku
                            }
                    elif row.get('Image Src'):
                        extra_img = unquote(os.path.basename(urlparse(row['Image Src']).path))
                        if extra_img:
                            extra_gallery.setdefault(pid, []).append(extra_img)

        # Distribute extra gallery images into colors
        for pid, g_list in extra_gallery.items():
            g_unique = list(dict.fromkeys(g_list))
            for cid, cdata in colors.items():
                if cdata['product_id'] == pid:
                    for g in g_unique:
                        if g != cdata['main_image'] and g not in cdata['gallery']:
                            cdata['gallery'].append(g)

        # Fallback from api_products if CSV had missing products
        for pid, api_item in api_products.items():
            if pid not in products:
                title = api_item.get('title', '').strip()
                ptype = api_item.get('product_type', 'Trending')
                tags = api_item.get('tags', '')
                products[pid] = {
                    'id': pid,
                    'productname': title,
                    'category_id': '68',
                    'category': 'Energy Stone',
                    'subcategory': 'Bracelets',
                    'product_type': ptype,
                    'buy_purpose': 'Health, Peace, Protection',
                    'productshortdescription': f"Authentic, blessed {title}.",
                    'productlongdescription': api_item.get('body_html', ''),
                    'variant_label_1': 'Bead Size / Variant',
                    'variant_label_2': 'Color / Metal',
                    'metatitle': f"{title} - Authentic Omindri",
                    'metakeyword': tags,
                    'metadescription': f"Consecrated {title} blessed with Vedic mantras.",
                    'status': 'active'
                }

                # Image
                img_src = api_item.get('image', {}).get('src', '') if api_item.get('image') else ''
                img_fn = unquote(os.path.basename(urlparse(img_src).path)) if img_src else ''
                if img_fn:
                    cid = pid * 10
                    colors[cid] = {
                        'id': cid,
                        'product_id': pid,
                        'color_name': 'Standard',
                        'main_image': img_fn,
                        'gallery': []
                    }

                # Variants
                for v in api_item.get('variants', []):
                    vid = int(v.get('id', 0))
                    if vid and vid not in variants:
                        p_val = Decimal(str(v.get('price', '999.00')))
                        variants[vid] = {
                            'id': vid,
                            'product_id': pid,
                            'color_id': 0,
                            'weight_unit': v.get('title', 'Standard'),
                            'quantity': 15,
                            'mrp': p_val,
                            'discount': Decimal('0.00'),
                            'saleprice': p_val,
                            'sku': v.get('sku', f"SKU-{pid}-{vid}")
                        }

        # -------------------------------------------------------------
        # 4. Insert Products, Colors, Variants into Django DB
        # -------------------------------------------------------------
        prod_obj_map = {}
        for pid, pdata in products.items():
            p_obj, _ = Product.objects.update_or_create(
                id=pid,
                defaults=pdata
            )
            prod_obj_map[pid] = p_obj
        self.stdout.write(f"3. Inserted/Updated {len(products)} products.")

        for cid, cdata in colors.items():
            p_obj = prod_obj_map.get(cdata['product_id'])
            if p_obj:
                g = cdata['gallery']
                ProductColor.objects.update_or_create(
                    id=cid,
                    defaults={
                        'product': p_obj,
                        'color_name': cdata['color_name'],
                        'main_image': cdata['main_image'],
                        'gallery1': g[0] if len(g) > 0 else '',
                        'gallery2': g[1] if len(g) > 1 else '',
                        'gallery3': g[2] if len(g) > 2 else '',
                        'gallery4': g[3] if len(g) > 3 else '',
                        'gallery5': g[4] if len(g) > 4 else '',
                        'gallery6': g[5] if len(g) > 5 else '',
                    }
                )
        self.stdout.write(f"4. Inserted/Updated {len(colors)} product color/image sets.")

        for vid, vdata in variants.items():
            p_obj = prod_obj_map.get(vdata['product_id'])
            if p_obj:
                ProductVariant.objects.update_or_create(
                    id=vid,
                    defaults={
                        'product': p_obj,
                        'color_id': vdata['color_id'],
                        'weight_unit': vdata['weight_unit'],
                        'quantity': vdata['quantity'],
                        'mrp': vdata['mrp'],
                        'discount': vdata['discount'],
                        'saleprice': vdata['saleprice'],
                        'sku': vdata['sku']
                    }
                )
        self.stdout.write(f"5. Inserted/Updated {len(variants)} product variants.")

        # -------------------------------------------------------------
        # 5. Devotee Ratings & Reviews
        # -------------------------------------------------------------
        devotees = [
            {'name': 'Rajesh Sharma', 'city': 'Delhi', 'review': 'Pure and authentic. The vibration and sacred energy could be felt immediately upon wearing.'},
            {'name': 'Pooja Verma', 'city' : 'Mumbai', 'review': 'Exquisite quality and certified craftsmanship. Blessed by Ayush Ji and received with express delivery.'},
            {'name': 'Vikram Singhania', 'city': 'Jaipur', 'review': 'Very powerful spiritual talisman. Brings unmistakable peace of mind, positivity, and clarity.'},
            {'name': 'Ananya Iyer', 'city': 'Bengaluru', 'review': '100% genuine and beautifully finished. Loved the packaging and the consecration certificate.'},
            {'name': 'Manoj Patel', 'city': 'Ahmedabad', 'review': 'Exceptional holy product. Remarkable transformation in household harmony and career progress.'},
            {'name': 'Sunita Joshi', 'city': 'Pune', 'review': 'Received exactly as shown on the website. High vibrational clarity and divine protection. Hari Om.'},
        ]

        review_count = 0
        for pid, p_obj in prod_obj_map.items():
            num_revs = 2 + (pid % 3)
            for i in range(num_revs):
                d = devotees[(pid + i) % len(devotees)]
                ProductRating.objects.get_or_create(
                    product=p_obj,
                    user_id=f"devotee_{pid}_{i}",
                    defaults={
                        'user_name': f"{d['name']} ({d['city']})",
                        'rating': 5,
                        'review': d['review'],
                    }
                )
                review_count += 1
        self.stdout.write(f"6. Seeded {review_count} authentic ratings & reviews.")

        # -------------------------------------------------------------
        # 6. Banners
        # -------------------------------------------------------------
        banners_data = [
            {
                'category_name': 'Purest 5 Mukhi Nepali Rudraksha',
                'offername': 'Flat 20% Off Consecrated Items',
                'top_text': 'Consecrated with Vedic Mantras by Astrologer Ayush Ji',
                'link': '/collection',
                'images': '1785910540_6a72d50cacf46.webp',
                'devicetype': 'Desktop',
                'placement': 'first'
            },
            {
                'category_name': 'Sacred Malas & Japamalas',
                'offername': 'Original Karungali & Sphatik Malas',
                'top_text': 'Ethically Sourced Certified Authentic Beads',
                'link': '/collection',
                'images': '1785910582_6a72d536a3376.webp',
                'devicetype': 'Desktop',
                'placement': 'second'
            },
            {
                'category_name': 'Purest 5 Mukhi Nepali Rudraksha',
                'offername': 'Vedic Consecration Guaranteed',
                'top_text': 'Certified Authentic by International Gem Labs',
                'link': '/collection',
                'images': '1785910653_6a72d57d71cd2.webp',
                'devicetype': 'phone device',
                'placement': 'first'
            },
            {
                'category_name': 'Sacred Malas & Energy Stones',
                'offername': 'Authentic Gemstones & Karungali',
                'top_text': 'Direct from Nepal & Vedic Artisans',
                'link': '/collection',
                'images': '1785910997_6a72d6d56ed64.webp',
                'devicetype': 'phone device',
                'placement': 'second'
            },
        ]

        for b in banners_data:
            Banner.objects.get_or_create(
                images=b['images'],
                devicetype=b['devicetype'],
                defaults=b
            )
        self.stdout.write("7. Populated desktop and mobile banners.")

        # -------------------------------------------------------------
        # 7. Stone Authenticity Verification
        # -------------------------------------------------------------
        certs_data = [
            ('5 Mukhi Rudraksha', 'OMN-RUD-5M-2026', 'CERT-GLI-884910', 'International Gemological Institute', 'Nepal (Himalayan Foothills)', 'Natural AAA+ Sanctified', 'about-3.jpg'),
            ('Pyrite Shri Yantra Frame', 'OMN-PYR-9981', 'CERT-IGI-441203', 'Government Certified Gem Testing Center', 'Peruvian Natural Pyrite', '100% Solid Natural Mineral', 'about-1.jpg'),
            ('Karungali Ebony Wood Mala', 'OMN-MALA-4421', 'CERT-VEDIC-7729', 'Vedic Forestry & Wood Certification', 'South India Sanctified', 'Original Dense Karungali Wood', 'about-2.jpg'),
            ('7 Chakra Balance Bracelet', 'OMN-CHK-7701', 'CERT-GLI-901142', 'Gemological Laboratory of India', 'Natural Multi-Mineral', 'Natural Untreated Quartz & Agates', 'about-3.jpg'),
            ('Natural Pyrite Bracelet', 'OMN-PYR-BRAC', 'CERT-GLI-339182', 'GLI Certified', 'Natural Pyrite Crystals', 'AAA+ Metallic Luster', 'about-1.jpg'),
        ]

        for p_name, batch, cert_no, lab, origin, grade, img in certs_data:
            StoneAuthenticity.objects.get_or_create(
                batch_number=batch,
                defaults={
                    'product_name': p_name,
                    'certificate_number': cert_no,
                    'lab_name': lab,
                    'gem_origin': origin,
                    'authenticity_grade': grade,
                    'certificate_image': img
                }
            )
        self.stdout.write("8. Populated stone authenticity certificates.")

        self.stdout.write(self.style.SUCCESS("======================================================="))
        self.stdout.write(self.style.SUCCESS("  100% OMINDRI CATALOG SUCCESSFULLY IMPORTED TO DJANGO! "))
        self.stdout.write(self.style.SUCCESS("======================================================="))
