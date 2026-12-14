"""Django formalar — xodim, bo'lim, davomat to'g'irlash."""

from pathlib import Path
from django import forms
from .models import (
    Employee,
    Department,
    AccessLog,
    TurnstileDevice,
    WorkSchedule,
    TelegramBotSettings,
    OrganizationSettings,
    Holiday,
    EmployeeLeave,
    BackupSettings,
)


WEEKDAY_CHOICES = [
    ("0", "Dushanba"),
    ("1", "Seshanba"),
    ("2", "Chorshanba"),
    ("3", "Payshanba"),
    ("4", "Juma"),
    ("5", "Shanba"),
    ("6", "Yakshanba"),
]


class WorkScheduleForm(forms.ModelForm):
    """Ish jadvali va smenani sozlash formasi."""

    work_days_list = forms.MultipleChoiceField(
        choices=WEEKDAY_CHOICES,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
        required=False,
        label="Haftalik ish kunlari",
    )

    class Meta:
        model = WorkSchedule
        fields = [
            "name", "name_ru", "work_start", "work_end", "lunch_start", "lunch_end",
            "late_tolerance_minutes", "early_leave_tolerance_minutes",
            "is_night_shift", "shift_pattern", "pattern_anchor_date",
            "is_default", "description",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Masalan: Standart smena (09:00 - 18:00)"}),
            "name_ru": forms.TextInput(attrs={"class": "form-control", "placeholder": "Например: Стандартная смена (09:00 - 18:00)"}),
            "work_start": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "work_end": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "lunch_start": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "lunch_end": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "late_tolerance_minutes": forms.NumberInput(attrs={"class": "form-control", "placeholder": "15"}),
            "early_leave_tolerance_minutes": forms.NumberInput(attrs={"class": "form-control", "placeholder": "15"}),
            "is_night_shift": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "shift_pattern": forms.Select(attrs={"class": "form-select"}),
            "pattern_anchor_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}, format="%Y-%m-%d"),
            "is_default": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "description": forms.TextInput(attrs={"class": "form-control", "placeholder": "Jadval haqida qisqacha izoh"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["shift_pattern"].required = False
        raw = (self.instance.work_days if self.instance and self.instance.pk else "0,1,2,3,4") or "0,1,2,3,4"
        self.fields["work_days_list"].initial = [x.strip() for x in raw.split(",") if x.strip()]

    def save(self, commit=True):
        obj = super().save(commit=False)
        if not obj.shift_pattern:
            obj.shift_pattern = "WEEKLY"
        selected = self.cleaned_data.get("work_days_list")
        if selected:
            obj.work_days = ",".join(sorted(set(selected), key=int))
        elif not obj.work_days:
            obj.work_days = "0,1,2,3,4"
        if commit:
            obj.save()
        return obj


class EmployeeForm(forms.ModelForm):
    push_to_turnstiles = forms.BooleanField(
        required=False,
        initial=False,
        label="Saqlangandan so'ng barcha faol turniketlarga yuborish",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = Employee
        fields = [
            "tab_number", "full_name", "department", "schedule", "position",
            "phone", "card_uid", "photo", "is_active", "work_start", "work_end",
            "lunch_start", "lunch_end",
            "salary_type", "base_salary", "late_penalty_per_min", "overtime_multiplier",
        ]
        widgets = {
            "tab_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "001"}),
            "full_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Ism Familiya"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "schedule": forms.Select(attrs={"class": "form-select"}),
            "position": forms.TextInput(attrs={"class": "form-control", "placeholder": "Dasturchi"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "+998 90 123 45 67"}),
            "card_uid": forms.TextInput(attrs={"class": "form-control", "placeholder": "Karta UID"}),
            "photo": forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/png,image/jpeg,image/webp"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "work_start": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "work_end": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "lunch_start": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "lunch_end": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "salary_type": forms.Select(attrs={"class": "form-select"}),
            "base_salary": forms.NumberInput(attrs={"class": "form-control", "min": "0", "step": "1000", "placeholder": "5000000"}),
            "late_penalty_per_min": forms.NumberInput(attrs={"class": "form-control", "min": "0", "step": "100", "placeholder": "0"}),
            "overtime_multiplier": forms.NumberInput(attrs={"class": "form-control", "min": "1", "max": "5", "step": "0.1", "placeholder": "1.5"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for fname in ("salary_type", "base_salary", "late_penalty_per_min", "overtime_multiplier"):
            self.fields[fname].required = False

    def save(self, commit=True):
        obj = super().save(commit=False)
        if not obj.salary_type:
            obj.salary_type = "MONTHLY"
        if obj.base_salary is None:
            obj.base_salary = 0
        if obj.late_penalty_per_min is None:
            obj.late_penalty_per_min = 0
        if obj.overtime_multiplier is None:
            obj.overtime_multiplier = 1.5
        if commit:
            obj.save()
        return obj

    def clean_photo(self):
        f = self.cleaned_data.get("photo")
        if f and hasattr(f, "name"):
            ext = Path(f.name).suffix.lower()
            if ext not in (".jpg", ".jpeg", ".png", ".webp"):
                raise forms.ValidationError("Faqat JPG, PNG yoki WEBP rasm yuklash mumkin!")
            if getattr(f, "size", 0) > 3 * 1024 * 1024:
                raise forms.ValidationError("Rasm hajmi 3 MB dan oshmasligi kerak!")
        return f


class TurnstileDeviceForm(forms.ModelForm):
    """Turniket apparatini qo'shish va tahrirlash formasi."""

    class Meta:
        model = TurnstileDevice
        fields = [
            "name", "name_ru", "ip_address", "port", "username", "password",
            "direction", "door_number", "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Masalan: Asosiy kirish turniketi"}),
            "name_ru": forms.TextInput(attrs={"class": "form-control", "placeholder": "Например: Главный турникет (вход)"}),
            "ip_address": forms.TextInput(attrs={"class": "form-control", "placeholder": "192.168.1.10"}),
            "port": forms.NumberInput(attrs={"class": "form-control", "placeholder": "80"}),
            "username": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "admin",
                "autocomplete": "off",
                "readonly": "readonly",
                "onfocus": "this.removeAttribute('readonly');",
            }),
            "password": forms.PasswordInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Turniket paroli",
                    "autocomplete": "new-password",
                    "readonly": "readonly",
                    "onfocus": "this.removeAttribute('readonly');",
                },
                render_value=True,
            ),
            "direction": forms.Select(attrs={"class": "form-select"}),
            "door_number": forms.NumberInput(attrs={"class": "form-control", "placeholder": "1"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def clean_ip_address(self):
        return (self.cleaned_data.get("ip_address") or "").strip()

    def clean_username(self):
        return (self.cleaned_data.get("username") or "").strip()


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = ["name", "name_ru"]
        widgets = {
            "name": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Bo'lim nomini kiriting",
            }),
            "name_ru": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Название отдела (напр.: Бухгалтерия)",
            }),
        }





class AccessLogForm(forms.ModelForm):
    """Qo'lda kirish/chiqish yozuvi qo'shish yoki tahrirlash."""

    class Meta:
        model = AccessLog
        fields = ["action", "timestamp", "note"]
        widgets = {
            "action": forms.Select(attrs={"class": "form-select"}),
            "timestamp": forms.DateTimeInput(
                attrs={"class": "form-control", "type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
            "note": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Izoh (ixtiyoriy)",
            }),
        }


from django.contrib.auth.models import User
from .models import UserProfile


class UserCreateForm(forms.ModelForm):
    """Admin tomonidan yangi foydalanuvchi va uning rolini yaratish formasi."""

    role = forms.ChoiceField(
        choices=UserProfile.ROLE_CHOICES,
        label="Foydalanuvchi roli",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    password = forms.CharField(
        label="Parol",
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Yangi parol kiriting"}),
    )
    first_name = forms.CharField(
        label="F.I.O. (Ism va familiya)",
        required=True,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Masalan: Alisher Vohidov"}),
    )

    class Meta:
        model = User
        fields = ["username", "first_name", "email", "password", "is_active"]
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control", "placeholder": "Login (username)"}),
            "email": forms.EmailInput(attrs={"class": "form-control", "placeholder": "email@tashkilot.uz"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class UserEditForm(forms.ModelForm):
    """Mavjud foydalanuvchi ma'lumotlari va rolini tahrirlash formasi."""

    role = forms.ChoiceField(
        choices=UserProfile.ROLE_CHOICES,
        label="Foydalanuvchi roli",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    new_password = forms.CharField(
        label="Yangi parol (agar o'zgartirmoqchi bo'lsangiz)",
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "Bo'sh qoldirilsa, eski parol o'zgarmaydi"}),
    )
    first_name = forms.CharField(
        label="F.I.O. (Ism va familiya)",
        required=True,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )

    class Meta:
        model = User
        fields = ["first_name", "email", "is_active"]
        widgets = {
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class TelegramBotSettingsForm(forms.ModelForm):
    """Telegram Bot xabarnomalarini sozlash formasi."""

    class Meta:
        model = TelegramBotSettings
        fields = [
            "is_enabled",
            "bot_token",
            "chat_ids",
            "notify_entry",
            "notify_exit",
            "notify_late_only",
            "notify_manual",
            "include_department",
            "include_device",
            "send_photo",
            "notify_unknown_persons",
            "sync_interval_seconds",
            "daily_report_enabled",
            "daily_report_time",
            "monthly_report_enabled",
            "monthly_report_day",
        ]
        widgets = {
            "is_enabled": forms.CheckboxInput(attrs={"class": "form-check-input", "role": "switch"}),
            "bot_token": forms.TextInput(attrs={
                "class": "form-control font-monospace",
                "placeholder": "1234567890:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
                "autocomplete": "off",
            }),
            "chat_ids": forms.Textarea(attrs={
                "class": "form-control font-monospace",
                "rows": 3,
                "placeholder": "-1001234567890, 987654321",
            }),
            "notify_entry": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "notify_exit": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "notify_late_only": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "notify_manual": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "include_department": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "include_device": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "send_photo": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "notify_unknown_persons": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "sync_interval_seconds": forms.NumberInput(attrs={
                "class": "form-control",
                "min": 5,
                "max": 300,
            }),
            "daily_report_enabled": forms.CheckboxInput(attrs={"class": "form-check-input", "role": "switch"}),
            "daily_report_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "monthly_report_enabled": forms.CheckboxInput(attrs={"class": "form-check-input", "role": "switch"}),
            "monthly_report_day": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 28}),
        }

    def clean_bot_token(self):
        return (self.cleaned_data.get("bot_token") or "").strip()

    def clean_sync_interval_seconds(self):
        val = self.cleaned_data.get("sync_interval_seconds") or 15
        return max(5, min(300, int(val)))

    def clean_monthly_report_day(self):
        val = self.cleaned_data.get("monthly_report_day") or 1
        return max(1, min(28, int(val)))


class OrganizationSettingsForm(forms.ModelForm):
    """Mijoz tashkilot nomi va logotipini sozlash formasi."""

    class Meta:
        model = OrganizationSettings
        fields = ["company_name", "logo", "address", "phone"]
        widgets = {
            "company_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Smart Control"}),
            "logo": forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".png,.jpg,.jpeg,.webp,.svg"}),
            "address": forms.TextInput(attrs={"class": "form-control", "placeholder": "Toshkent sh., ..."}),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "+998 71 000 00 00"}),
        }

    def clean_logo(self):
        f = self.cleaned_data.get("logo")
        if f and hasattr(f, "name"):
            ext = Path(f.name).suffix.lower()
            if ext not in (".png", ".jpg", ".jpeg", ".webp", ".svg"):
                raise forms.ValidationError("Logo uchun faqat PNG, JPG, WEBP yoki SVG ruxsat etiladi!")
            if getattr(f, "size", 0) > 3 * 1024 * 1024:
                raise forms.ValidationError("Logo hajmi 3 MB dan oshmasligi kerak!")
        return f


class HolidayForm(forms.ModelForm):
    """Bayram va dam olish kuni formasi."""

    class Meta:
        model = Holiday
        fields = ["date", "name", "is_recurring"]
        widgets = {
            "date": forms.DateInput(attrs={"class": "form-control", "type": "date", "data-sc-date": "1"}, format="%Y-%m-%d"),
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Masalan: Navro'z bayrami"}),
            "is_recurring": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class EmployeeLeaveForm(forms.ModelForm):
    """Xodim ta'tili, kasallik varaqasi yoki sababli ruxsati formasi."""

    class Meta:
        model = EmployeeLeave
        fields = ["employee", "leave_type", "start_date", "end_date", "note"]
        widgets = {
            "employee": forms.Select(attrs={"class": "form-select"}),
            "leave_type": forms.Select(attrs={"class": "form-select"}),
            "start_date": forms.DateInput(attrs={"class": "form-control", "type": "date", "data-sc-date": "1"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"class": "form-control", "type": "date", "data-sc-date": "1"}, format="%Y-%m-%d"),
            "note": forms.TextInput(attrs={"class": "form-control", "placeholder": "Sabab / buyruq № (ixtiyoriy)"}),
        }

    def clean(self):
        cleaned = super().clean()
        sd = cleaned.get("start_date")
        ed = cleaned.get("end_date")
        if sd and ed and ed < sd:
            raise forms.ValidationError("Tugash sanasi boshlanish sanasidan oldin bo'lishi mumkin emas!")
        return cleaned


class BackupSettingsForm(forms.ModelForm):
    """Ma'lumotlar bazasi zaxira nusxa sozlamalari formasi."""

    class Meta:
        model = BackupSettings
        fields = ["is_enabled", "backup_dir", "backup_time", "keep_count", "send_to_telegram"]
        widgets = {
            "is_enabled": forms.CheckboxInput(attrs={"class": "form-check-input", "role": "switch"}),
            "backup_dir": forms.TextInput(attrs={
                "class": "form-control font-monospace",
                "placeholder": r"Masalan: D:\SmartControl_Backups (bo'sh qoldirilsa: dastur papkasi\backups)",
            }),
            "backup_time": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "keep_count": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 365}),
            "send_to_telegram": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def clean_backup_dir(self):
        return (self.cleaned_data.get("backup_dir") or "").strip()

    def clean_keep_count(self):
        val = self.cleaned_data.get("keep_count") or 14
        return max(1, min(365, int(val)))


