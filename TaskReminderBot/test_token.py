import aiohttp
import asyncio
import os
from dotenv import load_dotenv

load_dotenv()
token = os.getenv("BOT_TOKEN")

async def main():
    async with aiohttp.ClientSession() as session:
        async with session.get(f"https://api.telegram.org/bot{token}/getMe") as resp:
            print(await resp.json())

asyncio.run(main())
