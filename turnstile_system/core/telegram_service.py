"""
Turniket kirish/chiqish hodisalarini Telegram Bot orqali yuborish servisi.
Telegram Bot API (HTTP requests) orqali ishlaydi — Waitress / Django / PyInstaller .exe
muhitida hech qanday qo'shimcha bog'liqliksiz va bloklamasdan orqa fonda rasm + matn yuboradi.
"""

import html
import logging
import sys
import threading
from datetime import datetime, time as dt_time, timedelta
from typing import Dict, Iterable, List, Optional, Tuple

import requests
from django.utils import timezone

from .models import AccessLog, TelegramBotSettings, UnknownAccessEvent

logger = logging.getLogger(__name__)

# Tarixiy (eski) loglarni sinxronizatsiya qilganda Telegramga spam ketmasligi uchun chegara (daqiqa)
MAX_EVENT_AGE_MINUTES = 15


def _telegram_api_request(
    token: str,
    method: str,
    payload: Optional[dict] = None,
    files: Optional[dict] = None,
    timeout: int = 10,
) -> Tuple[bool, dict, str]:
    """Telegram Bot API ga so'rov yuboradi (JSON yoki multipart/form-data)."""
    clean_token = (token or "").strip()
    if not clean_token:
        return False, {}, "Bot token kiritilmagan"

    url = f"https://api.telegram.org/bot{clean_token}/{method}"
    try:
        if files is not None:
            res = requests.post(url, data=payload or {}, files=files, timeout=timeout)
        elif payload is not None:
            res = requests.post(url, json=payload, timeout=timeout)
        else:
            res = requests.get(url, timeout=timeout)
        data = res.json() if res.content else {}
        if res.status_code == 200 and data.get("ok"):
            return True, data, ""
        err_desc = data.get("description") or f"HTTP {res.status_code}"
        return False, data, err_desc
    except requests.exceptions.Timeout:
        return False, {}, "Telegram serveriga ulanish vaqti tugadi (Timeout)"
    except Exception as exc:
        return False, {}, f"Tarmoq xatosi: {exc}"


def _is_first_entry_of_day(log: AccessLog) -> bool:
    """Berilgan KIRISH yozuvi xodimning shu kundagi birinchi kirishi ekanligini tekshiradi."""
    if log.action != "KIRISH":
        return False
    local_ts = timezone.localtime(log.timestamp)
    tz = timezone.get_current_timezone()
    day_start = timezone.make_aware(datetime.combine(local_ts.date(), dt_time.min), tz)
    return not AccessLog.objects.filter(
        employee_id=log.employee_id,
        action="KIRISH",
        timestamp__gte=day_start,
        timestamp__lt=log.timestamp,
    ).exists()


def _get_late_minutes_if_applicable(log: AccessLog) -> int:
    """Faqat kunning birinchi KIRISH yozuvi uchun kechikish daqiqasini qaytaradi (aks holda 0)."""
    if log.action != "KIRISH" or not _is_first_entry_of_day(log):
        return 0
    local_ts = timezone.localtime(log.timestamp)
    emp = log.employee
    ws = emp.effective_work_start
    tol = emp.effective_late_tolerance
    threshold = (datetime.combine(local_ts.date(), ws) + timedelta(minutes=tol)).time()
    if threshold < local_ts.time() < dt_time(14, 0):
        diff_sec = (
            datetime.combine(local_ts.date(), local_ts.time())
            - datetime.combine(local_ts.date(), ws)
        ).total_seconds()
        return max(0, int(diff_sec // 60))
    return 0


def _format_access_log_message(log: AccessLog, cfg: TelegramBotSettings) -> str:
    """AccessLog yozuvidan chiroyli HTML Telegram xabarini tayyorlaydi."""
    emp = log.employee
    local_ts = timezone.localtime(log.timestamp)
    time_str = local_ts.strftime("%d.%m.%Y %H:%M:%S")

    if log.action == "KIRISH":
        badge = "🟢 <b>KIRISH</b>"
    else:
        badge = "🔴 <b>CHIQISH</b>"

    lines = [badge, ""]
    lines.append(f"👤 <b>Xodim:</b> {html.escape(emp.full_name)}")
    lines.append(f"🆔 <b>Tabel №:</b> <code>{html.escape(str(emp.tab_number))}</code>")

    if cfg.include_department:
        dept_txt = emp.department_name
        if emp.position:
            dept_txt = f"{dept_txt} ({emp.position})"
        lines.append(f"🏢 <b>Bo'lim:</b> {html.escape(dept_txt)}")

    if cfg.include_device:
        if log.device:
            lines.append(f"🚪 <b>Turniket:</b> {html.escape(log.device.name)}")
        elif log.is_manual:
            lines.append("✋ <b>Manba:</b> Qo'lda kiritilgan")
        elif log.note:
            lines.append(f"🚪 <b>Manba:</b> {html.escape(log.note)}")

    # Kechikish faqat kunning BIRINCHI kirishida tekshiriladi
    late_min = _get_late_minutes_if_applicable(log)
    if late_min > 0:
        lines.append(f"⏰ <b>Holat:</b> ⚠️ Kechikish (+{late_min} daqiqa)")

    lines.append(f"🕒 <b>Vaqt:</b> <code>{time_str}</code>")
    return "\n".join(lines)


def _should_notify(log: AccessLog, cfg: TelegramBotSettings, enforce_recency: bool = True) -> bool:
    """Berilgan log uchun Telegram xabari yuborilishi kerakligini tekshiradi."""
    if not cfg.is_enabled or not cfg.bot_token:
        return False
    if not cfg.get_chat_id_list():
        return False
    if log.is_manual and not cfg.notify_manual:
        return False
    if log.action == "KIRISH" and not cfg.notify_entry:
        return False
    if log.action == "CHIQISH" and not cfg.notify_exit:
        return False

    # Tarixiy sinxronizatsiyada eski yozuvlarni yubormaslik
    if enforce_recency:
        now = timezone.now()
        age_sec = abs((now - log.timestamp).total_seconds())
        if age_sec > MAX_EVENT_AGE_MINUTES * 60:
            return False

    # Faqat kechikkanlarni yuborish rejimi
    if cfg.notify_late_only:
        if _get_late_minutes_if_applicable(log) <= 0:
            return False

    return True


def _resolve_log_photo(log: AccessLog, picture_url: str = "") -> Optional[bytes]:
    """Avval turniket kamerasidan jonli o'tish rasmini, bo'lmasa xodim profil rasmini oladi."""
    try:
        from .hikvision_service import fetch_event_photo_from_device, fetch_employee_face_photo
        if picture_url and log.device:
            photo = fetch_event_photo_from_device(log.device, picture_url)
            if photo:
                return photo
        return fetch_employee_face_photo(log.employee.tab_number, preferred_device=log.device)
    except Exception as exc:
        logger.debug("[TELEGRAM] Rasm olishda xato: %s", exc)
        return None


def _dispatch_logs_sync(
    log_ids: List[int],
    enforce_recency: bool = True,
    picture_urls: Optional[Dict[int, str]] = None,
    photo_bytes_map: Optional[Dict[int, bytes]] = None,
):
    """Background thread ichida loglarni Telegram chatlariga (rasm bilan) yuboradi."""
    from django.db import close_old_connections

    pic_map = picture_urls or {}
    bytes_map = photo_bytes_map or {}

    try:
        close_old_connections()
        cfg = TelegramBotSettings.get_solo()
        if not cfg.is_enabled or not cfg.bot_token:
            return
        chat_ids = cfg.get_chat_id_list()
        if not chat_ids:
            return

        logs = list(
            AccessLog.objects.filter(id__in=log_ids)
            .select_related("employee", "employee__department", "employee__schedule", "device")
            .order_by("timestamp")
        )

        sent_count = 0
        last_err = ""

        for log in logs:
            if not _should_notify(log, cfg, enforce_recency=enforce_recency):
                continue
            text = _format_access_log_message(log, cfg)
            if getattr(cfg, "send_photo", True):
                photo_bytes = bytes_map.get(log.id) or _resolve_log_photo(log, pic_map.get(log.id, ""))
            else:
                photo_bytes = None

            for cid in chat_ids:
                ok = False
                err = ""
                if photo_bytes:
                    ok, _, err = _telegram_api_request(
                        cfg.bot_token,
                        "sendPhoto",
                        payload={
                            "chat_id": cid,
                            "caption": text,
                            "parse_mode": "HTML",
                        },
                        files={"photo": ("turnstile.jpg", photo_bytes, "image/jpeg")},
                    )
                if not ok:
                    ok, _, err = _telegram_api_request(
                        cfg.bot_token,
                        "sendMessage",
                        payload={
                            "chat_id": cid,
                            "text": text,
                            "parse_mode": "HTML",
                            "disable_web_page_preview": True,
                        },
                    )
                if ok:
                    sent_count += 1
                else:
                    last_err = f"Chat {cid}: {err}"
                    logger.warning("[TELEGRAM] Xabar yuborishda xato (%s): %s", cid, err)

        if sent_count > 0 or last_err:
            cfg.total_sent = (cfg.total_sent or 0) + sent_count
            if sent_count > 0:
                cfg.last_sent_at = timezone.now()
                if not last_err:
                    cfg.last_error = ""
            if last_err:
                cfg.last_error = last_err[:500]
            cfg.save(update_fields=["total_sent", "last_sent_at", "last_error", "updated_at"])
    except Exception as exc:
        logger.error("[TELEGRAM] Background dispatch xatosi: %s", exc)
    finally:
        try:
            close_old_connections()
        except Exception:
            pass


def notify_access_logs_async(
    logs: Iterable[AccessLog],
    enforce_recency: bool = True,
    picture_urls: Optional[Dict[int, str]] = None,
    photo_bytes_map: Optional[Dict[int, bytes]] = None,
):
    """Yangi AccessLog yozuvlarini bloklamasdan orqa fonda Telegram botga yuboradi."""
    if "test" in sys.argv:
        return
    log_ids = [l.id for l in logs if getattr(l, "id", None)]
    if not log_ids:
        return
    try:
        if not TelegramBotSettings.objects.filter(pk=1, is_enabled=True).exclude(bot_token="").exists():
            return
    except Exception:
        return
    threading.Thread(
        target=_dispatch_logs_sync,
        args=(log_ids, enforce_recency, picture_urls or {}, photo_bytes_map or {}),
        daemon=True,
        name="TelegramNotifyThread",
    ).start()


def _format_unknown_event_message(ev: UnknownAccessEvent, cfg: TelegramBotSettings) -> str:
    """Turniketdan o'tgan noma'lum shaxs (begona yuz/karta) uchun Telegram xabarini shakllantiradi."""
    local_ts = timezone.localtime(ev.timestamp)
    time_str = local_ts.strftime("%d.%m.%Y %H:%M:%S")
    lines = ["🚨 <b>NOMA'LUM SHAXS (RO'YXATDA YO'Q)</b>", ""]
    if ev.reason:
        lines.append(f"⚠️ <b>Holat:</b> {html.escape(ev.reason)}")
    if ev.card_no:
        lines.append(f"💳 <b>Karta / ID:</b> <code>{html.escape(ev.card_no)}</code>")
    if cfg.include_device and ev.device:
        lines.append(f"🚪 <b>Turniket:</b> {html.escape(ev.device.name)}")
    lines.append(f"🕒 <b>Vaqt:</b> <code>{time_str}</code>")
    return "\n".join(lines)


def _dispatch_unknown_events_sync(
    event_ids: List[int],
    enforce_recency: bool = True,
    photo_bytes_map: Optional[Dict[int, bytes]] = None,
):
    """Noma'lum shaxs hodisalarini Telegram chatlariga (iloji bo'lsa kamera rasmi bilan) yuboradi."""
    from django.db import close_old_connections

    bytes_map = photo_bytes_map or {}

    try:
        close_old_connections()
        cfg = TelegramBotSettings.get_solo()
        if not cfg.is_enabled or not cfg.bot_token or not getattr(cfg, "notify_unknown_persons", True):
            return
        chat_ids = cfg.get_chat_id_list()
        if not chat_ids:
            return

        events = list(
            UnknownAccessEvent.objects.filter(id__in=event_ids, notified_telegram=False)
            .select_related("device")
            .order_by("timestamp")
        )
        now = timezone.now()
        sent_count = 0
        last_err = ""

        for ev in events:
            if enforce_recency and abs((now - ev.timestamp).total_seconds()) > MAX_EVENT_AGE_MINUTES * 60:
                continue

            text = _format_unknown_event_message(ev, cfg)
            photo_bytes = None
            if getattr(cfg, "send_photo", True):
                photo_bytes = bytes_map.get(ev.id)
                if not photo_bytes and ev.picture_url and ev.device:
                    try:
                        from .hikvision_service import fetch_event_photo_from_device
                        photo_bytes = fetch_event_photo_from_device(ev.device, ev.picture_url)
                    except Exception:
                        photo_bytes = None

            ev_sent = False
            for cid in chat_ids:
                ok = False
                err = ""
                if photo_bytes:
                    ok, _, err = _telegram_api_request(
                        cfg.bot_token,
                        "sendPhoto",
                        payload={"chat_id": cid, "caption": text, "parse_mode": "HTML"},
                        files={"photo": ("unknown.jpg", photo_bytes, "image/jpeg")},
                    )
                if not ok:
                    ok, _, err = _telegram_api_request(
                        cfg.bot_token,
                        "sendMessage",
                        payload={"chat_id": cid, "text": text, "parse_mode": "HTML"},
                    )
                if ok:
                    sent_count += 1
                    ev_sent = True
                else:
                    last_err = f"Chat {cid}: {err}"

            if ev_sent:
                ev.notified_telegram = True
                ev.save(update_fields=["notified_telegram"])

        if sent_count > 0 or last_err:
            cfg.total_sent = (cfg.total_sent or 0) + sent_count
            if sent_count > 0:
                cfg.last_sent_at = timezone.now()
                if not last_err:
                    cfg.last_error = ""
            if last_err:
                cfg.last_error = last_err[:500]
            cfg.save(update_fields=["total_sent", "last_sent_at", "last_error", "updated_at"])
    except Exception as exc:
        logger.error("[TELEGRAM] Unknown event dispatch xatosi: %s", exc)
    finally:
        try:
            close_old_connections()
        except Exception:
            pass


def notify_unknown_events_async(
    event_ids: List[int],
    enforce_recency: bool = True,
    photo_bytes_map: Optional[Dict[int, bytes]] = None,
):
    """Noma'lum shaxs hodisalarini orqa fonda Telegram botga yuboradi."""
    if "test" in sys.argv or not event_ids:
        return
    try:
        if not TelegramBotSettings.objects.filter(
            pk=1, is_enabled=True, notify_unknown_persons=True
        ).exclude(bot_token="").exists():
            return
    except Exception:
        return
    threading.Thread(
        target=_dispatch_unknown_events_sync,
        args=(list(event_ids), enforce_recency, photo_bytes_map or {}),
        daemon=True,
        name="TelegramUnknownNotifyThread",
    ).start()


def record_and_notify_unknown_event(
    device,
    event_dt,
    event_minor: int = 0,
    card_no: str = "",
    reason: str = "",
    picture_url: str = "",
    notify: bool = True,
    enforce_recency: bool = True,
) -> Optional[UnknownAccessEvent]:
    """Noma'lum shaxs hodisasini dublikatsiz saqlaydi va kerak bo'lsa Telegramga yuboradi."""
    if timezone.is_naive(event_dt):
        event_dt = timezone.make_aware(event_dt)

    dup_qs = UnknownAccessEvent.objects.filter(
        device=device,
        event_minor=int(event_minor or 0),
        timestamp__gte=event_dt - timedelta(seconds=2),
        timestamp__lte=event_dt + timedelta(seconds=2),
    )
    if dup_qs.exists():
        return None

    ev = UnknownAccessEvent.objects.create(
        device=device,
        timestamp=event_dt,
        event_minor=int(event_minor or 0),
        card_no=str(card_no or "")[:80],
        reason=str(reason or "Noma'lum shaxs")[:150],
        picture_url=str(picture_url or ""),
    )
    if notify:
        notify_unknown_events_async([ev.id], enforce_recency=enforce_recency)
    return ev


def send_test_telegram_message(token: str, chat_ids: List[str]) -> Tuple[bool, str]:
    """Bot tokeni va chat ID larni tekshirib, sinov xabarini yuboradi."""
    ok_me, me_data, err_me = _telegram_api_request(token, "getMe")
    if not ok_me:
        return False, f"Bot tokeni noto'g'ri yoki aloqa yo'q: {err_me}"

    bot_username = me_data.get("result", {}).get("username", "bot")
    if not chat_ids:
        return False, f"Bot (@{bot_username}) ulandi, lekin hech qanday Chat ID kiritilmagan!"

    now_str = timezone.localtime(timezone.now()).strftime("%d.%m.%Y %H:%M:%S")
    test_text = (
        "✅ <b>Smart Control — Sinov xabari</b>\n\n"
        f"🤖 <b>Bot:</b> @{html.escape(bot_username)}\n"
        f"🕒 <b>Vaqt:</b> <code>{now_str}</code>\n"
        "📡 Turniket kirish/chiqish xabarnomalari muvaffaqiyatli ulandi!"
    )

    success_chats = []
    failed_chats = []
    for cid in chat_ids:
        ok, _, err = _telegram_api_request(
            token,
            "sendMessage",
            payload={"chat_id": cid, "text": test_text, "parse_mode": "HTML"},
        )
        if ok:
            success_chats.append(cid)
        else:
            failed_chats.append(f"{cid} ({err})")

    if success_chats and not failed_chats:
        return True, f"@{bot_username} orqali {len(success_chats)} ta chatga sinov xabari yuborildi!"
    if success_chats and failed_chats:
        return True, f"Yuborildi: {', '.join(success_chats)}. Xatolik: {'; '.join(failed_chats)}"
    return False, f"Xabar yuborib bo'lmadi: {'; '.join(failed_chats)}"


def discover_telegram_chats(token: str) -> Tuple[bool, List[Dict], str]:
    """Botga so'nggi yozgan foydalanuvchilar va guruhlarning Chat ID larini topadi (getUpdates)."""
    ok, data, err = _telegram_api_request(token, "getUpdates", payload={"limit": 30})
    if not ok:
        return False, [], err

    chats_by_id: Dict[str, Dict] = {}
    for upd in data.get("result", []):
        msg = upd.get("message") or upd.get("channel_post") or upd.get("my_chat_member") or {}
        chat = msg.get("chat") or {}
        cid = chat.get("id")
        if cid is None:
            continue
        cid_str = str(cid)
        if cid_str not in chats_by_id:
            title = chat.get("title") or " ".join(
                p for p in (chat.get("first_name"), chat.get("last_name")) if p
            ).strip() or chat.get("username") or cid_str
            chats_by_id[cid_str] = {
                "id": cid_str,
                "title": title,
                "type": chat.get("type", "private"),
                "username": chat.get("username", ""),
            }

    return True, list(chats_by_id.values()), ""


def send_document_to_telegram(
    token: str,
    chat_ids: List[str],
    file_bytes: bytes,
    filename: str,
    caption: str = "",
) -> Tuple[bool, str]:
    """Telegram chatlariga fayl (Excel/Zip/PDF) yuboradi."""
    if not (token or "").strip():
        return False, "Bot token kiritilmagan"
    if not chat_ids:
        return False, "Chat ID kiritilmagan"

    ok_any = False
    errors = []
    for cid in chat_ids:
        payload = {"chat_id": cid}
        if caption:
            payload["caption"] = caption[:1000]
            payload["parse_mode"] = "HTML"
        ok, _, err = _telegram_api_request(
            token,
            "sendDocument",
            payload=payload,
            files={"document": (filename, file_bytes, "application/octet-stream")},
            timeout=25,
        )
        if ok:
            ok_any = True
        else:
            errors.append(f"{cid}: {err}")

    if ok_any and not errors:
        return True, f"Fayl ({filename}) {len(chat_ids)} ta chatga yuborildi!"
    if ok_any:
        return True, f"Qisman yuborildi. Xatolar: {'; '.join(errors)}"
    return False, f"Yuborib bo'lmadi: {'; '.join(errors)}"


def send_daily_summary_report(target_date=None, force: bool = False) -> Tuple[bool, str]:
    """Kunlik davomat xulosasini Telegram chatlariga yuboradi."""
    from .models import Employee, OrganizationSettings
    from .attendance_calculator import (
        get_local_date_range_bounds,
        get_holiday_dates_in_range,
        get_employee_leave_dates_map,
        _compute_daily_metrics_from_logs,
    )

    cfg = TelegramBotSettings.get_solo()
    if not cfg.bot_token or not cfg.get_chat_id_list():
        return False, "Bot Token yoki Chat ID sozlanmagan"
    if not force and not (cfg.is_enabled and cfg.daily_report_enabled):
        return False, "Kunlik avtomatik hisobot o'chirilgan"

    now_local = timezone.localtime(timezone.now())
    rep_date = target_date or now_local.date()

    emps = list(Employee.objects.filter(is_active=True).select_related("department", "schedule"))
    start_dt, end_dt = get_local_date_range_bounds(rep_date, rep_date)
    logs = list(
        AccessLog.objects.filter(timestamp__gte=start_dt, timestamp__lte=end_dt)
        .select_related("device")
        .order_by("timestamp")
    )
    logs_by_emp = {}
    for l in logs:
        logs_by_emp.setdefault(l.employee_id, []).append(l)

    holidays = get_holiday_dates_in_range(rep_date, rep_date)
    leaves_map = get_employee_leave_dates_map([e.id for e in emps], rep_date, rep_date)

    present_count = 0
    late_list = []
    absent_count = 0
    leave_count = 0

    for emp in emps:
        emp_logs = logs_by_emp.get(emp.id, [])
        if emp_logs:
            present_count += 1
            m = _compute_daily_metrics_from_logs(emp, rep_date, emp_logs)
            if m["is_late"]:
                late_list.append(f"• {html.escape(emp.full_name)} (+{m['late_minutes']} daq.)")
        elif rep_date in leaves_map.get(emp.id, set()):
            leave_count += 1
        elif rep_date.weekday() in emp.effective_work_weekdays and rep_date not in holidays:
            absent_count += 1

    org = OrganizationSettings.objects.filter(pk=1).first()
    org_header = f"🏢 <b>{html.escape(org.company_name)}</b>\n" if (org and org.company_name) else ""

    lines = [
        f"📊 <b>Smart Control — Kunlik davomat hisoboti</b>",
        f"{org_header}📅 <b>Sana:</b> <code>{rep_date.strftime('%d.%m.%Y')}</code>",
        "",
        f"👥 <b>Jami faol xodimlar:</b> {len(emps)}",
        f"🟢 <b>Kelganlar:</b> {present_count}",
        f"🔴 <b>Kelmaganlar:</b> {absent_count}",
        f"🟡 <b>Sababli / Ta'tilda:</b> {leave_count}",
        f"⏰ <b>Kechikkanlar:</b> {len(late_list)}",
    ]
    if late_list:
        lines.append("")
        lines.append("<b>Kechikkan xodimlar:</b>")
        lines.extend(late_list[:20])
        if len(late_list) > 20:
            lines.append(f"… va yana {len(late_list) - 20} nafar")

    text = "\n".join(lines)
    chat_ids = cfg.get_chat_id_list()
    sent = 0
    errs = []
    for cid in chat_ids:
        ok, _, err = _telegram_api_request(
            cfg.bot_token,
            "sendMessage",
            payload={"chat_id": cid, "text": text, "parse_mode": "HTML"},
        )
        if ok:
            sent += 1
        else:
            errs.append(f"{cid}: {err}")

    if sent > 0:
        cfg.last_daily_report_date = rep_date
        cfg.last_sent_at = timezone.now()
        cfg.total_sent = (cfg.total_sent or 0) + sent
        cfg.save(update_fields=["last_daily_report_date", "last_sent_at", "total_sent", "updated_at"])
        return True, f"Kunlik hisobot ({rep_date:%d.%m.%Y}) {sent} ta chatga yuborildi!"
    return False, f"Kunlik hisobot yuborilmadi: {'; '.join(errs)}"


def send_monthly_summary_report(year: Optional[int] = None, month: Optional[int] = None, force: bool = False) -> Tuple[bool, str]:
    """Oylik davomat xulosasi va Excel faylini Telegram chatlariga yuboradi."""
    import calendar
    from .models import Employee, OrganizationSettings
    from .attendance_calculator import (
        calculate_employee_attendance_report,
        get_local_date_range_bounds,
        get_holiday_dates_in_range,
        get_employee_leave_dates_map,
    )
    from .export_import_service import build_report_excel_bytes

    cfg = TelegramBotSettings.get_solo()
    if not cfg.bot_token or not cfg.get_chat_id_list():
        return False, "Bot Token yoki Chat ID sozlanmagan"
    if not force and not (cfg.is_enabled and cfg.monthly_report_enabled):
        return False, "Oylik avtomatik hisobot o'chirilgan"

    now_local = timezone.localtime(timezone.now())
    if year and month:
        rep_year, rep_month = year, month
    else:
        # O'tgan oy (yoki qo'lda yuborilganda joriy oy)
        if force:
            rep_year, rep_month = now_local.year, now_local.month
        else:
            first_of_this_month = now_local.date().replace(day=1)
            prev_last = first_of_this_month - timedelta(days=1)
            rep_year, rep_month = prev_last.year, prev_last.month

    last_day = calendar.monthrange(rep_year, rep_month)[1]
    start_d = datetime(rep_year, rep_month, 1).date()
    end_d = datetime(rep_year, rep_month, last_day).date()
    effective_end = min(end_d, now_local.date())

    emps = list(Employee.objects.filter(is_active=True).select_related("department", "schedule"))
    emp_ids = [e.id for e in emps]
    logs_by_emp = {eid: [] for eid in emp_ids}
    if emp_ids and effective_end >= start_d:
        s_dt, e_dt = get_local_date_range_bounds(start_d, effective_end)
        for l in AccessLog.objects.filter(employee_id__in=emp_ids, timestamp__gte=s_dt, timestamp__lte=e_dt).order_by("timestamp"):
            logs_by_emp[l.employee_id].append(l)

    holidays = get_holiday_dates_in_range(start_d, effective_end) if effective_end >= start_d else set()
    leaves_map = get_employee_leave_dates_map(emp_ids, start_d, effective_end) if effective_end >= start_d else {}

    report_data = [
        calculate_employee_attendance_report(
            emp,
            start_d,
            end_d,
            prefetched_logs=logs_by_emp.get(emp.id, []),
            holiday_dates=holidays,
            leave_dates=leaves_map.get(emp.id, set()),
        )
        for emp in emps
    ]

    org = OrganizationSettings.objects.filter(pk=1).first()
    company_name = org.company_name if org else ""
    total_work_days = sum(
        1 for i in range((effective_end - start_d).days + 1)
        if (start_d + timedelta(days=i)).weekday() < 5 and (start_d + timedelta(days=i)) not in holidays
    ) if effective_end >= start_d else 0

    xlsx_bytes = build_report_excel_bytes(
        report_data,
        start_d,
        end_d,
        total_work_days,
        company_name=company_name,
    )
    total_sec = sum(r.get("total_worked_seconds", 0) for r in report_data)
    tot_h = total_sec // 3600
    tot_m = (total_sec % 3600) // 60

    caption = (
        f"📑 <b>Smart Control — Oylik davomat hisoboti</b>\n"
        + (f"🏢 <b>{html.escape(company_name)}</b>\n" if company_name else "")
        + f"📅 <b>Davr:</b> {start_d:%d.%m.%Y} — {end_d:%d.%m.%Y}\n"
        f"👥 <b>Xodimlar:</b> {len(report_data)} | ⏱ <b>Jami soat:</b> {tot_h}:{tot_m:02d}"
    )

    ok, msg = send_document_to_telegram(
        cfg.bot_token,
        cfg.get_chat_id_list(),
        xlsx_bytes,
        f"oylik_hisobot_{rep_year}_{rep_month:02d}.xlsx",
        caption=caption,
    )
    if ok:
        cfg.last_monthly_report_month = f"{now_local.year}-{now_local.month:02d}"
        cfg.last_sent_at = timezone.now()
        cfg.save(update_fields=["last_monthly_report_month", "last_sent_at", "updated_at"])
    return ok, msg


def check_and_run_scheduled_telegram_reports():
    """Avto-sinxronizatsiya sikli ichida kunlik va oylik Telegram hisobot vaqtini tekshiradi."""
    try:
        cfg = TelegramBotSettings.objects.filter(pk=1).first()
        if not cfg or not cfg.is_enabled or not cfg.bot_token or not cfg.get_chat_id_list():
            return
        now_local = timezone.localtime(timezone.now())
        today = now_local.date()

        if cfg.daily_report_enabled and cfg.last_daily_report_date != today:
            if now_local.time() >= cfg.daily_report_time:
                send_daily_summary_report(target_date=today, force=False)

        ym = f"{today.year}-{today.month:02d}"
        if cfg.monthly_report_enabled and cfg.last_monthly_report_month != ym:
            target_day = min(28, max(1, int(cfg.monthly_report_day or 1)))
            if today.day >= target_day and now_local.hour >= 9:
                send_monthly_summary_report(force=False)
    except Exception as exc:
        logger.debug("[TELEGRAM] Rejali hisobot tekshiruvida xato: %s", exc)
