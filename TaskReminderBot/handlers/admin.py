from aiogram import Router, F
from aiogram.types import CallbackQuery
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import ADMIN_IDS
from database import User
from locales import get_text
from keyboards import get_main_keyboard

router = Router()

@router.callback_query(F.data.func(lambda c: c.startswith("approve_") or c.startswith("reject_")))
async def process_admin_decision(callback: CallbackQuery, session: AsyncSession):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Siz admin emassiz!", show_alert=True)
        return

    action, user_id_str = callback.data.split("_")
    target_user_id = int(user_id_str)
    
    result = await session.execute(select(User).where(User.id == target_user_id))
    target_user = result.scalar_one_or_none()
    
    if not target_user:
        await callback.answer("Foydalanuvchi topilmadi.")
        return
        
    if action == "approve":
        target_user.is_approved = True
        await session.commit()
        await callback.message.edit_text(callback.message.text + "\n\n✅ Tasdiqlandi.")
        try:
            await callback.bot.send_message(
                chat_id=target_user_id,
                text=get_text(target_user.language, "user_approved_msg"),
                reply_markup=get_main_keyboard(target_user.language)
            )
        except Exception:
            pass
    elif action == "reject":
        await session.delete(target_user)
        await session.commit()
        await callback.message.edit_text(callback.message.text + "\n\n❌ Rad etildi.")
        try:
            await callback.bot.send_message(
                chat_id=target_user_id,
                text=get_text(target_user.language, "user_rejected_msg")
            )
        except Exception:
            pass

import psutil
from datetime import datetime
START_TIME = datetime.now()
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy import func
from database import Task

@router.message(Command('stats'))
async def cmd_stats(message: Message, session: AsyncSession):
    user_id = message.from_user.id
    if user_id not in ADMIN_IDS:
        return
        
    user_result = await session.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()
    lang = user.language if user else 'uz'
        
    uptime_duration = datetime.now() - START_TIME
    days, seconds = uptime_duration.days, uptime_duration.seconds
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    uptime_str = f'{days}d {hours}h {minutes}m'
    
    cpu = psutil.cpu_percent()
    ram = psutil.virtual_memory()
    ram_used = int(ram.used / (1024 * 1024))
    ram_total = int(ram.total / (1024 * 1024))
    ram_percent = ram.percent
    
    users_result = await session.execute(select(func.count(User.id)))
    users_count = users_result.scalar()
    
    tasks_result = await session.execute(select(func.count(Task.id)))
    tasks_count = tasks_result.scalar()
    
    done_result = await session.execute(select(func.count(Task.id)).where(Task.status == 'done'))
    done_tasks = done_result.scalar()
    
    text = get_text(lang, 'admin_stats', cpu=cpu, ram_used=ram_used, ram_total=ram_total, ram_percent=ram_percent, uptime=uptime_str, users_count=users_count, tasks_count=tasks_count, done_tasks=done_tasks)
    
    await message.answer(text, parse_mode='HTML')

