import asyncio
import logging
import os
import sys

# Dastur qayerdan ishga tushishidan qat'i nazar, Asosiy papkaga yo'naltiramiz
os.chdir(os.path.dirname(os.path.abspath(__file__)))

import sys
sys.stdout = open("bot_stdout.log", "a", encoding="utf-8")
sys.stderr = open("bot_stderr.log", "a", encoding="utf-8")

import atexit
import os
import sys

def enforce_single_instance():
    lock_file = "bot.lock"
    if os.path.exists(lock_file):
        try:
            os.remove(lock_file)
        except OSError as e:
            print(f"BLOCK1: Bot is already running. Exiting. Error: {e}")
            sys.exit(1)
    
    try:
        lock_fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        import msvcrt
        msvcrt.locking(lock_fd, msvcrt.LK_NBLCK, 1)
    except Exception as e:
        print(f"Bot is already running. Exiting. Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
        
    def cleanup():
        os.close(lock_fd)
        try:
            os.remove(lock_file)
        except OSError:
            pass
            
    atexit.register(cleanup)
    return lock_fd

_bot_lock = enforce_single_instance()



from aiogram import Bot, Dispatcher, BaseMiddleware
from aiogram.types import TelegramObject
from typing import Callable, Dict, Any, Awaitable
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from config import BOT_TOKEN, TIMEZONE, ADMIN_IDS
from database import init_db, AsyncSessionLocal
from datetime import datetime
START_TIME = datetime.now()
from handlers import base, admin, tasks, analytics
from scheduler import check_reminders

logging.basicConfig(level=logging.INFO)
logging.getLogger('apscheduler').setLevel(logging.WARNING)

class DbSessionMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        async with AsyncSessionLocal() as session:
            data['session'] = session
            return await handler(event, data)

from datetime import datetime


import asyncio

async def on_startup(bot: Bot):
    for admin_id in ADMIN_IDS:
        for attempt in range(10): # 10 marta urinib ko'ramiz
            try:
                await bot.send_message(admin_id, "🚀 Bot ishga tushdi!")
                break # Muvaffaqiyatli bo'lsa to'xtatamiz
            except Exception as e:
                logging.error(f"Xabar yuborishda xatolik ({attempt+1}-urinish): {e}")
                await asyncio.sleep(5) # 5 soniya kutib, yana urinamiz

async def on_shutdown(bot: Bot):
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, "🔴 Bot to'xtadi (o'chdi)!")
        except Exception as e:
            logging.error(f"Xabar yuborishda xatolik: {e}")

import socket

async def wait_for_internet():
    logging.info("Checking internet connection...")
    while True:
        try:
            # api.telegram.org:443 ga ulanishga harakat qilamiz
            socket.create_connection(("api.telegram.org", 443), timeout=3)
            logging.info("Internet connection established!")
            break
        except OSError:
            logging.warning("No internet connection yet. Waiting 3 seconds...")
            await asyncio.sleep(3)

async def main():
    if not BOT_TOKEN:
        logging.error("BOT_TOKEN is not set in .env")
        return

    await wait_for_internet()

    await init_db()

    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher()
    
    middleware = DbSessionMiddleware()
    dp.message.middleware(middleware)
    dp.callback_query.middleware(middleware)

    dp.include_router(base.router)
    dp.include_router(admin.router)
    dp.include_router(tasks.router)
    dp.include_router(analytics.router)
    
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    scheduler = AsyncIOScheduler(timezone=TIMEZONE)
    from scheduler import check_reminders, send_daily_summary, reset_daily_tasks, send_morning_briefing, send_weekly_report
    scheduler.add_job(check_reminders, CronTrigger(minute="*"), args=[bot])
    scheduler.add_job(send_daily_summary, CronTrigger(hour="22", minute="00"), args=[bot])
    scheduler.add_job(reset_daily_tasks, CronTrigger(hour="23", minute="59"))
    scheduler.add_job(send_morning_briefing, CronTrigger(hour="07", minute="00"), args=[bot])
    scheduler.add_job(send_weekly_report, CronTrigger(day_of_week="sun", hour="23", minute="50"), args=[bot])
    scheduler.start()

    # Pomodoro taymerida bot kerak bo'lishi uchun global o'zgaruvchi yaratamiz
    import sys
    sys.modules['main'] = sys.modules[__name__]
    sys.modules['main'].scheduler = scheduler
    sys.modules['main'].bot = bot

    logging.info("Bot started!")
    
    # Komyuter endi yonganda internet yo'q bo'lsa, bot qulamasligi uchun cheksiz sikl
    while True:
        try:
            await dp.start_polling(bot)
            break # Agar bekor qilinsa (Ctrl+C), sikldan chiqadi
        except Exception as e:
            logging.error(f"Ulanishda xatolik (internet yo'q bo'lishi mumkin), 5 soniyadan so'ng qayta uriniladi... Xato: {e}")
            await asyncio.sleep(5)

if __name__ == "__main__":
    asyncio.run(main())
