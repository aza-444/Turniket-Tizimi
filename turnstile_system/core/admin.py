from django.contrib import admin
from .models import (
    Department,
    Employee,
    AccessLog,
    TurnstileDevice,
    WorkSchedule,
    TelegramBotSettings,
    OrganizationSettings,
    Holiday,
    EmployeeLeave,
    BackupSettings,
    AuditLog,
    LicenseSettings,
    UnknownAccessEvent,
)


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ["name"]
    search_fields = ["name"]


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ["tab_number", "full_name", "department", "position", "card_uid", "is_active"]
    list_filter = ["is_active", "department"]
    search_fields = ["full_name", "tab_number", "card_uid"]


@admin.register(AccessLog)
class AccessLogAdmin(admin.ModelAdmin):
    list_display = ["employee", "device", "action", "timestamp", "is_manual"]
    list_filter = ["action", "is_manual", "device", "timestamp"]
    search_fields = ["employee__full_name", "employee__tab_number"]
    date_hierarchy = "timestamp"


@admin.register(TurnstileDevice)
class TurnstileDeviceAdmin(admin.ModelAdmin):
    list_display = ["name", "ip_address", "port", "direction", "is_active", "last_status"]


@admin.register(WorkSchedule)
class WorkScheduleAdmin(admin.ModelAdmin):
    list_display = ["name", "work_start", "work_end", "work_days", "is_default"]


@admin.register(TelegramBotSettings)
class TelegramBotSettingsAdmin(admin.ModelAdmin):
    list_display = ["is_enabled", "notify_entry", "notify_exit", "total_sent", "last_sent_at"]


@admin.register(OrganizationSettings)
class OrganizationSettingsAdmin(admin.ModelAdmin):
    list_display = ["company_name", "phone", "updated_at"]


@admin.register(Holiday)
class HolidayAdmin(admin.ModelAdmin):
    list_display = ["date", "name", "is_recurring"]
    list_filter = ["is_recurring"]


@admin.register(EmployeeLeave)
class EmployeeLeaveAdmin(admin.ModelAdmin):
    list_display = ["employee", "leave_type", "start_date", "end_date"]
    list_filter = ["leave_type"]


@admin.register(BackupSettings)
class BackupSettingsAdmin(admin.ModelAdmin):
    list_display = ["is_enabled", "backup_dir", "backup_time", "keep_count", "last_backup_at"]


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ["created_at", "username", "action", "model_name", "object_repr", "ip_address"]
    list_filter = ["action", "model_name"]
    search_fields = ["username", "object_repr", "details"]


@admin.register(LicenseSettings)
class LicenseSettingsAdmin(admin.ModelAdmin):
    list_display = ["licensed_to", "hwid", "is_active", "expires_at", "max_employees", "installed_at"]


@admin.register(UnknownAccessEvent)
class UnknownAccessEventAdmin(admin.ModelAdmin):
    list_display = ["timestamp", "device", "reason", "card_no", "event_minor", "notified_telegram"]
    list_filter = ["notified_telegram", "device"]
