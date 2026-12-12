"""Smart Control litsenziya va HWID tekshiruv servisi."""

import base64
import hashlib
import hmac
import json
import platform
import sys
import uuid
from datetime import date, timedelta
from typing import Dict, Optional, Tuple

from django.conf import settings
from django.db.models import Max
from django.utils import timezone

from .models import AccessLog, LicenseSettings

TRIAL_DAYS = 14
_LICENSE_SECRET = getattr(
    settings,
    "SMART_CONTROL_LICENSE_SECRET",
    "SmartControl-2026-AzizB-998940021444-SecretSalt",
)


def get_machine_hwid() -> str:
    """Kompyuter uchun deterministik 16 belgili HWID kodini qaytaradi (XXXX-XXXX-XXXX-XXXX)."""
    raw_seed = ""
    if sys.platform.startswith("win"):
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "MachineGuid")
                if val:
                    raw_seed = str(val).strip()
        except Exception:
            raw_seed = ""

    if not raw_seed:
        raw_seed = f"{platform.node()}:{uuid.getnode()}"

    digest = hashlib.sha256(f"SmartControl::{raw_seed}".encode("utf-8")).hexdigest().upper()
    code = digest[:16]
    return f"{code[0:4]}-{code[4:8]}-{code[8:12]}-{code[12:16]}"


def generate_license_key(
    hwid: str,
    licensed_to: str = "",
    expires_at: str = "",
    max_employees: int = 0,
) -> str:
    """HWID asosida HMAC-SHA256 imzolangan SC1.<b64>.<sig> litsenziya kalitini yaratadi."""
    norm_hwid = (hwid or "*").strip().upper()
    payload = {
        "hwid": norm_hwid,
        "to": (licensed_to or "").strip(),
        "exp": (expires_at or "").strip(),
        "max_emp": int(max_employees or 0),
        "v": 1,
    }
    raw_json = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw_json).decode("ascii").rstrip("=")
    sig = (
        hmac.new(
            _LICENSE_SECRET.encode("utf-8"),
            b64.encode("ascii"),
            hashlib.sha256,
        )
        .hexdigest()[:24]
        .upper()
    )
    return f"SC1.{b64}.{sig}"


def verify_license_key(
    key: str,
    current_hwid: Optional[str] = None,
    reference_date: Optional[date] = None,
) -> Tuple[bool, Dict, str]:
    """Litsenziya kalitining imzosi, HWID mosligi va muddatini tekshiradi."""
    cleaned = (key or "").strip()
    parts = cleaned.split(".")
    if len(parts) != 3 or parts[0] != "SC1":
        return False, {}, "Litsenziya kaliti formati noto'g'ri (SC1.<data>.<sig> kutilgan)."

    _, b64, sig = parts
    expected_sig = (
        hmac.new(
            _LICENSE_SECRET.encode("utf-8"),
            b64.encode("ascii"),
            hashlib.sha256,
        )
        .hexdigest()[:24]
        .upper()
    )
    if not hmac.compare_digest(sig.strip().upper(), expected_sig):
        return False, {}, "Litsenziya kaliti imzosi noto'g'ri yoki buzilgan."

    try:
        padded = b64 + "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception:
        return False, {}, "Litsenziya kaliti ma'lumotlarini o'qib bo'lmadi."

    target_hwid = (current_hwid or get_machine_hwid()).strip().upper()
    key_hwid = str(payload.get("hwid", "")).strip().upper()
    if key_hwid != "*" and key_hwid != target_hwid:
        return False, payload, f"Ushbu kalit boshqa qurilma (HWID: {key_hwid}) uchun berilgan."

    exp_str = str(payload.get("exp", "") or "").strip()
    if exp_str:
        try:
            exp_date = date.fromisoformat(exp_str)
            ref_date = reference_date or timezone.localdate()
            if exp_date < ref_date:
                return False, payload, f"Litsenziya muddati {exp_date:%d.%m.%Y} sanasida tugagan."
        except ValueError:
            return False, payload, "Litsenziyadagi muddat formati noto'g'ri."

    return True, payload, "Litsenziya faol."


def _get_effective_now_and_rollback(lic: LicenseSettings) -> Tuple[object, bool, bool]:
    """
    Soatni orqaga burishga qarshi himoya:
      - bazadagi oxirgi qayd etilgan vaqt (last_seen_at)
      - turniketdan tushgan eng oxirgi AccessLog sanasi
    bilan joriy kompyuter vaqtini solishtiradi.
    """
    now = timezone.now()
    latest_log_ts = None
    try:
        latest_log_ts = AccessLog.objects.aggregate(m=Max("timestamp")).get("m")
    except Exception:
        latest_log_ts = None

    last_seen = lic.last_seen_at
    server_clock_tampered = bool(last_seen and (last_seen - now) > timedelta(hours=24))
    log_clock_rollback = bool(latest_log_ts and (latest_log_ts - now) > timedelta(hours=24))

    if not server_clock_tampered:
        if last_seen is None or (now - last_seen) > timedelta(minutes=30):
            lic.last_seen_at = now
            lic.save(update_fields=["last_seen_at"])
            last_seen = now

    candidates = [ts for ts in (now, last_seen, latest_log_ts) if ts is not None]
    effective_now = max(candidates)
    return effective_now, server_clock_tampered, log_clock_rollback


def get_current_license_status() -> Dict:
    """Hozirgi tizim litsenziyasi yoki sinov muddati holatini qaytaradi."""
    lic = LicenseSettings.get_solo()
    current_hwid = get_machine_hwid()
    if lic.hwid != current_hwid:
        lic.hwid = current_hwid
        lic.save(update_fields=["hwid"])

    effective_now, server_clock_tampered, log_clock_rollback = _get_effective_now_and_rollback(lic)
    effective_date = timezone.localtime(effective_now).date()

    if server_clock_tampered:
        return {
            "valid": False,
            "mode": "CLOCK_TAMPERED",
            "hwid": current_hwid,
            "licensed_to": lic.licensed_to,
            "expires_at": lic.expires_at.isoformat() if lic.expires_at else "",
            "max_employees": int(lic.max_employees or 0),
            "trial_days_left": 0,
            "installed_at": lic.installed_at,
            "error": (
                "Kompyuter sanasi orqaga burilgani aniqlandi! "
                "Iltimos, Windows soatini to'g'rilang."
            ),
        }

    if lic.is_active and lic.license_key:
        ok, payload, msg = verify_license_key(lic.license_key, current_hwid, reference_date=effective_date)
        if ok:
            return {
                "valid": True,
                "mode": "LICENSED",
                "hwid": current_hwid,
                "licensed_to": payload.get("to") or lic.licensed_to or "Mijoz",
                "expires_at": payload.get("exp") or (lic.expires_at.isoformat() if lic.expires_at else ""),
                "max_employees": int(payload.get("max_emp", lic.max_employees) or 0),
                "trial_days_left": 0,
                "installed_at": lic.installed_at,
                "error": "",
            }
        err_msg = msg
        if log_clock_rollback:
            err_msg += f" (Turniket oxirgi log sanasi: {effective_date:%d.%m.%Y})"
        return {
            "valid": False,
            "mode": "INVALID",
            "hwid": current_hwid,
            "licensed_to": payload.get("to") or lic.licensed_to,
            "expires_at": payload.get("exp") or "",
            "max_employees": int(payload.get("max_emp", 0) or 0),
            "trial_days_left": 0,
            "installed_at": lic.installed_at,
            "error": err_msg,
        }

    trial_end = lic.installed_at + timedelta(days=TRIAL_DAYS)
    remaining_seconds = (trial_end - effective_now).total_seconds()
    days_left = max(0, int((remaining_seconds + 86399) // 86400)) if remaining_seconds > 0 else 0

    if remaining_seconds > 0:
        return {
            "valid": True,
            "mode": "TRIAL",
            "hwid": current_hwid,
            "licensed_to": "",
            "expires_at": timezone.localtime(trial_end).date().isoformat(),
            "max_employees": 0,
            "trial_days_left": days_left,
            "installed_at": lic.installed_at,
            "error": "",
        }

    err_msg = "14 kunlik bepul sinov muddati tugagan. Iltimos, litsenziya kalitini kiriting."
    if log_clock_rollback:
        err_msg += f" (Turniket oxirgi log sanasi: {effective_date:%d.%m.%Y})"
    return {
        "valid": False,
        "mode": "EXPIRED",
        "hwid": current_hwid,
        "licensed_to": "",
        "expires_at": timezone.localtime(trial_end).date().isoformat(),
        "max_employees": 0,
        "trial_days_left": 0,
        "installed_at": lic.installed_at,
        "error": err_msg,
    }


def activate_license_key(key: str) -> Tuple[bool, str, Dict]:
    """Kiritilgan litsenziya kalitini tekshiradi va bazaga saqlaydi."""
    lic = LicenseSettings.get_solo()
    current_hwid = get_machine_hwid()
    effective_now, _, _ = _get_effective_now_and_rollback(lic)
    effective_date = timezone.localtime(effective_now).date()

    ok, payload, msg = verify_license_key(key, current_hwid, reference_date=effective_date)
    if not ok:
        return False, msg, payload

    lic.license_key = key.strip()
    lic.hwid = current_hwid
    lic.licensed_to = str(payload.get("to") or "")[:200]
    exp_str = str(payload.get("exp") or "").strip()
    lic.expires_at = date.fromisoformat(exp_str) if exp_str else None
    lic.max_employees = int(payload.get("max_emp") or 0)
    lic.is_active = True
    lic.save()
    return True, "Litsenziya muvaffaqiyatli faollashtirildi!", payload
