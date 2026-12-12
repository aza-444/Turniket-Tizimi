"""Django management buyrug'i: mijoz uchun litsenziya kaliti yaratish."""

from django.core.management.base import BaseCommand

from core.license_service import generate_license_key


class Command(BaseCommand):
    help = "Smart Control uchun HWID asosida litsenziya kalitini yaratadi."

    def add_arguments(self, parser):
        parser.add_argument("--hwid", required=True, help="Mijoz qurilmasi HWID kodi (yoki '*' universal)")
        parser.add_argument("--to", default="", help="Tashkilot / mijoz nomi")
        parser.add_argument("--expires", default="", help="Amal qilish muddati (YYYY-MM-DD), bo'sh=cheksiz")
        parser.add_argument("--max-emp", type=int, default=0, help="Maksimal xodimlar soni (0=cheksiz)")

    def handle(self, *args, **options):
        key = generate_license_key(
            hwid=options["hwid"],
            licensed_to=options["to"],
            expires_at=options["expires"],
            max_employees=options["max_emp"],
        )
        self.stdout.write(self.style.SUCCESS(key))
