"""Ma'lumotlar modellari — Bo'lim, Xodim, Kirish/Chiqish jurnali."""

from datetime import time as dt_time
from django.db import models


class Department(models.Model):
    """Bo'lim (IT, Buxgalteriya, …)."""

    name = models.CharField("Bo'lim nomi", max_length=100, unique=True)

    class Meta:
        verbose_name = "Bo'lim"
        verbose_name_plural = "Bo'limlar"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class WorkSchedule(models.Model):
    """Ish jadvali va smena sozlamalari (Ish vaqti, tushlik, kechikish chegarasi)."""

    name = models.CharField("Jadval nomi", max_length=100, unique=True)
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
        from datetime import datetime
        d = datetime(2026, 1, 1)
        ws = datetime.combine(d, self.work_start)
        we = datetime.combine(d, self.work_end)
        ls = datetime.combine(d, self.lunch_start)
        le = datetime.combine(d, self.lunch_end)
        total = (we - ws).total_seconds()
        lunch = max(0, (le - ls).total_seconds())
        return round((total - lunch) / 3600.0, 1)


class Employee(models.Model):
    """Xodim profili va ish jadvali."""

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


class TurnstileDevice(models.Model):
    """Jismoniy turniket / biometrik terminal (Hikvision, ZKTeco, etc.)."""

    DIRECTION_CHOICES = [
        ("KIRISH", "Kirish terminali"),
        ("CHIQISH", "Chiqish terminali"),
        ("UNIVERSAL", "Ikki tomonlama (Universal)"),
    ]

    name = models.CharField("Turniket nomi", max_length=100)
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
    sync_interval_seconds = models.PositiveIntegerField(
        "Turniketni tekshirish oralig'i (soniya)",
        default=15,
        help_text="Turniketdan yangi o'tishlarni tekshirish va botga yuborish tezligi (5–300 soniya)",
    )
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


