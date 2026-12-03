"""
main.py — Dastur kirish nuqtasi.

Bir vaqtda:
  1. Telegram bot (aiogram polling)
  2. Kirish terminali DS-K1T671M (alertStream)
  3. Chiqish terminali DS-K1T331 (alertStream)

barchasini asyncio + threading yordamida ishlatadi.
"""

import sys
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

import asyncio
import logging
from logging.handlers import RotatingFileHandler
import os
import socket

import config

# CLI buyruqlarni bot yuklanishidan oldin tekshiramiz
if "--setup" in sys.argv or "--config" in sys.argv:
    config.run_setup_wizard()
    sys.exit(0)

if "--autostart" in sys.argv:
    config.setup_windows_autostart(True)
    sys.exit(0)

if "--remove-autostart" in sys.argv:
    config.setup_windows_autostart(False)
    sys.exit(0)

# Birinchi marta ishga tushganda yoki sozlamalar yo'q bo'lsa sozlash ustasini ishga tushirish
config.ensure_configured()

from bot import notify_event, start_bot, terminal_status, update_terminal_status
from http_server import start_http_server

# ─── Logging sozlamasi ────────────────────────────────────────────────────────
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
logging.basicConfig(
    level=logging.INFO,
    format=LOG_FORMAT,
    handlers=[
        logging.StreamHandler(sys.stdout),                    # Konsol
        RotatingFileHandler(config.TERMINAL_LOG_FILE, maxBytes=10*1024*1024, backupCount=5, encoding="utf-8"),  # Fayl
    ],
)
logger = logging.getLogger(__name__)


# ─── Terminal holat monitori ──────────────────────────────────────────────────

async def status_watcher():
    """
    Har 60 soniyada barcha sozlangan turniketlarni TCP ping qiladi (port 80).
    Ulanish bo'lsa Online, bo'lmasa Offline deb belgilaydi.
    """
    def _tcp_ping(ip: str, port: int = 80, timeout: float = 2.0) -> bool:
        try:
            with socket.create_connection((ip, port), timeout=timeout):
                return True
        except (OSError, socket.timeout):
            return False

    while True:
        terminals = config.get_terminals()
        for t in terminals:
            ip = t.get("ip")
            name = t.get("name", ip)
            if ip:
                online = await asyncio.to_thread(_tcp_ping, ip)
                update_terminal_status(name, online)
                update_terminal_status(ip, online)
        await asyncio.sleep(60)


async def network_watcher():
    """
    Doimiy ravishda har 30 soniyada:
      1. Tarmoqda Petlya (Loop) va Broadcast shtorm borligini tekshiradi.
      2. Serverlar (1C, Kerio, Gateway, Printerlar) uzilishi yoki tiklanishini kuzatadi.
      3. Yangi ulangan noma'lum qurilmalarni aniqlaydi va Telegramga xabar beradi.
    """
    from network_monitor import monitor
    logger.info("Tarmoq Watchdog (Petlya, Serverlar, Yangi qurilmalar) fonga ishga tushirildi...")
    while True:
        try:
            await asyncio.to_thread(monitor.check_loop_and_broadcast_storm)
            await asyncio.to_thread(monitor.check_infrastructure)
            await asyncio.to_thread(monitor.scan_arp_for_new_devices)
        except Exception as e:
            logger.error("Network watcher xatolik: %s", e)
        await asyncio.sleep(30)



async def send_admin_notification(text: str):
    from bot import bot
    for chat_id in config.CHAT_IDS:
        try:
            await bot.send_message(chat_id, text)
        except Exception as e:
            logger.error("Failed to send admin notification to %s: %s", chat_id, e)

def is_port_in_use(port: int) -> bool:
    """Belgilangan port band yoki yo'qligini tekshiradi."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("0.0.0.0", port))
            return False
        except socket.error:
            return True


# ─── Asosiy funksiya ──────────────────────────────────────────────────────────

async def main():
    # CLI buyruqlarni tekshirish
    if "--setup" in sys.argv or "--config" in sys.argv:
        config.run_setup_wizard()
        return

    if "--autostart" in sys.argv:
        config.setup_windows_autostart(True)
        return

    if "--remove-autostart" in sys.argv:
        config.setup_windows_autostart(False)
        return

    # 1. Sozlamalarni tekshirish (chala bo'lsa avtomatik sozlash ustasini chiqaradi)
    config.ensure_configured()
    errors = config.validate()
    if errors:
        logger.critical("Konfiguratsiya xatosi:\n%s", "\n".join(errors))
        print("\n❌ Xatolik: Sozlamalar to'liq emas!")
        for err in errors:
            print(f"  • {err}")
        print("\nSozlamalarni o'zgartirish uchun dasturni quyidagicha ishga tushiring:")
        print("  Hikvision_Terminal_Bot.exe --setup")
        input("\nDasturni yopish uchun Enter bosing...")
        return

    # 2. Portni tekshirish (Singleton pattern o'rnida)
    # Agar port band bo'lsa, demak botning boshqa nusxasi ishlayapti
    if is_port_in_use(config.HTTP_SERVER_PORT):
        msg = f"Xatolik: {config.HTTP_SERVER_PORT}-port hozirda band! Botning boshqa nusxasi ishlayotgan bo'lishi mumkin."
        logger.error(msg)
        print("\n" + "=" * 65)
        print(f"⚠️  {msg}")
        print("Iltimos, avval ishga tushgan bot oynasini yoping yoki")
        print("Vazifalar Menejeridan (Task Manager) jarayonni to'xtating.")
        print("=" * 65)
        input("\nDasturni yopish uchun Enter bosing...")
        return

    terminals = config.get_terminals()
    logger.info("=" * 65)
    logger.info("  Hikvision Enterprise Multi-Turnstile Bot ishga tushmoqda...")
    logger.info("  Kuzatilayotgan turniketlar soni: %d", len(terminals))
    for idx, t in enumerate(terminals, 1):
        loc = f"[{t.get('location', '')} / {t.get('lane', '')}]" if t.get('location') or t.get('lane') else ""
        logger.info("   %d. %-18s %-16s %-6s %s", idx, t.get("name", "Terminal"), t.get("ip", ""), t.get("direction", "BOTH"), loc)
    logger.info("  HTTP Push Port: %d", config.HTTP_SERVER_PORT)
    logger.info("=" * 65)

    # ── Parallel vazifalar: bot + HTTP server + monitor ──────────
    status_msg = f"🚀 <b>Bot ishga tushdi!</b>\nFaol turniketlar soni: <b>{len(terminals)} ta</b>\nHTTP Port: <code>{config.HTTP_SERVER_PORT}</code>"
    await send_admin_notification(status_msg)
    
    try:
        await asyncio.gather(
            start_bot(),
            start_http_server(
                callback=notify_event,
                terminals=terminals,
                port=config.HTTP_SERVER_PORT,
            ),
            status_watcher(),
            network_watcher(),
        )
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("Dastur to'xtatildi.")
    except Exception as e:
        logger.critical("Kutilmagan xato: %s", e, exc_info=True)
        await send_admin_notification(f"⚠️ <b>Bot xatolik bilan to'xtadi!</b>\n{str(e)}")
        print(f"\n❌ DIQQAT! Xatolik: {e}")
        input("\nDasturni yopish uchun Enter bosing...")
    finally:
        logger.info("Dastur yopildi.")
        await send_admin_notification("🛑 <b>Bot to'xtatildi!</b>")



if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nDastur to'xtatildi.")
    except Exception as e:
        logger.critical("Kutilmagan kritik xatolik: %s", e, exc_info=True)
        print(f"\n❌ DIQQAT! Kritik xatolik: {e}")
        print("Batafsil ma'lumot 'terminal.log' fayliga yozildi.")
        input("\nDasturni yopish uchun Enter bosing...")
