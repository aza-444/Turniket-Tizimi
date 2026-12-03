import asyncio
import aiosqlite

async def main():
    async with aiosqlite.connect('bot.db') as db:
        async with db.execute('SELECT title, remind_time, status FROM tasks') as cursor:
            async for row in cursor:
                print(row)

asyncio.run(main())
