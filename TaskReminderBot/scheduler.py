import logging
from datetime import datetime, timedelta
import pytz
from aiogram import Bot
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import TIMEZONE
from database import Task, User, AsyncSessionLocal
from locales import get_text
from keyboards import get_reminder_keyboard

tz = pytz.timezone(TIMEZONE)

async def check_reminders(bot: Bot):
    now = datetime.now(tz)
    current_time_str = now.strftime("%H:%M")
    current_date_str = now.strftime("%Y-%m-%d")
    
    async with AsyncSessionLocal() as session:
        # Fetch tasks that are pending or started
        result = await session.execute(
            select(Task, User)
            .join(User, Task.user_id == User.id)
            .where(Task.status.in_(["pending", "started"]))
        )
        
        tasks_to_check = result.all()
        
        # 1. Hozirgi daqiqada ishga tushayotgan vazifalari bor foydalanuvchilarni aniqlash
        triggering_users = set()
        for task, user in tasks_to_check:
            if task.remind_date is not None and task.remind_date != current_date_str:
                continue
            if task.remind_time == current_time_str and not task.is_nagging:
                if task.last_notified and task.last_notified.astimezone(tz).date() == now.date():
                    continue
                triggering_users.add(user.id)
        
        # 2. Barcha kutilayotgan vazifalarni qayta ishlash
        for task, user in tasks_to_check:
            # Check if task is for today or everyday
            if task.remind_date is not None and task.remind_date != current_date_str:
                continue
                
            # Qat'iy Qoida: Agar ushbu foydalanuvchida hozir yangi vazifa ishga tushayotgan bo'lsa va bu vazifa vaqti o'tib ketgan bo'lsa
            if user.id in triggering_users and task.remind_time < current_time_str:
                task.status = 'missed'
                user.xp = max(0, user.xp - 5)
                task.is_nagging = False
                await session.commit()
                continue  # Bu vazifa uchun hech qanday eslatma yoki nagging yuborilmasligi uchun davom etish
                
            # Primary reminder
            if task.remind_time == current_time_str and not task.is_nagging:
                if task.last_notified and task.last_notified.astimezone(tz).date() == now.date():
                    continue
                    
                try:
                    text = get_text(user.language, "reminder_text", name=task.title, desc=task.description)
                    await bot.send_message(
                        chat_id=task.user_id,
                        text=text,
                        reply_markup=get_reminder_keyboard(task.id, user.language)
                    )
                    task.last_notified = now
                    task.is_nagging = True
                    await session.commit()
                except Exception as e:
                    logging.error(f"Failed to send reminder for task {task.id}: {e}")
            
            # Nagging: if is_nagging is True and 30 minutes have passed since last_notified
            elif task.is_nagging and task.last_notified:
                time_diff = now - task.last_notified.astimezone(tz)
                if time_diff.total_seconds() >= 1800: # 30 minutes
                    try:
                        if task.status == "started":
                            text = get_text(user.language, "progress_text", name=task.title)
                        else:
                            text = get_text(user.language, "nagging_text", name=task.title)
                            
                        await bot.send_message(
                            chat_id=task.user_id,
                            text=text,
                            reply_markup=get_reminder_keyboard(task.id, user.language)
                        )
                        task.last_notified = now
                        await session.commit()
                    except Exception as e:
                        logging.error(f"Failed to send nagging reminder for task {task.id}: {e}")

async def send_daily_summary(bot: Bot):
    now = datetime.now(tz)
    current_date_str = now.strftime("%Y-%m-%d")
    
    async with AsyncSessionLocal() as session:
        # Get all users
        users_result = await session.execute(select(User).where(User.is_approved == True))
        users = users_result.scalars().all()
        
        for user in users:
            # Get today's tasks for user
            tasks_result = await session.execute(
                select(Task).where(
                    Task.user_id == user.id,
                    (Task.remind_date == current_date_str) | (Task.remind_date == None)
                )
            )
            tasks = tasks_result.scalars().all()
            
            if not tasks:
                continue
                
            total = len(tasks)
            done = sum(1 for t in tasks if t.status == "done")
            pending = total - done
            
            # Streak and Gamification Logic
            if pending == 0:
                user.streak += 1
                user.xp += 5  # Bonus for completing all tasks
            else:
                user.streak = 0
            
            await session.commit()
            
            msg = "Ajoyib natija! Barcha vazifalar bajarildi! 💯" if pending == 0 else "Ertaga hammasini bajarishga harakat qiling! 💪"
            if user.language == "ru":
                msg = "Отличный результат! Все задачи выполнены! 🎉" if pending == 0 else "Постарайтесь завершить все завтра! 💪"
            elif user.language == "en":
                msg = "Great result! All tasks completed! 🎉" if pending == 0 else "Try to complete everything tomorrow! 💪"
            
            text = get_text(user.language, "daily_summary", total=total, done=done, pending=pending, msg=msg)
            
            try:
                await bot.send_message(chat_id=user.id, text=text)
            except Exception as e:
                logging.error(f"Failed to send summary to user {user.id}: {e}")

async def reset_daily_tasks():
    now = datetime.now(tz)
    current_date_str = now.strftime("%Y-%m-%d")
    
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Task).where(Task.remind_date == None)
        )
        tasks = result.scalars().all()
        
        for t in tasks:
            # 1. Bugungi kun uchun yakuniy holat
            today_status = t.status
            if today_status in ['pending', 'started']:
                today_status = 'missed'
                
            # 2. Bugungi tarix uchun nusxalash
            historical_task = Task(
                user_id=t.user_id,
                title=t.title,
                description=t.description,
                remind_date=current_date_str,
                remind_time=t.remind_time,
                priority=t.priority,
                status=today_status,
                comment=t.comment,
                is_nagging=False
            )
            session.add(historical_task)
            
            # 3. Asosiy "Har kuni" vazifasini reset qilish
            t.status = 'pending'
            t.is_nagging = False
            t.last_notified = None
            t.comment = None
            
        await session.commit()
        logging.info(f'Daily tasks reset and cloned for {current_date_str}.')

async def send_morning_briefing(bot: Bot):
    now = datetime.now(tz)
    current_date_str = now.strftime("%Y-%m-%d")
    
    async with AsyncSessionLocal() as session:
        users_result = await session.execute(select(User).where(User.is_approved == True))
        users = users_result.scalars().all()
        
        for user in users:
            tasks_result = await session.execute(
                select(Task).where(
                    Task.user_id == user.id,
                    (Task.remind_date == current_date_str) | (Task.remind_date == None),
                    Task.status.in_(["pending", "started"])
                ).order_by(Task.remind_time)
            )
            tasks = tasks_result.scalars().all()
            
            if not tasks:
                continue
                
            total = len(tasks)
            first_time = tasks[0].remind_time
            
            text = f"☀️ <b>Xayrli tong!</b>\n\nBugun sizni jami <b>{total} ta</b> vazifa kutmoqda.\nBirinchi vazifangiz soat <b>{first_time}</b> da boshlanadi.\n\nKuningiz barakali va sermahsul o'tsin! 🔥"
            
            try:
                await bot.send_message(chat_id=user.id, text=text, parse_mode="HTML")
            except Exception as e:
                pass

async def send_weekly_report(bot: Bot):
    now = datetime.now(tz)
    start_date = now - timedelta(days=7)
    
    async with AsyncSessionLocal() as session:
        users_result = await session.execute(select(User).where(User.is_approved == True))
        users = users_result.scalars().all()
        
        for user in users:
            try:
                # Same logic as analytics
                import io
                import csv
                from aiogram.types import BufferedInputFile
                
                from sqlalchemy import or_
                
                tasks_result = await session.execute(
                    select(Task).where(
                        Task.user_id == user.id,
                        or_(
                            Task.remind_date.between(start_date.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")),
                            Task.remind_date == None
                        )
                    ).order_by(Task.remind_date.desc(), Task.remind_time.asc())
                )
                tasks = tasks_result.scalars().all()
                if not tasks:
                    continue
                    
                output = io.StringIO()
                writer = csv.writer(output)
                writer.writerow(["Sana", "Vaqt", "Muhimlik", "Holat", "Nomi", "Ta'rif", "Izoh/Sabab"])
                
                for t in tasks:
                    writer.writerow([t.remind_date or "Har kuni", t.remind_time, t.priority, t.status, t.title, t.description, t.comment or ""])
                    
                csv_bytes = output.getvalue().encode('utf-8-sig')
                file = BufferedInputFile(csv_bytes, filename=f"Haftalik_Tahlil_{now.strftime('%Y-%m-%d')}.csv")
                
                text = f"📊 <b>Haftalik Hisobot!</b>\n\nO'tgan 7 kundagi natijalaringiz fayl ko'rinishida yuborildi.\n\nSizning joriy ballingiz: <b>{user.xp} XP</b>\nKetma-ketlik (Streak): <b>{user.streak} 🔥</b>"
                
                await bot.send_document(chat_id=user.id, document=file, caption=text, parse_mode="HTML")
            except Exception as e:
                logging.error(f"Failed to send weekly report: {e}")

async def send_pomodoro_end(bot: Bot, chat_id: int):
    try:
        text = "⏰ <b>Fokus vaqti tugadi! (25 daqiqa)</b>\n\nEndi 5 daqiqa tanaffus qilishingiz mumkin. Katta ishni uddaladingiz! 🍅"
        await bot.send_message(chat_id=chat_id, text=text, parse_mode="HTML")
    except Exception as e:
        logging.error(f"Failed to send pomodoro to {chat_id}: {e}")

