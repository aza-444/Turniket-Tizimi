from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import ADMIN_IDS
from database import User, get_session
from locales import get_text
from keyboards import get_lang_keyboard, get_main_keyboard, get_admin_approve_keyboard
import logging

router = Router()

@router.message(Command("start"))
async def cmd_start(message: Message, session: AsyncSession):
    user_id = message.from_user.id
    
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user:
        user = User(
            id=user_id,
            username=message.from_user.username,
            full_name=message.from_user.full_name,
            language="uz",
            is_approved=user_id in ADMIN_IDS
        )
        session.add(user)
        await session.commit()
    
    if not user.is_approved:
        await message.answer(get_text(user.language, "welcome"), reply_markup=get_lang_keyboard())
    else:
        await message.answer(get_text(user.language, "main_menu"), reply_markup=get_main_keyboard(user.language))

@router.callback_query(F.data.startswith("lang_"))
async def process_lang_selection(callback: CallbackQuery, session: AsyncSession):
    lang = callback.data.split("_")[1]
    user_id = callback.from_user.id
    
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if user:
        user.language = lang
        await session.commit()
        
        await callback.message.edit_text(get_text(lang, "lang_saved"))
        
        if not user.is_approved:
            await callback.message.answer(get_text(lang, "request_sent"))
            # Notify admins
            for admin_id in ADMIN_IDS:
                try:
                    await callback.bot.send_message(
                        chat_id=admin_id,
                        text=get_text(
                            "uz", 
                            "admin_new_user", 
                            id=user.id, 
                            name=user.full_name, 
                            username=user.username or "none"
                        ),
                        reply_markup=get_admin_approve_keyboard(user.id, "uz")
                    )
                except Exception as e:
                    logging.error(f"Failed to send admin msg: {e}")
        else:
            await callback.message.answer(get_text(lang, "main_menu"), reply_markup=get_main_keyboard(lang))

@router.message(F.text.in_({"⚙️ Sozlamalar", "⚙️ Настройки", "⚙️ Settings"}))
async def cmd_settings(message: Message, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user or not user.is_approved:
        return
        
    await message.answer(get_text(user.language, "settings_text"), reply_markup=get_lang_keyboard())
