"""
Turniketlardan xodimlarni avtomatik ravishda olib turuvchi mustaqil fon xizmati.
Buyruq: python manage.py run_autosync --interval 60
"""

import time
from datetime import datetime
from django.core.management.base import BaseCommand
from core.hikvision_service import sync_employees_from_turnstiles


class Command(BaseCommand):
    help = "192.168.1.10 va 192.168.1.11 turniketlaridan xodimlarni davriy AVTOMATIK olish xizmati"

    def add_arguments(self, parser):
        parser.add_argument(
            "--interval",
            type=int,
            default=60,
            help="Sinxronizatsiya oralig'i (soniyalarda, default: 60)",
        )

    def handle(self, *args, **options):
        interval = options["interval"]
        self.stdout.write(self.style.SUCCESS("=" * 60))
        self.stdout.write(self.style.SUCCESS(f"  Turniketlardan xodimlarni AVTOMATIK OLISH xizmati ishga tushdi"))
        self.stdout.write(self.style.SUCCESS(f"  Tekshirish oralig'i: har {interval} soniyada"))
        self.stdout.write(self.style.SUCCESS(f"  Terminallar: 192.168.1.10 (Kirish) & 192.168.1.11 (Chiqish)"))
        self.stdout.write(self.style.SUCCESS("=" * 60))

        cycle = 0
        try:
            while True:
                cycle += 1
                now_str = datetime.now().strftime("%H:%M:%S")
                self.stdout.write(f"\n[{now_str}] #{cycle} — Turniketlar tekshirilmoqda...")
                res = sync_employees_from_turnstiles()

                for term in res["terminals_status"]:
                    icon = "[ONLINE]" if term["connected"] else "[OFFLINE]"
                    self.stdout.write(f"  {icon} {term['name']}: {term['message']}")

                imported = res.get("imported_count", 0)
                updated = res.get("updated_count", 0)
                if imported > 0:
                    self.stdout.write(self.style.SUCCESS(f"  --> [YANGI] {imported} ta yangi xodim avtomatik bazaga qo'shildi!"))
                if updated > 0:
                    self.stdout.write(self.style.WARNING(f"  --> [YANGILANDI] {updated} ta xodim yangilandi."))
                if imported == 0 and updated == 0:
                    self.stdout.write(f"  --> Yangi xodimlar yo'q. Jami topilgan: {res.get('total_found', 0)}")

                time.sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write("\n[TO'XTATILDI] Avtomatik sinxronizatsiya to'xtatildi.")
