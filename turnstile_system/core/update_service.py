"""Dastur yangilanishlarini GitHub Releases orqali tekshirish va 1 bosishda o'rnatish servisi."""

import ctypes
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

import requests

APP_VERSION = "2.0.0"
GITHUB_REPO = "aza-444/Turniket-Tizimi"
GITHUB_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
UPDATER_TASK_NAME = "SmartControlUpdater"

_TRUSTED_ASSET_PREFIXES = (
    "https://github.com/",
    "https://objects.githubusercontent.com/",
    "https://release-assets.githubusercontent.com/",
)

_INSTALL_LOCK = threading.Lock()
_INSTALL_STATE: Dict = {
    "running": False,
    "stage": "idle",
    "progress": 0,
    "downloaded_mb": 0.0,
    "total_mb": 0.0,
    "version": "",
    "message": "",
    "file_path": "",
}


def _set_install_state(**kwargs) -> Dict:
    with _INSTALL_LOCK:
        _INSTALL_STATE.update(kwargs)
        return dict(_INSTALL_STATE)


def get_update_install_status() -> Dict:
    """Yangilanish yuklab olish va o'rnatish jarayoni holatini qaytaradi."""
    with _INSTALL_LOCK:
        return dict(_INSTALL_STATE)


def parse_version(version_str: str) -> Tuple[int, ...]:
    """Versiya satrini solishtiriladigan sonli kortejga aylantiradi."""
    cleaned = (version_str or "").strip().lstrip("vV")
    nums = [int(x) for x in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def _is_trusted_github_asset_url(url: str) -> bool:
    u = (url or "").strip()
    return any(u.startswith(prefix) for prefix in _TRUSTED_ASSET_PREFIXES)


def _is_running_as_admin() -> bool:
    """Jarayon Windows Administrator yoki NT AUTHORITY\\SYSTEM huquqida ishlayaptimi."""
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _clean_pyinstaller_env() -> Dict[str, str]:
    """Yangi ishga tushadigan .exe eski jarayonning _MEI vaqtinchalik papkasini meros olmasligi uchun muhitni tozalaydi."""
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


def _pick_installer_asset(assets: List[Dict], prefer_standalone: bool = False) -> Optional[Dict]:
    """GitHub Release assetlaridan mos Windows .exe faylini tanlaydi."""
    if not assets:
        return None
    if prefer_standalone:
        for a in assets:
            n = str(a.get("name", "")).lower()
            if n.endswith(".exe") and not n.endswith("setup.exe"):
                return a
        for a in assets:
            if str(a.get("name", "")).lower().endswith("setup.exe"):
                return a
    else:
        for a in assets:
            if str(a.get("name", "")).lower().endswith("setup.exe"):
                return a
        for a in assets:
            if str(a.get("name", "")).lower().endswith(".exe"):
                return a
    return None


def _launch_windows_installer(
    exe_path: Path,
    silent_mode: bool = False,
    is_iexpress_setup: bool = False,
) -> Tuple[bool, str]:
    """Yuklab olingan yangilanuvchini ishga tushiradi (xizmatda mustaqil Task Scheduler vazifasi bilan)."""
    if os.name != "nt":
        return False, "Avtomatik o'rnatish faqat Windows tizimida ishlaydi."

    if silent_mode:
        no_window = 0x08000000  # CREATE_NO_WINDOW
        args_list = ["/Q"] if is_iexpress_setup else ["--install", "--silent"]
        args_str = " ".join(args_list)

        # 1. Eng ishonchli usul: Alohida Windows Task Scheduler vazifasi (SmartControlUpdater).
        # TurniketTizimiServer vazifasi tugatilganda uning Job Object ichidagi bolalari ham o'chib ketmasligi uchun!
        xml_content = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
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
    <ExecutionTimeLimit>PT10M</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{xml_escape(str(exe_path))}</Command>
      <Arguments>{xml_escape(args_str)}</Arguments>
      <WorkingDirectory>{xml_escape(str(exe_path.parent))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""
        tmp_xml = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-16") as tf:
                tf.write(xml_content)
                tmp_xml = tf.name
            res_create = subprocess.run(
                ["schtasks.exe", "/Create", "/TN", UPDATER_TASK_NAME, "/XML", tmp_xml, "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=no_window,
                timeout=15,
            )
            if res_create.returncode == 0:
                res_run = subprocess.run(
                    ["schtasks.exe", "/Run", "/TN", UPDATER_TASK_NAME],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    creationflags=no_window,
                    timeout=15,
                )
                if res_run.returncode == 0:
                    return (
                        True,
                        "Yangilanish fonda avtomatik o'rnatilmoqda va server qayta ishga tushmoqda (15-25 soniya kuting)...",
                    )
        except Exception:
            pass
        finally:
            if tmp_xml and os.path.exists(tmp_xml):
                try:
                    os.unlink(tmp_xml)
                except OSError:
                    pass

        # 2. Zaxira usul: to'g'ridan-to'g'ri Popen (cmd.exe siz) + CREATE_BREAKAWAY_FROM_JOB
        try:
            detached = 0x00000008  # DETACHED_PROCESS
            new_group = 0x00000200  # CREATE_NEW_PROCESS_GROUP
            breakaway = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB
            cmd = [str(exe_path), *args_list]
            env = _clean_pyinstaller_env()
            try:
                subprocess.Popen(
                    cmd,
                    cwd=str(exe_path.parent),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=breakaway | detached | new_group | no_window,
                )
            except OSError:
                subprocess.Popen(
                    cmd,
                    cwd=str(exe_path.parent),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=detached | new_group | no_window,
                )
            return (
                True,
                "Yangilanish fonda avtomatik o'rnatilmoqda va server qayta ishga tushmoqda (15-25 soniya kuting)...",
            )
        except Exception as exc:
            return False, f"Fonda yangilashni boshlashda xato: {exc}. Fayl manzili: {exe_path}"

    try:
        rc = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            str(exe_path),
            "",
            str(exe_path.parent),
            1,
        )
        if int(rc) > 32:
            return True, "O'rnatuvchi ishga tushirildi! Windows oynasida 'Yes' tugmasini tasdiqlang."
        return False, (
            f"Windows UAC tasdiqlanmadi yoki ishga tushirib bo'lmadi (kod: {rc}). "
            f"Fayl manzili: {exe_path}"
        )
    except Exception as exc:
        return False, f"O'rnatuvchini ochishda xato: {exc}. Fayl manzili: {exe_path}"


def check_for_updates(timeout: int = 8) -> Dict:
    """GitHub Releases dan eng so'nggi versiyani tekshiradi."""
    try:
        resp = requests.get(
            GITHUB_RELEASE_API,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"SmartControl/{APP_VERSION}",
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            return {
                "ok": False,
                "current_version": APP_VERSION,
                "latest_version": APP_VERSION,
                "has_update": False,
                "release_name": "",
                "release_notes": "",
                "html_url": f"https://github.com/{GITHUB_REPO}/releases",
                "published_at": "",
                "assets": [],
                "error": f"GitHub API javob kodi: {resp.status_code}",
            }

        data = resp.json()
        tag = str(data.get("tag_name") or "").strip()
        latest_ver = tag.lstrip("vV") or APP_VERSION
        has_update = parse_version(latest_ver) > parse_version(APP_VERSION)

        assets: List[Dict] = []
        for a in data.get("assets") or []:
            size_mb = round(float(a.get("size") or 0) / (1024 * 1024), 1)
            assets.append({
                "name": a.get("name", ""),
                "size_mb": size_mb,
                "download_url": a.get("browser_download_url", ""),
            })

        return {
            "ok": True,
            "current_version": APP_VERSION,
            "latest_version": latest_ver,
            "has_update": has_update,
            "release_name": data.get("name") or tag or f"v{latest_ver}",
            "release_notes": data.get("body") or "",
            "html_url": data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases",
            "published_at": (data.get("published_at") or "")[:10],
            "assets": assets,
            "error": "",
        }
    except Exception as exc:
        return {
            "ok": False,
            "current_version": APP_VERSION,
            "latest_version": APP_VERSION,
            "has_update": False,
            "release_name": "",
            "release_notes": "",
            "html_url": f"https://github.com/{GITHUB_REPO}/releases",
            "published_at": "",
            "assets": [],
            "error": str(exc),
        }


def download_and_launch_update(allow_reinstall: bool = False) -> Tuple[bool, str]:
    """GitHub Releases dan .exe ni yuklab olib Windows xizmatini avtomatik yangilaydi."""
    _set_install_state(
        running=True,
        stage="checking",
        progress=5,
        downloaded_mb=0.0,
        total_mb=0.0,
        version="",
        message="GitHub Releases tekshirilmoqda...",
        file_path="",
    )

    info = check_for_updates(timeout=15)
    if not info.get("ok"):
        err = info.get("error") or "GitHub bilan bog'lanishda xato."
        _set_install_state(running=False, stage="error", progress=0, message=err)
        return False, err

    if not info.get("has_update") and not allow_reinstall:
        msg = f"Siz eng so'nggi versiyadan (v{info['current_version']}) foydalanmoqdasiz."
        _set_install_state(
            running=False,
            stage="done",
            progress=100,
            version=info.get("latest_version", APP_VERSION),
            message=msg,
        )
        return True, msg

    is_admin_proc = _is_running_as_admin()
    asset = _pick_installer_asset(info.get("assets") or [], prefer_standalone=is_admin_proc)
    if not asset:
        msg = "Relizda Windows o'rnatuvchi (.exe) fayli topilmadi."
        _set_install_state(running=False, stage="error", progress=0, message=msg)
        return False, msg

    download_url = str(asset.get("download_url") or "").strip()
    if not _is_trusted_github_asset_url(download_url):
        msg = "O'rnatuvchi havolasi ishonchli GitHub manbasiga mos kelmadi."
        _set_install_state(running=False, stage="error", progress=0, message=msg)
        return False, msg

    is_setup_pkg = str(asset.get("name", "")).lower().endswith("setup.exe")
    # Muhim: TurniketTizimi.exe nomini qo'ymaymiz — aks holda eski xizmat tasklist bo'yicha o'z yangilagichini to'xtatib qo'ymaydi!
    safe_name = "TurniketTizimi_Setup.exe" if is_setup_pkg else "SmartControl_Updater.exe"

    target_dir = Path(tempfile.gettempdir()) / "SmartControl_Updates"
    target_dir.mkdir(parents=True, exist_ok=True)
    dest_path = target_dir / safe_name
    part_path = target_dir / f"{safe_name}.part"

    total_mb = float(asset.get("size_mb") or 0.0)
    latest_ver = str(info.get("latest_version") or APP_VERSION)
    _set_install_state(
        stage="downloading",
        progress=10,
        downloaded_mb=0.0,
        total_mb=total_mb,
        version=latest_ver,
        message=f"v{latest_ver} yuklab olinmoqda...",
    )

    try:
        with requests.get(
            download_url,
            stream=True,
            timeout=60,
            headers={"User-Agent": f"SmartControl/{APP_VERSION}"},
        ) as resp:
            if resp.status_code != 200:
                msg = f"Yuklab olishda HTTP xato: {resp.status_code}"
                _set_install_state(running=False, stage="error", progress=0, message=msg)
                return False, msg

            hdr_len = int(resp.headers.get("Content-Length") or 0)
            expected_bytes = hdr_len or int(total_mb * 1024 * 1024)
            if expected_bytes > 0:
                total_mb = round(expected_bytes / (1024 * 1024), 1)

            downloaded = 0
            with open(part_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    f.write(chunk)
                    downloaded += len(chunk)
                    dl_mb = round(downloaded / (1024 * 1024), 1)
                    if expected_bytes > 0:
                        pct = 10 + int(min(85, (downloaded / expected_bytes) * 85))
                    else:
                        pct = min(90, 15 + int(dl_mb * 2))
                    _set_install_state(
                        stage="downloading",
                        progress=pct,
                        downloaded_mb=dl_mb,
                        total_mb=total_mb,
                        message=f"Yuklab olinmoqda: {dl_mb:.1f} MB"
                        + (f" / {total_mb:.1f} MB" if total_mb > 0 else ""),
                    )

            if downloaded <= 0:
                msg = "Yuklab olingan fayl bo'sh chiqdi."
                _set_install_state(running=False, stage="error", progress=0, message=msg)
                return False, msg

        os.replace(part_path, dest_path)
    except Exception as exc:
        try:
            if part_path.exists():
                part_path.unlink()
        except OSError:
            pass
        msg = f"Yuklab olishda xato: {exc}"
        _set_install_state(running=False, stage="error", progress=0, message=msg)
        return False, msg

    if is_admin_proc:
        # Brauzerning status polleri server o'chishidan oldin "restarting" holatini olishi uchun avval holatni yozamiz
        _set_install_state(
            running=False,
            stage="restarting",
            progress=98,
            message="Yangilanish fonda avtomatik o'rnatilmoqda va server qayta ishga tushmoqda (15-25 soniya kuting)...",
            file_path=str(dest_path),
        )
        if "test" not in sys.argv:
            time.sleep(2.0)
        ok_launch, launch_msg = _launch_windows_installer(
            dest_path,
            silent_mode=True,
            is_iexpress_setup=is_setup_pkg,
        )
        if not ok_launch:
            _set_install_state(
                running=False,
                stage="error",
                progress=97,
                message=launch_msg,
                file_path=str(dest_path),
            )
        return ok_launch, launch_msg

    _set_install_state(
        stage="launching",
        progress=97,
        message="O'rnatuvchi ishga tushirilmoqda...",
        file_path=str(dest_path),
    )

    ok_launch, launch_msg = _launch_windows_installer(
        dest_path,
        silent_mode=False,
        is_iexpress_setup=is_setup_pkg,
    )
    _set_install_state(
        running=False,
        stage="done" if ok_launch else "error",
        progress=100 if ok_launch else 97,
        message=launch_msg,
        file_path=str(dest_path),
    )
    return ok_launch, launch_msg


def start_one_click_update_install(allow_reinstall: bool = False) -> Tuple[bool, str]:
    """1 bosishda yuklab olish va o'rnatishni fon oqimida ishga tushiradi."""
    if os.name != "nt":
        return False, "1 bosishda o'rnatish faqat Windows tizimida ishlaydi."

    with _INSTALL_LOCK:
        if _INSTALL_STATE.get("running"):
            return False, "Yangilanish allaqachon yuklab olinmoqda..."
        _INSTALL_STATE.update({
            "running": True,
            "stage": "checking",
            "progress": 2,
            "downloaded_mb": 0.0,
            "total_mb": 0.0,
            "version": "",
            "message": "Boshlanmoqda...",
            "file_path": "",
        })

    t = threading.Thread(
        target=download_and_launch_update,
        kwargs={"allow_reinstall": allow_reinstall},
        daemon=True,
    )
    t.start()
    return True, "Yuklab olish boshlandi..."
