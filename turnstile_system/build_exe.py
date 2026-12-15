"""
Turniket Tizimi uchun tayyor mustaqil .exe va o'rnatuvchi (Setup.exe) yig'ish skripti.
Ishlatish: python build_exe.py
"""

import ctypes
import ctypes.wintypes as wt
import os
import sqlite3
import struct
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DIST_DIR = BASE_DIR / "dist"
BUILD_DIR = BASE_DIR / "build"
SEED_DB = BASE_DIR / "seed_db.sqlite3"
SOURCE_DB = BASE_DIR / "db.sqlite3"


def create_safe_db_snapshot():
    """SQLite WAL rejimida ham xavfsiz seed_db.sqlite3 nusxasini oladi."""
    if not SOURCE_DB.exists():
        print("[INFO] db.sqlite3 topilmadi, yangi bo'sh baza bilan yig'iladi.")
        return
    if SEED_DB.exists():
        SEED_DB.unlink()
    src = sqlite3.connect(str(SOURCE_DB))
    dst = sqlite3.connect(str(SEED_DB))
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    print(f"[OK] Baza nusxasi tayyorlandi: {SEED_DB} ({SEED_DB.stat().st_size // 1024} KB)")


def run_collectstatic():
    print("[INFO] Statik fayllar yig'ilmoqda (collectstatic)...")
    subprocess.run(
        [sys.executable, "manage.py", "collectstatic", "--noinput"],
        cwd=str(BASE_DIR),
        check=True,
    )


def build_pyinstaller_exe():
    print("[INFO] PyInstaller orqali TurniketTizimi.exe yig'ilmoqda...")
    hidden_imports = [
        "turnstile_project",
        "turnstile_project.settings",
        "turnstile_project.urls",
        "turnstile_project.wsgi",
        "core",
        "core.apps",
        "core.models",
        "core.views",
        "core.urls",
        "core.forms",
        "core.decorators",
        "core.context_processors",
        "core.middleware",
        "core.translations",
        "core.hikvision_service",
        "core.attendance_calculator",
        "core.export_import_service",
        "core.telegram_service",
        "core.backup_service",
        "core.audit_service",
        "core.license_service",
        "core.update_service",
        "core.management",
        "core.management.commands",
        "core.management.commands.generate_license",
        "core.migrations",
        "core.migrations.0001_initial",
        "core.migrations.0002_userprofile",
        "core.migrations.0003_turnstiledevice_accesslog_device",
        "core.migrations.0004_workschedule_employee_lunch_end_employee_lunch_start_and_more",
        "core.migrations.0005_alter_turnstiledevice_password",
        "core.migrations.0006_telegrambotsettings",
        "core.migrations.0007_telegrambotsettings_send_photo",
        "core.migrations.0008_userprofile_must_change_password",
        "core.migrations.0009_backupsettings_holiday_organizationsettings_and_more",
        "core.migrations.0010_licensesettings_employee_base_salary_and_more",
        "core.migrations.0011_telegrambotsettings_notify_unknown_persons_and_more",
        "core.migrations.0012_licensesettings_last_seen_at",
        "core.migrations.0013_department_name_ru_turnstiledevice_name_ru_and_more",
        "core.migrations.0014_delete_organizationsettings",
        "openpyxl",
        "openpyxl.drawing.image",
        "PIL",
        "PIL.Image",
        "PIL.ImageOps",
        "PIL.PngImagePlugin",
        "PIL.JpegImagePlugin",
        "PIL.WebPImagePlugin",
        "reportlab",
        "reportlab.graphics.barcode",
        "reportlab.platypus",
        "reportlab.pdfbase.ttfonts",
        "widget_tweaks",
        "widget_tweaks.templatetags.widget_tweaks",
        "whitenoise",
        "whitenoise.middleware",
        "whitenoise.storage",
        "waitress",
        "requests",
        "urllib3",
        "charset_normalizer",
        "idna",
        "certifi",
        "django.contrib.admin",
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "django.contrib.sessions",
        "django.contrib.messages",
        "django.contrib.staticfiles",
        "django.template.defaulttags",
        "django.template.loader_tags",
        "django.templatetags.static",
        "django.templatetags.i18n",
        "django.db.backends.sqlite3",
        "concurrent.futures",
        "tkinter",
        "tkinter.ttk",
        "tkinter.scrolledtext",
    ]

    add_data = [
        ("core/templates", "core/templates"),
        ("core/static", "core/static"),
        ("core/migrations", "core/migrations"),
        ("staticfiles", "staticfiles"),
    ]
    if SEED_DB.exists():
        add_data.append(("seed_db.sqlite3", "."))

    version_file = BASE_DIR / "version_info.txt"
    ico_file = BASE_DIR / "core" / "static" / "core" / "img" / "smart_control.ico"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--noconsole",
        "--name",
        "TurniketTizimi",
        "--collect-all",
        "widget_tweaks",
        "--collect-all",
        "whitenoise",
        "--collect-all",
        "openpyxl",
        "--collect-all",
        "reportlab",
    ]
    if ico_file.exists():
        cmd.extend(["--icon", str(ico_file)])
    if version_file.exists():
        cmd.extend(["--version-file", str(version_file)])

    for hi in hidden_imports:
        cmd.extend(["--hidden-import", hi])

    for src, dst in add_data:
        cmd.extend(["--add-data", f"{src};{dst}"])

    cmd.append("app_launcher.py")

    subprocess.run(cmd, cwd=str(BASE_DIR), check=True)
    exe_path = DIST_DIR / "TurniketTizimi.exe"
    print(f"[OK] Tayyor .exe yaratildi: {exe_path} ({exe_path.stat().st_size // (1024 * 1024)} MB)")


def set_exe_icon(exe_path: Path, ico_path: Path) -> bool:
    """Windows .exe (jumladan IExpress Setup.exe) ikonasini Smart Control ikonasiga almashtiradi."""
    if os.name != "nt" or not exe_path.exists() or not ico_path.exists():
        return False

    ico_bytes = ico_path.read_bytes()
    if len(ico_bytes) < 6:
        raise ValueError("ICO fayli buzilgan yoki juda kichik.")

    _res, ico_type, count = struct.unpack_from("<HHH", ico_bytes, 0)
    if ico_type != 1 or count <= 0:
        raise ValueError("Noto'g'ri ICO formati.")

    icon_entries = []
    grp_entries = []
    for idx in range(count):
        w, h, color_cnt, res_b, planes, bit_cnt, size, offset = struct.unpack_from(
            "<BBBBHHII", ico_bytes, 6 + idx * 16
        )
        img_data = ico_bytes[offset : offset + size]
        icon_id = idx + 1
        icon_entries.append((icon_id, img_data))
        grp_entries.append(
            struct.pack("<BBBBHHIH", w, h, color_cnt, res_b, planes, bit_cnt, size, icon_id)
        )

    grp_bytes = struct.pack("<HHH", 0, 1, count) + b"".join(grp_entries)

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    EnumNamesCB = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMODULE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    EnumLangsCB = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMODULE, ctypes.c_void_p, ctypes.c_void_p, wt.WORD, ctypes.c_void_p)

    k32.LoadLibraryExW.argtypes = [wt.LPCWSTR, wt.HANDLE, wt.DWORD]
    k32.LoadLibraryExW.restype = wt.HMODULE
    k32.FreeLibrary.argtypes = [wt.HMODULE]
    k32.FreeLibrary.restype = wt.BOOL
    k32.EnumResourceNamesW.argtypes = [wt.HMODULE, ctypes.c_void_p, EnumNamesCB, ctypes.c_void_p]
    k32.EnumResourceNamesW.restype = wt.BOOL
    k32.EnumResourceLanguagesW.argtypes = [wt.HMODULE, ctypes.c_void_p, ctypes.c_void_p, EnumLangsCB, ctypes.c_void_p]
    k32.EnumResourceLanguagesW.restype = wt.BOOL
    k32.BeginUpdateResourceW.argtypes = [wt.LPCWSTR, wt.BOOL]
    k32.BeginUpdateResourceW.restype = wt.HANDLE
    k32.UpdateResourceW.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wt.WORD, ctypes.c_void_p, wt.DWORD]
    k32.UpdateResourceW.restype = wt.BOOL
    k32.EndUpdateResourceW.argtypes = [wt.HANDLE, wt.BOOL]
    k32.EndUpdateResourceW.restype = wt.BOOL

    def _res_arg(val):
        if isinstance(val, int):
            return ctypes.c_void_p(val)
        return ctypes.cast(ctypes.c_wchar_p(str(val)), ctypes.c_void_p)

    existing_resources = []
    hmod = k32.LoadLibraryExW(str(exe_path), None, 2)  # LOAD_LIBRARY_AS_DATAFILE
    if not hmod:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        for res_type in (14, 3):  # RT_GROUP_ICON=14, RT_ICON=3
            names_found = []

            def _on_name(_hm, _t, name_ptr, _lp):
                if name_ptr is not None and int(name_ptr) < 0x10000:
                    names_found.append(int(name_ptr))
                elif name_ptr:
                    names_found.append(ctypes.wstring_at(name_ptr))
                return True

            cb_names = EnumNamesCB(_on_name)
            k32.EnumResourceNamesW(hmod, ctypes.c_void_p(res_type), cb_names, None)

            for rname in names_found:
                langs_found = []

                def _on_lang(_hm, _t, _n, lang_id, _lp):
                    langs_found.append(int(lang_id))
                    return True

                cb_langs = EnumLangsCB(_on_lang)
                k32.EnumResourceLanguagesW(hmod, ctypes.c_void_p(res_type), _res_arg(rname), cb_langs, None)
                if not langs_found:
                    langs_found.append(0x0409)
                for lid in langs_found:
                    existing_resources.append((res_type, rname, lid))
    finally:
        k32.FreeLibrary(hmod)

    h_upd = k32.BeginUpdateResourceW(str(exe_path), False)
    if not h_upd:
        raise ctypes.WinError(ctypes.get_last_error())

    committed = False
    try:
        for res_type, rname, lid in existing_resources:
            k32.UpdateResourceW(h_upd, ctypes.c_void_p(res_type), _res_arg(rname), lid, None, 0)

        for icon_id, img_data in icon_entries:
            buf = ctypes.create_string_buffer(img_data, len(img_data))
            if not k32.UpdateResourceW(h_upd, ctypes.c_void_p(3), ctypes.c_void_p(icon_id), 0x0409, buf, len(img_data)):
                raise ctypes.WinError(ctypes.get_last_error())

        grp_buf = ctypes.create_string_buffer(grp_bytes, len(grp_bytes))
        if not k32.UpdateResourceW(h_upd, ctypes.c_void_p(14), ctypes.c_void_p(3000), 0x0409, grp_buf, len(grp_bytes)):
            raise ctypes.WinError(ctypes.get_last_error())

        if not k32.EndUpdateResourceW(h_upd, False):
            raise ctypes.WinError(ctypes.get_last_error())
        committed = True
    finally:
        if not committed:
            k32.EndUpdateResourceW(h_upd, True)

    return True


def build_iexpress_setup():
    """Windows IExpress orqali TurniketTizimi_Setup.exe (avto-o'rnatuvchi) yaratadi."""
    exe_path = DIST_DIR / "TurniketTizimi.exe"
    if not exe_path.exists():
        return

    sed_path = BUILD_DIR / "setup.sed"
    setup_out = DIST_DIR / "TurniketTizimi_Setup.exe"
    if setup_out.exists():
        setup_out.unlink()

    sed_content = f"""[Version]
Class=IEXPRESS
SEDVersion=3
[Options]
PackagePurpose=InstallApp
ShowInstallProgramWindow=1
HideExtractAnimation=0
UseLongFileName=1
InsideCompressed=0
CAB_FixedSize=0
CAB_ResvCodeSigning=0
RebootMode=N
InstallPrompt=
DisplayLicense=
FinishMessage=
TargetName={setup_out}
FriendlyName=Smart Control
AppLaunched=TurniketTizimi.exe --install
PostInstallCmd=<None>
AdminQuietInstCmd=TurniketTizimi.exe --install --silent
UserQuietInstCmd=TurniketTizimi.exe --install --silent
SourceFiles=SourceFiles
[Strings]
FILE0="TurniketTizimi.exe"
[SourceFiles]
SourceFiles0={DIST_DIR}
[SourceFiles0]
%FILE0%=
"""
    sed_path.write_text(sed_content, encoding="utf-8")
    res = subprocess.run(["iexpress.exe", "/N", str(sed_path)], capture_output=True, text=True)
    if res.returncode == 0 and setup_out.exists():
        ico_file = BASE_DIR / "core" / "static" / "core" / "img" / "smart_control.ico"
        if ico_file.exists():
            try:
                if set_exe_icon(setup_out, ico_file):
                    print(f"[OK] Smart Control ikonkasi biriktirildi: {setup_out}")
            except Exception as ico_err:
                print(f"[WARN] Setup.exe ikonasini almashtirib bo'lmadi: {ico_err}")
        print(f"[OK] Tayyor Setup.exe yaratildi: {setup_out} ({setup_out.stat().st_size // (1024 * 1024)} MB)")
    else:
        print(f"[WARN] IExpress bajarilmadi: {res.stderr}")


def write_helper_scripts():
    install_bat = DIST_DIR / "Ornatish_AutoStart.bat"
    install_bat.write_text(
        "@echo off\r\n"
        "echo Turniket Tizimi o'rnatilmoqda va avto-start yoqilmoqda...\r\n"
        '"%~dp0TurniketTizimi.exe" --install\r\n',
        encoding="utf-8",
    )
    uninstall_bat = DIST_DIR / "Ochirish_AutoStart.bat"
    uninstall_bat.write_text(
        "@echo off\r\n"
        "echo Turniket Tizimi avto-start xizmati o'chirilmoqda...\r\n"
        '"%~dp0TurniketTizimi.exe" --uninstall\r\n',
        encoding="utf-8",
    )


if __name__ == "__main__":
    create_safe_db_snapshot()
    run_collectstatic()
    build_pyinstaller_exe()
    write_helper_scripts()
    build_iexpress_setup()
    if SEED_DB.exists():
        SEED_DB.unlink()
    print("\n[YAKUNLANDI] Barcha tayyor fayllar dist/ papkasida!")
