import asyncio
from datetime import datetime
from database import AsyncSessionLocal, Task
from sqlalchemy import delete

async def import_tasks():
    user_id = 5441726257
    
    excel_tasks = [
        ("Bomdod namozi + Qur'on tilovat", "05:00", "Bomdod namozi va Qur'on"),
        ("Python - aktiv o'rganish (yangi mavzu)", "05:15", "Python aktiv o'rganish"),
        ("CCNA - nazariya o'qish, Anki kartochka", "06:00", "CCNA nazariya + Anki"),
        ("English - vocab/grammar - kitob/app", "06:30", "English vocab/grammar"),
        ("Jismoniy mashq (push-up/stretch) + Nonushta", "07:00", "Jismoniy + Nonushta"),
        ("Yo'lda: CCNA podcast / Anki flashcards / English audio", "07:30", "Yo'lda o'rganish"),
        ("Ish + tanaffuslarda Anki - telefonda", "09:00", "Ish + Anki tanaffus"),
        ("Tanaffus: CCNA Anki kartochkalar", "10:30", "CCNA Anki"),
        ("Tushlik + YouTube CCNA/Python video", "12:00", "Video tushlikda"),
        ("Kichik tanaffus: Python notes/kod ko'rish", "15:00", "Python notes"),
        ("Peshin/Asr namozi + Dam olish", "17:30", "Peshin+Asr namozi"),
        ("Shom namozi", "18:00", "Shom namozi"),
        ("ASOSIY BLOK - Dars / Zal+Speaking", "18:30", "Dars / Zal trening + Speaking"),
        ("Xufton namozi", "21:00", "Xufton namozi"),
        ("CCNA - Lab / Packet Tracer", "21:15", "CCNA Lab/Packet Tracer"),
        ("Python - kod yozish / loyiha", "22:15", "Python kod yozish"),
        ("Kun sharhi + Ertangi 3 ta maqsad yozish", "23:00", "Kun sharhi + reja"),
        ("UXLASH (6 soat) - telefon boshqa xonada", "23:15", "Uxlash 6 soat")
    ]

    async with AsyncSessionLocal() as session:
        # Delete old tasks
        await session.execute(delete(Task).where(Task.user_id == user_id))
        
        # Insert new tasks
        for title, time_str, desc in excel_tasks:
            task = Task(
                user_id=user_id,
                title=title,
                description=desc,
                remind_date=None,
                remind_time=time_str,
                priority="high",
                status="pending"
            )
            session.add(task)
            
        await session.commit()
        print("Excel tasks imported successfully!")

asyncio.run(import_tasks())
