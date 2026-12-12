"""
Ma'lumotlar bazasini (SQLite) avtomatik va qo'lda zaxiralash (Backup) servisi.
Administrator tanlagan papkaga kunlik zaxira oladi, eski nusxalarni rotatsiya qiladi
va xohishga ko'ra Telegram botga .zip arxiv sifatida yuboradi.
"""

import io
import logging
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from django.conf import settings
from django.utils import timezone

from .models import BackupSettings, TelegramBotSettings

logger = logging.getLogger(__name__)


def get_effective_backup_dir(cfg: Optional[BackupSettings] = None) -> Path:
    """Sozlangan papkani yoki dastur yonidagi standart backups/ papkasini qaytaradi."""
    if cfg is None:
        cfg = BackupSettings.get_solo()
    custom_dir = (cfg.backup_dir or "").strip()
    if custom_dir:
        return Path(custom_dir)
    return Path(settings.APP_DATA_DIR) / "backups"


def _rotate_old_backups(dest_dir: Path, keep_count: int):
    """Eng yangi keep_count ta nusxadan tashqari eski zaxira fayllarini o'chiradi."""
    keep = max(1, int(keep_count or 14))
    files = sorted(
        dest_dir.glob("smart_control_backup_*.sqlite3"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old_file in files[keep:]:
        try:
            old_file.unlink()
        except Exception as exc:
            logger.debug("Eski zaxirani o'chirishda xato (%s): %s", old_file, exc)


def list_backup_files(cfg: Optional[BackupSettings] = None) -> List[Dict]:
    """Zaxira papkasidagi mavjud .sqlite3 fayllar ro'yxatini qaytaradi (yangilari birinchi)."""
    dest_dir = get_effective_backup_dir(cfg)
    if not dest_dir.exists():
        return []
    items = []
    for f in sorted(dest_dir.glob("*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            st = f.stat()
            mod_dt = datetime.fromtimestamp(st.st_mtime, tz=timezone.get_current_timezone())
            items.append({
                "name": f.name,
                "size_kb": max(1, round(st.st_size / 1024)),
                "modified_at": mod_dt,
            })
        except Exception:
            continue
    return items


def create_database_backup(
    cfg: Optional[BackupSettings] = None,
    send_telegram: Optional[bool] = None,
    source_db_path: Optional[Path] = None,
) -> Tuple[bool, str, Optional[Path]]:
    """
    SQLite WAL rejimida ham xavfsiz jonli zaxira nusxasini yaratadi.
    Qaytaradi: (success, message, backup_path)
    """
    if cfg is None:
        cfg = BackupSettings.get_solo()

    src_db = Path(source_db_path) if source_db_path else Path(settings.DATABASES["default"]["NAME"])
    if not src_db.exists():
        return False, f"Asosiy baza topilmadi: {src_db}", None

    dest_dir = get_effective_backup_dir(cfg)
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        msg = f"Zaxira papkasini yaratib bo'lmadi ({dest_dir}): {exc}"
        cfg.last_error = msg[:500]
        cfg.save(update_fields=["last_error", "updated_at"])
        return False, msg, None

    now_local = timezone.localtime(timezone.now())
    stamp = now_local.strftime("%Y%m%d_%H%M%S")
    dest_file = dest_dir / f"smart_control_backup_{stamp}.sqlite3"

    try:
        src_conn = sqlite3.connect(str(src_db), timeout=30)
        dst_conn = sqlite3.connect(str(dest_file))
        with dst_conn:
            src_conn.backup(dst_conn)
        dst_conn.close()
        src_conn.close()
    except Exception as exc:
        msg = f"Baza nusxasini olishda xatolik: {exc}"
        cfg.last_error = msg[:500]
        cfg.save(update_fields=["last_error", "updated_at"])
        return False, msg, None

    _rotate_old_backups(dest_dir, cfg.keep_count)

    should_send_tg = cfg.send_to_telegram if send_telegram is None else bool(send_telegram)
    tg_note = ""
    if should_send_tg:
        try:
            tg_cfg = TelegramBotSettings.get_solo()
            chat_ids = tg_cfg.get_chat_id_list()
            if tg_cfg.bot_token and chat_ids:
                from .telegram_service import send_document_to_telegram

                zip_buf = io.BytesIO()
                with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.write(dest_file, arcname=dest_file.name)
                zip_buf.seek(0)
                ok_tg, msg_tg = send_document_to_telegram(
                    tg_cfg.bot_token,
                    chat_ids,
                    zip_buf.getvalue(),
                    f"{dest_file.stem}.zip",
                    caption=(
                        f"💾 <b>Smart Control — Baza zaxira nusxasi</b>\n"
                        f"🕒 {now_local.strftime('%d.%m.%Y %H:%M:%S')}\n"
                        f"📦 Hajmi: {max(1, dest_file.stat().st_size // 1024)} KB"
                    ),
                )
                tg_note = " | Telegramga yuborildi" if ok_tg else f" | Telegram xatosi: {msg_tg}"
            else:
                tg_note = " | Telegram bot sozlanmagan"
        except Exception as tg_exc:
            tg_note = f" | Telegram xatosi: {tg_exc}"

    cfg.last_backup_at = timezone.now()
    cfg.last_backup_file = str(dest_file)
    cfg.last_backup_date = now_local.date()
    cfg.last_error = ""
    cfg.save(update_fields=["last_backup_at", "last_backup_file", "last_backup_date", "last_error", "updated_at"])

    size_kb = max(1, round(dest_file.stat().st_size / 1024))
    return True, f"Zaxira nusxa yaratildi: {dest_file.name} ({size_kb} KB){tg_note}", dest_file


def check_and_run_scheduled_backup():
    """Avto-sinxronizatsiya sikli ichida kunlik zaxira vaqtini tekshiradi."""
    try:
        cfg = BackupSettings.objects.filter(pk=1).first()
        if not cfg or not cfg.is_enabled:
            return
        now_local = timezone.localtime(timezone.now())
        if cfg.last_backup_date == now_local.date():
            return
        if now_local.time() >= cfg.backup_time:
            ok, msg, _ = create_database_backup(cfg)
            if ok:
                logger.info("[BACKUP] %s", msg)
            else:
                logger.warning("[BACKUP] %s", msg)
    except Exception as exc:
        logger.debug("[BACKUP] Tekshiruv xatosi: %s", exc)
