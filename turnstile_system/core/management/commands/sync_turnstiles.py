"""Turniketlardan xodimlarni va loglarni sinxronizatsiya qilish buyrug'i."""

from django.core.management.base import BaseCommand
from core.hikvision_service import sync_employees_from_turnstiles, sync_all_turnstile_logs


class Command(BaseCommand):
    help = "Barcha faol turniketlardan xodimlarni va o'tish loglarini yuklash"

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=7,
            help="Necha kunlik loglarni yuklash kerak (standart: 7 kun)",
        )

    def handle(self, *args, **options):
        days = options.get("days", 7)
        self.stdout.write("[INFO] Turniketlar bilan aloqa tekshirilmoqda va xodimlar sinxronlanmoqda...")
        results = sync_employees_from_turnstiles()

        for status in results["terminals_status"]:
            state = "[ONLINE]" if status["connected"] else "[OFFLINE]"
            self.stdout.write(f"  {state} {status['name']} ({status['ip']}): {status['message']}")

        self.stdout.write(f"\n[XODIMLAR] Jami topildi: {results['total_found']}")
        self.stdout.write(f"[XODIMLAR] Yangi qo'shildi: {results['imported_count']}")
        self.stdout.write(f"[XODIMLAR] Yangilandi: {results['updated_count']}")

        self.stdout.write(f"\n[INFO] Turniketlardan so'nggi {days} kunlik o'tish loglari yuklanmoqda...")
        log_res = sync_all_turnstile_logs(days_back=days, max_per_device=500)
        self.stdout.write(f"[LOGLAR] Jami topildi: {log_res['total_found']}")
        self.stdout.write(f"[LOGLAR] Yangi saqlangan o'tishlar: {log_res['total_saved']}")

        for d in log_res.get("details", []):
            err_msg = f" (Xato: {d['error']})" if d.get("error") else ""
            self.stdout.write(f"  - {d['device']} ({d['ip']}): Topildi {d['found']} ta, yangi saqlandi {d['saved']} ta{err_msg}")

        if results["errors"]:
            self.stdout.write(self.style.WARNING(f"\nOgohlantirishlar:\n" + "\n".join(results["errors"])))
        else:
            self.stdout.write(self.style.SUCCESS("\n[OK] Barcha turniketlar va loglar muvaffaqiyatli sinxronizatsiya qilindi!"))
