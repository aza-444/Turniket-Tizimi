"""
Turniket Tizimi — Mustaqil Windows (.exe) ishga tushiruvchi va fon xizmati.

Rejimlar:
  TurniketTizimi.exe                -> Serverni ishga tushiradi va brauzerda ochadi (yoki allaqachon ishlayotgan bo'lsa brauzerni ochadi)
  TurniketTizimi.exe --background   -> Yashirin fon xizmati sifatida ishga tushiradi (Windows yuklanganda)
  TurniketTizimi.exe --install      -> C:\TurniketTizimi ga o'rnatadi, Windows yonganda avto-start (SYSTEM) qo'shadi va ishga tushiradi
  TurniketTizimi.exe --uninstall    -> Avto-start xizmatini o'chiradi
"""

import ctypes
import logging
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

PORT = int(os.environ.get("TURNSTILE_PORT", "8008"))
INSTALL_DIR = Path(os.environ.get("TURNSTILE_INSTALL_DIR", r"C:\TurniketTizimi"))
TASK_NAME = "TurniketTizimiServer"

IS_FROZEN = getattr(sys, "frozen", False)
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
APP_DATA_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent


def setup_logging() -> logging.Logger:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    log_dir = APP_DATA_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "turniket_tizimi.log"

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    file_handler = RotatingFileHandler(
        log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    root_logger.addHandler(file_handler)

    return logging.getLogger("TurniketLauncher")


def is_port_open(port: int = PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.8)
        return s.connect_ex(("127.0.0.1", port)) == 0


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def ensure_database(logger: logging.Logger):
    """DB mavjud bo'lmasa seed nusxasidan yaratadi, migratsiya va boshlang'ich sozlamalarni tekshiradi."""
    db_path = APP_DATA_DIR / "db.sqlite3"
    seed_db = BUNDLE_DIR / "seed_db.sqlite3"

    if not db_path.exists() and seed_db.exists():
        logger.info("Boshlang'ich ma'lumotlar bazasi ko'chirilmoqda...")
        shutil.copy2(seed_db, db_path)

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "turnstile_project.settings")
    os.environ["TURNSTILE_AUTOSYNC"] = "1"

    import django
    django.setup()

    from django.core.management import call_command
    call_command("migrate", interactive=False, verbosity=0)

    # Agar baza bo'sh bo'lsa boshlang'ich admin, ish jadvali va turniketlarni yaratish
    from django.contrib.auth.models import User
    from core.models import UserProfile, WorkSchedule, TurnstileDevice

    if not WorkSchedule.objects.exists():
        WorkSchedule.objects.create(
            name="Standart rejim (09:00 - 18:00)",
            work_start="09:00",
            work_end="18:00",
            lunch_start="13:00",
            lunch_end="14:00",
            late_tolerance_minutes=15,
            early_leave_tolerance_minutes=15,
            is_default=True,
        )

    if not User.objects.exists():
        admin_user = User.objects.create_superuser("admin", "admin@example.com", "admin123")
        UserProfile.objects.get_or_create(user=admin_user, defaults={"role": "admin"})

    if not TurnstileDevice.objects.exists():
        default_dev_pw = os.environ.get("TURNSTILE_PASSWORD", "")
        TurnstileDevice.objects.create(
            name="Kirish Terminali (DS-K1T671M)",
            ip_address="192.168.1.10",
            port=80,
            username="admin",
            password=default_dev_pw,
            direction="KIRISH",
            is_active=True,
        )
        TurnstileDevice.objects.create(
            name="Chiqish Terminali (DS-K1T331)",
            ip_address="192.168.1.11",
            port=80,
            username="admin",
            password=default_dev_pw,
            direction="CHIQISH",
            is_active=True,
        )


def create_desktop_shortcut():
    """Ish stolida tezkor kirish yorlig'ini yaratadi."""
    desktop = Path(os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop"))
    if not desktop.exists():
        desktop = Path.home() / "Desktop"
    if desktop.exists():
        url_file = desktop / "Turniket Tizimi.url"
        url_file.write_text(
            f"[InternetShortcut]\nURL=http://127.0.0.1:{PORT}/\nIconIndex=0\n",
            encoding="utf-8",
        )


def install_service(logger: logging.Logger, silent: bool = False):
    """Tizimni C:\\TurniketTizimi ga o'rnatib, Windows yonganda avto-start xizmatini sozlaydi."""
    if not is_admin() and IS_FROZEN:
        # Administrator huquqi bilan qayta ishga tushirish va tugashini kutish (IExpress temp papkasini o'chirib yubormasligi uchun)
        args_list = " ".join(sys.argv[1:])
        subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f'Start-Process -FilePath "{sys.executable}" -ArgumentList "{args_list}" -Verb RunAs -Wait',
            ],
            capture_output=True,
        )
        return

    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    target_exe = INSTALL_DIR / "TurniketTizimi.exe"

    # Oldin ishlayotgan eski jarayonni to'xtatish (o'z PID imizdan tashqari)
    my_pid = os.getpid()
    stop_ps = f"""
Stop-ScheduledTask -TaskName "{TASK_NAME}" -ErrorAction SilentlyContinue
Get-Process -Name "TurniketTizimi" -ErrorAction SilentlyContinue | Where-Object {{ $_.Id -ne {my_pid} }} | Stop-Process -Force -ErrorAction SilentlyContinue
Get-NetTCPConnection -LocalPort {PORT} -State Listen -ErrorAction SilentlyContinue | ForEach-Object {{
    if ($_.OwningProcess -ne {my_pid}) {{ Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }}
}}
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", stop_ps], capture_output=True)

    if IS_FROZEN:
        current_exe = Path(sys.executable).resolve()
        if current_exe != target_exe.resolve():
            time.sleep(0.8)
            shutil.copy2(current_exe, target_exe)

    # DB ni ko'chirish (agar C:\TurniketTizimi\db.sqlite3 hali yo'q bo'lsa!)
    target_db = INSTALL_DIR / "db.sqlite3"
    local_db = APP_DATA_DIR / "db.sqlite3"
    seed_db = BUNDLE_DIR / "seed_db.sqlite3"
    if not target_db.exists():
        if local_db.exists():
            shutil.copy2(local_db, target_db)
        elif seed_db.exists():
            shutil.copy2(seed_db, target_db)

    exe_to_run = str(target_exe) if IS_FROZEN else sys.executable
    arg_to_run = "--background" if IS_FROZEN else f'"{Path(__file__).resolve()}" --background'

    # Windows Task Scheduler: kompyuter yonganda (login bo'lishidan oldin) avto-start + xatoda qayta ishga tushirish
    ps_script = f"""
$Action = New-ScheduledTaskAction -Execute "{exe_to_run}" -Argument '{arg_to_run}' -WorkingDirectory "{INSTALL_DIR}"
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\\SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$Settings = New-ScheduledTaskSettingsSet -Hidden -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Unregister-ScheduledTask -TaskName "{TASK_NAME}" -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName "{TASK_NAME}" -Action $Action -Trigger $Trigger -Principal $Principal -Settings $Settings -Force | Out-Null
Start-ScheduledTask -TaskName "{TASK_NAME}"
"""
    res = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        logger.error("ScheduledTask yaratishda xatolik: %s", res.stderr)
    else:
        logger.info("Windows avto-start xizmati muvaffaqiyatli o'rnatildi: %s", TASK_NAME)

    # Windows Firewall port 8008 ruxsati
    subprocess.run(
        [
            "netsh", "advfirewall", "firewall", "add", "rule",
            f"name=TurniketTizimi {PORT}", "dir=in", "action=allow",
            "protocol=TCP", f"localport={PORT}",
        ],
        capture_output=True,
    )

    create_desktop_shortcut()

    # Server tayyor bo'lishini kutib, brauzerni ochish
    for _ in range(15):
        if is_port_open(PORT):
            break
        time.sleep(0.5)

    if not silent:
        webbrowser.open(f"http://127.0.0.1:{PORT}/")
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                f"Turniket Tizimi muvaffaqiyatli o'rnatildi!\n\n"
                f"Manzil: http://127.0.0.1:{PORT}/\n"
                f"Joylashuv: {INSTALL_DIR}\n"
                f"Kompyuter yonganda avtomatik ishga tushadi.",
                "Turniket Tizimi",
                0x40,
            )
        except Exception:
            pass


def uninstall_service(logger: logging.Logger):
    if not is_admin() and IS_FROZEN:
        ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, "--uninstall", None, 1)
        return

    ps_script = f"""
Stop-ScheduledTask -TaskName "{TASK_NAME}" -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName "{TASK_NAME}" -Confirm:$false -ErrorAction SilentlyContinue
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True)
    subprocess.run(
        ["netsh", "advfirewall", "firewall", "delete", "rule", f"name=TurniketTizimi {PORT}"],
        capture_output=True,
    )
    logger.info("Avto-start xizmati o'chirildi.")


def run_server(background: bool = False):
    logger = setup_logging()

    if is_port_open(PORT):
        logger.info("Server allaqachon %s portda ishlayapti.", PORT)
        if not background:
            webbrowser.open(f"http://127.0.0.1:{PORT}/")
        return

    try:
        ensure_database(logger)
    except Exception as e:
        logger.exception("Ma'lumotlar bazasini tayyorlashda xatolik: %s", e)
        raise

    from django.core.wsgi import get_wsgi_application
    from waitress import serve

    application = get_wsgi_application()

    if not background:
        def _open_browser():
            for _ in range(20):
                if is_port_open(PORT):
                    webbrowser.open(f"http://127.0.0.1:{PORT}/")
                    return
                time.sleep(0.4)

        threading.Thread(target=_open_browser, daemon=True).start()

    logger.info("Turniket Tizimi Waitress WSGI serveri http://0.0.0.0:%s da ishga tushdi.", PORT)
    serve(application, host="0.0.0.0", port=PORT, threads=8, connection_limit=200)


def main():
    args = sys.argv[1:]
    if "--install" in args:
        logger = setup_logging()
        install_service(logger, silent="--silent" in args)
    elif "--uninstall" in args:
        logger = setup_logging()
        uninstall_service(logger)
    elif "--background" in args:
        run_server(background=True)
    else:
        run_server(background=False)


if __name__ == "__main__":
    main()
