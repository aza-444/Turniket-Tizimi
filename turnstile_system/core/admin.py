from django.contrib import admin
from .models import Department, Employee, AccessLog, TurnstileDevice, WorkSchedule, TelegramBotSettings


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
    list_display = ["name", "work_start", "work_end", "is_default"]


@admin.register(TelegramBotSettings)
class TelegramBotSettingsAdmin(admin.ModelAdmin):
    list_display = ["is_enabled", "notify_entry", "notify_exit", "total_sent", "last_sent_at"]
