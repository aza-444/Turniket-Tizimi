from django.contrib import admin
from .models import Department, Employee, AccessLog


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
    list_display = ["employee", "action", "timestamp", "is_manual"]
    list_filter = ["action", "is_manual", "timestamp"]
    search_fields = ["employee__full_name"]
    date_hierarchy = "timestamp"
