import csv
import io
import pandas as pd
from aiogram import Router, F
from aiogram.types import Message, BufferedInputFile
from aiogram.fsm.context import FSMContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import User, Task
from locales import get_text
from states import TaskImportState
from keyboards import get_main_keyboard, get_cancel_keyboard

router = Router()

def generate_progress_bar(percent: float) -> str:
    filled = int((percent / 100) * 10)
    empty = 10 - filled
    return "🟩" * filled + "⬜" * empty

@router.message(F.text.in_({"📊 Mening tahlilim", "📊 Моя аналитика", "📊 My Analytics"}))
async def show_analytics(message: Message, session: AsyncSession):
    user_id = message.from_user.id
    user_result = await session.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()
    
    if not user or not user.is_approved:
        return
        
    tasks_result = await session.execute(select(Task).where(Task.user_id == user_id))
    tasks = tasks_result.scalars().all()
    
    total = len(tasks)
    if total == 0:
        await message.answer(get_text(user.language, "export_empty"))
        return
        
    done = sum(1 for t in tasks if t.status == "done")
    pending = sum(1 for t in tasks if t.status in ["pending", "started", "missed"])
    
    rate = int((done / total) * 100) if total > 0 else 0
    progress_bar = generate_progress_bar(rate)
    
    high_tasks = [t for t in tasks if t.priority == "high"]
    high_total = len(high_tasks)
    high_done = sum(1 for t in high_tasks if t.status == "done")
    
    text = get_text(user.language, "analytics_text", total=total, done=done, pending=pending, rate=rate, progress_bar=progress_bar, high_done=high_done, high_total=high_total)
    
    await message.answer(text, parse_mode="HTML")

@router.message(F.text.in_({"📥 Excel formatida yuklash", "📥 Скачать в Excel", "📥 Export to Excel"}))
async def export_tasks(message: Message, session: AsyncSession):
    user_id = message.from_user.id
    user_result = await session.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()
    
    if not user or not user.is_approved:
        return
        
    tasks_result = await session.execute(select(Task).where(Task.user_id == user_id).order_by(Task.remind_date, Task.remind_time))
    tasks = tasks_result.scalars().all()
    
    if not tasks:
        await message.answer(get_text(user.language, "export_empty"))
        return
        
    output = io.StringIO()
    writer = csv.writer(output)
    
    # Headers
    writer.writerow(["ID", "Sana (Date)", "Vaqt (Time)", "Muhimlik (Priority)", "Holat (Status)", "Nomi (Title)", "Ta'rif (Description)", "Izoh/Sabab (Comment)"])
    
    for t in tasks:
        writer.writerow([t.id, t.remind_date if t.remind_date else "Har kuni", t.remind_time, t.priority, t.status, t.title, t.description, t.comment if t.comment else ""])
        
    output.seek(0)
    file_bytes = output.getvalue().encode('utf-8-sig') # Add BOM for Excel compatibility
    
    document = BufferedInputFile(file_bytes, filename=f"tasks_report_{user_id}.csv")
    
    await message.answer_document(document, caption=get_text(user.language, "export_success"))

@router.message(F.text.in_({"📤 Fayldan yuklash", "📤 Загрузить из файла", "📤 Import from file"}))
async def start_import_tasks(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    user_result = await session.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()
    
    if not user or not user.is_approved:
        return
        
    await state.set_state(TaskImportState.waiting_for_file)
    await message.answer(
        get_text(user.language, "ask_import_file"),
        parse_mode="HTML",
        reply_markup=get_cancel_keyboard(user.language)
    )

@router.message(TaskImportState.waiting_for_file, F.text.in_({"❌ Bekor qilish", "❌ Отмена", "❌ Cancel"}))
async def cancel_import(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    user_result = await session.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()
    lang = user.language if user else "uz"
    await state.clear()
    await message.answer(get_text(lang, "action_cancelled"), reply_markup=get_main_keyboard(lang))

@router.message(TaskImportState.waiting_for_file, F.document)
async def process_import_file(message: Message, state: FSMContext, session: AsyncSession):
    user_id = message.from_user.id
    user_result = await session.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()
    if not user or not user.is_approved:
        return
        
    lang = user.language
    doc = message.document
    file_name = (doc.file_name or "").lower()
    
    if not (file_name.endswith('.csv') or file_name.endswith('.xlsx') or file_name.endswith('.xls')):
        await message.answer(get_text(lang, "import_invalid_format"), parse_mode="HTML")
        return
        
    await message.answer("⏳ <i>Fayl tahlil qilinmoqda va bazaga kiritilmoqda...</i>", parse_mode="HTML")
    
    try:
        file = await message.bot.get_file(doc.file_id)
        file_bytes = await message.bot.download_file(file.file_path)
        content = file_bytes.read()
        
        if file_name.endswith('.csv'):
            try:
                df = pd.read_csv(io.BytesIO(content), encoding='utf-8-sig')
            except Exception:
                try:
                    df = pd.read_csv(io.BytesIO(content), encoding='utf-8')
                except Exception:
                    df = pd.read_csv(io.BytesIO(content), encoding='cp1251')
        else:
            df = pd.read_excel(io.BytesIO(content))
            
        # Standardize column names
        col_map = {}
        for c in df.columns:
            cl = str(c).strip().lower()
            if 'id' in cl and 'mid' not in cl:
                col_map[c] = 'id'
            elif 'sana' in cl or 'date' in cl:
                col_map[c] = 'remind_date'
            elif 'vaqt' in cl or 'time' in cl:
                col_map[c] = 'remind_time'
            elif 'muhimlik' in cl or 'priority' in cl:
                col_map[c] = 'priority'
            elif 'holat' in cl or 'status' in cl:
                col_map[c] = 'status'
            elif 'nomi' in cl or 'title' in cl or 'name' in cl:
                col_map[c] = 'title'
            elif "ta'rif" in cl or 'tarif' in cl or 'desc' in cl:
                col_map[c] = 'description'
            elif 'izoh' in cl or 'sabab' in cl or 'comment' in cl:
                col_map[c] = 'comment'
                
        df = df.rename(columns=col_map)
        
        if 'title' not in df.columns or 'remind_time' not in df.columns:
            await message.answer(
                get_text(lang, "import_error", error="Faylda 'Nomi' va 'Vaqt' ustunlari topilmadi."),
                parse_mode="HTML",
                reply_markup=get_main_keyboard(lang)
            )
            await state.clear()
            return
            
        count = 0
        for _, row in df.iterrows():
            title = str(row.get('title', '')).strip()
            if not title or pd.isna(title) or title.lower() == 'nan':
                continue
                
            remind_time = str(row.get('remind_time', '')).strip()
            if len(remind_time) > 5 and ':' in remind_time:
                remind_time = remind_time[:5]
                
            remind_date = row.get('remind_date', None)
            if pd.notna(remind_date):
                remind_date = str(remind_date).strip()
                if remind_date.lower() in ['har kuni', 'everyday', 'nan', 'none', '']:
                    remind_date = None
                elif len(remind_date) > 10 and ' ' in remind_date:
                    remind_date = remind_date.split(' ')[0]
            else:
                remind_date = None
                
            priority = str(row.get('priority', 'high')).strip().lower()
            if priority not in ['high', 'normal', 'low']:
                priority = 'high'
                
            status = str(row.get('status', 'pending')).strip().lower()
            if status not in ['pending', 'started', 'done', 'cancelled', 'deleted', 'postponed', 'missed']:
                status = 'pending'
                
            desc = row.get('description', '')
            desc = str(desc).strip() if pd.notna(desc) and str(desc).lower() != 'nan' else ""
            
            comment = row.get('comment', None)
            comment = str(comment).strip() if pd.notna(comment) and str(comment).lower() != 'nan' else None
            
            task_id = row.get('id', None)
            existing_task = None
            if pd.notna(task_id):
                try:
                    tid = int(task_id)
                    res = await session.execute(select(Task).where(Task.id == tid))
                    existing_task = res.scalar_one_or_none()
                except (ValueError, TypeError):
                    existing_task = None
                    
            if existing_task:
                existing_task.user_id = user_id
                existing_task.title = title
                existing_task.description = desc
                existing_task.remind_date = remind_date
                existing_task.remind_time = remind_time
                existing_task.priority = priority
                existing_task.status = status
                existing_task.comment = comment
            else:
                new_task = Task(
                    user_id=user_id,
                    title=title,
                    description=desc,
                    remind_date=remind_date,
                    remind_time=remind_time,
                    priority=priority,
                    is_nagging=False,
                    status=status,
                    comment=comment
                )
                session.add(new_task)
            count += 1
            
        await session.commit()
        await state.clear()
        await message.answer(get_text(lang, "import_success", count=count), parse_mode="HTML", reply_markup=get_main_keyboard(lang))
        
    except Exception as e:
        await state.clear()
        await message.answer(get_text(lang, "import_error", error=str(e)), parse_mode="HTML", reply_markup=get_main_keyboard(lang))
