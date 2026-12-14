"""Ma'lumotlar modellari — Bo'lim, Xodim, Kirish/Chiqish jurnali."""

from datetime import datetime, time as dt_time, timedelta
from django.conf import settings
from django.db import models


class Department(models.Model):
    """Bo'lim (IT, Buxgalteriya, …)."""

    name = models.CharField("Bo'lim nomi", max_length=100, unique=True)
    name_ru = models.CharField("Ruscha nomi (ixtiyoriy)", max_length=100, blank=True, default="")

    def display_name(self, lang: str = "uz") -> str:
        if lang == "ru" and self.name_ru:
            return self.name_ru
        return self.name

    class Meta:
        verbose_name = "Bo'lim"
        verbose_name_plural = "Bo'limlar"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class WorkSchedule(models.Model):
    """Ish jadvali va smena sozlamalari (Ish vaqti, tushlik, kechikish chegarasi)."""

    SHIFT_PATTERN_CHOICES = [
        ("WEEKLY", "Haftalik (5/2, 6/1, ...)"),
        ("ROT_2_2", "2/2 smena (2 ish, 2 dam)"),
        ("ROT_1_3", "1/3 sutkali smena (1 ish, 3 dam)"),
    ]

    name = models.CharField("Jadval nomi", max_length=100, unique=True)
    name_ru = models.CharField("Ruscha nomi (ixtiyoriy)", max_length=100, blank=True, default="")

    def display_name(self, lang: str = "uz") -> str:
        if lang == "ru" and self.name_ru:
            return self.name_ru
        return self.name
    work_start = models.TimeField("Ish boshlanishi", default=dt_time(9, 0))
    work_end = models.TimeField("Ish tugashi", default=dt_time(18, 0))
    lunch_start = models.TimeField("Tushlik boshlanishi", default=dt_time(13, 0))
    lunch_end = models.TimeField("Tushlik tugashi", default=dt_time(14, 0))
    late_tolerance_minutes = models.PositiveIntegerField(
        "Kechikish uchun ruxsat etilgan vaqt (daqiqa)", default=15,
        help_text="Belgilangan daqiqagacha kechikkanlar jarima/kechikish hisoblanmaydi"
    )
    early_leave_tolerance_minutes = models.PositiveIntegerField(
        "Erta ketish chegarasi (daqiqa)", default=15,
        help_text="Ish tugashiga qadar ruxsat etilgan daqiqa"
    )
    is_default = models.BooleanField("Asosiy standart jadval", default=False)
    is_night_shift = models.BooleanField("Tungi smena (tundan tonggacha)", default=False)
    shift_pattern = models.CharField(
        "Smena tartibi",
        max_length=20,
        choices=SHIFT_PATTERN_CHOICES,
        default="WEEKLY",
    )
    pattern_anchor_date = models.DateField(
        "Smena boshlanish sanasi",
        null=True,
        blank=True,
        help_text="2/2 yoki 1/3 sikl uchun birinchi ish kuni",
    )
    work_days = models.CharField("Haftalik ish kunlari", max_length=20, default="0,1,2,3,4")
    description = models.CharField("Izoh", max_length=255, blank=True)

    class Meta:
        verbose_name = "Ish jadvali"
        verbose_name_plural = "Ish jadvallari"
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.work_start.strftime('%H:%M')} - {self.work_end.strftime('%H:%M')})"

    @property
    def total_work_hours(self) -> float:
        """Kungi rejadagi sof ish soati (tushlik ayirilgan)."""
        d = datetime(2026, 1, 1).date()
        ws = datetime.combine(d, self.work_start)
        we = datetime.combine(d, self.work_end)
        if self.is_night_shift or we <= ws:
            we += timedelta(days=1)
        ls = datetime.combine(d, self.lunch_start)
        le = datetime.combine(d, self.lunch_end)
        if ls < ws:
            ls += timedelta(days=1)
        if le < ls:
            le += timedelta(days=1)
        total = (we - ws).total_seconds()
        lunch = max(0, (le - ls).total_seconds())
        return round(max(0, total - lunch) / 3600.0, 1)

    def get_work_weekdays(self) -> set:
        """Ishlanadigan hafta kunlari to'plamini qaytaradi (0=Du .. 6=Ya)."""
        days = set()
        for part in (self.work_days or "").split(","):
            part = part.strip()
            if part.isdigit():
                val = int(part)
                if 0 <= val <= 6:
                    days.add(val)
        return days or {0, 1, 2, 3, 4}

    def is_working_day(self, d) -> bool:
        """Berilgan sana ushbu jadval bo'yicha ish kunimi?"""
        if self.shift_pattern == "ROT_2_2":
            anchor = self.pattern_anchor_date or d.__class__(2026, 1, 1)
            delta = (d - anchor).days
            return (delta % 4) in (0, 1)
        if self.shift_pattern == "ROT_1_3":
            anchor = self.pattern_anchor_date or d.__class__(2026, 1, 1)
            delta = (d - anchor).days
            return (delta % 4) == 0
        return d.weekday() in self.get_work_weekdays()

    @property
    def work_days_display(self) -> str:
        night_suffix = " (Tungi)" if self.is_night_shift else ""
        if self.shift_pattern == "ROT_2_2":
            return f"2/2 smena{night_suffix}"
        if self.shift_pattern == "ROT_1_3":
            return f"1/3 sutka{night_suffix}"
        days = self.get_work_weekdays()
        if days == {0, 1, 2, 3, 4}:
            base = "5/2 (Du–Ju)"
        elif days == {0, 1, 2, 3, 4, 5}:
            base = "6/1 (Du–Sha)"
        elif days == {0, 1, 2, 3, 4, 5, 6}:
            base = "7/0 (Har kuni)"
        else:
            names = ["Du", "Se", "Cho", "Pa", "Ju", "Sha", "Ya"]
            base = ", ".join(names[i] for i in sorted(days))
        return f"{base}{night_suffix}"


class Employee(models.Model):
    """Xodim profili va ish jadvali."""

    SALARY_TYPE_CHOICES = [
        ("MONTHLY", "Oylik maosh"),
        ("HOURLY", "Soatbay maosh"),
    ]

    tab_number = models.CharField(
        "Tabel raqami", max_length=20, unique=True, db_index=True,
    )
    full_name = models.CharField("F.I.O.", max_length=200)
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Bo'lim",
        related_name="employees",
    )
    schedule = models.ForeignKey(
        WorkSchedule,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Ish jadvali",
        related_name="employees",
    )
    position = models.CharField("Lavozim", max_length=100, blank=True)
    phone = models.CharField("Telefon", max_length=20, blank=True)
    card_uid = models.CharField(
        "Karta UID", max_length=50, unique=True, db_index=True,
    )
    photo = models.FileField("Xodim rasmi", upload_to="employee_photos/", blank=True, null=True)
    is_active = models.BooleanField("Faol", default=True)
    work_start = models.TimeField(
        "Ish boshlanishi", default=dt_time(9, 0),
    )
    work_end = models.TimeField(
        "Ish tugashi", default=dt_time(18, 0),
    )
    lunch_start = models.TimeField(
        "Tushlik boshlanishi", default=dt_time(13, 0),
    )
    lunch_end = models.TimeField(
        "Tushlik tugashi", default=dt_time(14, 0),
    )
    salary_type = models.CharField(
        "To'lov turi", max_length=15, choices=SALARY_TYPE_CHOICES, default="MONTHLY"
    )
    base_salary = models.DecimalField(
        "Asosiy maosh / stavka (so'm)", max_digits=14, decimal_places=0, default=0
    )
    late_penalty_per_min = models.DecimalField(
        "Kechikish jarimasi (so'm/daq)", max_digits=10, decimal_places=0, default=0
    )
    overtime_multiplier = models.DecimalField(
        "Ortiqcha ish koeffitsienti", max_digits=4, decimal_places=2, default=1.5
    )
    created_at = models.DateTimeField("Yaratilgan", auto_now_add=True)

    class Meta:
        verbose_name = "Xodim"
        verbose_name_plural = "Xodimlar"
        ordering = ["full_name"]

    def __str__(self) -> str:
        return f"{self.tab_number} — {self.full_name}"

    @property
    def department_name(self) -> str:
        return self.department.name if self.department else "—"

    @property
    def effective_work_start(self):
        return self.schedule.work_start if self.schedule else self.work_start

    @property
    def effective_work_end(self):
        return self.schedule.work_end if self.schedule else self.work_end

    @property
    def effective_lunch_start(self):
        return self.schedule.lunch_start if self.schedule else self.lunch_start

    @property
    def effective_lunch_end(self):
        return self.schedule.lunch_end if self.schedule else self.lunch_end

    @property
    def effective_late_tolerance(self) -> int:
        return self.schedule.late_tolerance_minutes if self.schedule else 15

    @property
    def effective_early_tolerance(self) -> int:
        return self.schedule.early_leave_tolerance_minutes if self.schedule else 15

    @property
    def effective_work_weekdays(self) -> set:
        return self.schedule.get_work_weekdays() if self.schedule else {0, 1, 2, 3, 4}

    def is_working_day(self, d) -> bool:
        """Berilgan sana xodim jadvali bo'yicha ish kunimi?"""
        if self.schedule:
            return self.schedule.is_working_day(d)
        return d.weekday() in {0, 1, 2, 3, 4}

    @property
    def is_night_shift_employee(self) -> bool:
        if self.schedule and self.schedule.is_night_shift:
            return True
        return self.effective_work_end <= self.effective_work_start

    @property
    def planned_daily_work_seconds(self) -> int:
        d = datetime(2026, 1, 1).date()
        ws = datetime.combine(d, self.effective_work_start)
        we = datetime.combine(d, self.effective_work_end)
        if self.is_night_shift_employee or we <= ws:
            we += timedelta(days=1)
        ls = datetime.combine(d, self.effective_lunch_start)
        le = datetime.combine(d, self.effective_lunch_end)
        if ls < ws:
            ls += timedelta(days=1)
        if le < ls:
            le += timedelta(days=1)
        total = (we - ws).total_seconds()
        lunch = max(0, (le - ls).total_seconds())
        return int(max(0, total - lunch))


class TurnstileDevice(models.Model):
    """Jismoniy turniket / biometrik terminal (Hikvision, ZKTeco, etc.)."""

    DIRECTION_CHOICES = [
        ("KIRISH", "Kirish terminali"),
        ("CHIQISH", "Chiqish terminali"),
        ("UNIVERSAL", "Ikki tomonlama (Universal)"),
    ]

    name = models.CharField("Turniket nomi", max_length=100)
    name_ru = models.CharField("Ruscha nomi (ixtiyoriy)", max_length=100, blank=True, default="")

    def display_name(self, lang: str = "uz") -> str:
        if lang == "ru" and self.name_ru:
            return self.name_ru
        return self.name
    ip_address = models.GenericIPAddressField("IP manzil", protocol="IPv4", unique=True)
    port = models.PositiveIntegerField("Port", default=80)
    username = models.CharField("Login", max_length=50, default="admin")
    password = models.CharField("Parol", max_length=100, default="", blank=True)
    direction = models.CharField(
        "Yo'nalish", max_length=20, choices=DIRECTION_CHOICES, default="KIRISH"
    )
    model_name = models.CharField("Qurilma modeli", max_length=100, blank=True)
    serial_number = models.CharField("Seriya raqami", max_length=100, blank=True)
    door_number = models.PositiveIntegerField("Eshik/Rele raqami", default=1)
    is_active = models.BooleanField("Faol", default=True)
    last_sync_time = models.DateTimeField("Oxirgi sinxronizatsiya", null=True, blank=True)
    last_status = models.CharField("Oxirgi holat", max_length=100, default="Tekshirilmagan")
    created_at = models.DateTimeField("Qo'shilgan vaqti", auto_now_add=True)

    class Meta:
        verbose_name = "Turniket qurilmasi"
        verbose_name_plural = "Turniket qurilmalari"
        ordering = ["ip_address"]

    def __str__(self) -> str:
        return f"{self.name} ({self.ip_address})"


class AccessLog(models.Model):
    """Turniketdan o'tish yozuvi."""

    ACTION_CHOICES = [
        ("KIRISH", "Kirish"),
        ("CHIQISH", "Chiqish"),
    ]

    employee = models.ForeignKey(
        Employee,
        on_delete=models.CASCADE,
        verbose_name="Xodim",
        related_name="access_logs",
    )
    device = models.ForeignKey(
        TurnstileDevice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Turniket",
        related_name="access_logs",
    )
    action = models.CharField(
        "Harakat", max_length=10, choices=ACTION_CHOICES,
    )
    timestamp = models.DateTimeField("Vaqt", db_index=True)
    is_manual = models.BooleanField("Qo'lda kiritilgan", default=False)
    note = models.CharField("Izoh", max_length=200, blank=True)

    class Meta:
        verbose_name = "Kirish/Chiqish"
        verbose_name_plural = "Kirish/Chiqish jurnali"
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["timestamp", "employee"]),
        ]

    def __str__(self) -> str:
        return f"{self.employee.full_name} — {self.action} — {self.timestamp:%H:%M}"


from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver


class UserProfile(models.Model):
    """Foydalanuvchi roli va profili."""

    ROLE_ADMIN = "admin"
    ROLE_HR = "hr"
    ROLE_SECURITY = "security"
    ROLE_VIEWER = "viewer"

    ROLE_CHOICES = [
        (ROLE_ADMIN, "Tizim administratori (To'liq huquq)"),
        (ROLE_HR, "Kadrlar bo'limi (Otdel kadr)"),
        (ROLE_SECURITY, "Xavfsizlik / Turniket operatori"),
        (ROLE_VIEWER, "Kuzatuvchi (Faqat ko'rish)"),
    ]

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="profile", verbose_name="Foydalanuvchi"
    )
    role = models.CharField(
        "Foydalanuvchi roli", max_length=20, choices=ROLE_CHOICES, default=ROLE_HR
    )
    phone = models.CharField("Telefon", max_length=20, blank=True)
    must_change_password = models.BooleanField("Parolni o'zgartirishi shart", default=False)

    class Meta:
        verbose_name = "Foydalanuvchi profili"
        verbose_name_plural = "Foydalanuvchilar profillari"

    def __str__(self) -> str:
        return f"{self.user.username} — {self.get_role_display()}"

    @property
    def is_admin(self) -> bool:
        return self.role == self.ROLE_ADMIN or self.user.is_superuser

    @property
    def is_hr(self) -> bool:
        return self.role in (self.ROLE_ADMIN, self.ROLE_HR) or self.user.is_superuser

    @property
    def is_security(self) -> bool:
        return self.role in (self.ROLE_ADMIN, self.ROLE_HR, self.ROLE_SECURITY) or self.user.is_superuser


@receiver(post_save, sender=User)
def create_or_save_user_profile(sender, instance, created, **kwargs):
    if created:
        role = UserProfile.ROLE_ADMIN if instance.is_superuser else UserProfile.ROLE_HR
        UserProfile.objects.create(user=instance, role=role)
    else:
        if hasattr(instance, "profile"):
            instance.profile.save()
        else:
            role = UserProfile.ROLE_ADMIN if instance.is_superuser else UserProfile.ROLE_HR
            UserProfile.objects.create(user=instance, role=role)


class TelegramBotSettings(models.Model):
    """Turniket kirish/chiqish hodisalarini Telegram botga yuborish sozlamalari (singleton)."""

    is_enabled = models.BooleanField("Telegram xabarnomalarini yoqish", default=False)
    bot_token = models.CharField(
        "Bot Token",
        max_length=255,
        blank=True,
        help_text="@BotFather dan olingan token (masalan: 123456:ABC-DEF...)",
    )
    chat_ids = models.TextField(
        "Chat ID / Guruh ID lar",
        blank=True,
        help_text="Vergul yoki yangi qatordan ajratib kiriting (masalan: -1001234567890, 123456789)",
    )
    notify_entry = models.BooleanField("Kirish (KIRISH) xabarlarini yuborish", default=True)
    notify_exit = models.BooleanField("Chiqish (CHIQISH) xabarlarini yuborish", default=True)
    notify_late_only = models.BooleanField("Faqat kechikib kelganlarni yuborish", default=False)
    notify_manual = models.BooleanField("Qo'lda kiritilgan yozuvlarni ham yuborish", default=False)
    include_department = models.BooleanField("Bo'lim va lavozimni ko'rsatish", default=True)
    include_device = models.BooleanField("Turniket nomini ko'rsatish", default=True)
    send_photo = models.BooleanField("Xodim rasmini ham yuborish", default=True)
    notify_unknown_persons = models.BooleanField("Noma'lum shaxslarni (begona yuz/karta) botga yuborish", default=True)
    sync_interval_seconds = models.PositiveIntegerField(
        "Turniketni tekshirish oralig'i (soniya)",
        default=15,
        help_text="Turniketdan yangi o'tishlarni tekshirish va botga yuborish tezligi (5–300 soniya)",
    )
    daily_report_enabled = models.BooleanField("Kunlik avtomatik hisobot", default=False)
    daily_report_time = models.TimeField("Kunlik hisobot vaqti", default=dt_time(18, 30))
    monthly_report_enabled = models.BooleanField("Oylik avtomatik hisobot", default=False)
    monthly_report_day = models.PositiveIntegerField("Oylik hisobot kuni (1-28)", default=1)
    last_daily_report_date = models.DateField("Oxirgi kunlik hisobot sanasi", null=True, blank=True)
    last_monthly_report_month = models.CharField("Oxirgi oylik hisobot (YYYY-MM)", max_length=7, blank=True)
    last_sent_at = models.DateTimeField("Oxirgi yuborilgan vaqt", null=True, blank=True)
    last_error = models.TextField("Oxirgi xatolik", blank=True)
    total_sent = models.PositiveIntegerField("Jami yuborilgan xabarlar", default=0)
    updated_at = models.DateTimeField("Yangilangan", auto_now=True)

    class Meta:
        verbose_name = "Telegram Bot sozlamalari"
        verbose_name_plural = "Telegram Bot sozlamalari"

    def __str__(self) -> str:
        status = "Yoqilgan" if self.is_enabled else "O'chirilgan"
        return f"Telegram Bot ({status})"

    @classmethod
    def get_solo(cls) -> "TelegramBotSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def get_chat_id_list(self) -> list:
        """Chat ID lar ro'yxatini tozalab qaytaradi."""
        if not self.chat_ids:
            return []
        result = []
        for raw in self.chat_ids.replace("\n", ",").replace(";", ",").split(","):
            val = raw.strip()
            if val and (val.lstrip("-").isdigit() or val.startswith("@")):
                if val not in result:
                    result.append(val)
        return result


class OrganizationSettings(models.Model):
    """Mijoz tashkilot nomi va logotipi sozlamalari (singleton)."""

    company_name = models.CharField("Tashkilot nomi", max_length=200, blank=True, default="")
    logo = models.FileField("Tashkilot logotipi", upload_to="org_logos/", blank=True, null=True)
    address = models.CharField("Manzil", max_length=255, blank=True, default="")
    phone = models.CharField("Tashkilot telefoni", max_length=50, blank=True, default="")
    updated_at = models.DateTimeField("Yangilangan", auto_now=True)

    class Meta:
        verbose_name = "Tashkilot sozlamalari"
        verbose_name_plural = "Tashkilot sozlamalari"

    def __str__(self) -> str:
        return self.company_name or "Tashkilot sozlamalari"

    @classmethod
    def get_solo(cls) -> "OrganizationSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Holiday(models.Model):
    """Bayram va umumiy dam olish kunlari."""

    date = models.DateField("Sana", unique=True, db_index=True)
    name = models.CharField("Bayram / dam olish nomi", max_length=150)
    is_recurring = models.BooleanField("Har yili takrorlanadi", default=False)

    class Meta:
        verbose_name = "Bayram / Dam olish kuni"
        verbose_name_plural = "Bayramlar va dam olish kunlari"
        ordering = ["date"]

    def __str__(self) -> str:
        return f"{self.date:%d.%m.%Y} — {self.name}"


class EmployeeLeave(models.Model):
    """Xodimning ta'til, kasallik varaqasi, xizmat safari yoki sababli ruxsati."""

    LEAVE_TYPE_CHOICES = [
        ("TATIL", "Mehnat ta'tili"),
        ("KASALLIK", "Kasallik varaqasi"),
        ("XIZMAT", "Xizmat safari"),
        ("SABABLI", "Sababli ruxsat"),
    ]

    employee = models.ForeignKey(
        Employee,
        on_delete=models.CASCADE,
        related_name="leaves",
        verbose_name="Xodim",
    )
    leave_type = models.CharField(
        "Sabab turi", max_length=20, choices=LEAVE_TYPE_CHOICES, default="TATIL"
    )
    start_date = models.DateField("Boshlanish sanasi", db_index=True)
    end_date = models.DateField("Tugash sanasi", db_index=True)
    note = models.CharField("Izoh", max_length=255, blank=True)
    created_at = models.DateTimeField("Yaratilgan", auto_now_add=True)

    class Meta:
        verbose_name = "Xodim ta'tili / sababli kuni"
        verbose_name_plural = "Xodimlar ta'tillari va sababli kunlari"
        ordering = ["-start_date"]

    def __str__(self) -> str:
        return f"{self.employee.full_name}: {self.get_leave_type_display()} ({self.start_date:%d.%m}–{self.end_date:%d.%m.%Y})"


class BackupSettings(models.Model):
    """Ma'lumotlar bazasi avtomatik zaxira nusxa (Backup) sozlamalari (singleton)."""

    is_enabled = models.BooleanField("Avtomatik kunlik zaxirani yoqish", default=False)
    backup_dir = models.CharField(
        "Zaxira saqlash papkasi",
        max_length=500,
        blank=True,
        default="",
        help_text="Masalan: D:\\SmartControl_Backups (bo'sh qoldirilsa dastur ichidagi backups/ papkasi ishlatiladi)",
    )
    backup_time = models.TimeField("Kunlik zaxira vaqti", default=dt_time(23, 0))
    keep_count = models.PositiveIntegerField("Saqlanadigan nusxalar soni", default=14)
    send_to_telegram = models.BooleanField("Zaxirani Telegramga ham yuborish", default=False)
    last_backup_at = models.DateTimeField("Oxirgi zaxira vaqti", null=True, blank=True)
    last_backup_file = models.CharField("Oxirgi zaxira fayli", max_length=500, blank=True, default="")
    last_backup_date = models.DateField("Oxirgi zaxira sanasi", null=True, blank=True)
    last_error = models.TextField("Oxirgi xatolik", blank=True, default="")
    updated_at = models.DateTimeField("Yangilangan", auto_now=True)

    class Meta:
        verbose_name = "Zaxira nusxa (Backup) sozlamalari"
        verbose_name_plural = "Zaxira nusxa (Backup) sozlamalari"

    def __str__(self) -> str:
        return f"Backup ({'Yoqilgan' if self.is_enabled else 'Ochirilgan'})"

    @classmethod
    def get_solo(cls) -> "BackupSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class AuditLog(models.Model):
    """Tizimdagi barcha muhim amallar va o'zgarishlar auditi."""

    ACTION_CHOICES = [
        ("CREATE", "Yaratildi"),
        ("UPDATE", "Tahrirlandi"),
        ("DELETE", "O'chirildi"),
        ("DOOR", "Eshik boshqaruvi"),
        ("SECURITY", "Xavfsizlik / Kirish"),
        ("BACKUP", "Zaxira nusxa"),
        ("SYNC", "Sinxronizatsiya"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
        verbose_name="Foydalanuvchi",
    )
    username = models.CharField("Login", max_length=150, blank=True, default="")
    action = models.CharField("Amal turi", max_length=20, choices=ACTION_CHOICES, db_index=True)
    model_name = models.CharField("Bo'lim / Model", max_length=80, blank=True, default="", db_index=True)
    object_id = models.CharField("Obyekt ID", max_length=64, blank=True, default="")
    object_repr = models.CharField("Obyekt", max_length=255, blank=True, default="")
    details = models.TextField("Tafsilotlar", blank=True, default="")
    ip_address = models.CharField("IP manzil", max_length=64, blank=True, default="")
    created_at = models.DateTimeField("Vaqt", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Audit yozuvi"
        verbose_name_plural = "Audit jurnali"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"[{self.action}] {self.username or 'system'}: {self.object_repr or self.model_name}"


class LicenseSettings(models.Model):
    """Dastur litsenziyasi va HWID faollashtirish sozlamalari (singleton)."""

    license_key = models.TextField("Litsenziya kaliti", blank=True, default="")
    licensed_to = models.CharField("Kimga berilgan", max_length=200, blank=True, default="")
    hwid = models.CharField("Qurilma kodi (HWID)", max_length=64, blank=True, default="")
    installed_at = models.DateTimeField("O'rnatilgan vaqt", auto_now_add=True)
    expires_at = models.DateField("Amal qilish muddati", null=True, blank=True)
    max_employees = models.PositiveIntegerField("Maksimal xodimlar soni (0=cheksiz)", default=0)
    is_active = models.BooleanField("Faollashtirilgan", default=False)
    last_seen_at = models.DateTimeField("Oxirgi qayd etilgan vaqt", null=True, blank=True)
    updated_at = models.DateTimeField("Yangilangan", auto_now=True)

    class Meta:
        verbose_name = "Litsenziya sozlamalari"
        verbose_name_plural = "Litsenziya sozlamalari"

    def __str__(self) -> str:
        return f"Litsenziya ({'Faol' if self.is_active else 'Sinov / Nofaol'})"

    @classmethod
    def get_solo(cls) -> "LicenseSettings":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class UnknownAccessEvent(models.Model):
    """Turniketdan o'tgan noma'lum shaxs (ro'yxatda yo'q yuz/karta) hodisalari."""

    device = models.ForeignKey(
        TurnstileDevice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="unknown_events",
        verbose_name="Turniket",
    )
    timestamp = models.DateTimeField("Vaqt", db_index=True)
    event_minor = models.IntegerField("Hikvision minor kodi", default=0)
    card_no = models.CharField("Karta / ID", max_length=80, blank=True, default="")
    reason = models.CharField("Sabab", max_length=150, blank=True, default="")
    picture_url = models.TextField("Rasm URL", blank=True, default="")
    notified_telegram = models.BooleanField("Telegramga yuborildi", default=False)
    created_at = models.DateTimeField("Yaratilgan", auto_now_add=True)

    class Meta:
        verbose_name = "Noma'lum shaxs hodisasi"
        verbose_name_plural = "Noma'lum shaxslar hodisalari"
        ordering = ["-timestamp"]

    def __str__(self) -> str:
        return f"Noma'lum shaxs ({self.reason or self.card_no or self.event_minor}) — {self.timestamp:%d.%m.%Y %H:%M:%S}"


