"""
Turniket Tizimi — Mustaqil Windows (.exe) ishga tushiruvchi va fon xizmati.

Rejimlar:
  TurniketTizimi.exe                -> Serverni ishga tushiradi va brauzerda ochadi (yoki allaqachon ishlayotgan bo'lsa brauzerni ochadi)
  TurniketTizimi.exe --background   -> Yashirin fon xizmati sifatida ishga tushiradi (Windows yuklanganda)
  TurniketTizimi.exe --install      -> Jonli jarayon oynasi bilan C:\TurniketTizimi ga o'rnatadi va avto-startni yoqadi
  TurniketTizimi.exe --uninstall    -> Avto-start xizmatini o'chiradi
"""

import csv
import ctypes
import logging
import os
import queue
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import winreg
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

PORT = int(os.environ.get("TURNSTILE_PORT", "8008"))
INSTALL_DIR = Path(os.environ.get("TURNSTILE_INSTALL_DIR", r"C:\TurniketTizimi"))
TASK_NAME = "TurniketTizimiServer"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200

IS_FROZEN = getattr(sys, "frozen", False)
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
APP_DATA_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent


def _decode_bytes(data: bytes) -> str:
    if not data:
        return ""
    try:
        return data.decode("utf-8")
    except Exception:
        pass
    for enc in ("oem", "cp866", "mbcs", "cp1251"):
        try:
            text = data.decode(enc)
            if enc in ("oem", "cp866") and any("\u2500" <= ch <= "\u259f" for ch in text):
                continue
            return text
        except Exception:
            continue
    return data.decode("utf-8", errors="replace")


def _run_quiet(cmd) -> Tuple[int, str, str]:
    """GUI (--noconsole) jarayonidan konsolsiz xavfsiz buyruq bajarish."""
    res = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    return res.returncode, _decode_bytes(res.stdout).strip(), _decode_bytes(res.stderr).strip()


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
    want_autosync = os.environ.get("TURNSTILE_AUTOSYNC", "1") != "0"
    # Migratsiyalar tugamaguncha CoreConfig.ready() avto-sinxronizatsiyani boshlamasligi kerak
    os.environ["TURNSTILE_AUTOSYNC"] = "0"

    import django
    django.setup()

    from django.core.management import call_command
    call_command("migrate", interactive=False, verbosity=0)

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
        UserProfile.objects.update_or_create(
            user=admin_user,
            defaults={"role": "admin", "must_change_password": True},
        )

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

    if want_autosync:
        os.environ["TURNSTILE_AUTOSYNC"] = "1"
        from core.hikvision_service import start_background_auto_sync
        start_background_auto_sync(interval_seconds=60)


def create_desktop_shortcut():
    """Ish stolida tezkor kirish yorlig'ini yaratadi."""
    desktop = Path(os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop"))
    if not desktop.exists():
        desktop = Path.home() / "Desktop"
    if desktop.exists():
        icon_file = INSTALL_DIR / "TurniketTizimi.exe"
        url_file = desktop / "Smart Control.url"
        url_file.write_text(
            f"[InternetShortcut]\nURL=http://127.0.0.1:{PORT}/\nIconFile={icon_file}\nIconIndex=0\n",
            encoding="utf-8",
        )


def _remove_desktop_shortcut():
    """Ish stolidagi Smart Control / Turniket Tizimi yorliqlarini o'chiradi."""
    for desktop in (
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
        Path.home() / "Desktop",
    ):
        for fname in ("Smart Control.url", "Turniket Tizimi.url"):
            try:
                url_file = desktop / fname
                if url_file.exists():
                    url_file.unlink()
            except Exception:
                pass


_UNINSTALL_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\TurniketTizimi"


def _register_windows_uninstaller(target_exe: Path) -> Optional[str]:
    """Windows 'Apps & Features' / 'Программы и компоненты' ro'yxatiga o'chirish yozuvini qo'shadi."""
    for hive, hive_name in ((winreg.HKEY_LOCAL_MACHINE, "HKLM"), (winreg.HKEY_CURRENT_USER, "HKCU")):
        try:
            with winreg.CreateKeyEx(hive, _UNINSTALL_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "Smart Control (Turniket Tizimi)")
                winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, "Aziz B")
                winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, "2.0")
                winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(INSTALL_DIR))
                winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, f'"{target_exe}" --uninstall')
                winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(target_exe))
                winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
                winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)
            return hive_name
        except Exception:
            continue
    return None


def _unregister_windows_uninstaller():
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            winreg.DeleteKey(hive, _UNINSTALL_REG_PATH)
        except Exception:
            pass


def _write_registry_autostart(exe_cmd: str) -> Optional[str]:
    """Windows Registry Run kalitiga avto-start yozadi (HKLM yoki HKCU)."""
    for hive, hive_name in ((winreg.HKEY_LOCAL_MACHINE, "HKLM"), (winreg.HKEY_CURRENT_USER, "HKCU")):
        try:
            key = winreg.CreateKeyEx(
                hive,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE,
            )
            with key:
                winreg.SetValueEx(key, TASK_NAME, 0, winreg.REG_SZ, exe_cmd)
            return hive_name
        except Exception:
            continue
    return None


def _remove_registry_autostart():
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(
                hive,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.DeleteValue(key, TASK_NAME)
        except Exception:
            pass


def _task_exists() -> bool:
    rc, _, _ = _run_quiet(["schtasks.exe", "/Query", "/TN", TASK_NAME])
    return rc == 0


def _query_process_image_path(pid: int) -> str:
    """Jarayon PID bo'yicha to'liq exe yo'lini qaytaradi (SYSTEM jarayonlari uchun ham ishlaydi)."""
    if os.name != "nt":
        return ""
    try:
        import ctypes.wintypes as wt

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ""
        try:
            buf_len = wt.DWORD(1024)
            buf = ctypes.create_unicode_buffer(1024)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
                return buf.value.lower()
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass
    return ""


def _stop_existing_install_processes(port: int, install_dir: Path):
    """Eski TurniketTizimi jarayonlarini, Task Scheduler vazifasini va port bandligini to'xtatadi."""
    _run_quiet(["schtasks.exe", "/Change", "/TN", TASK_NAME, "/DISABLE"])
    _run_quiet(["schtasks.exe", "/End", "/TN", TASK_NAME])

    skip_pids = {os.getpid(), os.getppid()}
    install_prefix = str(install_dir).rstrip("\\/").lower()
    pids_to_kill = set()

    # 1. tasklist CSV orqali barcha TurniketTizimi.exe jarayonlarini tekshirish
    rc_tl, out_tl, _ = _run_quiet(
        ["tasklist.exe", "/FI", "IMAGENAME eq TurniketTizimi.exe", "/FO", "CSV", "/NH"]
    )
    if rc_tl == 0 and out_tl:
        for row in csv.reader(out_tl.splitlines()):
            if len(row) >= 2 and row[1].strip().isdigit():
                pid = int(row[1].strip())
                if pid in skip_pids:
                    continue
                img = _query_process_image_path(pid)
                if not img or img.startswith(install_prefix):
                    pids_to_kill.add(pid)

    # 2. netstat orqali portni tinglayotgan jarayonlarni topish (barcha Windows tillarida ishlaydi)
    rc_ns, out_ns, _ = _run_quiet(["netstat.exe", "-ano", "-p", "TCP"])
    if rc_ns == 0 and out_ns:
        port_suffix = f":{port}"
        for line in out_ns.splitlines():
            parts = line.split()
            if len(parts) < 5:
                continue
            proto, local_addr, foreign_addr = parts[0].upper(), parts[1], parts[2]
            pid_str = parts[-1]
            state_str = " ".join(parts[3:-1]).upper()
            if proto == "TCP" and local_addr.endswith(port_suffix) and (
                foreign_addr.endswith(":0")
                or "LISTENING" in state_str
                or "ПРОСЛУШИВАНИЕ" in state_str
            ):
                if pid_str.isdigit():
                    pid = int(pid_str)
                    if pid > 0 and pid not in skip_pids:
                        pids_to_kill.add(pid)

    for pid in pids_to_kill:
        _run_quiet(["taskkill.exe", "/F", "/T", "/PID", str(pid)])

    # 3. Qo'shimcha himoya: PowerShell Get-NetTCPConnection orqali portni tozalash
    ps_kill = (
        f"$skip = @({os.getpid()}, {os.getppid()}); "
        f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | "
        f"ForEach-Object {{ if ($skip -notcontains $_.OwningProcess) {{ "
        f"Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }} }}"
    )
    _run_quiet(["powershell", "-NoProfile", "-Command", ps_kill])

    for _ in range(12):
        if not is_port_open(port):
            break
        time.sleep(0.5)


def _replace_target_exe(current_exe: Path, target_exe: Path):
    """Band yoki ochiq fayl bo'lsa ham NTFS rename + os.replace orqali xavfsiz almashtiradi."""
    target_dir = target_exe.parent
    for old_f in target_dir.glob("TurniketTizimi.old.*.exe"):
        try:
            old_f.unlink()
        except Exception:
            pass

    staging = target_dir / "TurniketTizimi.new.exe"
    shutil.copy2(current_exe, staging)

    last_exc = None
    for attempt in range(10):
        try:
            if target_exe.exists():
                try:
                    os.chmod(target_exe, 0o666)
                except Exception:
                    pass
            os.replace(staging, target_exe)
            return
        except (PermissionError, OSError) as exc:
            last_exc = exc
            if target_exe.exists():
                backup = target_dir / f"TurniketTizimi.old.{int(time.time())}.{attempt}.exe"
                try:
                    target_exe.rename(backup)
                    os.replace(staging, target_exe)
                    return
                except Exception as ren_exc:
                    last_exc = ren_exc
            time.sleep(0.5)

    try:
        if staging.exists():
            staging.unlink()
    except Exception:
        pass
    if last_exc is not None:
        raise last_exc


def _clean_child_env() -> dict:
    """O'rnatuvchi jarayonning vaqtinchalik _MEI muhit o'zgaruvchilarini tozalab beradi."""
    env = dict(os.environ)
    for var in ("_MEIPASS2", "TCL_LIBRARY", "TK_LIBRARY", "PYTHONHOME", "PYTHONPATH"):
        env.pop(var, None)
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass and "PATH" in env:
        mei_lower = os.path.normcase(os.path.normpath(str(meipass)))
        parts = [
            p for p in env["PATH"].split(os.pathsep)
            if p and os.path.normcase(os.path.normpath(p)) != mei_lower
        ]
        env["PATH"] = os.pathsep.join(parts)
    return env


def _perform_install_steps(logger: logging.Logger, report: Callable[[int, str], None]):
    """O'rnatishning barcha bosqichlarini aniq tushuntirish bilan bajaradi."""
    _orig_report = report

    def report(pct: int, msg: str):  # noqa: F811 — jurnalni ham C:\TurniketTizimi\logs\install.log ga yozadi
        _orig_report(pct, msg)
        try:
            log_dir = INSTALL_DIR / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / "install.log", "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{pct}%] {msg}\n")
        except Exception:
            pass

    report(10, "[1/6] Eski jarayonlar va 8008-port tekshirilmoqda...")
    _stop_existing_install_processes(PORT, INSTALL_DIR)
    report(20, "  -> Eski jarayonlar tozalandi.")

    report(30, f"[2/6] Dastur fayllari {INSTALL_DIR} papkasiga joylanmoqda...")
    try:
        INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        target_exe = INSTALL_DIR / "TurniketTizimi.exe"
        if IS_FROZEN:
            current_exe = Path(sys.executable).resolve()
            if current_exe != target_exe.resolve():
                _replace_target_exe(current_exe, target_exe)
        report(42, f"  -> Dastur fayli ko'chirildi: {target_exe}")
    except Exception as e:
        raise RuntimeError(f"Dastur faylini {INSTALL_DIR} ga ko'chirib bo'lmadi: {e}") from e

    report(50, "[3/6] Ma'lumotlar bazasi (SQLite) tekshirilmoqda...")
    target_db = INSTALL_DIR / "db.sqlite3"
    local_db = APP_DATA_DIR / "db.sqlite3"
    seed_db = BUNDLE_DIR / "seed_db.sqlite3"
    if not target_db.exists():
        if local_db.exists() and local_db.resolve() != target_db.resolve():
            shutil.copy2(local_db, target_db)
            report(58, "  -> Mavjud ma'lumotlar bazasi ko'chirildi.")
        elif seed_db.exists():
            shutil.copy2(seed_db, target_db)
            report(58, "  -> Boshlang'ich baza (xodimlar va loglar) yaratildi.")
        else:
            report(58, "  -> Yangi bo'sh baza ilk ishga tushishda yaratiladi.")
    else:
        report(58, "  -> Mavjud baza topildi va saqlab qolindi (ma'lumotlar o'chirilmadi).")

    report(65, f"[4/6] Windows avto-start xizmati ({TASK_NAME}) o'rnatilmoqda...")
    exe_to_run = str(target_exe) if IS_FROZEN else sys.executable
    arg_to_run = "--background" if IS_FROZEN else f'"{Path(__file__).resolve()}" --background'
    full_run_cmd = f'"{exe_to_run}" {arg_to_run}'

    task_created = False
    boot_task = False
    task_errors = []

    # 1-usul: Universal XML orqali SYSTEM (S-1-5-18) AtStartup vazifasi (barcha tillardagi Windows'da ishlaydi)
    xml_content = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
    <BootTrigger>
      <Enabled>true</Enabled>
    </BootTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{xml_escape(exe_to_run)}</Command>
      <Arguments>{xml_escape(arg_to_run)}</Arguments>
      <WorkingDirectory>{xml_escape(str(INSTALL_DIR))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""
    tmp_xml = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-16") as tf:
            tf.write(xml_content)
            tmp_xml = tf.name
        rc, out, err = _run_quiet(["schtasks.exe", "/Create", "/TN", TASK_NAME, "/XML", tmp_xml, "/F"])
        if rc == 0 and _task_exists():
            task_created = boot_task = True
            report(74, "  -> Windows SYSTEM avto-start vazifasi (AtStartup + RestartOnFailure) yaratildi va tekshirildi.")
        else:
            task_errors.append(f"1-usul XML/SYSTEM (rc={rc}): {err or out or 'vazifa topilmadi'}")
            report(70, f"  -> 1-usul (XML) ishlamadi: {err or out or 'vazifa topilmadi'}")
    except Exception as e:
        task_errors.append(f"1-usul XML xatosi: {e}")
        report(70, f"  -> 1-usul (XML) ishlamadi: {e}")
    finally:
        if tmp_xml and os.path.exists(tmp_xml):
            try:
                os.unlink(tmp_xml)
            except Exception:
                pass

    # 2-usul: oddiy schtasks ONSTART + SYSTEM (kompyuter yoqilganda, hech kim kirmasa ham)
    if not task_created:
        rc2, out2, err2 = _run_quiet([
            "schtasks.exe", "/Create", "/TN", TASK_NAME, "/TR", full_run_cmd,
            "/SC", "ONSTART", "/RU", "SYSTEM", "/RL", "HIGHEST", "/F",
        ])
        if rc2 == 0 and _task_exists():
            task_created = boot_task = True
            report(74, "  -> Windows SYSTEM avto-start vazifasi (ONSTART) yaratildi va tekshirildi.")
        else:
            task_errors.append(f"2-usul ONSTART (rc={rc2}): {err2 or out2 or 'vazifa topilmadi'}")
            report(71, f"  -> 2-usul (ONSTART) ishlamadi: {err2 or out2 or 'vazifa topilmadi'}")

    # 3-usul: PowerShell ScheduledTasks moduli (S-1-5-18, AtStartup)
    if not task_created:
        ps_reg = (
            f"$a = New-ScheduledTaskAction -Execute '{exe_to_run}' -Argument '{arg_to_run}' -WorkingDirectory '{INSTALL_DIR}'; "
            f"$t = New-ScheduledTaskTrigger -AtStartup; "
            f"$p = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest; "
            f"$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable "
            f"-ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1); "
            f"Register-ScheduledTask -TaskName '{TASK_NAME}' -Action $a -Trigger $t -Principal $p -Settings $s -Force | Out-Null"
        )
        rc3, out3, err3 = _run_quiet(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_reg])
        if _task_exists():
            task_created = boot_task = True
            report(74, "  -> Windows SYSTEM avto-start vazifasi (PowerShell AtStartup) yaratildi va tekshirildi.")
        else:
            task_errors.append(f"3-usul PowerShell (rc={rc3}): {err3 or out3 or 'vazifa topilmadi'}")
            report(72, f"  -> 3-usul (PowerShell) ishlamadi: {(err3 or out3 or 'vazifa topilmadi')[:300]}")

    # 4-usul: Agar SYSTEM vazifasi ruxsat bermasa, foydalanuvchi tizimga kirganda (ONLOGON)
    if not task_created:
        rc4, out4, err4 = _run_quiet([
            "schtasks.exe", "/Create", "/TN", TASK_NAME,
            "/TR", full_run_cmd, "/SC", "ONLOGON", "/RL", "HIGHEST", "/F",
        ])
        if rc4 == 0 and _task_exists():
            task_created = True
            report(74, "  -> Foydalanuvchi tizimga kirganda avto-start vazifasi yaratildi (ONLOGON).")
        else:
            task_errors.append(f"4-usul ONLOGON (rc={rc4}): {err4 or out4 or 'vazifa topilmadi'}")
            report(73, f"  -> 4-usul (ONLOGON) ishlamadi: {err4 or out4 or 'vazifa topilmadi'}")

    # 3-usul: Qo'shimcha himoya — Registry Run kalitiga ham yozib qo'yamiz
    reg_hive = _write_registry_autostart(full_run_cmd)
    if reg_hive:
        report(78, f"  -> Registry ({reg_hive}\\...\\Run) avto-start kaliti qo'shildi.")
    elif not task_created:
        detail = " | ".join(task_errors) or "Ruxsat yetarli emas"
        logger.error("Avto-start xatosi: %s", detail)
        raise RuntimeError(f"Windows avto-startini o'rnatib bo'lmadi: {detail}")
    if not boot_task:
        report(79, "  -> DIQQAT: Kompyuter yoqilganda (tizimga kirmasdan) avto-start sozlanmadi; "
                   "server faqat foydalanuvchi tizimga kirganda ishga tushadi.")

    report(82, f"[5/6] Firewall {PORT}-porti ochilmoqda va Ish stoliga yorliq qo'yilmoqda...")
    rc_fw, out_fw, err_fw = _run_quiet([
        "netsh", "advfirewall", "firewall", "add", "rule",
        f"name=TurniketTizimi {PORT}", "dir=in", "action=allow",
        "protocol=TCP", f"localport={PORT}",
    ])
    if rc_fw != 0:
        report(86, "  -> Ogohlantirish: Firewall qoidasini qo'shib bo'lmadi (mahalliy kirish ishlayveradi).")
    else:
        report(86, f"  -> Firewall {PORT}-porti ochildi.")

    try:
        create_desktop_shortcut()
        report(90, "  -> Ish stoliga 'Turniket Tizimi' yorlig'i yaratildi.")
    except Exception as e:
        report(90, f"  -> Ogohlantirish: Ish stoli yorlig'i yaratilmadi ({e}).")

    try:
        uninstall_bat = INSTALL_DIR / "Ochirish.bat"
        uninstall_bat.write_text(
            '@echo off\r\n"%~dp0TurniketTizimi.exe" --uninstall\r\n',
            encoding="utf-8",
        )
        uninst_hive = _register_windows_uninstaller(target_exe)
        if uninst_hive:
            report(91, f"  -> O'chirish (Ochirish.bat va Windows Apps & Features [{uninst_hive}]) sozlandi.")
    except Exception as e:
        logger.debug("Uninstaller yozishda ogohlantirish: %s", e)

    report(93, "[6/6] Server fon xizmati ishga tushirilmoqda...")
    rc_run = 1
    if task_created:
        rc_run, _, _ = _run_quiet(["schtasks.exe", "/Run", "/TN", TASK_NAME])

    server_up = False
    fallback_launched = False
    for attempt in range(120):
        if is_port_open(PORT):
            server_up = True
            break
        if attempt in (20, 40, 60, 80, 100):
            report(95, f"  -> Server ishga tushishi kutilmoqda ({attempt // 2} soniya)...")
        if not fallback_launched and ((not task_created or rc_run != 0) or attempt == 40):
            fallback_launched = True
            try:
                cmd_bg = [exe_to_run, "--background"] if IS_FROZEN else [exe_to_run, str(Path(__file__).resolve()), "--background"]
                subprocess.Popen(
                    cmd_bg,
                    cwd=str(INSTALL_DIR),
                    env=_clean_child_env(),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=(DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW) if os.name == "nt" else 0,
                )
            except Exception as pop_err:
                logger.warning("Bevosita fon ishga tushirishda xato: %s", pop_err)
        time.sleep(0.5)

    if not server_up:
        log_hint = INSTALL_DIR / "logs" / "turniket_tizimi.log"
        raise RuntimeError(
            f"Server {PORT}-portda ishga tushmadi (60 soniya kutilganidan keyin ham javob bermadi).\n"
            f"Sababini bilish uchun log faylni tekshiring:\n{log_hint}"
        )

    report(100, f"[TAYYOR] Hammasi muvaffaqiyatli yakunlandi! Manzil: http://127.0.0.1:{PORT}/")


def _run_install_gui(logger: logging.Logger, _dry_run: bool = False):
    """Foydalanuvchiga zamonaviy Smart Control o'rnatish ustasi (6 bosqichli indikator + progress bar) oynasini ko'rsatadi."""
    import tkinter as tk
    from tkinter import scrolledtext

    root = tk.Tk()
    try:
        root.title("Smart Control v2.0 — O'rnatish ustasi (Aziz B)")
        win_w, win_h = 660, 560
        root.configure(bg="#f1f5f9")
        root.resizable(False, False)

        ico_path = BUNDLE_DIR / "core" / "static" / "core" / "img" / "smart_control.ico"
        if ico_path.exists():
            try:
                root.iconbitmap(str(ico_path))
            except Exception:
                pass

        root.update_idletasks()
        x = max(0, (root.winfo_screenwidth() - win_w) // 2)
        y = max(0, (root.winfo_screenheight() - win_h) // 2)
        root.geometry(f"{win_w}x{win_h}+{x}+{y}")

        # Yuqori brend banneri (#0f172a)
        banner = tk.Frame(root, bg="#0f172a", height=96)
        banner.pack(fill="x")
        banner.pack_propagate(False)

        banner_inner = tk.Frame(banner, bg="#0f172a")
        banner_inner.pack(fill="both", expand=True, padx=20, pady=14)

        logo_img_ref = None
        png64_path = BUNDLE_DIR / "core" / "static" / "core" / "img" / "smart_control_logo_64.png"
        if png64_path.exists():
            try:
                logo_img_ref = tk.PhotoImage(file=str(png64_path))
            except Exception:
                logo_img_ref = None

        if logo_img_ref is not None:
            logo_lbl = tk.Label(banner_inner, image=logo_img_ref, bg="#0f172a", bd=0)
            logo_lbl.image = logo_img_ref
            logo_lbl.pack(side="left", padx=(0, 14))
        else:
            badge_lbl = tk.Label(
                banner_inner,
                text="SC",
                font=("Segoe UI", 16, "bold"),
                bg="#2563eb",
                fg="#ffffff",
                width=3,
                height=1,
                pady=6,
            )
            badge_lbl.pack(side="left", padx=(0, 14))

        title_col = tk.Frame(banner_inner, bg="#0f172a")
        title_col.pack(side="left", fill="both", expand=True)

        header = tk.Label(
            title_col,
            text="Smart Control v2.0 o'rnatilmoqda...",
            font=("Segoe UI", 14, "bold"),
            fg="#ffffff",
            bg="#0f172a",
            anchor="w",
        )
        header.pack(fill="x")
        tk.Label(
            title_col,
            text="Aqlli Davomat va Kirish-Chiqish Nazorat Tizimi",
            font=("Segoe UI", 9),
            fg="#94a3b8",
            bg="#0f172a",
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            title_col,
            text="Aziz B  •  Telegram: @Aziz_555  •  Tel: +998 94 002 14 44",
            font=("Segoe UI", 9, "bold"),
            fg="#38bdf8",
            bg="#0f172a",
            anchor="w",
        ).pack(fill="x", pady=(2, 0))

        # Asosiy kontent
        body = tk.Frame(root, bg="#f1f5f9")
        body.pack(fill="both", expand=True, padx=20, pady=14)

        status_row = tk.Frame(body, bg="#f1f5f9")
        status_row.pack(fill="x", pady=(0, 6))
        status_var = tk.StringVar(value="Tayyorlanmoqda...")
        pct_var = tk.StringVar(value="0%")
        tk.Label(status_row, textvariable=status_var, font=("Segoe UI", 10, "bold"), fg="#1e293b", bg="#f1f5f9", anchor="w").pack(side="left", fill="x", expand=True)
        pct_lbl = tk.Label(status_row, textvariable=pct_var, font=("Segoe UI", 11, "bold"), fg="#2563eb", bg="#f1f5f9")
        pct_lbl.pack(side="right")

        # Silliq Canvas progress bar
        pbar_state = {"width": 616, "pct": 0}
        pbar_canvas = tk.Canvas(body, width=pbar_state["width"], height=14, bg="#f1f5f9", highlightthickness=0)
        pbar_canvas.pack(fill="x", pady=(0, 12))
        pbar_bg = pbar_canvas.create_rectangle(0, 2, pbar_state["width"], 12, fill="#cbd5e1", outline="")
        pbar_fill = pbar_canvas.create_rectangle(0, 2, 0, 12, fill="#2563eb", outline="")

        def _redraw_bar():
            w = max(100, int(pbar_state["width"]))
            fill_w = int((w * pbar_state["pct"]) / 100)
            pbar_canvas.coords(pbar_bg, 0, 2, w, 12)
            pbar_canvas.coords(pbar_fill, 0, 2, fill_w, 12)

        def _on_pbar_resize(event):
            if event.width > 50:
                pbar_state["width"] = int(event.width)
                _redraw_bar()

        pbar_canvas.bind("<Configure>", _on_pbar_resize)

        def set_progress(pct: int, color: Optional[str] = None):
            clamped = max(0, min(100, int(pct)))
            pbar_state["pct"] = clamped
            pct_var.set(f"{clamped}%")
            _redraw_bar()
            if color:
                pbar_canvas.itemconfig(pbar_fill, fill=color)
                pct_lbl.configure(fg=color)

        # 6 bosqichli vizual karta
        steps_card = tk.Frame(body, bg="#ffffff", highlightbackground="#e2e8f0", highlightthickness=1)
        steps_card.pack(fill="x", pady=(0, 10))

        step_titles = [
            "1. Eski jarayonlar va 8008-portni tekshirish",
            "2. Smart Control fayllarini joylash (C:\\TurniketTizimi)",
            "3. Ma'lumotlar bazasi va migratsiyalarni sozlash",
            "4. Windows avto-ishga tushish xizmatini ulash",
            "5. Ish stoli yorlig'i va o'chirish menyusini sozlash",
            "6. Serverni ishga tushirish (http://127.0.0.1:8008/)",
        ]
        step_widgets = []
        for s_title in step_titles:
            row_f = tk.Frame(steps_card, bg="#ffffff")
            row_f.pack(fill="x", padx=14, pady=5)
            icon_l = tk.Label(row_f, text="○", font=("Segoe UI", 10, "bold"), fg="#94a3b8", bg="#ffffff", width=3, anchor="w")
            icon_l.pack(side="left")
            text_l = tk.Label(row_f, text=s_title, font=("Segoe UI", 10), fg="#64748b", bg="#ffffff", anchor="w")
            text_l.pack(side="left", fill="x", expand=True)
            step_widgets.append((icon_l, text_l))

        def update_step_visual(active_step: int, failed: bool = False):
            for i, (ic_l, tx_l) in enumerate(step_widgets, start=1):
                if failed and i == active_step:
                    ic_l.configure(text="✖", fg="#dc2626")
                    tx_l.configure(fg="#dc2626", font=("Segoe UI", 10, "bold"))
                elif i < active_step or (active_step > 6):
                    ic_l.configure(text="✔", fg="#059669")
                    tx_l.configure(fg="#0f172a", font=("Segoe UI", 10))
                elif i == active_step:
                    ic_l.configure(text="⏳", fg="#2563eb")
                    tx_l.configure(fg="#1d4ed8", font=("Segoe UI", 10, "bold"))
                else:
                    ic_l.configure(text="○", fg="#94a3b8")
                    tx_l.configure(fg="#64748b", font=("Segoe UI", 10))

        # Yig'iladigan (collapsible) batafsil jurnal
        log_visible = {"open": False}
        log_frame = tk.Frame(body, bg="#f1f5f9")
        log_box = scrolledtext.ScrolledText(
            log_frame, height=6, font=("Consolas", 9), state="disabled", bg="#0f172a", fg="#e2e8f0", bd=0
        )
        log_box.pack(fill="both", expand=True)

        def toggle_logs():
            if log_visible["open"]:
                log_frame.pack_forget()
                log_toggle_btn.configure(text="▼ Batafsil jurnalni ko'rsatish")
                log_visible["open"] = False
            else:
                log_frame.pack(fill="both", expand=True, pady=(4, 4))
                log_toggle_btn.configure(text="▲ Jurnalni yashirish")
                log_visible["open"] = True

        log_toggle_btn = tk.Button(
            body,
            text="▼ Batafsil jurnalni ko'rsatish",
            font=("Segoe UI", 9),
            fg="#475569",
            bg="#f1f5f9",
            bd=0,
            cursor="hand2",
            anchor="w",
            command=toggle_logs,
        )
        log_toggle_btn.pack(fill="x")

        # Pastki tugmalar
        btn_frame = tk.Frame(root, bg="#f1f5f9")
        btn_frame.pack(fill="x", padx=20, pady=(0, 14))

        open_btn = tk.Button(
            btn_frame,
            text="🌐 Brauzerda ochish",
            font=("Segoe UI", 10, "bold"),
            bg="#059669",
            fg="#ffffff",
            padx=14,
            pady=5,
            bd=0,
            state="disabled",
            cursor="hand2",
            command=lambda: webbrowser.open(f"http://127.0.0.1:{PORT}/"),
        )
        open_btn.pack(side="left")

        close_btn = tk.Button(
            btn_frame,
            text="Yopish",
            font=("Segoe UI", 10),
            bg="#e2e8f0",
            fg="#1e293b",
            padx=14,
            pady=5,
            bd=0,
            state="disabled",
            command=root.destroy,
        )
        close_btn.pack(side="right")

        msg_queue: "queue.Queue[tuple]" = queue.Queue()
        last_step_seen = {"num": 1}

        def append_log(text: str):
            log_box.configure(state="normal")
            log_box.insert("end", text + "\n")
            log_box.see("end")
            log_box.configure(state="disabled")

        def worker():
            def report(pct: int, msg: str):
                logger.info(msg)
                msg_queue.put(("progress", pct, msg))

            try:
                _perform_install_steps(logger, report)
                msg_queue.put(("done", True, "O'rnatish muvaffaqiyatli yakunlandi!"))
            except Exception as exc:
                logger.exception("O'rnatishda xatolik: %s", exc)
                msg_queue.put(("done", False, str(exc)))

        def poll():
            try:
                while True:
                    item = msg_queue.get_nowait()
                    kind = item[0]
                    if kind == "progress":
                        _, pct, text = item
                        set_progress(pct)
                        for step_idx in range(1, 7):
                            if text.startswith(f"[{step_idx}/6]"):
                                last_step_seen["num"] = step_idx
                                update_step_visual(step_idx)
                                status_var.set(text)
                                break
                        else:
                            if text.startswith("[TAYYOR]"):
                                last_step_seen["num"] = 7
                                update_step_visual(7)
                                status_var.set("Tayyor! Server ishga tushdi.")
                        append_log(text)
                    elif kind == "done":
                        _, ok, summary = item
                        close_btn.configure(state="normal")
                        if ok:
                            set_progress(100, "#059669")
                            update_step_visual(7)
                            header.configure(text="Smart Control tayyor!", fg="#34d399")
                            status_var.set(f"Muvaffaqiyatli o'rnatildi: http://127.0.0.1:{PORT}/")
                            open_btn.configure(state="normal")
                            webbrowser.open(f"http://127.0.0.1:{PORT}/")
                        else:
                            set_progress(max(10, int(pct_var.get().rstrip("%") or 10)), "#dc2626")
                            update_step_visual(last_step_seen["num"], failed=True)
                            header.configure(text="O'rnatishda xatolik yuz berdi!", fg="#f87171")
                            status_var.set("Xatolik tafsilotini pastdagi jurnaldan ko'ring:")
                            append_log("\n[XATOLIK] " + summary)
                            if not log_visible["open"]:
                                toggle_logs()
                        return
            except queue.Empty:
                pass
            root.after(100, poll)

        update_step_visual(1)
        root.update_idletasks()
        root.update()
        if _dry_run:
            root.destroy()
            return
        threading.Thread(target=worker, daemon=True).start()
        root.after(100, poll)
        root.mainloop()
    except Exception:
        try:
            root.destroy()
        except Exception:
            pass
        raise


def _run_elevated_and_wait(exe_path: str, params: str) -> Tuple[bool, int]:
    """Native ShellExecuteExW orqali Administrator (UAC) bilan ishga tushiradi va kutadi."""
    import ctypes.wintypes as wt

    SEE_MASK_NOCLOSEPROCESS = 0x00000040
    SEE_MASK_FLAG_NO_UI = 0x00000400

    class SHELLEXECUTEINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("fMask", wt.ULONG),
            ("hwnd", wt.HWND),
            ("lpVerb", wt.LPCWSTR),
            ("lpFile", wt.LPCWSTR),
            ("lpParameters", wt.LPCWSTR),
            ("lpDirectory", wt.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wt.HINSTANCE),
            ("lpIDList", wt.LPVOID),
            ("lpClass", wt.LPCWSTR),
            ("hkeyClass", wt.HKEY),
            ("dwHotKey", wt.DWORD),
            ("hIconOrMonitor", wt.HANDLE),
            ("hProcess", wt.HANDLE),
        ]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    sei = SHELLEXECUTEINFO()
    sei.cbSize = ctypes.sizeof(SHELLEXECUTEINFO)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_FLAG_NO_UI
    sei.lpVerb = "runas"
    sei.lpFile = exe_path
    sei.lpParameters = params
    sei.nShow = 1

    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        return False, ctypes.get_last_error()

    if sei.hProcess:
        kernel32.WaitForSingleObject(sei.hProcess, 0xFFFFFFFF)
        exit_code = wt.DWORD(0)
        kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(exit_code))
        kernel32.CloseHandle(sei.hProcess)
        return True, int(exit_code.value)
    return True, 0


def install_service(logger: logging.Logger, silent: bool = False):
    """Tizimni C:\\TurniketTizimi ga o'rnatib, Windows yonganda avto-start xizmatini sozlaydi."""
    if not is_admin() and IS_FROZEN:
        args_list = " ".join(sys.argv[1:])
        launched, code = _run_elevated_and_wait(sys.executable, args_list)
        if not launched and not silent:
            msg = (
                "Administrator ruxsati berilmadi (UAC rad etildi).\n"
                "O'rnatishni davom ettirish uchun Administrator ruxsatini tasdiqlang."
                if code == 1223
                else f"Administrator rejimida ishga tushirib bo'lmadi (kod: {code})."
            )
            try:
                ctypes.windll.user32.MessageBoxW(0, msg, "Turniket Tizimi — Ruxsat kerak", 0x10)
            except Exception:
                pass
        return

    if not silent:
        try:
            _run_install_gui(logger)
            return
        except Exception as gui_err:
            logger.warning("GUI o'rnatish oynasini ochib bo'lmadi (%s), konsolsiz davom etiladi.", gui_err)

    try:
        _perform_install_steps(logger, lambda pct, msg: logger.info("[%s%%] %s", pct, msg))
        if not silent:
            webbrowser.open(f"http://127.0.0.1:{PORT}/")
    except Exception as e:
        logger.exception("O'rnatish xatosi: %s", e)
        if not silent:
            try:
                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"O'rnatish jarayonida xatolik yuz berdi:\n\n{e}",
                    "Turniket Tizimi — Xatolik",
                    0x10,
                )
            except Exception:
                pass


def uninstall_service(logger: logging.Logger, silent: bool = False):
    """Turniket Tizimini kompyuterdan to'liq o'chiradi (avto-start, firewall, yorliq va dastur papkasi)."""
    if not is_admin() and IS_FROZEN:
        args_list = " ".join(sys.argv[1:]) or "--uninstall"
        _run_elevated_and_wait(sys.executable, args_list)
        return

    if not silent:
        try:
            ans = ctypes.windll.user32.MessageBoxW(
                0,
                "Turniket Tizimini kompyuterdan to'liq o'chirmoqchimisiz?\n\n"
                "Avto-start xizmati, Firewall qoidasi, Ish stoli yorlig'i va C:\\TurniketTizimi papkasi o'chiriladi.",
                "Turniket Tizimi — O'chirish",
                0x24,  # MB_YESNO | MB_ICONQUESTION
            )
            if ans != 6:  # IDYES
                return
        except Exception:
            pass

    _stop_existing_install_processes(PORT, INSTALL_DIR)
    _run_quiet(["schtasks.exe", "/End", "/TN", TASK_NAME])
    _run_quiet(["schtasks.exe", "/Delete", "/TN", TASK_NAME, "/F"])
    _remove_registry_autostart()
    _unregister_windows_uninstaller()
    _remove_desktop_shortcut()
    _run_quiet(["netsh", "advfirewall", "firewall", "delete", "rule", f"name=TurniketTizimi {PORT}"])

    for handler in list(logging.getLogger().handlers):
        try:
            handler.close()
            logging.getLogger().removeHandler(handler)
        except Exception:
            pass

    if INSTALL_DIR.exists() and len(INSTALL_DIR.resolve().parts) >= 2:
        try:
            os.chdir(tempfile.gettempdir())
        except Exception:
            pass
        try:
            subprocess.Popen(
                f'cmd.exe /c ping -n 3 127.0.0.1 >nul & rmdir /s /q "{INSTALL_DIR}"',
                cwd=tempfile.gettempdir(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=(DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW) if os.name == "nt" else 0,
            )
        except Exception:
            pass

    if not silent:
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                "Turniket Tizimi kompyuterdan to'liq o'chirildi!",
                "Turniket Tizimi — O'chirish",
                0x40,  # MB_ICONINFORMATION
            )
        except Exception:
            pass


def run_server(background: bool = False):
    logger = setup_logging()

    if is_port_open(PORT):
        logger.info("Server allaqachon %s portda ishlayapti.", PORT)
        if not background:
            webbrowser.open(f"http://127.0.0.1:{PORT}/")
        return

    try:
        ensure_database(logger)
        from django.core.wsgi import get_wsgi_application
        from waitress import serve

        application = get_wsgi_application()

        if not background:
            def _open_browser():
                for _ in range(25):
                    if is_port_open(PORT):
                        webbrowser.open(f"http://127.0.0.1:{PORT}/")
                        return
                    time.sleep(0.4)

            threading.Thread(target=_open_browser, daemon=True).start()

        logger.info("Turniket Tizimi Waitress WSGI serveri http://0.0.0.0:%s da ishga tushdi.", PORT)
        serve(application, host="0.0.0.0", port=PORT, threads=8, connection_limit=200)
    except Exception as e:
        logger.exception("Serverni ishga tushirishda xatolik: %s", e)
        if not background:
            try:
                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"Turniket Tizimi ishga tushishda xatolik berdi:\n\n{e}\n\n"
                    f"Batafsil log: {APP_DATA_DIR / 'logs' / 'turniket_tizimi.log'}",
                    "Turniket Tizimi — Xatolik",
                    0x10,
                )
            except Exception:
                pass
        raise


def main():
    args = sys.argv[1:]
    if "--install" in args:
        logger = setup_logging()
        install_service(logger, silent="--silent" in args)
    elif "--uninstall" in args:
        logger = setup_logging()
        uninstall_service(logger, silent="--silent" in args)
    elif "--background" in args:
        run_server(background=True)
    else:
        run_server(background=False)


if __name__ == "__main__":
    main()
