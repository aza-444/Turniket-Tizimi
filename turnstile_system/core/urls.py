"""Core app URL patterns."""

from django.urls import path
from . import views

urlpatterns = [
    # Dashboard
    path("", views.dashboard, name="dashboard"),

    # Xodimlar
    path("employees/", views.employee_list, name="employee_list"),
    path("employees/create/", views.employee_create, name="employee_create"),
    path("employees/<int:pk>/", views.employee_detail, name="employee_detail"),
    path("employees/<int:pk>/photo/", views.employee_photo_view, name="employee_photo"),
    path("employees/<int:pk>/photo/refresh/", views.employee_refresh_photo_view, name="employee_refresh_photo"),
    path("employees/<int:pk>/edit/", views.employee_edit, name="employee_edit"),
    path("employees/<int:pk>/delete/", views.employee_delete, name="employee_delete"),
    path("employees/<int:pk>/push-turnstiles/", views.employee_push_turnstiles_view, name="employee_push_turnstiles"),

    # Turniket
    path("turnstile/", views.turnstile_page, name="turnstile_page"),
    path("turnstiles/", views.turnstile_device_list, name="turnstile_device_list"),
    path("turnstiles/create/", views.turnstile_device_create, name="turnstile_device_create"),
    path("turnstiles/<int:pk>/edit/", views.turnstile_device_edit, name="turnstile_device_edit"),
    path("turnstiles/<int:pk>/delete/", views.turnstile_device_delete, name="turnstile_device_delete"),
    path("turnstiles/<int:pk>/control/", views.turnstile_remote_control_view, name="turnstile_remote_control"),
    path("turnstiles/<int:pk>/sync/", views.turnstile_sync_device_view, name="turnstile_sync_device"),
    path("turnstiles/<int:pk>/sync-time/", views.turnstile_sync_time_view, name="turnstile_sync_time"),
    path("turnstiles/<int:pk>/test/", views.turnstile_test_connection_view, name="turnstile_test_connection"),
    path("turnstiles/sync-all-logs/", views.turnstile_sync_all_logs_view, name="turnstile_sync_all_logs"),
    path("api/scan/", views.scan_card, name="scan_card"),
    path("api/quick-register/", views.quick_register, name="quick_register"),
    path("api/departments/", views.api_departments, name="api_departments"),
    path("api/sync-turnstiles/", views.api_sync_turnstiles, name="api_sync_turnstiles"),
    path("api/sync-status/", views.api_sync_status, name="api_sync_status"),
    path("api/ivms/event/", views.ivms_event_webhook, name="ivms_event_webhook"),

    # Kirish/Chiqish jurnali
    path("logs/", views.access_log_list, name="access_log_list"),
    path("logs/export/excel/", views.access_logs_export_excel, name="access_logs_export_excel"),
    path("logs/export/pdf/", views.access_logs_export_pdf, name="access_logs_export_pdf"),
    path("logs/import/excel/", views.access_logs_import_excel, name="access_logs_import_excel"),

    # Ish vaqti to'g'irlash
    path("attendance/<int:pk>/edit/", views.attendance_edit, name="attendance_edit"),
    path("attendance/<int:pk>/add/", views.attendance_add, name="attendance_add"),
    path("attendance/<int:pk>/update/<int:log_id>/", views.attendance_update, name="attendance_update"),
    path("attendance/<int:pk>/delete/<int:log_id>/", views.attendance_delete_log, name="attendance_delete_log"),

    # Hisobotlar va T-13 Tabel
    path("reports/", views.reports, name="reports"),
    path("reports/export/excel/", views.reports_export_excel, name="reports_export_excel"),
    path("reports/export/pdf/", views.reports_export_pdf, name="reports_export_pdf"),
    path("reports/timesheet-t13/", views.timesheet_t13_view, name="timesheet_t13"),
    path("reports/timesheet-t13/salary/<int:pk>/", views.timesheet_t13_update_salary_view, name="timesheet_t13_update_salary"),
    path("reports/timesheet-t13/export/excel/", views.timesheet_t13_export_excel, name="timesheet_t13_export_excel"),
    path("reports/timesheet-t13/export/pdf/", views.timesheet_t13_export_pdf, name="timesheet_t13_export_pdf"),

    # Audit, Litsenziya va Yangilanishlar
    path("audit-logs/", views.audit_log_list_view, name="audit_log_list"),
    path("license/", views.license_settings_view, name="license_settings"),
    path("settings/updates/", views.system_update_view, name="system_update"),
    path("settings/updates/install/", views.system_update_install_view, name="system_update_install"),
    path("settings/updates/status/", views.system_update_status_view, name="system_update_status"),

    # Telegram Bot sozlamalari
    path("telegram-settings/", views.telegram_settings_view, name="telegram_settings"),
    path("telegram-settings/test/", views.telegram_test_view, name="telegram_test"),
    path("telegram-settings/discover-chats/", views.telegram_discover_chats_view, name="telegram_discover_chats"),
    path("telegram-settings/send-daily-report/", views.telegram_send_daily_report_view, name="telegram_send_daily_report"),
    path("telegram-settings/send-monthly-report/", views.telegram_send_monthly_report_view, name="telegram_send_monthly_report"),

    # Tashkilot & Logo, Bayramlar & Ta'tillar, Zaxira nusxa (Backup)
    path("organization/logo/", views.organization_logo_view, name="organization_logo"),
    path("settings/organization/", views.organization_settings_view, name="organization_settings"),
    path("holidays-leaves/", views.holidays_leaves_view, name="holidays_leaves"),
    path("holidays/create/", views.holiday_create_view, name="holiday_create"),
    path("holidays/<int:pk>/delete/", views.holiday_delete_view, name="holiday_delete"),
    path("leaves/create/", views.leave_create_view, name="leave_create"),
    path("leaves/<int:pk>/delete/", views.leave_delete_view, name="leave_delete"),
    path("settings/backup/", views.backup_settings_view, name="backup_settings"),
    path("settings/backup/run-now/", views.backup_run_now_view, name="backup_run_now"),
    path("settings/backup/download/<str:filename>/", views.backup_download_view, name="backup_download"),
    path("settings/backup/delete/<str:filename>/", views.backup_delete_view, name="backup_delete"),

    # Bo'limlar
    path("departments/", views.department_list, name="department_list"),
    path("departments/create/", views.department_create, name="department_create"),
    path("departments/<int:pk>/delete/", views.department_delete, name="department_delete"),

    # Autentifikatsiya
    path("login/", views.user_login, name="login"),
    path("logout/", views.user_logout, name="logout"),
    path("change-password/", views.change_password_view, name="change_password"),

    # Foydalanuvchilar va Rollar (Faqat Admin)
    path("users/", views.user_list, name="user_list"),
    path("users/create/", views.user_create, name="user_create"),
    path("users/<int:pk>/edit/", views.user_edit, name="user_edit"),
    path("users/<int:pk>/delete/", views.user_delete, name="user_delete"),

    # Ish jadvallari va Smenalar
    path("schedules/", views.work_schedule_list, name="work_schedule_list"),
    path("schedules/create/", views.work_schedule_create, name="work_schedule_create"),
    path("schedules/<int:pk>/edit/", views.work_schedule_edit, name="work_schedule_edit"),
    path("schedules/<int:pk>/delete/", views.work_schedule_delete, name="work_schedule_delete"),

    # Tilni o'zgartirish (O'zbekcha / Ruscha)
    path("set-language/", views.set_language_view, name="set_language"),
]
