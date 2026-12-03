import re
from datetime import datetime, timedelta
import pytz
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from config import TIMEZONE
from database import User, Task
from locales import get_text
from states import TaskForm, TaskAction
from keyboards import get_main_keyboard, get_reminder_keyboard, get_cancel_keyboard, get_task_manage_keyboard, get_date_keyboard, get_priority_keyboard

router = Router()
tz = pytz.timezone(TIMEZONE)

async def check_cancel(message: Message, state: FSMContext, user: User) -> bool:
    text = message.text
    cancel_texts = {get_text(lang, "btn_cancel_reply") for lang in ["uz", "ru", "en"]}
    menu_texts = {
        get_text(lang, "btn_add_task") for lang in ["uz", "ru", "en"]
    }.union({
        get_text(lang, "btn_my_tasks") for lang in ["uz", "ru", "en"]
    }).union({
        get_text(lang, "btn_settings") for lang in ["uz", "ru", "en"]
    }).union({
        get_text(lang, "btn_import") for lang in ["uz", "ru", "en"]
    }).union(cancel_texts)
    
    if text in menu_texts or text.startswith("/"):
        await state.clear()
        if text in cancel_texts:
            await message.answer(get_text(user.language, "action_cancelled"), reply_markup=get_main_keyboard(user.language))
        return True
    return False

@router.message(F.text.in_({"➕ Yangi vazifa", "➕ Новая задача", "➕ New Task"}))
async def start_add_task(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user or not user.is_approved:
        return
        
    await state.set_state(TaskForm.task_date)
    await message.answer(get_text(user.language, "ask_task_date"), reply_markup=get_date_keyboard(user.language))

@router.message(TaskForm.task_date)
async def process_date(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if await check_cancel(message, state, user):
        return

    text = message.text
    today_texts = {get_text(l, "btn_today") for l in ["uz", "ru", "en"]}
    tomorrow_texts = {get_text(l, "btn_tomorrow") for l in ["uz", "ru", "en"]}
    everyday_texts = {get_text(l, "btn_everyday") for l in ["uz", "ru", "en"]}
    
    date_val = None
    now = datetime.now(tz)
    
    if text in today_texts:
        date_val = now.strftime("%Y-%m-%d")
    elif text in tomorrow_texts:
        date_val = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    elif text in everyday_texts:
        date_val = None
    else:
        # Check custom date YYYY-MM-DD
        if re.match(r'^\d{4}-\d{2}-\d{2}$', text):
            date_val = text
        else:
            await message.answer(get_text(user.language, "invalid_date"))
            return

    await state.update_data(task_date=date_val)
    
    await state.set_state(TaskForm.remind_time)
    await message.answer(get_text(user.language, "ask_task_time"), reply_markup=get_cancel_keyboard(user.language))

@router.message(TaskForm.remind_time)
async def process_time(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if await check_cancel(message, state, user):
        return

    time_text = message.text.strip()
    if not re.match(r'^([0-1]?[0-9]|2[0-3]):[0-5][0-9]$', time_text):
        await message.answer(get_text(user.language, "invalid_time"), reply_markup=get_cancel_keyboard(user.language))
        return
        
    parts = time_text.split(":")
    time_text = f"{int(parts[0]):02d}:{int(parts[1]):02d}"
    
    await state.update_data(remind_time=time_text)
    
    await state.set_state(TaskForm.priority)
    await message.answer(get_text(user.language, "ask_task_priority"), reply_markup=get_priority_keyboard(user.language))

@router.message(TaskForm.priority)
async def process_priority(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if await check_cancel(message, state, user):
        return

    text = message.text
    high_texts = {get_text(l, "btn_p_high") for l in ["uz", "ru", "en"]}
    low_texts = {get_text(l, "btn_p_low") for l in ["uz", "ru", "en"]}
    
    priority_val = "normal"
    if text in high_texts:
        priority_val = "high"
    elif text in low_texts:
        priority_val = "low"
        
    await state.update_data(priority=priority_val)
    
    await state.set_state(TaskForm.title)
    await message.answer(get_text(user.language, "ask_task_name"), reply_markup=get_cancel_keyboard(user.language))

@router.message(TaskForm.title)
async def process_title(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if await check_cancel(message, state, user):
        return

    title = message.text
    data = await state.get_data()
    
    # Duplicate check
    existing = await session.execute(
        select(Task).where(
            Task.user_id == user_id,
            Task.title == title,
            Task.remind_date == data.get('task_date'),
            Task.status.in_(["pending", "started"])
        )
    )
    if existing.scalar_one_or_none():
        await message.answer(get_text(user.language, "duplicate_task"))
        return

    await state.update_data(title=title)
    
    await state.set_state(TaskForm.description)
    await message.answer(get_text(user.language, "ask_task_desc"), reply_markup=get_cancel_keyboard(user.language))

@router.message(TaskForm.description)
async def process_description(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if await check_cancel(message, state, user):
        return

    data = await state.get_data()
    
    task = Task(
        user_id=user_id,
        title=data['title'],
        description=message.text,
        remind_date=data['task_date'],
        remind_time=data['remind_time'],
        priority=data['priority'],
        status="pending"
    )
    session.add(task)
    await session.commit()
    
    await state.clear()
    await message.answer(get_text(user.language, "task_added"), reply_markup=get_main_keyboard(user.language))

async def render_tasks_view(session: AsyncSession, user_id: int, user_lang: str, filter_type: str = "today", page: int = 1):
    now_tz = datetime.now(tz)
    today_str = now_tz.strftime("%Y-%m-%d")
    tomorrow_str = (now_tz + timedelta(days=1)).strftime("%Y-%m-%d")
    
    # Counts for all 3 categories
    today_count = (await session.execute(
        select(func.count(Task.id)).where(
            Task.user_id == user_id,
            Task.status.in_(["pending", "started"]),
            or_(Task.remind_date == today_str, Task.remind_date.is_(None))
        )
    )).scalar() or 0

    tomorrow_count = (await session.execute(
        select(func.count(Task.id)).where(
            Task.user_id == user_id,
            Task.status.in_(["pending", "started"]),
            or_(Task.remind_date == tomorrow_str, Task.remind_date.is_(None))
        )
    )).scalar() or 0

    all_count = (await session.execute(
        select(func.count(Task.id)).where(
            Task.user_id == user_id,
            Task.status.in_(["pending", "started"])
        )
    )).scalar() or 0
    
    if filter_type == "tomorrow":
        query = select(Task).where(
            Task.user_id == user_id,
            Task.status.in_(["pending", "started"]),
            or_(Task.remind_date == tomorrow_str, Task.remind_date.is_(None))
        ).order_by(Task.remind_time.asc(), Task.id.asc())
        title = "Ertangi vazifalar" if user_lang == "uz" else ("Завтрашние задачи" if user_lang == "ru" else "Tomorrow's Tasks")
        date_label = f"{tomorrow_str} (Ertaga)"
    elif filter_type == "all":
        query = select(Task).where(
            Task.user_id == user_id,
            Task.status.in_(["pending", "started"])
        ).order_by(Task.remind_date.asc().nulls_first(), Task.remind_time.asc(), Task.id.asc())
        title = "Barcha kutilayotgan vazifalar" if user_lang == "uz" else ("Все задачи" if user_lang == "ru" else "All Pending Tasks")
        date_label = "Barchasi"
    else:
        filter_type = "today"
        query = select(Task).where(
            Task.user_id == user_id,
            Task.status.in_(["pending", "started"]),
            or_(Task.remind_date == today_str, Task.remind_date.is_(None))
        ).order_by(Task.remind_time.asc(), Task.id.asc())
        title = "Bugungi vazifalar" if user_lang == "uz" else ("Сегодняшние задачи" if user_lang == "ru" else "Today's Tasks")
        date_label = f"{today_str} (Bugun)"
        
    tasks_result = await session.execute(query)
    all_tasks = tasks_result.scalars().all()
    total_items = len(all_tasks)
    
    # Common filter switcher row
    tab_row = []
    if filter_type != "today":
        tab_row.append(InlineKeyboardButton(text=f"📅 Bugun ({today_count})", callback_data="tp_today_1"))
    if filter_type != "tomorrow":
        tab_row.append(InlineKeyboardButton(text=f"📆 Ertaga ({tomorrow_count})", callback_data="tp_tomorrow_1"))
    if filter_type != "all":
        tab_row.append(InlineKeyboardButton(text=f"📋 Barchasi ({all_count})", callback_data="tp_all_1"))
        
    if total_items == 0:
        empty_text = (
            f"📭 <b>{title}:</b>\n\n"
            f"Hozircha hech qanday kutilayotgan vazifa topilmadi!"
        )
        kb_empty = InlineKeyboardMarkup(inline_keyboard=[tab_row] if tab_row else [])
        return empty_text, kb_empty
        
    ITEMS_PER_PAGE = 5
    total_pages = (total_items + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE
    page = max(1, min(page, total_pages))
    
    start_idx = (page - 1) * ITEMS_PER_PAGE
    end_idx = start_idx + ITEMS_PER_PAGE
    page_tasks = all_tasks[start_idx:end_idx]
    
    text = (
        f"📋 <b>{title}</b> (Jami: {total_items} ta)\n"
        f"📅 <b>Sana:</b> <code>{date_label}</code> | 📄 Sahifa: {page}/{total_pages}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
    )
    
    kb_rows = []
    for i, t in enumerate(page_tasks, start=start_idx + 1):
        p_emoji = "🔴" if t.priority == "high" else ("🟡" if t.priority == "normal" else "🟢")
        status_icon = "▶️" if t.status == "started" else "⏳"
        status_text = "Boshlangan" if t.status == "started" else "Kutilmoqda"
        date_str = f" <i>({t.remind_date})</i>" if t.remind_date and filter_type == "all" else ""
        desc_str = f"\n   📝 <i>{t.description}</i>" if t.description else ""
        
        text += (
            f"{i}. {p_emoji} <b>{t.remind_time}</b> — <b>{t.title}</b>{date_str}\n"
            f"   {status_icon} <i>{status_text}</i>{desc_str}\n\n"
        )
        
        btn_label = f"#{i} {t.remind_time} {t.title}"
        if len(btn_label) > 25:
            btn_label = btn_label[:24] + "…"
        
        kb_rows.append([
            InlineKeyboardButton(text=f"✅ {btn_label}", callback_data=f"tldone_{t.id}_{filter_type}_{page}"),
            InlineKeyboardButton(text=f"🗑 #{i}", callback_data=f"tldel_{t.id}_{filter_type}_{page}")
        ])
        
    # Navigation row
    nav_row = []
    if page > 1:
        nav_row.append(InlineKeyboardButton(text="⬅️ Oldingi", callback_data=f"tp_{filter_type}_{page-1}"))
    if total_pages > 1:
        nav_row.append(InlineKeyboardButton(text=f"📄 {page}/{total_pages}", callback_data="tp_ignore"))
    if page < total_pages:
        nav_row.append(InlineKeyboardButton(text="Keyingi ➡️", callback_data=f"tp_{filter_type}_{page+1}"))
    if nav_row:
        kb_rows.append(nav_row)
        
    if tab_row:
        kb_rows.append(tab_row)
        
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    return text, kb


@router.message(F.text.in_({"📋 Mening vazifalarim", "📋 Мои задачи", "📋 My Tasks"}))
async def list_tasks(message: Message, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if not user or not user.is_approved:
        return
        
    text, kb = await render_tasks_view(session, user_id, user.language, filter_type="today", page=1)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("tp_"))
async def process_tasks_pagination(callback: CallbackQuery, session: AsyncSession):
    if callback.data == "tp_ignore":
        await callback.answer()
        return
        
    parts = callback.data.split("_")
    filter_type = parts[1]
    page = int(parts[2])
    
    user_id = callback.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        await callback.answer()
        return
        
    await callback.answer()
    text, kb = await render_tasks_view(session, user_id, user.language, filter_type=filter_type, page=page)
    try:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        pass


@router.callback_query(F.data.startswith("tldone_"))
async def process_task_list_done(callback: CallbackQuery, session: AsyncSession):
    parts = callback.data.split("_")
    task_id = int(parts[1])
    filter_type = parts[2]
    page = int(parts[3])
    
    user_id = callback.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        await callback.answer()
        return
        
    task_res = await session.execute(select(Task).where(Task.id == task_id, Task.user_id == user_id))
    task = task_res.scalar_one_or_none()
    if not task:
        await callback.answer("Vazifa topilmadi", show_alert=True)
        return
        
    task.status = "done"
    task.is_nagging = False
    user.xp += 10
    await session.commit()
    
    await callback.answer(f"✅ \"{task.title}\" bajarildi! (+10 XP)", show_alert=False)
    
    text, kb = await render_tasks_view(session, user_id, user.language, filter_type=filter_type, page=page)
    try:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        pass


@router.callback_query(F.data.startswith("tldel_"))
async def process_task_list_delete(callback: CallbackQuery, session: AsyncSession):
    parts = callback.data.split("_")
    task_id = int(parts[1])
    filter_type = parts[2]
    page = int(parts[3])
    
    user_id = callback.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        await callback.answer()
        return
        
    task_res = await session.execute(select(Task).where(Task.id == task_id, Task.user_id == user_id))
    task = task_res.scalar_one_or_none()
    if not task:
        await callback.answer("Vazifa topilmadi", show_alert=True)
        return
        
    task_title = task.title
    task.status = "deleted"
    task.is_nagging = False
    await session.delete(task)
    await session.commit()
    
    await callback.answer(f"🗑 \"{task_title}\" o'chirildi", show_alert=False)
    
    text, kb = await render_tasks_view(session, user_id, user.language, filter_type=filter_type, page=page)
    try:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        pass

@router.callback_query(F.data.startswith("task_"))
async def process_task_action(callback: CallbackQuery, state: FSMContext, session: AsyncSession):
    parts = callback.data.split("_")
    action = parts[1]
    task_id = int(parts[2])
    
    user_id = callback.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        return
        
    task_result = await session.execute(select(Task).where(Task.id == task_id))
    task = task_result.scalar_one_or_none()
    
    if not task:
        await callback.answer("Vazifa topilmadi", show_alert=True)
        return
        
    if action == "started":
        task.status = "started"
        await session.commit()
        
        from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⏱ 25 daqiqalik Fokus yoqish", callback_data=f"pomodoroyes_{task.id}")],
            [InlineKeyboardButton(text="❌ Yo'q, shart emas", callback_data=f"pomodorono_{task.id}")]
        ])
        
        await callback.message.edit_text(callback.message.text + "\n\n" + get_text(user.language, "status_updated", status=get_text(user.language, "status_started")), reply_markup=kb)
    elif action in ["done", "cancel", "postpone"]:
        status_map = {"done": "done", "cancel": "cancelled", "postpone": "postponed"}
        
        # XP Logikasi
        if action == "done":
            user.xp += 10
        elif action == "cancel":
            user.xp = max(0, user.xp - 5)
            
        task.status = status_map[action]
        task.is_nagging = False
        await session.commit()
        await callback.message.edit_text(callback.message.text + "\n\n" + get_text(user.language, "status_updated", status=get_text(user.language, "status_" + status_map[action])))
        
        await state.update_data(comment_task_id=task.id)
        
        if action == "postpone":
            await state.set_state(TaskAction.waiting_for_postpone_time)
            # Smart postpone - vaqt so'rash
            await callback.message.answer("Qaysi soatga qoldiramiz? (Masalan: 15:30 yoki 2 soat)")
        else:
            await state.set_state(TaskAction.waiting_for_comment)
            msg_key = "task_ask_comment" if action == "done" else "task_ask_reason"
            await callback.message.answer(get_text(user.language, msg_key))
        
    elif action == "delete":
        task.status = "deleted"
        task.is_nagging = False
        await session.delete(task)
        await session.commit()
        await callback.message.edit_text(callback.message.text + "\n\n" + get_text(user.language, "status_deleted"))
    elif action == "snooze":
        now = datetime.now(tz)
        snoozed_time = now + timedelta(minutes=15)
        task.remind_time = snoozed_time.strftime("%H:%M")
        task.status = "pending"
        task.is_nagging = False
        task.last_notified = None
        await session.commit()
        await callback.message.edit_text(callback.message.text + "\n\n" + get_text(user.language, "snoozed"))

@router.message(TaskAction.waiting_for_comment)
async def process_task_comment(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if message.text == "/skip":
        await state.clear()
        return
        
    data = await state.get_data()
    task_id = data.get("comment_task_id")
    
    if task_id:
        task_result = await session.execute(select(Task).where(Task.id == task_id))
        task = task_result.scalar_one_or_none()
        if task:
            if message.voice or message.audio:
                task.comment = "🎤 Ovozli xabar"
            else:
                task.comment = message.text
            await session.commit()
            await message.answer(get_text(user.language, "comment_saved"))
            
    await state.clear()

@router.message(TaskAction.waiting_for_postpone_time)
async def process_task_postpone_time(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    
    if message.text == "/cancel":
        await state.clear()
        await message.answer("Bekor qilindi.")
        return
        
    text = message.text.strip()
    data = await state.get_data()
    task_id = data.get("comment_task_id")
    
    if not task_id:
        await state.clear()
        return

    new_time = None
    if re.match(r'^([0-1]?[0-9]|2[0-3]):[0-5][0-9]$', text):
        parts = text.split(":")
        new_time = f"{int(parts[0]):02d}:{int(parts[1]):02d}"
    elif re.search(r'\d+', text):
        try:
            num = int(re.findall(r'\d+', text)[0])
            now = datetime.now(tz)
            if "min" in text.lower() or "daq" in text.lower() or "m" in text.lower():
                new_time_dt = now + timedelta(minutes=num)
            else:
                new_time_dt = now + timedelta(hours=num)
            new_time = new_time_dt.strftime("%H:%M")
        except:
            pass
            
    if not new_time:
        await message.answer("Noto'g'ri format! Iltimos 15:30 ko'rinishida yoki '30 minut', '2 soat' deb yozing.")
        return
        
    task_result = await session.execute(select(Task).where(Task.id == task_id))
    task = task_result.scalar_one_or_none()
    
    if task:
        now = datetime.now(tz)
        cloned = Task(
            user_id=task.user_id,
            title=task.title,
            description=task.description,
            remind_date=now.strftime("%Y-%m-%d"),
            remind_time=new_time,
            priority=task.priority,
            status="pending"
        )
        session.add(cloned)
        
        task.comment = f"Qoldirildi: {new_time}"
        await session.commit()
        await message.answer(f"Vazifa {new_time} ga qoldirildi!")
        
    await state.clear()

@router.callback_query(F.data.startswith('pomodoro'))
async def process_pomodoro(callback: CallbackQuery, session: AsyncSession):
    action = callback.data.split('_')[0]
    task_id = int(callback.data.split('_')[1])
    
    if action == 'pomodorono':
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.answer('Taymer yoqilmadi.')
        return
        
    if action == 'pomodoroyes':
        await callback.message.edit_reply_markup(reply_markup=None)
        
        from main import scheduler, bot
        from scheduler import send_pomodoro_end
        from datetime import datetime, timedelta
        from config import TIMEZONE
        import pytz
        
        now = datetime.now(pytz.timezone(TIMEZONE))
        run_date = now + timedelta(minutes=25)
        
        scheduler.add_job(send_pomodoro_end, 'date', run_date=run_date, args=[bot, callback.from_user.id])
        await callback.message.answer("⏱ Fokus taymeri yoqildi! 25 daqiqadan so'ng sizga xabar beraman. Olg'a! 🍅")
