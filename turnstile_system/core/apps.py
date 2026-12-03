import os
import sys
from django.apps import AppConfig
from django.db.backends.signals import connection_created


def _enable_sqlite_wal(sender, connection, **kwargs):
    if connection.vendor == "sqlite":
        cursor = connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Turniket tizimi"

    def ready(self):
        connection_created.connect(_enable_sqlite_wal, dispatch_uid="core_sqlite_wal")

        # Testlar vaqtida orqa fon threadi xalaqit bermasligi uchun
        if "test" in sys.argv:
            return

        is_runserver = "runserver" in sys.argv
        is_main_worker = os.environ.get("RUN_MAIN") == "true" or not is_runserver
        explicit_autosync = os.environ.get("TURNSTILE_AUTOSYNC") == "1"

        if explicit_autosync or (is_main_worker and (is_runserver or "wsgi" in sys.argv or "asgi" in sys.argv)):
            try:
                from .hikvision_service import start_background_auto_sync
                # Har 60 soniyada turniketlardan avtomatik olish
                start_background_auto_sync(interval_seconds=60)
            except Exception:
                pass
