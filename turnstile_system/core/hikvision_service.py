"""
Hikvision turniketlari (DS-K1T671M, DS-K1T331 va boshqa modellar) bilan
to'g'ridan-to'g'ri integratsiya servisi.
ISAPI protokoli orqali xodimlarni olish, loglarni (ACS events) yuklash,
eshikni masofadan ochish va qurilmalarni boshqarish.
"""

import hashlib
import io
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from urllib.parse import quote, urlsplit
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
from typing import Dict, List, Tuple, Optional

import requests
from requests.auth import HTTPBasicAuth, HTTPDigestAuth
import urllib3
from urllib3.exceptions import InsecureRequestWarning
from django.utils import timezone

from .models import Employee, Department, AccessLog, TurnstileDevice, WorkSchedule

logger = logging.getLogger(__name__)

# Turniketda bazada bo'lmagan/rad etilgan/begona shaxs minor kodlari
# Izoh: minor=22 (Door Locked) va minor=23 (Exit Button) oddiy eshik holati bo'lgani uchun kiritilmaydi!
_HIKVISION_UNKNOWN_MINORS = {
    8: "Karta bazada topilmadi",
    9: "Yaroqsiz karta",
    10: "Karta muddati tugagan",
    11: "Karta bloklangan",
    39: "Barmoq izi tanilmadi",
    76: "Yuz tanilmadi (Begona shaxs)",
    104: "Begona shaxs aniqlandi",
    105: "Noma'lum yuz (ro'yxatda yo'q)",
    112: "Jonli yuz tasdiqlanmadi",
}

_HIKVISION_IGNORED_DOOR_MINORS = {
    0, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37
}


def _device_base_url(ip: str, port: int = 80) -> str:
    """Turniket IP va portidan asosiy HTTP/HTTPS manzilni yasaydi."""
    clean_ip = (ip or "").strip()
    p = int(port or 80)
    scheme = "https" if p == 443 else "http"
    return f"{scheme}://{clean_ip}:{p}"


def _prepare_https_kwargs(url: str, kwargs: dict) -> dict:
    """HTTPS (443) qurilmalarida o'z-o'zidan imzolangan sertifikat uchun verify=False ni sozlaydi."""
    if url.startswith("https://"):
        urllib3.disable_warnings(InsecureRequestWarning)
        kwargs = dict(kwargs)
        kwargs.setdefault("verify", False)
    return kwargs


def _try_hikvision_session_login(session: requests.Session, base_url: str, user: str, pasw: str, timeout: int = 4) -> bool:
    """Brauzer login sahifasi ishlatadigan Hikvision SessionLogin (SHA-256) orqali kirish."""
    try:
        cap_url = f"{base_url}/ISAPI/Security/sessionLogin/capabilities?username={quote(user)}"
        req_kw = _prepare_https_kwargs(cap_url, {"timeout": timeout})
        cap_res = session.get(cap_url, **req_kw)
        if cap_res.status_code != 200:
            return False

        root = ET.fromstring(cap_res.text)
        fields = {}
        for elem in root.iter():
            tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if elem.text:
                fields[tag] = elem.text.strip()

        session_id = fields.get("sessionID", "")
        challenge = fields.get("challenge", "")
        if not session_id or not challenge:
            return False

        iterations = int(fields.get("iterations", "100") or "100")
        is_irreversible = fields.get("isIrreversible", "false").lower() == "true"
        salt = fields.get("salt", "")
        s_ver = fields.get("sessionIDVersion", "2") or "2"

        if is_irreversible:
            hashed = hashlib.sha256(f"{user}{salt}{pasw}".encode("utf-8")).hexdigest()
            hashed = hashlib.sha256(f"{hashed}{challenge}".encode("utf-8")).hexdigest()
            for _ in range(2, iterations):
                hashed = hashlib.sha256(hashed.encode("utf-8")).hexdigest()
        else:
            hashed = hashlib.sha256(pasw.encode("utf-8")).hexdigest() + challenge
            for _ in range(1, iterations):
                hashed = hashlib.sha256(hashed.encode("utf-8")).hexdigest()

        login_xml = (
            f"<SessionLogin>"
            f"<userName>{xml_escape(user)}</userName>"
            f"<password>{hashed}</password>"
            f"<sessionID>{xml_escape(session_id)}</sessionID>"
            f"<isSessionIDValidLongTerm>false</isSessionIDValidLongTerm>"
            f"<sessionIDVersion>{xml_escape(s_ver)}</sessionIDVersion>"
            f"</SessionLogin>"
        )
        login_url = f"{base_url}/ISAPI/Security/sessionLogin?timeStamp={int(time.time() * 1000)}"
        login_kw = _prepare_https_kwargs(
            login_url,
            {"data": login_xml.encode("utf-8"), "headers": {"Content-Type": "application/xml"}, "timeout": timeout},
        )
        login_res = session.post(login_url, **login_kw)
        return login_res.status_code == 200
    except Exception as exc:
        logger.debug("Hikvision SessionLogin xatosi: %s", exc)
        return False


def _session_isapi_call(
    session: requests.Session,
    method: str,
    url: str,
    user: str,
    pasw: str,
    allow_fallback: bool = True,
    **kwargs,
) -> requests.Response:
    """Bitta Session ichida Digest -> Basic -> SessionLogin zanjiri bilan ISAPI so'rov yuboradi."""
    u = (user or "").strip()
    p = pasw or ""
    timeout = kwargs.get("timeout", 4)
    req_kw = _prepare_https_kwargs(url, kwargs)

    if session.auth is None and not session.cookies:
        session.auth = HTTPDigestAuth(u, p)

    res = session.request(method, url, **req_kw)
    if res.status_code == 401 and allow_fallback:
        www_auth = (res.headers.get("WWW-Authenticate") or "").lower()
        if "basic" in www_auth:
            session.auth = HTTPBasicAuth(u, p)
            res_basic = session.request(method, url, **req_kw)
            if res_basic.status_code != 401:
                return res_basic
            res = res_basic
        if "lock" not in (res.text or "").lower():
            parsed = urlsplit(url)
            base_url = f"{parsed.scheme}://{parsed.netloc}"
            old_auth = session.auth
            session.auth = None
            if _try_hikvision_session_login(session, base_url, u, p, timeout=timeout):
                res_sess = session.request(method, url, **req_kw)
                if res_sess.status_code != 401:
                    return res_sess
            session.auth = old_auth
    return res


def _isapi_request(method: str, url: str, user: str, pasw: str, **kwargs) -> requests.Response:
    """Hikvision ISAPI so'rovini yuboradi (Proxy chetlab o'tiladi; Digest -> Basic -> SessionLogin)."""
    session = requests.Session()
    session.trust_env = False
    try:
        return _session_isapi_call(session, method, url, user, pasw, allow_fallback=True, **kwargs)
    finally:
        session.close()


def _extract_unlock_seconds(res_text: str) -> Optional[int]:
    try:
        root = ET.fromstring(res_text or "")
        for elem in root.iter():
            tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if tag == "unlockTime" and elem.text and elem.text.strip().isdigit():
                return int(elem.text.strip())
    except Exception:
        pass
    return None


_auth_cooldown_lock = threading.Lock()
_ip_lock_cooldown: Dict[Tuple[str, int], Tuple[float, Optional[int]]] = {}
_cred_cooldown: Dict[Tuple[str, int, str, str], Tuple[float, str]] = {}


def clear_device_auth_cooldown(ip: Optional[str] = None, port: Optional[int] = None):
    """Qurilma paroli tahrirlanganda yoki qo'lda tekshirilganda keshdagi 401/bloklash kutishini tozalaydi."""
    with _auth_cooldown_lock:
        if ip is None:
            _ip_lock_cooldown.clear()
            _cred_cooldown.clear()
            return
        clean_ip = ip.strip()
        for k in [k for k in _ip_lock_cooldown if k[0] == clean_ip and (port is None or k[1] == int(port))]:
            _ip_lock_cooldown.pop(k, None)
        for k in [k for k in _cred_cooldown if k[0] == clean_ip and (port is None or k[1] == int(port))]:
            _cred_cooldown.pop(k, None)


def _get_auth_cooldown_message(ip: str, port: int, user: str, pasw: str, check_cred: bool = True) -> Optional[str]:
    clean_ip = (ip or "").strip()
    p = int(port or 80)
    clean_user = (user or "").strip()
    now = time.time()
    with _auth_cooldown_lock:
        lock_info = _ip_lock_cooldown.get((clean_ip, p))
        if lock_info:
            until, _ = lock_info
            if until > now:
                rem = max(1, int(until - now))
                return f"Qurilma IP-manzilni vaqtincha bloklagan (401, kutish: ~{rem}s)"
            _ip_lock_cooldown.pop((clean_ip, p), None)
        if check_cred:
            cred_info = _cred_cooldown.get((clean_ip, p, clean_user, pasw or ""))
            if cred_info:
                until, msg = cred_info
                if until > now:
                    return msg
                _cred_cooldown.pop((clean_ip, p, clean_user, pasw or ""), None)
    return None


def _record_401_cooldown(ip: str, port: int, user: str, pasw: str, res: requests.Response) -> str:
    msg = _format_401_message(res)
    clean_ip = (ip or "").strip()
    p = int(port or 80)
    clean_user = (user or "").strip()
    now = time.time()
    with _auth_cooldown_lock:
        if "bloklagan" in msg:
            secs = _extract_unlock_seconds(res.text)
            wait_s = min(max(secs or 300, 30), 3600)
            _ip_lock_cooldown[(clean_ip, p)] = (now + wait_s + 5, secs)
        else:
            _cred_cooldown[(clean_ip, p, clean_user, pasw or "")] = (now + 600, msg)
    return msg


def _format_401_message(res: requests.Response) -> str:
    """401 javobidagi Hikvision XML sababini (masalan, bloklanish yoki login/parol xatosi) ajratib oladi."""
    detail = ""
    try:
        root = ET.fromstring(res.text)
        fields = {}
        for elem in root.iter():
            tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
            if elem.text:
                fields[tag] = elem.text.strip()
        sub = fields.get("subStatusCode", "")
        lock_status = fields.get("lockStatus", "")
        unlock_time = fields.get("unlockTime", "")
        if "lock" in sub.lower() or lock_status.lower() == "lock":
            wait_part = f", kutish: {unlock_time}s" if unlock_time else ""
            return f"Qurilma IP-manzilni vaqtincha bloklagan (401{wait_part})"
        if sub:
            detail = f" ({sub})"
    except Exception:
        pass
    return f"Login yoki parol noto'g'ri (401{detail})"


# ╔═══════════════════════════════════════════════════════════╗
# ║             ULANISH VA QURILMA MA'LUMOTLARI              ║
# ╚═══════════════════════════════════════════════════════════╝

def test_terminal_connection(
    ip: str,
    user: str,
    pasw: str,
    port: int = 80,
    timeout: int = 4,
    respect_ip_lock: bool = False,
    respect_cred_cooldown: bool = False,
) -> Tuple[bool, str, dict]:
    """
    Turniket bilan aloqani tekshirish va model/seriya ma'lumotlarini olish.
    """
    info = {"model": "", "serialNumber": "", "deviceName": "", "macAddress": ""}
    if not (pasw or ""):
        return False, "Parol kiritilmagan — Tahrirlash tugmasi orqali parol kiriting", info

    if respect_ip_lock or respect_cred_cooldown:
        cd_msg = _get_auth_cooldown_message(ip, port, user, pasw, check_cred=respect_cred_cooldown)
        if cd_msg:
            return False, cd_msg, info

    url = f"{_device_base_url(ip, port)}/ISAPI/System/deviceInfo"

    try:
        res = _isapi_request("GET", url, user, pasw, timeout=timeout)
        if res.status_code == 200:
            clear_device_auth_cooldown(ip, port)
            try:
                root = ET.fromstring(res.text)
                # XML teglaridan xmlns ni olib tashlash
                for elem in root.iter():
                    tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                    if tag in info and elem.text:
                        info[tag] = elem.text.strip()
            except Exception as e:
                logger.debug(f"XML parse xatosi: {e}")
            return True, "Aloqa mavjud (200 OK)", info
        if res.status_code == 401:
            return False, _record_401_cooldown(ip, port, user, pasw, res), info
        return False, f"Xato javob kodi: {res.status_code}", info
    except requests.exceptions.ConnectTimeout:
        return False, f"Ulanish vaqti tugadi (Timeout: {ip} tarmoqda ko'rinmayapti)", info
    except Exception as e:
        return False, f"Tarmoq xatosi: {str(e)}", info


# ╔═══════════════════════════════════════════════════════════╗
# ║             XODIMLARNI TURNIKETDAN YUKLASH                ║
# ╚═══════════════════════════════════════════════════════════╝

def fetch_users_from_terminal(ip: str, user: str, pasw: str, port: int = 80, timeout: int = 5) -> List[dict]:
    """ISAPI UserInfo/Search orqali turniketdagi barcha xodimlarni yuklash."""
    url = f"{_device_base_url(ip, port)}/ISAPI/AccessControl/UserInfo/Search?format=json"
    all_users = []
    position = 0
    max_results = 30

    session = requests.Session()
    session.trust_env = False
    try:
        while True:
            payload = {
                "UserInfoSearchCond": {
                    "searchID": "1",
                    "searchResultPosition": position,
                    "maxResults": max_results,
                }
            }
            try:
                res = _session_isapi_call(
                    session, "POST", url, user, pasw, allow_fallback=(position == 0), json=payload, timeout=timeout
                )
                if not res or res.status_code != 200:
                    break
                data = res.json()
                ui_block = data.get("UserInfoSearch", {})
                users_list = ui_block.get("UserInfo", [])
                if not users_list:
                    break
                all_users.extend(users_list)
                status_str = str(ui_block.get("responseStatusStrg", "")).upper()
                if status_str in ("OK", "NO MATCH") or (status_str != "MORE" and len(users_list) < max_results):
                    break
                position += len(users_list)
            except Exception as e:
                logger.error(f"Xodimlarni yuklashda xatolik ({ip}): {e}")
                break
    finally:
        session.close()

    return all_users


def sync_employees_from_turnstiles(device_id: Optional[int] = None, respect_cooldown: bool = False) -> Dict:
    """
    Barcha faol (yoki bitta tanlangan) turniketlardan xodimlarni olib,
    Django bazasiga saqlash.
    """
    results = {
        "terminals_status": [],
        "imported_count": 0,
        "updated_count": 0,
        "total_found": 0,
        "errors": [],
    }

    general_dept, _ = Department.objects.get_or_create(name="Umumiy bo'lim")
    default_schedule = WorkSchedule.objects.filter(is_default=True).first()

    devices = TurnstileDevice.objects.filter(is_active=True)
    if device_id:
        devices = devices.filter(id=device_id)

    seen_cards = set()

    for dev in devices:
        is_ok, msg, dev_info = test_terminal_connection(
            dev.ip_address,
            dev.username,
            dev.password,
            dev.port,
            respect_ip_lock=respect_cooldown,
            respect_cred_cooldown=respect_cooldown,
        )
        dev.last_status = "ONLINE (200 OK)" if is_ok else "OFFLINE"
        if is_ok:
            if dev_info.get("model"):
                dev.model_name = dev_info["model"]
            if dev_info.get("serialNumber"):
                dev.serial_number = dev_info["serialNumber"]
            dev.last_sync_time = timezone.now()
        dev.save(update_fields=["last_status", "model_name", "serial_number", "last_sync_time"])

        results["terminals_status"].append({
            "name": dev.name,
            "ip": dev.ip_address,
            "connected": is_ok,
            "message": msg,
        })

        if not is_ok:
            results["errors"].append(f"{dev.name} ({dev.ip_address}): {msg}")
            continue

        users = fetch_users_from_terminal(dev.ip_address, dev.username, dev.password, dev.port)
        results["total_found"] += len(users)

        for u in users:
            emp_no = str(u.get("employeeNo", "")).strip()
            name = str(u.get("name", "")).strip() or f"Xodim #{emp_no}"

            card_no = ""
            if "Valid" in u and "cardNo" in u["Valid"]:
                card_no = str(u["Valid"]["cardNo"]).strip()
            if not card_no:
                card_no = f"CARD_{emp_no}"

            if not emp_no or card_no in seen_cards:
                continue
            seen_cards.add(card_no)

            emp, created = Employee.objects.get_or_create(
                tab_number=emp_no,
                defaults={
                    "full_name": name,
                    "card_uid": f"CARD_{emp_no}" if Employee.objects.filter(card_uid=card_no).exclude(tab_number=emp_no).exists() else card_no,
                    "department": general_dept,
                    "schedule": default_schedule,
                    "is_active": True,
                },
            )
            if created:
                results["imported_count"] += 1
            else:
                safe_card = card_no
                if safe_card != emp.card_uid and Employee.objects.filter(card_uid=safe_card).exclude(pk=emp.pk).exists():
                    safe_card = emp.card_uid
                if emp.full_name != name or emp.card_uid != safe_card:
                    emp.full_name = name
                    emp.card_uid = safe_card
                    emp.save()
                    results["updated_count"] += 1

    return results


# ╔═══════════════════════════════════════════════════════════╗
# ║             LOGLARNI TURNIKETDAN YUKLASH                  ║
# ╚═══════════════════════════════════════════════════════════╝

def fetch_logs_from_turnstile(
    device: TurnstileDevice,
    days_back: Optional[int] = None,
    max_records: int = 100000,
    start_override: Optional[datetime] = None,
    end_override: Optional[datetime] = None,
    send_telegram: Optional[bool] = None,
) -> Dict:
    """
    Turniket xotirasidagi o'tish loglarini (AcsEvent) yuklab,
    AccessLog jadvaliga tezkor saqlash.
    - days_back ko'rsatilmasa, inkremental rejimda so'nggi logdan boshlab yuklaydi.
    - days_back > 7 bo'lsa, Hikvision apparat limitlaridan o'tish uchun avtomatik
      7 kunlik bo'laklarga (chunk) bo'lib to'liq yuklaydi.
    """
    now_local = timezone.localtime(timezone.now())

    # Agar katta davr so'ralgan bo'lsa (> 7 kun yoki 0 = turniketdagi barcha tarix),
    # Hikvision apparat limitlaridan o'tish uchun 7 kunlik bo'laklarga bo'lib to'liq yuklaymiz
    if start_override is None and end_override is None and days_back is not None and (days_back > 7 or days_back == 0):
        total_res = {
            "device": device.name,
            "ip": device.ip_address,
            "found": 0,
            "saved": 0,
            "skipped": 0,
            "error": None,
        }
        chunk_end = (now_local + timedelta(days=1)).replace(hour=23, minute=59, second=59, microsecond=0)
        effective_days = 1095 if days_back == 0 else days_back  # 0 => 3 yilgacha barcha mavjud loglar
        target_start = (now_local - timedelta(days=effective_days)).replace(hour=0, minute=0, second=0, microsecond=0)
        chunk_days = 7
        empty_chunks_in_row = 0

        while chunk_end > target_start:
            chunk_start = max(target_start, (chunk_end - timedelta(days=chunk_days)).replace(hour=0, minute=0, second=0, microsecond=0))
            sub = fetch_logs_from_turnstile(
                device,
                days_back=None,
                max_records=max_records,
                start_override=chunk_start,
                end_override=chunk_end,
                send_telegram=False,
            )
            found_now = sub.get("found", 0)
            total_res["found"] += found_now
            total_res["saved"] += sub.get("saved", 0)
            total_res["skipped"] += sub.get("skipped", 0)
            if sub.get("error"):
                # 401 yoki tarmoq uzilishida to'xtaymiz
                total_res["error"] = sub["error"]
                break
            if found_now == 0:
                empty_chunks_in_row += 1
                # Agar ketma-ket 4 hafta (28 kun) hech qanday log topilmasa, turniket xotirasi tugagan deb to'xtaymiz
                if days_back == 0 and empty_chunks_in_row >= 4:
                    break
            else:
                empty_chunks_in_row = 0
            chunk_end = chunk_start - timedelta(seconds=1)
        return total_res

    url = f"{_device_base_url(device.ip_address, device.port)}/ISAPI/AccessControl/AcsEvent?format=json"

    if start_override is not None and end_override is not None:
        start_dt = start_override
        end_dt = end_override
    elif days_back is not None:
        start_dt = (now_local - timedelta(days=days_back)).replace(hour=0, minute=0, second=0, microsecond=0)
        end_dt = (now_local + timedelta(days=1)).replace(hour=23, minute=59, second=59, microsecond=0)
    else:
        # Inkremental rejim: shu qurilmadagi oxirgi yozuvdan 5 daqiqa oldingi vaqtdan boshlash
        latest_log = AccessLog.objects.filter(device=device).order_by("-timestamp").first()
        if latest_log and latest_log.timestamp:
            start_dt = timezone.localtime(latest_log.timestamp) - timedelta(minutes=5)
        else:
            # Agar umuman log bo'lmasa, so'nggi 7 kunni tezkor yuklaymiz (qolganini backfill oladi)
            start_dt = (now_local - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
        end_dt = (now_local + timedelta(days=1)).replace(hour=23, minute=59, second=59, microsecond=0)

    should_send_tg = (days_back is None and start_override is None) if send_telegram is None else bool(send_telegram)
    start_str = start_dt.isoformat(timespec="seconds")
    end_str = end_dt.isoformat(timespec="seconds")

    result = {
        "device": device.name,
        "ip": device.ip_address,
        "found": 0,
        "saved": 0,
        "skipped": 0,
        "error": None,
    }

    position = 0
    batch_size = 30  # Hikvision apparatlari bitta so'rovda ko'pi bilan 30 ta qaytaradi
    general_dept, _ = Department.objects.get_or_create(name="Umumiy bo'lim")
    default_schedule = WorkSchedule.objects.filter(is_default=True).first()

    # Tezkor dublikatsiz tekshirish uchun xodimlar va mavjud loglar keshlanadi
    emp_map = {str(emp.tab_number).strip(): emp for emp in Employee.objects.all()}
    existing_keys = set()
    existing_by_emp_ts = {}
    for emp_id, ts, act in AccessLog.objects.filter(
        timestamp__gte=start_dt - timedelta(minutes=10),
        timestamp__lte=end_dt + timedelta(minutes=10),
    ).values_list("employee_id", "timestamp", "action"):
        ts_sec = int(ts.timestamp())
        existing_keys.add((emp_id, ts_sec, act))
        existing_by_emp_ts[(emp_id, ts_sec)] = act

    session = requests.Session()
    session.trust_env = False
    clean_user = (device.username or "").strip()
    clean_pass = device.password or ""
    use_reverse_order = device.direction in ("KIRISH", "CHIQISH")
    use_pic_enable = True
    last_action_by_emp_date = {}

    try:
        while position < max_records:
            cond = {
                "searchID": "1",
                "searchResultPosition": position,
                "maxResults": batch_size,
                "major": 5,
                "minor": 0,
                "startTime": start_str,
                "endTime": end_str,
            }
            if use_pic_enable:
                cond["picEnable"] = True
            if use_reverse_order:
                cond["timeReverseOrder"] = True

            payload = {"AcsEventCond": cond}

            try:
                res = None
                for attempt in range(2):
                    try:
                        res = _session_isapi_call(
                            session, "POST", url, clean_user, clean_pass, allow_fallback=(position == 0 and attempt == 0), json=payload, timeout=8
                        )
                        break
                    except requests.exceptions.Timeout:
                        if attempt == 1:
                            raise
                        time.sleep(0.5)
                # Ba'zi eski proshivkalar timeReverseOrder ni qabul qilmasa, oddiy tartibda qayta so'raymiz
                if res.status_code != 200 and res.status_code != 401 and use_reverse_order and position == 0:
                    use_reverse_order = False
                    cond.pop("timeReverseOrder", None)
                    res = _session_isapi_call(
                        session, "POST", url, clean_user, clean_pass, allow_fallback=False, json={"AcsEventCond": cond}, timeout=8
                    )
                if res.status_code != 200 and res.status_code != 401 and use_pic_enable and position == 0:
                    use_pic_enable = False
                    cond.pop("picEnable", None)
                    res = _session_isapi_call(
                        session, "POST", url, clean_user, clean_pass, allow_fallback=False, json={"AcsEventCond": cond}, timeout=8
                    )

                if res.status_code == 401:
                    result["error"] = _record_401_cooldown(
                        device.ip_address, device.port, device.username, device.password, res
                    )
                    break
                if res.status_code != 200:
                    result["error"] = f"Turniket xato qaytardi ({res.status_code})"
                    break

                data = res.json()
                acs_data = data.get("AcsEvent", {})
                info_list = acs_data.get("InfoList", [])

                if not info_list:
                    break

                result["found"] += len(info_list)
                new_logs_to_create = []
                new_log_pic_urls = []
                new_log_photo_bytes = []
                new_unknown_ids = []
                new_unknown_photo_map = {}

                for item in info_list:
                    emp_no_raw = item.get("employeeNoString") or item.get("employeeNo") or item.get("cardNo")
                    card_raw = str(item.get("cardNo") or "").strip()
                    event_time_str = item.get("time")
                    item_name = str(item.get("name", "")).strip()
                    pic_url = str(item.get("pictureURL") or "").strip()
                    try:
                        minor_code = int(item.get("minor") or 0)
                    except (TypeError, ValueError):
                        minor_code = 0

                    if not event_time_str:
                        continue

                    try:
                        event_dt = datetime.fromisoformat(event_time_str.replace("Z", "+00:00"))
                        if timezone.is_naive(event_dt):
                            event_dt = timezone.make_aware(event_dt)
                    except Exception:
                        continue

                    # Agar noma'lum shaxs / tanilmagan yuz / ro'yxatda yo'q karta bo'lsa
                    is_unknown_event = (minor_code in _HIKVISION_UNKNOWN_MINORS) or (
                        not emp_no_raw and bool(pic_url) and minor_code not in _HIKVISION_IGNORED_DOOR_MINORS
                    )
                    if is_unknown_event:
                        from .telegram_service import record_and_notify_unknown_event
                        reason_text = _HIKVISION_UNKNOWN_MINORS.get(
                            minor_code, "Noma'lum shaxs (ro'yxatda yo'q)"
                        )
                        ev = record_and_notify_unknown_event(
                            device=device,
                            event_dt=event_dt,
                            event_minor=minor_code,
                            card_no=card_raw or str(emp_no_raw or ""),
                            reason=reason_text,
                            picture_url=pic_url,
                            notify=False,
                        )
                        if ev is not None:
                            new_unknown_ids.append(ev.id)
                            result["saved"] += 1
                            if should_send_tg and pic_url and abs((now_local - event_dt).total_seconds()) <= 900:
                                ev_jpg = _download_event_photo_with_session(
                                    session, device, pic_url, clean_user, clean_pass, timeout=4
                                )
                                if ev_jpg:
                                    new_unknown_photo_map[ev.id] = ev_jpg
                        else:
                            result["skipped"] += 1
                        continue

                    if not emp_no_raw:
                        continue

                    emp_no = str(emp_no_raw).strip()

                    # Xodimni topish yoki avto-yaratish
                    emp = emp_map.get(emp_no)
                    if not emp:
                        card_uid = f"CARD_{emp_no}"
                        emp_display_name = item_name or f"Xodim #{emp_no}"
                        emp, _ = Employee.objects.get_or_create(
                            tab_number=emp_no,
                            defaults={
                                "full_name": emp_display_name,
                                "card_uid": card_uid,
                                "department": general_dept,
                                "schedule": default_schedule,
                                "is_active": True,
                            },
                        )
                        emp_map[emp_no] = emp

                    # Harakat yo'nalishini aniqlash (KIRISH / CHIQISH / UNIVERSAL)
                    ts_sec = int(event_dt.timestamp())
                    if device.direction in ("KIRISH", "CHIQISH"):
                        action = device.direction
                    else:
                        att = str(item.get("attendanceStatus") or "").strip().lower()
                        ev_day = timezone.localtime(event_dt).date()
                        day_key = (emp.id, ev_day)
                        if "out" in att:
                            action = "CHIQISH"
                        elif "in" in att:
                            action = "KIRISH"
                        elif (emp.id, ts_sec) in existing_by_emp_ts:
                            action = existing_by_emp_ts[(emp.id, ts_sec)]
                        else:
                            prev_act = last_action_by_emp_date.get(day_key)
                            if prev_act is None:
                                prev_log = AccessLog.objects.filter(
                                    employee=emp, timestamp__date=ev_day, timestamp__lt=event_dt
                                ).order_by("-timestamp").first()
                                prev_act = prev_log.action if prev_log else None
                            action = "CHIQISH" if prev_act == "KIRISH" else "KIRISH"
                        last_action_by_emp_date[day_key] = action

                    key = (emp.id, ts_sec, action)
                    if key not in existing_keys:
                        existing_keys.add(key)
                        existing_by_emp_ts[(emp.id, ts_sec)] = action
                        new_logs_to_create.append(
                            AccessLog(
                                employee=emp,
                                device=device,
                                action=action,
                                timestamp=event_dt,
                                is_manual=False,
                                note=f"{device.name} ({device.ip_address})",
                            )
                        )
                        new_log_pic_urls.append(pic_url)
                        ev_photo = None
                        if should_send_tg and pic_url and abs((now_local - event_dt).total_seconds()) <= 900:
                            ev_photo = _download_event_photo_with_session(
                                session, device, pic_url, clean_user, clean_pass, timeout=4
                            )
                        new_log_photo_bytes.append(ev_photo)
                        result["saved"] += 1
                    else:
                        result["skipped"] += 1

                if new_logs_to_create:
                    created_logs = AccessLog.objects.bulk_create(new_logs_to_create)
                    if should_send_tg:
                        try:
                            from .telegram_service import notify_access_logs_async
                            pic_map = {
                                log.id: purl
                                for log, purl in zip(created_logs, new_log_pic_urls)
                                if getattr(log, "id", None) and purl
                            }
                            photo_bytes_map = {
                                log.id: pbytes
                                for log, pbytes in zip(created_logs, new_log_photo_bytes)
                                if getattr(log, "id", None) and pbytes
                            }
                            notify_access_logs_async(
                                created_logs,
                                enforce_recency=True,
                                picture_urls=pic_map,
                                photo_bytes_map=photo_bytes_map,
                            )
                        except Exception as tg_exc:
                            logger.debug("Telegram notify xatosi: %s", tg_exc)

                if new_unknown_ids and should_send_tg:
                    try:
                        from .telegram_service import notify_unknown_events_async
                        notify_unknown_events_async(
                            new_unknown_ids,
                            enforce_recency=True,
                            photo_bytes_map=new_unknown_photo_map,
                        )
                    except Exception as tg_u_exc:
                        logger.debug("Unknown Telegram notify xatosi: %s", tg_u_exc)

                status_str = str(acs_data.get("responseStatusStrg", "")).upper()
                if status_str in ("OK", "NO MATCH") or (status_str != "MORE" and len(info_list) < batch_size):
                    break
                position += len(info_list)

            except Exception as e:
                result["error"] = str(e)
                break
    finally:
        session.close()

    return result


_backfill_lock = threading.Lock()
_backfill_status = {
    "running": False,
    "days_back": 0,
    "saved": 0,
    "found": 0,
    "finished_at": None,
    "error": "",
}


def get_backfill_status() -> dict:
    return dict(_backfill_status)


def start_historical_backfill_async(days_back: int = 0, device_id: Optional[int] = None) -> bool:
    """
    Turniket xotirasidagi barcha (days_back=0) yoki belgilangan davrdagi loglarni
    HTTP so'rovni bloklamasdan orqa fonda 7 kunlik bo'laklarga bo'lib to'liq yuklaydi.
    """
    with _backfill_lock:
        if _backfill_status["running"]:
            return False
        _backfill_status.update({
            "running": True,
            "days_back": days_back,
            "saved": 0,
            "found": 0,
            "finished_at": None,
            "error": "",
        })

    def _worker():
        from django.db import close_old_connections
        try:
            close_old_connections()
            devices = TurnstileDevice.objects.filter(is_active=True)
            if device_id:
                devices = devices.filter(id=device_id)
            total_saved = 0
            total_found = 0
            errors = []
            for dev in devices:
                if not (dev.password or ""):
                    continue
                res = fetch_logs_from_turnstile(dev, days_back=days_back, max_records=100000, send_telegram=False)
                total_saved += res.get("saved", 0)
                total_found += res.get("found", 0)
                if res.get("error"):
                    errors.append(f"{dev.name}: {res['error']}")
                else:
                    dev.last_status = "ONLINE (200 OK)"
                    dev.last_sync_time = timezone.now()
                    dev.save(update_fields=["last_status", "last_sync_time"])
            with _backfill_lock:
                _backfill_status["saved"] = total_saved
                _backfill_status["found"] = total_found
                _backfill_status["error"] = "; ".join(errors)
                _backfill_status["finished_at"] = timezone.localtime(timezone.now()).strftime("%d.%m.%Y %H:%M:%S")
            logger.info("[TARIXIY YUKLASH] %d kunlik backfill tugadi: %d ta topildi, %d ta yangi saqlandi.", days_back, total_found, total_saved)
        except Exception as exc:
            logger.error("[TARIXIY YUKLASH] Xatolik: %s", exc)
            with _backfill_lock:
                _backfill_status["error"] = str(exc)
        finally:
            with _backfill_lock:
                _backfill_status["running"] = False
            try:
                close_old_connections()
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True, name="TurnstileHistoricalBackfill").start()
    return True


def sync_all_turnstile_logs(
    days_back: Optional[int] = None,
    max_per_device: int = 100000,
    respect_cooldown: bool = False,
) -> Dict:
    """Barcha faol turniketlardan loglarni tezkor va xatosiz yuklash."""
    devices = TurnstileDevice.objects.filter(is_active=True)
    total_saved = 0
    total_found = 0
    details = []

    for dev in devices:
        try:
            if not (dev.password or ""):
                res = {
                    "device": dev.name,
                    "ip": dev.ip_address,
                    "found": 0,
                    "saved": 0,
                    "skipped": 0,
                    "error": "Parol kiritilmagan",
                }
                details.append(res)
                continue
            if respect_cooldown:
                cd_msg = _get_auth_cooldown_message(
                    dev.ip_address, dev.port, dev.username, dev.password, check_cred=True
                )
                if cd_msg:
                    details.append({
                        "device": dev.name,
                        "ip": dev.ip_address,
                        "found": 0,
                        "saved": 0,
                        "skipped": 0,
                        "error": cd_msg,
                    })
                    continue

            res = fetch_logs_from_turnstile(dev, days_back=days_back, max_records=max_per_device)
            total_saved += res.get("saved", 0)
            total_found += res.get("found", 0)
            details.append(res)
            if not res.get("error"):
                clear_device_auth_cooldown(dev.ip_address, dev.port)
                dev.last_status = "ONLINE (200 OK)"
                dev.last_sync_time = timezone.now()
                dev.save(update_fields=["last_status", "last_sync_time"])
            else:
                dev.last_status = "OFFLINE"
                dev.save(update_fields=["last_status"])
        except Exception as e:
            details.append({
                "device": dev.name,
                "ip": dev.ip_address,
                "found": 0,
                "saved": 0,
                "skipped": 0,
                "error": str(e),
            })

    return {
        "success": True,
        "total_saved": total_saved,
        "total_found": total_found,
        "details": details,
    }


def _extract_jpeg_bytes(raw: bytes) -> Optional[bytes]:
    """HTTP yoki multipart javob ichidan JPEG rasm baytlarini ajratib oladi."""
    if not raw:
        return None
    start = raw.find(b"\xff\xd8\xff")
    if start == -1:
        return None
    end = raw.rfind(b"\xff\xd9")
    if end != -1 and end > start:
        return raw[start : end + 2]
    return raw[start:]


def _download_event_photo_with_session(
    session: requests.Session,
    device: TurnstileDevice,
    picture_url: str,
    clean_user: str,
    clean_pass: str,
    timeout: int = 4,
) -> Optional[bytes]:
    """Mavjud ISAPI sessiya orqali pictureURL/faceURL dan darhol JPEG rasmni yuklab oladi."""
    if not device or not picture_url or not clean_pass:
        return None
    url = str(picture_url).strip()
    if url.startswith("/"):
        url = f"{_device_base_url(device.ip_address, device.port)}{url}"
    elif not url.startswith(("http://", "https://")):
        url = f"{_device_base_url(device.ip_address, device.port)}/{url.lstrip('/')}"
    try:
        res = _session_isapi_call(
            session, "GET", url, clean_user, clean_pass, allow_fallback=False, timeout=timeout
        )
        if res.status_code == 200 and res.content:
            jpg = _extract_jpeg_bytes(res.content)
            if jpg and len(jpg) > 200:
                return jpg
    except Exception as exc:
        logger.debug("Sessiya orqali rasm yuklashda xato (%s): %s", device.ip_address, exc)
    return None


def fetch_event_photo_from_device(device: TurnstileDevice, picture_url: str, timeout: int = 4) -> Optional[bytes]:
    """Turniket kamerasi olgan o'tish rasmini (pictureURL) yuklab oladi."""
    if not device or not picture_url or not (device.password or ""):
        return None
    url = picture_url.strip()
    if url.startswith("/"):
        url = f"{_device_base_url(device.ip_address, device.port)}{url}"
    elif not url.startswith(("http://", "https://")):
        url = f"{_device_base_url(device.ip_address, device.port)}/{url.lstrip('/')}"
    try:
        res = _isapi_request("GET", url, device.username, device.password, timeout=timeout)
        if res.status_code == 200 and res.content:
            return _extract_jpeg_bytes(res.content) or res.content
    except Exception as exc:
        logger.debug("Turniket event rasmini yuklashda xato (%s): %s", device.ip_address, exc)
    return None


def fetch_employee_face_photo(tab_number: str, preferred_device: Optional[TurnstileDevice] = None, timeout: int = 4) -> Optional[bytes]:
    """Xodimning turniketdagi saqlangan yuz (FDLib/FDSearch) rasmini yuklab oladi."""
    emp_no = str(tab_number or "").strip()
    if not emp_no:
        return None

    devices = []
    if preferred_device and preferred_device.is_active and (preferred_device.password or ""):
        devices.append(preferred_device)
    for dev in TurnstileDevice.objects.filter(is_active=True):
        if (dev.password or "") and (not preferred_device or dev.id != preferred_device.id):
            devices.append(dev)

    for dev in devices:
        clean_user = (dev.username or "").strip()
        clean_pass = dev.password or ""
        base_url = _device_base_url(dev.ip_address, dev.port)
        sess = requests.Session()
        sess.trust_env = False
        try:
            # 1. Zamonaviy Hikvision terminallari (DS-K1T671M/DS-K1T331) uchun FDSearch -> faceURL
            try:
                search_url = f"{base_url}/ISAPI/Intelligent/FDLib/FDSearch?format=json"
                res_s = _session_isapi_call(
                    sess,
                    "POST",
                    search_url,
                    clean_user,
                    clean_pass,
                    allow_fallback=True,
                    json={
                        "searchResultPosition": 0,
                        "maxResults": 1,
                        "faceLibType": "blackFD",
                        "FDID": "1",
                        "FPID": emp_no,
                    },
                    timeout=timeout,
                )
                if res_s.status_code == 200:
                    match_list = res_s.json().get("MatchList") or []
                    if match_list and match_list[0].get("faceURL"):
                        jpg = _download_event_photo_with_session(
                            sess, dev, match_list[0]["faceURL"], clean_user, clean_pass, timeout=timeout
                        )
                        if jpg and len(jpg) > 500:
                            return jpg
            except Exception as exc_s:
                logger.debug("FDSearch rasm olishda xato (%s, emp=%s): %s", dev.ip_address, emp_no, exc_s)

            # 2. Eski modellar uchun FaceDataRecord fallback
            rec_url = f"{base_url}/ISAPI/Intelligent/FDLib/FaceDataRecord?FPID={quote(emp_no)}&FDID=1"
            try:
                res = _session_isapi_call(
                    sess, "GET", rec_url, clean_user, clean_pass, allow_fallback=True, timeout=timeout
                )
                if res.status_code == 200 and res.content:
                    jpg = _extract_jpeg_bytes(res.content)
                    if jpg and len(jpg) > 500:
                        return jpg
            except Exception as exc:
                logger.debug("FDLib FaceDataRecord xato (%s, emp=%s): %s", dev.ip_address, emp_no, exc)
        finally:
            sess.close()
    return None


# ╔═══════════════════════════════════════════════════════════╗
# ║             MASOFAVIY BOSHQARUV (ESHIKNI OCHISH)          ║
# ╚═══════════════════════════════════════════════════════════╝

def remote_door_control(device: TurnstileDevice, cmd: str = "open") -> Tuple[bool, str]:
    """
    Turniket eshigini masofadan boshqarish.
    cmd variantlari: 'open' (ochish), 'close' (yopish), 'alwaysOpen' (doimiy ochiq), 'alwaysClose' (bloklash).
    """
    url = f"{_device_base_url(device.ip_address, device.port)}/ISAPI/AccessControl/RemoteControl/door/{device.door_number}"
    xml_data = f"<RemoteControlDoor><cmd>{cmd}</cmd></RemoteControlDoor>"

    cmd_labels = {
        "open": "Eshik ochildi",
        "close": "Eshik yopildi",
        "alwaysOpen": "Turniket erkin o'tish rejimiga o'tkazildi (Doimiy ochiq)",
        "alwaysClose": "Turniket to'liq bloklandi (Yopiq)",
    }

    try:
        res = _isapi_request(
            "PUT",
            url,
            device.username,
            device.password,
            data=xml_data,
            headers={"Content-Type": "application/xml"},
            timeout=5,
        )
        if res.status_code == 200:
            return True, cmd_labels.get(cmd, "Buyruq muvaffaqiyatli bajarildi")
        if res.status_code == 401:
            return False, _format_401_message(res)
        return False, f"Qurilma xatosi ({res.status_code}): {res.text[:100]}"
    except Exception as e:
        return False, f"Ulanish xatosi: {str(e)}"


def sync_device_time(device: TurnstileDevice) -> Tuple[bool, str]:
    """Turniket apparat soatini server vaqti bilan to'g'irlash (ISAPI System/time)."""
    url = f"{_device_base_url(device.ip_address, device.port)}/ISAPI/System/time"

    now = timezone.localtime(timezone.now())
    now_str = now.isoformat(timespec="seconds")
    xml_data = f"""<?xml version="1.0" encoding="UTF-8"?>
<Time version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">
<timeMode>manual</timeMode>
<localTime>{now_str}</localTime>
<timeZone>CST-5:00:00</timeZone>
</Time>"""

    try:
        res = _isapi_request(
            "PUT",
            url,
            device.username,
            device.password,
            data=xml_data,
            headers={"Content-Type": "application/xml"},
            timeout=5,
        )
        if res.status_code == 200:
            return True, f"Turniket vaqti yangilandi: {now.strftime('%d.%m.%Y %H:%M:%S')}"
        if res.status_code == 401:
            return False, _format_401_message(res)
        return False, f"Vaqtni o'rnatib bo'lmadi ({res.status_code})"
    except Exception as e:
        return False, f"Ulanish xatosi: {str(e)}"


# ╔═══════════════════════════════════════════════════════════╗
# ║         ORQA FONDA AVTOMATIK SINXRONIZATSIYA              ║
# ╚═══════════════════════════════════════════════════════════╝

_auto_sync_thread = None
_auto_sync_running = False
_sync_lock = threading.Lock()
_last_sync_info = {
    "is_running": False,
    "last_run": None,
    "last_result": None,
    "total_auto_imported": 0,
    "total_logs_imported": 0,
    "interval_seconds": 60,
}


def get_auto_sync_status() -> dict:
    """Avtomatik sinxronizatsiya holatini qaytaradi."""
    return {
        "is_running": _last_sync_info["is_running"],
        "last_run": (
            timezone.localtime(_last_sync_info["last_run"]).strftime("%d.%m.%Y %H:%M:%S")
            if _last_sync_info["last_run"]
            else "Hali bajarilmadi"
        ),
        "total_auto_imported": _last_sync_info["total_auto_imported"],
        "total_logs_imported": _last_sync_info["total_logs_imported"],
        "interval_seconds": _last_sync_info["interval_seconds"],
        "last_result": _last_sync_info["last_result"],
    }


def start_background_auto_sync(interval_seconds: int = 60):
    """
    Orqa fonda xodimlarni va loglarni barcha turniketlardan
    har interval_seconds soniyada AVTOMATIK olib turuvchi va tarmoq uzilganda
    tiklangach o'zi davom etuvchi mustaqil daemon thread.
    """
    global _auto_sync_thread, _auto_sync_running
    with _sync_lock:
        if _auto_sync_running:
            return
        _auto_sync_running = True
        _last_sync_info["is_running"] = True
        _last_sync_info["interval_seconds"] = interval_seconds

    def _auto_sync_worker():
        from django.db import close_old_connections

        logger.info(
            f"[AVTO-SINXRONIZATSIYA] Turniket xizmati ishga tushdi (Har {interval_seconds} sek)."
        )
        cycle = 0
        offline_ips = set()
        backfilled_device_ids = set()

        while _auto_sync_running:
            cycle += 1
            any_offline = False
            try:
                close_old_connections()

                # Har bir faol (parolli) turniket uchun bazada 7 kundan eski tarix yo'q bo'lsa,
                # avtomatik 60 kunlik barcha turniket loglarini orqa fonda yuklaymiz!
                try:
                    if not _backfill_status["running"]:
                        cutoff = timezone.now() - timedelta(days=7)
                        for dev in TurnstileDevice.objects.filter(is_active=True).exclude(password=""):
                            if dev.id in backfilled_device_ids:
                                continue
                            has_old = AccessLog.objects.filter(device=dev, timestamp__lt=cutoff).exists()
                            backfilled_device_ids.add(dev.id)
                            if not has_old:
                                logger.info(
                                    "[AVTO-SINXRONIZATSIYA] %s (%s) uchun eski loglar topilmadi — turniketdagi BARCHA loglarni avtomatik yuklash boshlanmoqda...",
                                    dev.name,
                                    dev.ip_address,
                                )
                                start_historical_backfill_async(days_back=0, device_id=dev.id)
                                break
                except Exception as bf_exc:
                    logger.debug("Auto backfill tekshiruvida xato: %s", bf_exc)

                # Tarmoq uzilib qayta ulangan qurilmalarni aniqlash
                emp_res = None
                run_emp_sync = (cycle == 1 or cycle % 10 == 0 or bool(offline_ips))

                if run_emp_sync:
                    emp_res = sync_employees_from_turnstiles(respect_cooldown=True)
                    imported = emp_res.get("imported_count", 0)
                    if imported > 0:
                        _last_sync_info["total_auto_imported"] += imported
                        logger.info(f"[AVTO-SINXRONIZATSIYA] {imported} ta yangi xodim qo'shildi!")

                # Yangi o'tish loglarini tezkor inkremental yuklash
                log_res = sync_all_turnstile_logs(days_back=None, respect_cooldown=True)
                logs_saved = log_res.get("total_saved", 0)
                if logs_saved > 0:
                    _last_sync_info["total_logs_imported"] += logs_saved
                    logger.info(f"[AVTO-SINXRONIZATSIYA] Turniketlardan {logs_saved} ta yangi log yuklandi!")

                current_offline = set()
                for d in log_res.get("details", []):
                    ip = d.get("ip")
                    if d.get("error"):
                        any_offline = True
                        if ip:
                            current_offline.add(ip)
                            if ip not in offline_ips:
                                logger.warning(f"[TARMOQ] {d.get('device')} ({ip}) tarmoqdan uzildi: {d.get('error')}")
                    elif ip and ip in offline_ips:
                        logger.info(f"[TARMOQ TIKLANDI] {d.get('device')} ({ip}) qayta ulandi! Loglar sinxronlanmoqda.")
                offline_ips = current_offline

                _last_sync_info["last_run"] = timezone.now()
                _last_sync_info["last_result"] = {
                    "employees": emp_res,
                    "logs": log_res,
                }

                # Kunlik/oylik Telegram hisobotlari va kunlik baza zaxirasi (Backup) jadvalini tekshirish
                try:
                    from .telegram_service import check_and_run_scheduled_telegram_reports
                    check_and_run_scheduled_telegram_reports()
                except Exception as tg_rep_exc:
                    logger.debug("Rejali Telegram hisobot xatosi: %s", tg_rep_exc)

                try:
                    from .backup_service import check_and_run_scheduled_backup
                    check_and_run_scheduled_backup()
                except Exception as bk_exc:
                    logger.debug("Rejali backup xatosi: %s", bk_exc)
            except Exception as e:
                any_offline = True
                logger.error(f"[AVTO-SINXRONIZATSIYA] Xatolik (qayta uriniladi): {e}")
            finally:
                try:
                    close_old_connections()
                except Exception:
                    pass

            # Agar Telegram bot yoqilgan bo'lsa, uning tezlik sozlamasini inobatga olamiz
            effective_interval = interval_seconds
            try:
                from .models import TelegramBotSettings
                tg_cfg = TelegramBotSettings.objects.filter(pk=1).first()
                if tg_cfg and tg_cfg.is_enabled and tg_cfg.bot_token:
                    effective_interval = max(5, min(300, int(tg_cfg.sync_interval_seconds or 15)))
                    _last_sync_info["interval_seconds"] = effective_interval
            except Exception:
                pass

            # Agar tarmoq uzilgan bo'lsa, tezroq (15 sek) qayta tekshiramiz
            wait_sec = min(15, effective_interval) if any_offline else effective_interval
            for _ in range(max(1, wait_sec // 2)):
                if not _auto_sync_running:
                    break
                time.sleep(2)

    _auto_sync_thread = threading.Thread(
        target=_auto_sync_worker,
        daemon=True,
        name="TurnstileAutoSyncThread",
    )
    _auto_sync_thread.start()


# ╔═══════════════════════════════════════════════════════════╗
# ║      IKKI TOMONLAMA SINXRONIZATSIYA (PUSH / DELETE)        ║
# ╚═══════════════════════════════════════════════════════════╝

def _prepare_face_jpeg_bytes(photo_path: str, max_bytes: int = 180 * 1024, max_dim: int = 800) -> bytes:
    """
    Rasmni Hikvision turniketlari talabiga moslaydi:
    EXIF orientatsiyani to'g'rilaydi, RGB ga o'tkazadi, baseline JPEG (progressive=False)
    va <= max_bytes (odatda 180 KB, Hikvision 200 KB limitidan past) qilib siqadi.
    """
    with open(photo_path, "rb") as f:
        raw_bytes = f.read()

    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        if len(raw_bytes) <= 200 * 1024:
            return raw_bytes
        raise ValueError(f"Pillow kutubxonasi topilmadi va rasm hajmi 200 KB dan katta ({len(raw_bytes)} bayt)") from exc

    try:
        with Image.open(io.BytesIO(raw_bytes)) as opened:
            im = ImageOps.exif_transpose(opened)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            else:
                im = im.copy()
    except Exception as exc:
        if len(raw_bytes) <= 200 * 1024:
            return raw_bytes
        raise ValueError(f"Rasmni ochib bo'lmadi ({exc}) va hajmi 200 KB dan katta") from exc

    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", getattr(Image, "LANCZOS", Image.BICUBIC))
    dims = [max_dim] + [d for d in (640, 480, 360) if d < max_dim]
    qualities = (88, 82, 75, 68, 60, 50)
    last_buf = b""

    for dim in dims:
        work = im.copy()
        work.thumbnail((dim, dim), resample)
        for q in qualities:
            out = io.BytesIO()
            work.save(
                out,
                format="JPEG",
                quality=q,
                progressive=False,
                optimize=True,
                subsampling="4:2:0",
            )
            last_buf = out.getvalue()
            if len(last_buf) <= max_bytes:
                return last_buf

    if last_buf and len(last_buf) <= 200 * 1024:
        return last_buf
    raise ValueError(f"Rasmni {max_bytes // 1024} KB gacha siqib bo'lmadi ({len(last_buf)} bayt)")


def _check_hikvision_response(res: requests.Response) -> Tuple[bool, str, str]:
    """
    Hikvision ISAPI JSON/XML javobini tekshiradi.
    Qaytaradi: (is_ok, sub_status_code, error_message).
    """
    if res.status_code == 401:
        return False, "401", _format_401_message(res)

    text = (res.text or "").strip()
    status_code_val = None
    sub_code = ""
    status_str = ""
    err_msg = ""

    if text:
        try:
            data = res.json()
            if isinstance(data, dict):
                status_code_val = data.get("statusCode")
                sub_code = str(data.get("subStatusCode") or "").strip()
                status_str = str(data.get("statusString") or "").strip()
                err_msg = str(data.get("errorMsg") or "").strip()
        except Exception:
            try:
                root = ET.fromstring(text)
                fields = {}
                for elem in root.iter():
                    tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                    if elem.text:
                        fields[tag] = elem.text.strip()
                status_code_val = fields.get("statusCode")
                sub_code = fields.get("subStatusCode", "")
                status_str = fields.get("statusString", "")
                err_msg = fields.get("errorMsg", "")
            except Exception:
                pass

    http_ok = res.status_code in (200, 201)
    try:
        sc_ok = status_code_val is None or int(status_code_val) == 1
    except (TypeError, ValueError):
        sc_ok = True
    sub_ok = (not sub_code) or (sub_code.lower() == "ok")

    if http_ok and sc_ok and sub_ok:
        return True, sub_code or "ok", ""

    parts = [f"HTTP {res.status_code}"]
    if sub_code:
        parts.append(sub_code)
    elif status_str:
        parts.append(status_str)
    if err_msg and err_msg.lower() != (sub_code or "").lower():
        parts.append(err_msg)
    elif not sub_code and not status_str and text:
        parts.append(text[:140])

    return False, sub_code, " - ".join(parts)


_FACE_REJECT_KEYWORDS = (
    "facedetect",
    "noface",
    "multiface",
    "picsize",
    "imagequality",
    "facescore",
    "lowquality",
    "faceangle",
    "eyesdistance",
    "picformat",
)
_ENDPOINT_OR_FORMAT_KEYWORDS = (
    "notsupport",
    "badjson",
    "invalidoperation",
    "invalidformat",
)


def _is_true_face_rejection(sub_code: str, err_msg: str) -> bool:
    combined = f"{sub_code} {err_msg}".lower()
    if any(k in combined for k in _ENDPOINT_OR_FORMAT_KEYWORDS):
        return False
    return any(k in combined for k in _FACE_REJECT_KEYWORDS)


def _upload_face_to_device(base: str, device: TurnstileDevice, emp_no: str, img_bytes: bytes) -> Tuple[bool, str]:
    """
    Xodim yuz rasmini Hikvision terminaliga yuklaydi/yangilaydi.
    Avval zamonaviy FDSetUp (PUT, img/FaceImage), kerak bo'lsa FDSearch/Delete + FaceDataRecord (POST) ishlatadi.
    """
    fd_meta = json.dumps({
        "faceLibType": "blackFD",
        "FDID": "1",
        "FPID": emp_no,
    })

    def _send_multipart(method: str, endpoint: str, img_field: str) -> requests.Response:
        files = {
            "FaceDataRecord": (None, fd_meta, "application/json"),
            img_field: ("face.jpg", img_bytes, "image/jpeg"),
        }
        return _isapi_request(
            method,
            f"{base}{endpoint}",
            device.username,
            device.password,
            files=files,
            timeout=15,
        )

    # 1-urinish: PUT /ISAPI/Intelligent/FDLib/FDSetUp?format=json ("img")
    res = _send_multipart("PUT", "/ISAPI/Intelligent/FDLib/FDSetUp?format=json", "img")
    ok, sub_code, err_msg = _check_hikvision_response(res)
    if ok:
        return True, ""
    if res.status_code == 401 or _is_true_face_rejection(sub_code, err_msg):
        return False, err_msg

    last_err = err_msg
    combined = f"{sub_code} {err_msg}".lower()

    # 2-urinish: FDSetUp da "FaceImage" maydon nomi bilan qayta urinish
    if res.status_code == 400 or any(k in combined for k in ("badjson", "invaliddata", "invalidformat")):
        res2 = _send_multipart("PUT", "/ISAPI/Intelligent/FDLib/FDSetUp?format=json", "FaceImage")
        ok2, sub_code2, err_msg2 = _check_hikvision_response(res2)
        if ok2:
            return True, ""
        if res2.status_code == 401 or _is_true_face_rejection(sub_code2, err_msg2):
            return False, err_msg2
        last_err = err_msg2

    # 3-urinish: Eski proshivkalar uchun FDSearch/Delete + POST FaceDataRecord
    try:
        _isapi_request(
            "PUT",
            f"{base}/ISAPI/Intelligent/FDLib/FDSearch/Delete?format=json&FDID=1&faceLibType=blackFD",
            device.username,
            device.password,
            json={"FPID": [{"value": emp_no}]},
            timeout=10,
        )
    except Exception as del_exc:
        logger.debug("FDSearch/Delete e'tiborsiz (%s, emp=%s): %s", device.name, emp_no, del_exc)

    res3 = _send_multipart("POST", "/ISAPI/Intelligent/FDLib/FaceDataRecord?format=json", "img")
    ok3, sub_code3, err_msg3 = _check_hikvision_response(res3)
    if ok3:
        return True, ""
    if res3.status_code == 401 or _is_true_face_rejection(sub_code3, err_msg3):
        return False, err_msg3
    last_err = err_msg3

    combined3 = f"{sub_code3} {err_msg3}".lower()
    if res3.status_code == 400 or any(k in combined3 for k in ("badjson", "invaliddata", "invalidformat")):
        res4 = _send_multipart("POST", "/ISAPI/Intelligent/FDLib/FaceDataRecord?format=json", "FaceImage")
        ok4, _, err_msg4 = _check_hikvision_response(res4)
        if ok4:
            return True, ""
        last_err = err_msg4

    return False, last_err


def push_employee_to_device(device: TurnstileDevice, employee: Employee) -> Dict:
    """
    Xodim ma'lumotlari, karta raqami va yuz rasmini bitta Hikvision turniketiga yuboradi (yoki yangilaydi).
    """
    base = _device_base_url(device.ip_address, device.port)
    emp_no = str(employee.tab_number).strip()
    result = {
        "ok": False,
        "device": device.name,
        "ip": device.ip_address,
        "user_synced": False,
        "card_synced": False,
        "face_synced": False,
        "has_photo": False,
        "face_error": "",
        "error": "",
    }
    if not emp_no:
        result["error"] = "Tabel raqami bo'sh"
        return result

    user_payload = {
        "UserInfo": {
            "employeeNo": emp_no,
            "name": (employee.full_name or emp_no)[:32],
            "userType": "normal",
            "Valid": {
                "enable": bool(employee.is_active),
                "beginTime": "2024-01-01T00:00:00",
                "endTime": "2037-12-31T23:59:59",
            },
            "doorRight": "1",
            "RightPlan": [{"doorNo": 1, "planTemplateNo": "1"}],
        }
    }

    try:
        res = _isapi_request(
            "POST",
            f"{base}/ISAPI/AccessControl/UserInfo/Record?format=json",
            device.username,
            device.password,
            json=user_payload,
            timeout=10,
        )
        # Agar xodim terminalda mavjud bo'lsa, Modify orqali yangilaymiz
        if res.status_code not in (200, 201) or (
            "employeeNoAlreadyExist" in (res.text or "")
        ):
            mod_res = _isapi_request(
                "PUT",
                f"{base}/ISAPI/AccessControl/UserInfo/Modify?format=json",
                device.username,
                device.password,
                json=user_payload,
                timeout=10,
            )
            if mod_res.status_code in (200, 201):
                result["user_synced"] = True
            elif res.status_code in (200, 201):
                result["user_synced"] = True
            else:
                result["error"] = (
                    _format_401_message(mod_res)
                    if mod_res.status_code == 401
                    else f"UserInfo xatosi ({mod_res.status_code}): {(mod_res.text or '')[:160]}"
                )
                return result
        else:
            result["user_synced"] = True

        # Karta raqami raqamli bo'lsa CardInfo orqali biriktiramiz
        card_uid = str(employee.card_uid or "").strip()
        if card_uid and not card_uid.upper().startswith("CARD_") and card_uid.isdigit():
            card_payload = {
                "CardInfo": {
                    "employeeNo": emp_no,
                    "cardNo": card_uid,
                    "cardType": "normalCard",
                }
            }
            try:
                c_res = _isapi_request(
                    "POST",
                    f"{base}/ISAPI/AccessControl/CardInfo/Record?format=json",
                    device.username,
                    device.password,
                    json=card_payload,
                    timeout=8,
                )
                if c_res.status_code in (200, 201) or "cardNoAlreadyExist" in (c_res.text or ""):
                    result["card_synced"] = True
            except Exception as card_exc:
                logger.debug("CardInfo push e'tiborsiz (%s): %s", device.name, card_exc)

        # Yuz rasmi mavjud bo'lsa tayyorlab FDSetUp/FaceDataRecord orqali yuklaymiz
        if employee.photo:
            try:
                photo_path = employee.photo.path
                if photo_path and os.path.isfile(photo_path):
                    result["has_photo"] = True
                    img_bytes = _prepare_face_jpeg_bytes(photo_path)
                    face_ok, face_err = _upload_face_to_device(base, device, emp_no, img_bytes)
                    result["face_synced"] = face_ok
                    result["face_error"] = face_err
                    if not face_ok:
                        logger.warning("Face upload xatosi (%s, emp=%s): %s", device.name, emp_no, face_err)
            except Exception as face_exc:
                result["has_photo"] = True
                result["face_error"] = str(face_exc)
                logger.warning("Face upload xatosi (%s, emp=%s): %s", device.name, emp_no, face_exc)

        result["ok"] = result["user_synced"] and (not result["has_photo"] or result["face_synced"])
        if result["user_synced"] and result["has_photo"] and not result["face_synced"]:
            result["error"] = f"Yuz rasmi yuklanmadi: {result['face_error'] or 'noma`lum xato'}"
        return result
    except Exception as exc:
        result["error"] = str(exc)
        return result


def delete_employee_from_device(device: TurnstileDevice, employee_no: str) -> Dict:
    """Xodimni bitta Hikvision turniket xotirasidan o'chiradi."""
    base = _device_base_url(device.ip_address, device.port)
    emp_no = str(employee_no or "").strip()
    if not emp_no:
        return {"ok": False, "device": device.name, "ip": device.ip_address, "error": "Tabel raqami bo'sh"}

    payload = {
        "UserInfoDetail": {
            "mode": "byEmployeeNo",
            "EmployeeNoList": [{"employeeNo": emp_no}],
        }
    }
    try:
        res = _isapi_request(
            "PUT",
            f"{base}/ISAPI/AccessControl/UserInfoDetail/Delete?format=json",
            device.username,
            device.password,
            json=payload,
            timeout=10,
        )
        ok = res.status_code in (200, 204)
        err = "" if ok else (
            _format_401_message(res)
            if res.status_code == 401
            else f"O'chirish xatosi ({res.status_code}): {(res.text or '')[:160]}"
        )
        return {"ok": ok, "device": device.name, "ip": device.ip_address, "error": err}
    except Exception as exc:
        return {"ok": False, "device": device.name, "ip": device.ip_address, "error": str(exc)}


def push_employee_to_all_turnstiles(employee: Employee) -> Dict:
    """Xodimni barcha faol turniketlarga yuboradi."""
    devices = list(TurnstileDevice.objects.filter(is_active=True))
    details = []
    success = 0
    failed = 0
    for dev in devices:
        res = push_employee_to_device(dev, employee)
        details.append(res)
        if res.get("ok"):
            success += 1
        else:
            failed += 1
    return {"total": len(devices), "success": success, "failed": failed, "details": details}


def delete_employee_from_all_turnstiles(employee_no: str) -> Dict:
    """Xodimni barcha faol turniketlardan o'chiradi."""
    devices = list(TurnstileDevice.objects.filter(is_active=True))
    details = []
    success = 0
    failed = 0
    for dev in devices:
        res = delete_employee_from_device(dev, employee_no)
        details.append(res)
        if res.get("ok"):
            success += 1
        else:
            failed += 1
    return {"total": len(devices), "success": success, "failed": failed, "details": details}
