import asyncio
from sqlalchemy import select
from database import AsyncSessionLocal, Task

async def test():
    async with AsyncSessionLocal() as session:
        tasks_result = await session.execute(
            select(Task).where(
                Task.user_id == 5441726257, 
                Task.status.in_(["pending", "started"])
            ).order_by(Task.remind_date, Task.remind_time)
        )
        tasks = tasks_result.scalars().all()
        print(f"Pending tasks count: {len(tasks)}")

asyncio.run(test())
