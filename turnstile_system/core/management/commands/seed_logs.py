"""Test va ko'rgazma uchun namunaviy kirish/chiqish yozuvlarini yaratish."""

from datetime import datetime, date, timedelta, time
from django.core.management.base import BaseCommand
from django.utils import timezone
from core.models import Employee, AccessLog


class Command(BaseCommand):
    help = "Namunaviy kirish/chiqish loglarini yaratish"

    def handle(self, *args, **options):
        today = date.today()
        employees = Employee.objects.all()

        if not employees.exists():
            self.stdout.write("[ERROR] Xodimlar mavjud emas!")
            return

        created_logs = 0
        # Oxirgi 7 kun uchun namunaviy loglar
        for day_offset in range(7):
            cur_date = today - timedelta(days=day_offset)
            
            # Shanba va Yakshanba dam olish kuni
            if cur_date.weekday() >= 5:
                continue

            for idx, emp in enumerate(employees):
                # Ba'zi xodimlar kelmagan bo'lsin
                if (day_offset + idx) % 7 == 3:
                    continue

                # Kelish vaqti
                # idx == 1 bo'lsa kechikib kelgan (masalan 09:35)
                if idx == 1:
                    entry_time = time(9, 35, 12)
                else:
                    entry_time = time(8, 45 + (idx * 3), 20)

                entry_dt = datetime.combine(cur_date, entry_time)
                entry_dt = timezone.make_aware(entry_dt)

                AccessLog.objects.create(
                    employee=emp,
                    action="KIRISH",
                    timestamp=entry_dt,
                    is_manual=False,
                )
                created_logs += 1

                # Agar bugun bo'lsa va idx == 0 yoki 2 bo'lsa hali chiqmagan (binoda)
                if day_offset == 0 and idx in (0, 2):
                    continue

                # Ketish vaqti
                exit_time = time(18, 5 + (idx * 5), 10)
                exit_dt = datetime.combine(cur_date, exit_time)
                exit_dt = timezone.make_aware(exit_dt)

                AccessLog.objects.create(
                    employee=emp,
                    action="CHIQISH",
                    timestamp=exit_dt,
                    is_manual=False,
                )
                created_logs += 1

        self.stdout.write(self.style.SUCCESS(f"[OK] {created_logs} ta namunaviy kirish/chiqish yozuvi yaratildi!"))
