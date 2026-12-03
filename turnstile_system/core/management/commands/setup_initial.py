"""Boshlang'ich ma'lumotlarni yaratish — bo'limlar va demo xodimlar."""

from datetime import time as dt_time
from django.core.management.base import BaseCommand
from core.models import Department, Employee


DEFAULT_DEPARTMENTS = [
    "IT bo'limi",
    "Buxgalteriya",
    "Kadrlar bo'limi",
    "Marketing",
    "Sotish bo'limi",
    "Ishlab chiqarish",
    "Xavfsizlik",
    "Rahbariyat",
]

DEMO_EMPLOYEES = [
    {
        "tab_number": "001",
        "full_name": "Karimov Alisher Bahodirovich",
        "department": "IT bo'limi",
        "position": "Senior dasturchi",
        "phone": "+998 90 123 45 67",
        "card_uid": "A1B2C3D4",
    },
    {
        "tab_number": "002",
        "full_name": "Rahimova Nilufar Toxirovna",
        "department": "Buxgalteriya",
        "position": "Bosh hisobchi",
        "phone": "+998 91 234 56 78",
        "card_uid": "E5F6G7H8",
    },
    {
        "tab_number": "003",
        "full_name": "Toshmatov Jasur Erkinovich",
        "department": "Xavfsizlik",
        "position": "Xavfsizlik boshlig'i",
        "phone": "+998 93 345 67 89",
        "card_uid": "I9J0K1L2",
    },
    {
        "tab_number": "004",
        "full_name": "Abdullayeva Madina Rustamovna",
        "department": "Kadrlar bo'limi",
        "position": "HR menejeri",
        "phone": "+998 94 456 78 90",
        "card_uid": "M3N4O5P6",
    },
    {
        "tab_number": "005",
        "full_name": "Mirzo Bobur Shamsiddinovich",
        "department": "Marketing",
        "position": "Marketing mutaxassisi",
        "phone": "+998 95 567 89 01",
        "card_uid": "Q7R8S9T0",
    },
]


class Command(BaseCommand):
    help = "Boshlang'ich bo'limlar va demo xodimlarni yaratish"

    def add_arguments(self, parser):
        parser.add_argument(
            "--with-demo",
            action="store_true",
            help="Demo xodimlarni ham yaratish",
        )

    def handle(self, *args, **options):
        # Bo'limlar
        created_depts = 0
        for name in DEFAULT_DEPARTMENTS:
            _, is_new = Department.objects.get_or_create(name=name)
            if is_new:
                created_depts += 1
        self.stdout.write(self.style.SUCCESS(f"[OK] {created_depts} ta bo'lim yaratildi."))

        # Demo xodimlar
        if options["with_demo"]:
            created_emps = 0
            for emp_data in DEMO_EMPLOYEES:
                dept_name = emp_data.pop("department")
                dept = Department.objects.filter(name=dept_name).first()
                emp_data["department"] = dept
                _, is_new = Employee.objects.get_or_create(
                    tab_number=emp_data["tab_number"],
                    defaults=emp_data,
                )
                if is_new:
                    created_emps += 1
            self.stdout.write(
                self.style.SUCCESS(f"[OK] {created_emps} ta demo xodim yaratildi.")
            )

        # Standart rolli foydalanuvchilar
        from django.contrib.auth import get_user_model
        from core.models import UserProfile
        User = get_user_model()

        role_users = [
            ("admin", "admin123", "admin", "Bosh Administrator", True),
            ("hr_manager", "hr123", "hr", "Otdel Kadr Mas'uli", False),
            ("security_guard", "guard123", "security", "Qorovulxona / Turniket", False),
            ("viewer_user", "viewer123", "viewer", "Kuzatuvchi Rahbar", False),
        ]

        created_users = 0
        for username, pwd, role, full_name, is_super in role_users:
            u, is_new = User.objects.get_or_create(username=username)
            if is_new or not u.has_usable_password():
                u.set_password(pwd)
                u.first_name = full_name
                u.is_superuser = is_super
                u.is_staff = is_super
                u.save()
                created_users += 1
            # Profile rolini biriktirish
            prof, _ = UserProfile.objects.get_or_create(user=u)
            prof.role = role
            prof.save()

        self.stdout.write(self.style.SUCCESS(f"[OK] {created_users} ta foydalanuvchi hisobi tayyorlandi."))
        self.stdout.write(self.style.SUCCESS("[OK] Boshlang'ich sozlash tugallandi!"))
