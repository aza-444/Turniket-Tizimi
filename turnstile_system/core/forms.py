"""Django formalar — xodim, bo'lim, davomat to'g'irlash."""

from django import forms
from .models import Employee, Department, AccessLog, TurnstileDevice, WorkSchedule, TelegramBotSettings


class WorkScheduleForm(forms.ModelForm):
    """Ish jadvali va smenani sozlash formasi."""

    class Meta:
        model = WorkSchedule
        fields = [
            "name", "work_start", "work_end", "lunch_start", "lunch_end",
            "late_tolerance_minutes", "early_leave_tolerance_minutes",
            "is_default", "description",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Masalan: Standart smena (09:00 - 18:00)"}),
            "work_start": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "work_end": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "lunch_start": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "lunch_end": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "late_tolerance_minutes": forms.NumberInput(attrs={"class": "form-control", "placeholder": "15"}),
            "early_leave_tolerance_minutes": forms.NumberInput(attrs={"class": "form-control", "placeholder": "15"}),
            "is_default": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "description": forms.TextInput(attrs={"class": "form-control", "placeholder": "Jadval haqida qisqacha izoh"}),
        }


class EmployeeForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = [
            "tab_number", "full_name", "department", "schedule", "position",
            "phone", "card_uid", "is_active", "work_start", "work_end",
            "lunch_start", "lunch_end",
        ]
        widgets = {
            "tab_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "001"}),
            "full_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Ism Familiya"}),
            "department": forms.Select(attrs={"class": "form-select"}),
            "schedule": forms.Select(attrs={"class": "form-select"}),
            "position": forms.TextInput(attrs={"class": "form-control", "placeholder": "Dasturchi"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "+998 90 123 45 67"}),
            "card_uid": forms.TextInput(attrs={"class": "form-control", "placeholder": "Karta UID"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "work_start": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "work_end": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
            "lunch_start": forms.TimeInput(attrs={"class": "form-control", "type": "time"}, format="%H:%M"),
        }


class TurnstileDeviceForm(forms.ModelForm):
    """Turniket apparatini qo'shish va tahrirlash formasi."""

    class Meta:
        model = TurnstileDevice
        fields = [
            "name", "ip_address", "port", "username", "password",
            "direction", "door_number", "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Masalan: Asosiy kirish turniketi"}),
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
        fields = ["name"]
        widgets = {
            "name": forms.TextInput(attrs={
                "class": "form-control",
                "placeholder": "Bo'lim nomini kiriting",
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
            "sync_interval_seconds",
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
            "sync_interval_seconds": forms.NumberInput(attrs={
                "class": "form-control",
                "min": 5,
                "max": 300,
            }),
        }

    def clean_bot_token(self):
        return (self.cleaned_data.get("bot_token") or "").strip()

    def clean_sync_interval_seconds(self):
        val = self.cleaned_data.get("sync_interval_seconds") or 15
        return max(5, min(300, int(val)))


