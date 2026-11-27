import json
from pathlib import Path

from django.conf import settings
from django.core import serializers
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from core.models import (
    Address,
    Banner,
    Blog,
    Category,
    ContactMessage,
    Order,
    OrderItem,
    Product,
    ProductColor,
    ProductRating,
    ProductVariant,
    StoneAuthenticity,
    SubCategory,
    UserAccount,
)

# Order matters for foreign-key dependencies on import
CATALOG_MODELS = [
    Category,
    SubCategory,
    Banner,
    Product,
    ProductColor,
    ProductVariant,
    ProductRating,
    StoneAuthenticity,
    Blog,
]

CUSTOMER_MODELS = [
    UserAccount,
    Address,
    Order,
    OrderItem,
    ContactMessage,
]

DEFAULT_SNAPSHOT_PATH = Path(settings.BASE_DIR) / 'data' / 'local_db_snapshot.json'


class Command(BaseCommand):
    help = (
        'Export all local store data to backend/data/local_db_snapshot.json '
        'or import it into a server database.'
    )

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group(required=True)
        mode.add_argument(
            '--export',
            action='store_true',
            help='Export local database data into the JSON snapshot file.',
        )
        mode.add_argument(
            '--import',
            dest='do_import',
            action='store_true',
            help='Import data from the JSON snapshot file into the current database.',
        )
        parser.add_argument(
            '--file',
            type=str,
            default=str(DEFAULT_SNAPSHOT_PATH),
            help=f'Path to snapshot JSON file (default: {DEFAULT_SNAPSHOT_PATH})',
        )
        parser.add_argument(
            '--replace',
            action='store_true',
            help='(Import only) Replace existing catalog/CMS records so the server matches local data 1-for-1. Does NOT wipe admin users or live orders.',
        )
        parser.add_argument(
            '--include-customers',
            action='store_true',
            help='Also export/import UserAccount, Address, Order, OrderItem, and ContactMessage records.',
        )

    def handle(self, *args, **options):
        snapshot_path = Path(options['file'])
        include_customers = options['include_customers']

        if options['export']:
            self._run_export(snapshot_path, include_customers)
        elif options['do_import']:
            self._run_import(snapshot_path, replace=options['replace'], include_customers=include_customers)

    def _run_export(self, snapshot_path: Path, include_customers: bool):
        models_to_export = list(CATALOG_MODELS)
        if include_customers:
            models_to_export.extend(CUSTOMER_MODELS)

        all_objects = []
        counts = {}
        for model in models_to_export:
            qs = model.objects.all().order_by('pk')
            items = list(qs)
            counts[model._meta.label] = len(items)
            all_objects.extend(items)

        serialized_str = serializers.serialize('json', all_objects, indent=2)
        payload = {
            'version': 1,
            'counts': counts,
            'objects': json.loads(serialized_str),
        }

        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding='utf-8')

        self.stdout.write(self.style.SUCCESS(f'Exported {len(all_objects)} total records to: {snapshot_path}'))
        for label, count in counts.items():
            self.stdout.write(f'  - {label}: {count}')

    def _run_import(self, snapshot_path: Path, replace: bool, include_customers: bool):
        if not snapshot_path.exists():
            raise CommandError(f'Snapshot file not found: {snapshot_path}')

        raw = json.loads(snapshot_path.read_text(encoding='utf-8'))
        objects_list = raw['objects'] if isinstance(raw, dict) and 'objects' in raw else raw

        allowed_models = {m._meta.label_lower for m in CATALOG_MODELS}
        if include_customers:
            allowed_models.update(m._meta.label_lower for m in CUSTOMER_MODELS)

        filtered_objects = [
            obj for obj in objects_list
            if obj.get('model', '').lower() in allowed_models
        ]

        if not filtered_objects:
            raise CommandError('No matching records found in snapshot file.')

        models_to_reset = list(CATALOG_MODELS)
        if include_customers:
            models_to_reset.extend(CUSTOMER_MODELS)

        with transaction.atomic():
            if replace:
                self.stdout.write('Clearing existing catalog tables before clean 1-for-1 import...')
                # Delete in reverse FK order
                for model in reversed(models_to_reset):
                    deleted_count, _ = model.objects.all().delete()
                    if deleted_count:
                        self.stdout.write(f'  Cleared {model._meta.label}: {deleted_count} rows')

            # Deserialize and save preserving exact PKs and M2M links
            deserialized = list(serializers.deserialize('json', json.dumps(filtered_objects)))
            saved_counts = {}
            for deserialized_obj in deserialized:
                deserialized_obj.save()
                label = deserialized_obj.object._meta.label
                saved_counts[label] = saved_counts.get(label, 0) + 1

            # Sync DB autoincrement sequences after inserting explicit PKs
            self._sync_sequences(models_to_reset)

        self.stdout.write(self.style.SUCCESS(f'Successfully imported {len(deserialized)} records from {snapshot_path.name}!'))
        for label, count in saved_counts.items():
            self.stdout.write(f'  + {label}: {count}')

    def _sync_sequences(self, models_list):
        """Ensure DB primary-key sequences are ahead of max(id) after explicit PK import."""
        if connection.vendor == 'sqlite':
            with connection.cursor() as cursor:
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='sqlite_sequence'")
                if not cursor.fetchone():
                    return
                for model in models_list:
                    table = model._meta.db_table
                    cursor.execute(f'SELECT MAX(id) FROM "{table}"')
                    row = cursor.fetchone()
                    max_id = row[0] if row and row[0] is not None else 0
                    cursor.execute('DELETE FROM sqlite_sequence WHERE name = %s', [table])
                    if max_id > 0:
                        cursor.execute('INSERT INTO sqlite_sequence (name, seq) VALUES (%s, %s)', [table, max_id])
        else:
            from django.core.management.color import no_style
            sql_list = connection.ops.sequence_reset_sql(no_style(), models_list)
            if sql_list:
                with connection.cursor() as cursor:
                    for sql in sql_list:
                        cursor.execute(sql)
