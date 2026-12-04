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

from .models import AccessLog, TelegramBotSettings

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
):
    """Background thread ichida loglarni Telegram chatlariga (rasm bilan) yuboradi."""
    from django.db import close_old_connections

    pic_map = picture_urls or {}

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
            photo_bytes = _resolve_log_photo(log, pic_map.get(log.id, "")) if getattr(cfg, "send_photo", True) else None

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
        args=(log_ids, enforce_recency, picture_urls or {}),
        daemon=True,
        name="TelegramNotifyThread",
    ).start()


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
        "✅ <b>Turniket Tizimi — Sinov xabari</b>\n\n"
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
