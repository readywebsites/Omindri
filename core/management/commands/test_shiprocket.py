from django.core.management.base import BaseCommand

from core.shiprocket import (
    ShiprocketError,
    authenticate,
    check_serviceability,
    get_pickup_locations,
    get_shiprocket_config_status,
)


class Command(BaseCommand):
    help = 'Verify Shiprocket API credentials, list Pickup Location nicknames, and optionally test pincode serviceability.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--pincode',
            type=str,
            default='',
            help='Optional 6-digit delivery pincode to test live courier serviceability.',
        )

    def handle(self, *args, **options):
        status = get_shiprocket_config_status()
        self.stdout.write('--- Shiprocket Configuration Status ---')
        self.stdout.write(f"Configured:        {status['configured']}")
        self.stdout.write(f"Pickup Location:   {status['pickup_location']}")
        self.stdout.write(f"Pickup Pincode:    {status['pickup_pincode'] or '(not set)'}")
        self.stdout.write(f"Auto Sync Orders:  {status['auto_sync']}")
        self.stdout.write(f"Auto Assign AWB:   {status['auto_assign_awb']}")
        self.stdout.write(f"Webhook Protected: {status['webhook_protected']}")

        if not status['configured']:
            self.stderr.write(
                self.style.WARNING(
                    f"Missing credentials: {', '.join(status['missing_fields'])}. "
                    'Please update backend/.env and run this command again.'
                )
            )
            return

        try:
            authenticate(force_refresh=True)
            self.stdout.write(self.style.SUCCESS('Shiprocket API login succeeded!'))
        except ShiprocketError as err:
            self.stderr.write(self.style.ERROR(f'Shiprocket login failed: {err}'))
            return

        try:
            locations = get_pickup_locations()
            self.stdout.write('\n--- Your Shiprocket Pickup Locations ---')
            if not locations:
                self.stdout.write('No pickup locations found in Shiprocket yet.')
            for loc in locations:
                primary_tag = ' [PRIMARY]' if loc['is_primary_location'] else ''
                self.stdout.write(
                    f"  - Nickname: \"{loc['pickup_location']}\"{primary_tag} | "
                    f"Pincode: {loc['pin_code']} | {loc['city']}, {loc['state']}"
                )
        except ShiprocketError as err:
            self.stderr.write(self.style.WARNING(f'Could not fetch pickup locations: {err}'))

        test_pin = (options.get('pincode') or '').strip()
        if test_pin:
            self.stdout.write(f'\n--- Testing Serviceability for Pincode {test_pin} ---')
            try:
                res = check_serviceability(delivery_pincode=test_pin, cod=True)
                self.stdout.write(f"Serviceable:   {res['serviceable']}")
                self.stdout.write(f"COD Available: {res['cod_available']}")
                self.stdout.write(f"Courier:       {res['courier_name']}")
                self.stdout.write(f"Est. Delivery: {res['etd'] or res['estimated_delivery_days']}")
                self.stdout.write(f"Message:       {res['message']}")
            except ShiprocketError as err:
                self.stderr.write(self.style.ERROR(f'Serviceability check failed: {err}'))
