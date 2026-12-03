"""
bot.py — aiogram 3 Telegram bot.

Terminallardan kelgan AccessEvent'larni chiroyli xabar sifatida yuboradi.
Buyruqlar:
  /start  — botni boshlash va chat_id olish
  /status — ikkala terminal holati
"""

import logging
import asyncio
from datetime import datetime
import html
import re
import tempfile

from aiogram import Bot, Dispatcher, Router, F
from aiogram.types import Message, BotCommand, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.filters import CommandStart, Command, StateFilter
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
import uuid
import os
import json
import aiofiles
import io
from PIL import Image

# Image bomb va DoS hujumlaridan himoya (max 15 megapixel)
Image.MAX_IMAGE_PIXELS = 15_000_000

import config
from hikvision import (
    get_next_free_id, add_user, add_face, get_users, delete_user, get_face_image,
    add_user_to_all_terminals, delete_user_from_all_terminals, get_face_image_from_any_terminal
)

logger = logging.getLogger(__name__)

# ─── Atomic JSON Saver (Ma'lumotlar yo'qolishidan himoya) ──────────────────────
def atomic_save_json(filepath: str, data: dict | list):
    """Atomically save data to JSON file via a temporary file and replace."""
    dir_name = os.path.dirname(os.path.abspath(filepath))
    fd, tmp_path = tempfile.mkstemp(dir=dir_name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        os.replace(tmp_path, filepath)
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise e

# ─── Lazy Bot instance (Import vaqtida xatolik chiqmasligi uchun) ──────────────
class LazyBot:
    _instance: Bot | None = None
    
    @classmethod
    def get_instance(cls) -> Bot:
        if cls._instance is None:
            if not config.BOT_TOKEN:
                config.ensure_configured()
            cls._instance = Bot(
                token=config.BOT_TOKEN,
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
            )
        return cls._instance

    def __getattr__(self, name):
        return getattr(self.get_instance(), name)

bot = LazyBot()
dp = Dispatcher()
router = Router()
dp.include_router(router)

class RegisterState(StatesGroup):
    name = State()
    photo = State()

class DeleteState(StatesGroup):
    employee_no = State()

class SearchState(StatesGroup):
    query = State()

class RejectState(StatesGroup):
    reason = State()

# Vaqtinchalik arizalar xotirasi (temp_id -> dict)
PENDING_FILE = config.PENDING_FILE
pending_lock = asyncio.Lock()

def load_pending():
    if os.path.exists(PENDING_FILE):
        try:
            with open(PENDING_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_pending():
    try:
        atomic_save_json(PENDING_FILE, pending_applications)
    except Exception as e:
        logger.error(f"Cannot save pending.json: {e}")

async def save_pending_async():
    async with pending_lock:
        await asyncio.to_thread(save_pending)

pending_applications = load_pending()

# Obunachilar xotirasi
SUBSCRIBERS_FILE = config.SUBSCRIBERS_FILE
subscribers_lock = asyncio.Lock()

def load_subscribers() -> set:
    if os.path.exists(SUBSCRIBERS_FILE):
        try:
            with open(SUBSCRIBERS_FILE, "r") as f:
                return set(json.load(f))
        except:
            pass
    return set()

def save_subscribers():
    try:
        atomic_save_json(SUBSCRIBERS_FILE, list(global_subscribers))
    except Exception as e:
        logger.error(f"Cannot save subscribers.json: {e}")

async def save_subscribers_async():
    async with subscribers_lock:
        await asyncio.to_thread(save_subscribers)

global_subscribers = load_subscribers()

# Fayl ustma-ust yozilishini oldini olish uchun lock
users_file_lock = asyncio.Lock()

# ─── Terminal holatlari (dinamik barcha terminallar uchun) ───────────────────
terminal_status: dict[str, bool] = {}

def update_terminal_status(name: str, online: bool):
    terminal_status[name] = online

# Voqealarni takrorlanishini oldini olish uchun kesh (key -> unix_timestamp)
PROCESSED_EVENTS: dict[str, float] = {}
PROCESSED_EVENTS_LOCK = asyncio.Lock()

def get_main_keyboard(is_admin: bool, is_subscribed: bool = False) -> ReplyKeyboardMarkup:
    if is_admin:
        sub_btn = KeyboardButton(text="👥 Obunachilar (Admin)")
    elif is_subscribed:
        sub_btn = KeyboardButton(text="🔕 Obunani bekor qilish")
    else:
        sub_btn = KeyboardButton(text="🔔 Xabarlarga obuna bo'lish")

    kb = [
        [KeyboardButton(text="📝 Ro'yxatdan o'tish"), sub_btn]
    ]
    if is_admin:
        kb.append([KeyboardButton(text="👥 Xodimlar (Admin)"), KeyboardButton(text="🔍 Qidirish")])
        kb.append([KeyboardButton(text="📊 Statistika"), KeyboardButton(text="📡 Turniketlar")])
        kb.append([KeyboardButton(text="🗑 Xodimni o'chirish")])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def get_cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="❌ Bekor qilish")]], resize_keyboard=True)

# ─── Xabar formatlash (To'liq tafsilotlar: Kirish turi, Joylashuv, Yo'lak) ───

def _format_event(event: dict) -> str:
    """dict'dan chiroyli va to'liq Telegram xabari tayyorlaydi."""
    term_info = event.get("terminal_info", {})
    direction = event.get("direction", term_info.get("direction", "AUTO"))
    location = event.get("location", term_info.get("location", ""))
    lane = event.get("lane", term_info.get("lane", ""))
    terminal_name = event.get("terminal_name", "Turniket")
    
    # 1. Yo'nalish belgisi
    if direction == "IN" or "kirish" in terminal_name.lower():
        dir_badge = "🟢 <b>KIRISH</b>"
    elif direction == "OUT" or "chiqish" in terminal_name.lower():
        dir_badge = "🔴 <b>CHIQISH</b>"
    else:
        dir_badge = "🔄 <b>O'TISH (Turniket)</b>"

    # Joylashuv va Yo'lak (agar bir joyda bir nechta turniket tursa yoki alohida bo'lsa)
    loc_parts = []
    if location:
        loc_parts.append(html.escape(location))
    if lane:
        loc_parts.append(f"[{html.escape(lane)}]")
    loc_header = f" — <b>{' '.join(loc_parts)}</b>" if loc_parts else ""

    # 2. Xodim va Ism
    ism = event.get("name") or ""
    xodim = event.get("employee_no") or ""
    card_no = event.get("card_no") or ""

    if ism == "None" or not ism:
        ism_formatted = "<i>Noma'lum shaxs</i>"
    else:
        ism_formatted = html.escape(str(ism))
    
    if xodim == "None" or not xodim:
        xodim_formatted = "—"
    else:
        xodim_formatted = html.escape(str(xodim))

    # 3. Kirish usuli va Natija
    method = event.get("verification_method", "Biometrik / Tizim")
    result_text = event.get("result_text", "✅ Muvaffaqiyatli")

    lines = [
        f"{dir_badge}{loc_header}",
        f"📍 <i>{html.escape(terminal_name)}</i>",
        "",
        f"👤 <b>Ism:</b> {ism_formatted}",
        f"🆔 <b>Xodim №:</b> {xodim_formatted}",
    ]

    # Agar karta bilan o'tgan bo'lsa
    if card_no and card_no != "None":
        lines.append(f"💳 <b>Karta №:</b> <code>{html.escape(str(card_no))}</code>")

    lines.append(f"🔑 <b>Kirish turi:</b> {method}")
    lines.append(f"🎯 <b>Holat:</b> {result_text}")

    # Qo'shimcha sensorlar: Harorat va Niqob
    temp = event.get("temperature")
    if temp:
        lines.append(f"🌡️ <b>Harorat:</b> {temp} °C")

    mask = event.get("mask")
    if mask == "no":
        lines.append("😷 <b>Niqob:</b> ❌ Niqobsiz!")
    elif mask == "yes":
        lines.append("😷 <b>Niqob:</b> ✅ Niqob taqilgan")

    vaqt = event.get("event_time", "")
    lines.append(f"🕐 <b>Vaqt:</b> {html.escape(str(vaqt))}")

    return "\n".join(lines)


from aiogram.types import BufferedInputFile

async def _send_to_chat(chat_id: int | str, text: str, picture_data: bytes | None, terminal_name: str, event_type: str):
    """Bitta chatga xabar yuborish (3 marta urinish bilan)."""
    if not chat_id:
        return

    for attempt in range(3):
        try:
            if picture_data:
                photo = BufferedInputFile(picture_data, filename="photo.jpg")
                await bot.send_photo(chat_id=chat_id, photo=photo, caption=text)
            else:
                await bot.send_message(chat_id=chat_id, text=text)
                
            logger.info("Telegram xabari yuborildi: CHAT=%s | %s — %s", chat_id, terminal_name, event_type)
            break
        except Exception as e:
            logger.warning("Telegram xatosi (urinish %d/3, chat_id=%s): %s", attempt + 1, chat_id, e)
            if "Too Many Requests" in str(e):
                await asyncio.sleep(5)
            else:
                break


async def _get_or_create_user(employee_no: str) -> str | int | None:
    """Xodimning Telegram ID sini oladi. Agar users.json da bo'lmasa, bo'sh qilib qo'shib qo'yadi."""
    users_file = config.USERS_FILE
    
    async with users_file_lock:
        users_map = {}
        if os.path.exists(users_file):
            try:
                async with aiofiles.open(users_file, "r", encoding="utf-8") as f:
                    content = await f.read()
                    if content.strip():
                        users_map = json.loads(content)
            except Exception as e:
                logger.error("users.json o'qishda xato: %s", e)
                
        emp_key = str(employee_no)
        if emp_key not in users_map:
            # Yangi xodim o'tdi, hali bazada yo'q. JSON ga bo'sh qilib qoshib qoyamiz
            users_map[emp_key] = ""
            try:
                await asyncio.to_thread(atomic_save_json, users_file, users_map)
            except Exception as e:
                logger.error("users.json yozishda xato: %s", e)
            return None
            
        return users_map.get(emp_key)


async def notify_event(event: dict):
    """
    HTTP server har bir voqea uchun shu funksiyani chaqiradi.
    """
    text = _format_event(event)
    terminal_name = event.get("terminal_name", "Noma'lum")
    event_type = event.get("event_type", "Noma'lum")
    picture_data = event.get("picture")
    employee_no = event.get("employee_no", "")
    
    # ----------------------------------------------------------------------------------
    
    # --- Rasm bo'lmasa, Terminaldan yoki Telegramdan rasm olishga harakat qilamiz (Fallback) ---
    if not picture_data and employee_no and employee_no != "None":
        term_info = event.get("terminal_info", {})
        t_ip = term_info.get("ip")
        t_user = term_info.get("user", "admin")
        t_pass = term_info.get("pass", "")
        
        # 1-darajali: Voqea kelgan terminalning o'zidan so'rash
        if t_ip and t_pass:
            try:
                picture_data = await get_face_image(t_ip, t_user, t_pass, employee_no)
                if picture_data:
                    logger.info("[BOT] Terminaldan (%s) xodim rasmi muvaffaqiyatli olindi ✓ (%d bytes)", terminal_name, len(picture_data))
            except Exception as e:
                logger.error("[BOT] Terminaldan rasm olishda xato: %s", e)

        # 2-darajali: Boshqa istalgan sozlangan turniketdan qidirish
        if not picture_data:
            try:
                picture_data = await get_face_image_from_any_terminal(config.get_terminals(), employee_no)
                if picture_data:
                    logger.info("[BOT] Boshqa turniketdan xodim rasmi topildi ✓ (%d bytes)", len(picture_data))
            except Exception:
                pass

        # 3-darajali: Telegram profil rasmini qidirish
        if not picture_data:
            logger.info("[BOT] Terminalda rasm topilmadi, Telegram profil rasmini qidiryapmiz...")
            user_tg_id_str = await _get_or_create_user(employee_no)
            if user_tg_id_str:
                try:
                    user_tg_id = int(user_tg_id_str)
                    photos = await bot.get_user_profile_photos(user_tg_id, limit=1)
                    if photos.total_count > 0:
                        photo_id = photos.photos[0][-1].file_id
                        file = await bot.get_file(photo_id)
                        bio = await bot.download_file(file.file_path)
                        picture_data = bio.read()
                        logger.info("[BOT] Telegram profil rasmi muvaffaqiyatli olindi ✓ (%d bytes)", len(picture_data))
                    else:
                        logger.warning("[BOT] Telegramda xodim uchun profil rasmi topilmadi (TG ID: %s)", user_tg_id)
                except Exception as e:
                    logger.error("[BOT] Telegramdan rasm olishda xato: %s", e)
    # ----------------------------------------------------------------------------------
    
    # Faqat adminlarga yuborish: turniket xodimni tanisa ham, tanimasa ham
    # Agar rasm bo'lmasa va xodim ham noma'lum bo'lsa, quruq xabar jo'natmaslik uchun return qilamiz
    is_recognized = employee_no and employee_no != "None"
    
    if not is_recognized and not picture_data:
        logger.info("[BOT] Voqea bekori: Xodim noma'lum va rasm ham yo'q. Skip.")
        return

    # --- Deduplication (Takrorlanishni oldini olish) ---
    now = datetime.now().timestamp()
    # Kalit: xodim_id + vaqt + terminal
    event_key = f"{employee_no}_{event.get('event_time', '')}_{terminal_name}"
    
    async with PROCESSED_EVENTS_LOCK:
        # Eskirgan keshni tozalash (5 daqiqadan oshgan)
        expired = [k for k, v in PROCESSED_EVENTS.items() if now - v > 300]
        for k in expired: del PROCESSED_EVENTS[k]
        
        if event_key in PROCESSED_EVENTS:
            logger.info("[BOT] Takroriy voqea filtri: %s", event_key)
            return
        PROCESSED_EVENTS[event_key] = now
    # ---------------------------------------------------

    # Kimlarga yuborish: Adminlar + Obunachilar
    all_targets = set(config.CHAT_IDS) | global_subscribers
    
    # Agar xodim tanilgan bo'lsa, uning o'ziga ham alohida yuborish (agar u obunachilar orasida bo'lmasa ham)
    user_tg_id_str = await _get_or_create_user(employee_no)
    if user_tg_id_str:
        try:
            all_targets.add(int(user_tg_id_str))
        except:
            pass

    for target_chat_id in all_targets:
        await _send_to_chat(target_chat_id, text, picture_data, terminal_name, event_type)


# ─── Handlers ─────────────────────────────────────────────────────────────────

@router.message(CommandStart())
async def cmd_start(message: Message):
    chat_id = message.chat.id
    is_admin = chat_id in config.CHAT_IDS
    is_sub = chat_id in global_subscribers
    
    await message.answer(
        f"👋 Salom! Men <b>Hikvision Kirish/Chiqish Botiman</b>.\n\n"
        f"📋 Sizning <b>Chat ID</b>: <code>{chat_id}</code>\n\n"
        f"Buyruqlar ro'yxati: /help\n"
        f"Pastdagi tugmalardan foydalanib botni boshqaring:",
        reply_markup=get_main_keyboard(is_admin, is_sub)
    )

@router.message(Command("help"))
async def cmd_help(message: Message):
    is_admin = message.chat.id in config.CHAT_IDS
    text = [
        "❓ <b>Yordam bo'limi</b>\n",
        "🔹 <b>Umumiy buyruqlar:</b>",
        "/start — Botni boshlash",
        "/help — Ushbu yordam oynasi",
        "/subscribe — Terminal xabarlariga obuna bo'lish so'rovi",
        "/unsubscribe — Obunani bekor qilish",
        "/status — Terminallar holatini tekshirish",
        "/myid — Telegram ID raqamingizni ko'rish",
        "/register — Yangi xodim sifatida ro'yxatdan o'tish\n",
    ]
    
    if is_admin:
        text.extend([
            "🔸 <b>Admin buyruqlari:</b>",
            "/users — Barcha xodimlar ro'yxati",
            "/search — Xodimni qidirish",
            "/stats — Tizim statistikasi",
            "/subscribers — Obunachilar ro'yxati",
            "/getlog — Tizim loglarini yuklab olish",
            "/broadcast — Barcha foydalanuvchilarga xabar yuborish",
            "/logs — Oxirgi 20 ta log satrini ko'rish",
            "/backup — Ma'lumotlar bazasini yuklab olish",
            "/delete — Xodimni tizimdan o'chirish"
        ])
    
    await message.answer("\n".join(text))


@router.message(Command("terminals"))
@router.message(Command("status"))
@router.message(F.text == "📡 Turniketlar")
@router.message(F.text == "⚙️ Holat")
async def cmd_status(message: Message):
    terminals = config.get_terminals()
    if not terminals:
        return await message.answer("Hech qanday turniket sozlanmagan.")
        
    lines = ["📡 <b>Turniketlar va Terminallar holati:</b>\n"]
    
    # Joylashuv (location) bo'yicha guruhlash
    grouped: dict[str, list] = {}
    for t in terminals:
        loc = t.get("location") or "Asosiy bino"
        grouped.setdefault(loc, []).append(t)
        
    for loc, t_list in grouped.items():
        lines.append(f"🏢 <b>{html.escape(loc)}:</b>")
        for t in t_list:
            name = t.get("name", "Turniket")
            ip = t.get("ip", "")
            lane = t.get("lane", "")
            direction = t.get("direction", "BOTH")
            
            dir_str = "Kirish" if direction == "IN" else ("Chiqish" if direction == "OUT" else "Ikki tomonlama")
            online = terminal_status.get(name, False) or terminal_status.get(ip, False)
            icon = "🟢 Online" if online else "🔴 Offline"
            
            lane_str = f" [{html.escape(lane)}]" if lane else ""
            lines.append(f"  {icon} — <b>{html.escape(name)}</b>{lane_str} ({dir_str}) <code>{ip}</code>")
        lines.append("")
        
    await message.answer("\n".join(lines))


@router.message(Command("net_status"))
async def cmd_net_status(message: Message):
    if message.chat.id not in config.CHAT_IDS:
        return await message.answer("Sizda ruxsat yo'q.")
    from network_monitor import monitor
    msg = await message.answer("🔄 <i>Tarmoq holati tekshirilmoqda...</i>")
    try:
        report = await asyncio.to_thread(monitor.get_summary_report)
        await msg.edit_text(report)
    except Exception as e:
        await msg.edit_text(f"❌ Xatolik yuz berdi: {e}")


@router.message(Command("check_loop"))
async def cmd_check_loop(message: Message):
    if message.chat.id not in config.CHAT_IDS:
        return await message.answer("Sizda ruxsat yo'q.")
    from network_monitor import monitor
    msg = await message.answer("🔍 <i>Tarmoqda petlya (Loop) tahlil qilinmoqda...</i>")
    try:
        res = await asyncio.to_thread(monitor.check_loop_and_broadcast_storm)
        if res["loop"]:
            text = (
                f"🚨 <b>DIQQAT! TARMOQDA PETLYA ANIQLANDI!</b>\n"
                f"⚡ Broadcast tezligi: <b>{res['pps']:,} paket/s</b>\n"
                f"Switch va Wi-Fi ulanishlarni darhol tekshiring!"
            )
        else:
            text = (
                f"✅ <b>Tarmoqda Petlya (Loop) aniqlanmadi.</b>\n"
                f"⚡ Hozirgi Broadcast oqimi: <b>{res['pps']:,} pkt/s</b> (Me'yorda)\n"
                f"🛡️ Tarmoq barqaror ishlamoqda."
            )
        await msg.edit_text(text)
    except Exception as e:
        await msg.edit_text(f"❌ Xatolik: {e}")


@router.message(Command("net_servers"))
async def cmd_net_servers(message: Message):
    if message.chat.id not in config.CHAT_IDS:
        return await message.answer("Sizda ruxsat yo'q.")
    from network_monitor import monitor
    msg = await message.answer("📡 <i>Serverlar tekshirilmoqda...</i>")
    try:
        infra = await asyncio.to_thread(monitor.check_infrastructure)
        lines = ["🏢 <b>Serverlar va Asosiy Uskunalar:</b>\n"]
        for h in infra:
            icon = "🟢" if h["status"] == "ONLINE" else "🔴"
            lat = f"({h['latency_ms']} ms)" if h["status"] == "ONLINE" else ""
            lines.append(f"{icon} <b>{h['name']}</b> ({h['ip']}): {h['status']} {lat}")
        await msg.edit_text("\n".join(lines))
    except Exception as e:
        await msg.edit_text(f"❌ Xatolik: {e}")



@router.message(Command("myid"))
async def cmd_myid(message: Message):
    await message.answer(f"Sizning Telegram ID raqamingiz:\n<code>{message.chat.id}</code>")

@router.message(F.text == "⚙️ Holat")
async def btn_status(message: Message):
    await cmd_status(message)

@router.message(Command("cancel"))
@router.message(F.text == "❌ Bekor qilish")
async def cmd_cancel(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is None:
        return
    await state.clear()
    is_admin = message.chat.id in config.CHAT_IDS
    await message.answer("Amaliyot bekor qilindi.", reply_markup=get_main_keyboard(is_admin))

# ─── Xodim Qoshish FSM ────────────────────────────────────────────────────────
@router.message(Command("register"))
@router.message(F.text == "📝 Ro'yxatdan o'tish")
async def cmd_register(message: Message, state: FSMContext):
    await message.answer(
        "📝 Yangi xodimni ro'yxatga olish.\n\n"
        "Iltimos, xodimning to'liq <b>Ism va Familiyasini</b> yozib yuboring:",
        reply_markup=get_cancel_keyboard()
    )
    await state.set_state(RegisterState.name)

@router.message(RegisterState.name, F.text)
async def process_register_name(message: Message, state: FSMContext):
    # Agar adashib boshqa tugma bossa
    if message.text in [
        "📝 Ro'yxatdan o'tish", "🔔 Xabarlarga obuna bo'lish", "🔕 Obunani bekor qilish",
        "👥 Obunachilar (Admin)", "👥 Xodimlar (Admin)", "⚙️ Holat", "🗑 Xodimni o'chirish",
        "🔍 Qidirish", "📊 Statistika"
    ]:
        await state.clear()
        is_admin = message.chat.id in config.CHAT_IDS
        is_sub = message.chat.id in global_subscribers
        return await message.answer("Amaliyot bekori qilindi. Boshqa menyuga o'tdingiz. Tugmani qayta bosing.", reply_markup=get_main_keyboard(is_admin, is_sub))
        
    raw_name = message.text.strip()
    # 1. Uzunlik tekshiruvi (Hikvision terminal limiti: 32 belgi)
    if len(raw_name) < 2 or len(raw_name) > 32:
        return await message.answer(
            "⚠️ <b>Xatolik:</b> Ism va familiya uzunligi 2 dan 32 belgiga qadar bo'lishi kerak.\n\n"
            "Iltimos, to'g'ri kiriting (yoki ❌ Bekor qilish tugmasini bosing):"
        )
        
    # 2. Ruxsat etilgan belgilar tekshiruvi
    if not re.match(r"^[\w\s\'ʻʼ\-.]+$", raw_name, re.UNICODE):
        return await message.answer(
            "⚠️ <b>Xatolik:</b> Ismda maxsus belgilar bo'lmasligi kerak (faqat harflar, bo'sh joy va tutuq belgisi).\n\n"
            "Iltimos, qaytadan kiriting:"
        )

    await state.update_data(name=raw_name)
    await message.answer(
        "📸 Zo'r! Endi xodimning <b>Yuz rasmini</b> yuboring.\n\n"
        "💡 <i>Eslatma: Rasm aniq, yorug' joyda ishlangan bo'lishi va yuz to'liq ko'rinishi shart! (Document formatida emas, oddiy rasmdek yuboring)</i>"
    )
    await state.set_state(RegisterState.photo)

@router.message(RegisterState.photo, F.photo)
async def process_register_photo(message: Message, state: FSMContext):
    data = await state.get_data()
    name = data.get("name")
    
    # 1. Anti-spam / DoS himoyasi: allaqachon arizasi bor foydalanuvchidan qayta ariza qabul qilmaslik
    async with pending_lock:
        for p_id, p_app in pending_applications.items():
            if p_app.get("user_tg_id") == message.from_user.id:
                await state.clear()
                is_admin = message.chat.id in config.CHAT_IDS
                is_sub = message.chat.id in global_subscribers
                return await message.answer(
                    "⚠️ <b>Sizning arizangiz allaqachon ko'rib chiqilmoqda!</b>\n\n"
                    "Admin tasdiqlashini kuting. Yangi ariza yuborish shart emas.",
                    reply_markup=get_main_keyboard(is_admin, is_sub)
                )

    # Eng yaxshi sifatdagi rasmni olamiz
    photo_id = message.photo[-1].file_id
    
    # Vaqtinchalik ID yaratib xotiraga saqlaymiz
    temp_id = str(uuid.uuid4())[:8]
    async with pending_lock:
        pending_applications[temp_id] = {
            "name": name,
            "photo_id": photo_id,
            "user_tg_id": message.from_user.id
        }
        await save_pending_async()
    
    await state.clear()
    is_admin = message.chat.id in config.CHAT_IDS
    await message.answer("✅ Arizangiz adminlarga yuborildi. Tasdiqlanishini kuting!", reply_markup=get_main_keyboard(is_admin))
    
    # Adminlarga yuborish
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Qabul qilish", callback_data=f"approve_{temp_id}")],
        [InlineKeyboardButton(text="❌ Rad etish", callback_data=f"reject_{temp_id}")]
    ])
    
    safe_name = html.escape(str(name))
    admin_text = f"🆕 <b>YANGI ARIZA</b>\n\n👤 <b>Ism:</b> {safe_name}\n\nIltimos, qayta ishlang:"
    for admin_id in config.CHAT_IDS:
        try:
            await bot.send_photo(chat_id=admin_id, photo=photo_id, caption=admin_text, reply_markup=kb)
        except Exception as e:
            logger.error("Adminga ariza yuborish xatosi (ID %s): %s", admin_id, e)


def optimize_image(image_bytes: bytes) -> bytes:
    try:
        img = Image.open(io.BytesIO(image_bytes))
        if img.mode in ("RGBA", "P", "CMYK"):
            img = img.convert("RGB")
            
        max_size = 600
        if img.width > max_size or img.height > max_size:
            img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            
        quality = 95
        output = io.BytesIO()
        img.save(output, format="JPEG", quality=quality)
        
        while output.tell() > 190000 and quality > 10:
            quality -= 5
            output = io.BytesIO()
            img.save(output, format="JPEG", quality=quality)
            
        return output.getvalue()
    except Exception as e:
        logger.error("Rasm optimizatsiya qilishda xato: %s", e)
        return image_bytes

@router.callback_query(F.data.startswith("approve_"))
async def cb_approve(query: CallbackQuery):
    if query.from_user.id not in config.CHAT_IDS:
        return await query.answer("Kechirasiz, faqat adminlar arizani qabul qila oladi!", show_alert=True)
    await query.answer("Qabul qilinmoqda... Kuting")
    temp_id = query.data.split("_")[1]
    
    async with pending_lock:
        app = pending_applications.pop(temp_id, None)
        await save_pending_async()
        
    if not app:
        return await query.message.answer("Ariza topilmadi yoki eskirgan!")
        
    safe_name = html.escape(str(app['name']))
    await query.message.edit_caption(
        caption=f"⏳ <b>YANGI ARIZA</b>\n\n👤 <b>Ism:</b> {safe_name}\n\n<i>Terminalga yozilmoqda, kuting...</i>",
        reply_markup=None
    )
    
    # Yuklab olish rasmni bytes qilib
    file = await bot.get_file(app["photo_id"])
    image_bytes_stream = await bot.download_file(file.file_path)
    raw_bytes = image_bytes_stream.read()
    image_bytes = await asyncio.to_thread(optimize_image, raw_bytes)
    
    # Yangi bo'sh ID olish
    terminals = config.get_terminals()
    new_id = await get_next_free_id(terminals)
    
    # Barcha turniketlarga bir vaqtda parallel yuklaymiz
    sync_res = await add_user_to_all_terminals(terminals, new_id, app["name"], image_bytes)
    
    success_names = sync_res.get("success", [])
    failed_names = sync_res.get("failed", [])
    face_fail_names = sync_res.get("face_failed", [])
    
    if not success_names:
        # Hech bir turniketga yuklanmadi! Arizani qaytarib qo'yamiz.
        async with pending_lock:
            pending_applications[temp_id] = app
            await save_pending_async()
            
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Qayta urinish", callback_data=f"approve_{temp_id}")],
            [InlineKeyboardButton(text="❌ Rad etish", callback_data=f"reject_{temp_id}")]
        ])
        
        fail_msg = "Hech bir turniketga ulanib bo'lmadi! Tarmoqni tekshirib qaytadan urinib ko'ring."
        if face_fail_names:
            fail_msg = "Turniketlar rasmni qabul qilmadi (yuz aniqlanmadi yoki format xato). Xodimdan aniqroq rasm so'rang."
            
        return await query.message.edit_caption(
            caption=f"⚠️ <b>XATOLIK</b>\n\n👤 <b>Ism:</b> {safe_name}\n\n<i>{fail_msg}</i>",
            reply_markup=kb
        )
        
    safe_new_id = html.escape(str(new_id))
    sync_report = f"✅ <b>{len(success_names)}/{len(terminals)} ta turniketga yuklandi.</b>"
    if failed_names:
        sync_report += f"\n⚠️ Oflayn turniketlar: {', '.join([html.escape(x) for x in failed_names])}"
    if face_fail_names:
        sync_report += f"\n⚠️ Yuz yuklanmaganlar: {', '.join([html.escape(x) for x in face_fail_names])}"

    await query.message.edit_caption(
        caption=(
            f"✅ <b>QABUL QILINDI</b>\n\n"
            f"👤 <b>Ism:</b> {safe_name}\n"
            f"🆔 <b>Yangi ID:</b> <code>{safe_new_id}</code>\n"
            f"📡 <b>Sinxronlash:</b> {sync_report}\n\n"
            f"<i>Muvaffaqiyatli saqlandi!</i>"
        ),
        reply_markup=None
    )
    
    try:
        await bot.send_message(
            app['user_tg_id'], 
            f"🎉 Tabriklaymiz, arizangiz ma'qullandi!\n\n"
            f"👤 Ismingiz: {safe_name}\n"
            f"🆔 ID raqamingiz: {safe_new_id}\n\n"
            f"Yuzingiz tizimga muvaffaqiyatli kiritildi, bemalol terminaldan foydalanishingiz mumkin."
        )
    except Exception as e:
        logger.error(f"Foydalanuvchiga xabar yuborishda xato: {e}")
        
    # users.json ni ham yangilab qo'yamiz avtomatik (atomic save)
    users_file = config.USERS_FILE
    async with users_file_lock:
        try:
            u_map = {}
            if os.path.exists(users_file):
                async with aiofiles.open(users_file, "r", encoding="utf-8") as f:
                    content = await f.read()
                    u_map = json.loads(content) if content.strip() else {}
            u_map[str(new_id)] = app["user_tg_id"]
            await asyncio.to_thread(atomic_save_json, users_file, u_map)
        except Exception as e:
            logger.error("Admin approval: users.json update xatosi: %s", e)

@router.callback_query(F.data.startswith("reject_"))
async def cb_reject(query: CallbackQuery, state: FSMContext):
    if query.from_user.id not in config.CHAT_IDS:
        return await query.answer("Kechirasiz, faqat adminlar arizani rad eta oladi!", show_alert=True)
    await query.answer("Rad etilmoqda...")
    temp_id = query.data.split("_")[1]
    app = pending_applications.get(temp_id)
    if not app:
        return await query.message.answer("Ariza topilmadi yoki ko'rib chiqilgan!")
        
    await state.update_data(temp_id=temp_id)
    await state.set_state(RejectState.reason)
    
    safe_name = html.escape(str(app['name']))
    await query.message.edit_caption(
        caption=f"❌ <b>RAD ETISH BOSILDI</b>\n\n👤 <b>Ism:</b> {safe_name}\n\n<i>Iltimos pastga rad etish sababini xabar ko'rinishida yozib yuboring (Bu foydalanuvchiga boradi):</i>",
        reply_markup=None
    )

@router.message(StateFilter(RejectState.reason), F.text)
async def process_reject_reason(message: Message, state: FSMContext):
    data = await state.get_data()
    temp_id = data.get("temp_id")
    reason = message.text.strip()
    
    async with pending_lock:
        app = pending_applications.pop(temp_id, None)
        await save_pending_async()
    
    await state.clear()
    
    if not app:
        return await message.answer("Xatolik: Ariza ma'lumoti topilmadi.")
        
    safe_name = html.escape(str(app['name']))
    safe_reason = html.escape(reason)
    await message.answer(f"✅ {safe_name} arizasi rad etildi va foydalanuvchiga tushuntirish yuborildi.")
    
    try:
        await bot.send_message(
            app['user_tg_id'], 
            f"❌ Kechirasiz, arizangiz qabul qilinmadi.\n\n"
            f"Sizning arizangiz: {safe_name}\n\n"
            f"📝 <b>Sabab:</b> {safe_reason}"
        )
    except Exception as e:
        logger.error(f"Foydalanuvchiga rad xabari yuborishda xato: {e}")


@router.message(Command("users"))
@router.message(F.text == "👥 Xodimlar (Admin)")
async def cmd_users(message: Message):
    if message.chat.id not in config.CHAT_IDS:
        return await message.answer("Sizda ruxsat yo'q.")
        
    await message.answer("🔄 Xodimlar ro'yxati olinmoqda, kuting...")
    
    # Barcha sozlangan turniketlardan olish
    terminals = config.get_terminals()
    tasks = [get_users(t["ip"], t.get("user", "admin"), t.get("pass", "")) for t in terminals if t.get("ip")]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    all_data = {}
    for t, u_list in zip(terminals, results):
        if isinstance(u_list, list):
            t_name = t.get("name") or t.get("ip", "Turniket")
            for u in u_list:
                eid = u.get("employeeNo")
                if eid:
                    if eid not in all_data:
                        all_data[eid] = {"name": u.get("name", "?"), "terminals": []}
                    all_data[eid]["terminals"].append(t_name)
                
    if not all_data:
        return await message.answer("Bazada xodimlar topilmadi.")
        
    lines = [f"👥 <b>Barcha xodimlar ({len(all_data)} ta):</b>\n"]
    # Ism bo'yicha alifbo tartibida tartiblash
    sorted_items = sorted(all_data.items(), key=lambda x: x[1]['name'].lower())
    
    total_terminals = len([t for t in terminals if t.get("ip")])
    for eid, d in sorted_items:
        t_count = len(d["terminals"])
        if t_count >= total_terminals:
            status = "✅"
        else:
            status = f"⚠️ ({t_count}/{total_terminals} turniketda)"
            
        safe_eid = html.escape(str(eid))
        safe_name = html.escape(str(d['name']))
        lines.append(f"• ID: <code>{safe_eid}</code> — <b>{safe_name}</b> {status}")
        
    # Xabarni qismlarga bo'lib yuborish (HTML teglar buzilmasligi uchun qatorlab)
    current_chunk = ""
    for line in lines:
        if len(current_chunk) + len(line) + 1 > 4000:
            await message.answer(current_chunk)
            current_chunk = line + "\n"
        else:
            current_chunk += line + "\n"
    
    if current_chunk:
        await message.answer(current_chunk)

@router.message(Command("stats"))
@router.message(F.text == "📊 Statistika")
async def cmd_stats(message: Message):
    if message.chat.id not in config.CHAT_IDS: return
    
    users_file = config.USERS_FILE
    tg_linked = 0
    if os.path.exists(users_file):
        with open(users_file, "r", encoding="utf-8") as f:
            u_map = json.load(f)
            tg_linked = len([v for v in u_map.values() if v])
            
    users1 = await get_users(config.ENTRY_IP, config.ENTRY_USER, config.ENTRY_PASS)
    
    status_text = ""
    for name, online in terminal_status.items():
        icon = "🟢" if online else "🔴"
        status_text += f"\n{icon} {name}"
        
    await message.answer(
        f"📊 <b>Tizim statistikasi:</b>\n"
        f"• Terminallardagi jami xodimlar: <b>{len(users1) if users1 else '?'}</b>\n"
        f"• Telegramga bog'langanlar: <b>{tg_linked}</b>\n"
        f"• Kutilayotgan arizalar: <b>{len(pending_applications)}</b>\n"
        f"\n📡 <b>Aloqa holati:</b>{status_text}"
    )

@router.message(Command("search"))
@router.message(F.text == "🔍 Qidirish")
async def cmd_search_start(message: Message, state: FSMContext):
    if message.chat.id not in config.CHAT_IDS: return
    await message.answer("🔍 Qidirmoqchi bo'lgan xodimning <b>Ismini</b> yoki <b>ID raqamini</b> yozing:", reply_markup=get_cancel_keyboard())
    await state.set_state(SearchState.query)

@router.message(SearchState.query, F.text)
async def process_search(message: Message, state: FSMContext):
    if message.text == "❌ Bekor qilish": return
    query = message.text.strip().lower()
    await state.clear()
    
    await message.answer("🔎 Qidirilmoqda...")
    users = await get_users(config.ENTRY_IP, config.ENTRY_USER, config.ENTRY_PASS)
    temp_results = []
    for u in users:
        eid = str(u.get("employeeNo", ""))
        name = u.get("name", "")
        if query in eid or query in name.lower():
            temp_results.append((eid, name))
            
    # Alifbo tartibida tartiblash
    temp_results.sort(key=lambda x: x[1].lower())
    results = [f"• ID: <code>{html.escape(str(eid))}</code> — <b>{html.escape(str(name))}</b>" for eid, name in temp_results]
            
    is_admin = message.chat.id in config.CHAT_IDS
    if not results:
        await message.answer("❌ Hech narsa topilmadi.", reply_markup=get_main_keyboard(is_admin))
    else:
        await message.answer("✅ Topilgan natijalar:\n\n" + "\n".join(results), reply_markup=get_main_keyboard(is_admin))

@router.message(Command("logs"))
async def cmd_logs(message: Message):
    if message.chat.id not in config.CHAT_IDS: return
    log_file = config.TERMINAL_LOG_FILE
    if not os.path.exists(log_file): return await message.answer("Log fayli topilmadi.")
    
    try:
        with open(log_file, "r", encoding="utf-8") as f:
            lines = f.readlines()
            last_lines = lines[-20:]
            text = "".join(last_lines)
            await message.answer(f"📝 <b>Oxirgi 20 ta log:</b>\n\n<code>{text[-4000:]}</code>")
    except Exception as e:
        await message.answer(f"Xato: {e}")

@router.message(Command("backup"))
async def cmd_backup(message: Message):
    if message.chat.id not in config.CHAT_IDS: return
    from aiogram.types import FSInputFile
    if os.path.exists(config.USERS_FILE):
        await message.answer_document(FSInputFile(config.USERS_FILE), caption="📁 users.json zaxira nusxasi")
    if os.path.exists(config.PENDING_FILE):
        await message.answer_document(FSInputFile(config.PENDING_FILE), caption="📁 pending.json zaxira nusxasi")

@router.message(Command("getlog"))
async def cmd_getlog(message: Message):
    """Log faylini to'liq yuklab olish."""
    if message.chat.id not in config.CHAT_IDS: return
    
    log_file = config.TERMINAL_LOG_FILE
    if not os.path.exists(log_file):
        return await message.answer("Log fayli topilmadi.")
        
    from aiogram.types import FSInputFile
    await message.answer_document(FSInputFile(log_file), caption=f"📝 Tizim loglari ({datetime.now().strftime('%Y-%m-%d %H:%M')})")

# Kutilayotgan obuna so'rovlari
pending_subscribers: set[int] = set()

@router.message(Command("subscribe"))
@router.message(F.text == "🔔 Xabarlarga obuna bo'lish")
async def cmd_subscribe(message: Message):
    chat_id = message.chat.id
    is_admin = chat_id in config.CHAT_IDS
    
    if is_admin:
        return await message.answer(
            "👑 Siz bot adminisiz! Barcha terminal xabarlari sizga avtomatik yetkaziladi.",
            reply_markup=get_main_keyboard(True, True)
        )
        
    if chat_id in global_subscribers:
        return await message.answer(
            "✅ Siz allaqachon tasdiqlangan obunachisiz. Terminal xabarlari sizga yuborilmoqda.",
            reply_markup=get_main_keyboard(False, True)
        )
        
    if chat_id in pending_subscribers:
        return await message.answer(
            "⏳ Sizning so'rovingiz avvalroq adminlarga yuborilgan. Iltimos, tasdiqlanishini kuting."
        )
        
    pending_subscribers.add(chat_id)
    
    user_name = html.escape(str(message.from_user.full_name))
    username = html.escape(f"@{message.from_user.username}") if message.from_user.username else "mavjud emas"
    
    await message.answer(
        "📨 <b>Obuna so'rovi adminga yuborildi!</b>\n\n"
        "Admin ruxsat bergach, terminaldan o'tish xabarlari sizga ham kela boshlaydi.",
        reply_markup=get_main_keyboard(False, False)
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Ruxsat berish", callback_data=f"sub_allow_{chat_id}"),
            InlineKeyboardButton(text="❌ Rad etish", callback_data=f"sub_deny_{chat_id}")
        ]
    ])
    
    admin_msg = (
        f"🔔 <b>YANGI OBUNA SO'ROVI</b>\n\n"
        f"👤 <b>Foydalanuvchi:</b> {user_name} ({username})\n"
        f"🆔 <b>Chat ID:</b> <code>{chat_id}</code>\n\n"
        f"Ushbu foydalanuvchiga barcha terminal xabarlarini qabul qilishga ruxsat berasizmi?"
    )
    
    for admin_id in config.CHAT_IDS:
        try:
            await bot.send_message(chat_id=admin_id, text=admin_msg, reply_markup=kb)
        except Exception as e:
            logger.error("Adminga obuna so'rovi yuborishda xato (ID %s): %s", admin_id, e)


@router.message(Command("unsubscribe"))
@router.message(F.text == "🔕 Obunani bekor qilish")
async def cmd_unsubscribe(message: Message):
    chat_id = message.chat.id
    is_admin = chat_id in config.CHAT_IDS
    
    if chat_id in global_subscribers:
        async with subscribers_lock:
            global_subscribers.discard(chat_id)
            await save_subscribers_async()
            
        await message.answer(
            "🔕 Obuna bekor qilindi. Endi sizga terminal xabarlari yuborilmaydi.",
            reply_markup=get_main_keyboard(is_admin, False)
        )
    else:
        pending_subscribers.discard(chat_id)
        await message.answer(
            "Siz obunachilar ro'yxatida emassiz.",
            reply_markup=get_main_keyboard(is_admin, False)
        )


@router.callback_query(F.data.startswith("sub_allow_"))
async def cb_sub_allow(query: CallbackQuery):
    if query.from_user.id not in config.CHAT_IDS:
        return await query.answer("Faqat adminlar ruxsat bera oladi!", show_alert=True)
        
    target_chat_id = int(query.data.split("_")[2])
    pending_subscribers.discard(target_chat_id)
    
    async with subscribers_lock:
        global_subscribers.add(target_chat_id)
        await save_subscribers_async()
        
    await query.answer("Ruxsat berildi! ✓")
    
    orig_text = query.message.html_text or query.message.text or ""
    await query.message.edit_text(
        orig_text + f"\n\n✅ <b>Admin (@{query.from_user.username or query.from_user.id}) tomonidan RUXSAT BERILDI.</b>",
        reply_markup=None
    )
    
    try:
        await bot.send_message(
            target_chat_id,
            "🎉 <b>Ajoyib yangilik!</b>\nAdmin sizga terminal xabarlarini qabul qilishga ruxsat berdi.\nEndi turniket xabarlari sizga ham yuboriladi.",
            reply_markup=get_main_keyboard(False, True)
        )
    except Exception as e:
        logger.error("Obuna ruxsatini foydalanuvchiga yuborishda xato (%s): %s", target_chat_id, e)


@router.callback_query(F.data.startswith("sub_deny_"))
async def cb_sub_deny(query: CallbackQuery):
    if query.from_user.id not in config.CHAT_IDS:
        return await query.answer("Faqat adminlar rad eta oladi!", show_alert=True)
        
    target_chat_id = int(query.data.split("_")[2])
    pending_subscribers.discard(target_chat_id)
    
    await query.answer("Rad etildi!")
    
    orig_text = query.message.html_text or query.message.text or ""
    await query.message.edit_text(
        orig_text + f"\n\n❌ <b>Admin (@{query.from_user.username or query.from_user.id}) tomonidan RAD ETILDI.</b>",
        reply_markup=None
    )
    
    try:
        await bot.send_message(
            target_chat_id,
            "❌ Kechirasiz, admin terminal xabarlarini qabul qilish so'rovingizni rad etdi.",
            reply_markup=get_main_keyboard(False, False)
        )
    except Exception as e:
        logger.error("Obuna rad etilganini foydalanuvchiga yuborishda xato (%s): %s", target_chat_id, e)


@router.callback_query(F.data.startswith("sub_remove_"))
async def cb_sub_remove(query: CallbackQuery):
    if query.from_user.id not in config.CHAT_IDS:
        return await query.answer("Faqat adminlar obunachini o'chira oladi!", show_alert=True)
        
    target_chat_id = int(query.data.split("_")[2])
    async with subscribers_lock:
        global_subscribers.discard(target_chat_id)
        await save_subscribers_async()
        
    await query.answer("Obunachi o'chirildi!")
    await query.message.edit_text(
        f"🗑 Foydalanuvchi <code>{target_chat_id}</code> obunachilar ro'yxatidan o'chirildi.",
        reply_markup=None
    )
    
    try:
        await bot.send_message(
            target_chat_id,
            "ℹ️ Sizning terminal xabarlarini olish ruxsatingiz admin tomonidan to'xtatildi.",
            reply_markup=get_main_keyboard(False, False)
        )
    except Exception:
        pass


@router.message(Command("subscribers"))
@router.message(F.text == "👥 Obunachilar (Admin)")
async def cmd_subscribers(message: Message):
    """Barcha obunachilar ro'yxati."""
    if message.chat.id not in config.CHAT_IDS: return
    
    if not global_subscribers:
        return await message.answer("Hozircha obunachilar yo'q.")
        
    lines = [f"👥 <b>Jami obunachilar: {len(global_subscribers)}</b>\n"]
    sorted_subs = sorted(global_subscribers)
    inline_buttons = []
    
    for idx, sid in enumerate(sorted_subs, 1):
        is_adm = sid in config.CHAT_IDS
        admin_mark = " (Admin)" if is_adm else ""
        lines.append(f"{idx}. <code>{sid}</code>{admin_mark}")
        if not is_adm:
            inline_buttons.append([InlineKeyboardButton(text=f"❌ O'chirish: {sid}", callback_data=f"sub_remove_{sid}")])
            
    reply_markup = InlineKeyboardMarkup(inline_keyboard=inline_buttons) if inline_buttons else None
    await message.answer("\n".join(lines), reply_markup=reply_markup)

@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message):
    """Barcha foydalanuvchilarga xabar yuborish."""
    if message.chat.id not in config.CHAT_IDS: return
    
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        return await message.answer("⚠️ Format: <code>/broadcast Xabar matni</code>")
        
    text = html.escape(parts[1])
    count = 0
    await message.answer(f"📣 Xabar yuborish boshlandi ({len(global_subscribers)} kishiga)...")
    
    for sid in global_subscribers:
        try:
            await bot.send_message(sid, f"📢 <b>ADMIN XABARI:</b>\n\n{text}")
            count += 1
            await asyncio.sleep(0.05) # Flood limitdan qochish
        except Exception:
            pass
            
    await message.answer(f"✅ Xabar {count} ta foydalanuvchiga muvaffaqiyatli yetkazildi.")


@router.message(Command("delete"))
@router.message(F.text == "🗑 Xodimni o'chirish")
async def cmd_delete(message: Message, state: FSMContext):
    if message.chat.id not in config.CHAT_IDS:
        return await message.answer("Sizda ruxsat yo'q.")
        
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="🔙 Orqaga")]], resize_keyboard=True)
    await message.answer("🗑 O'chiriladigan xodimning ID raqamini yozib yuboring.\n(Ro'yxatni ko'rish uchun /users qiling)", reply_markup=kb)
    await state.set_state(DeleteState.employee_no)

@router.message(DeleteState.employee_no, F.text == "🔙 Orqaga")
async def process_del_back(message: Message, state: FSMContext):
    await state.clear()
    is_admin = message.chat.id in config.CHAT_IDS
    await message.answer("Bekor qilindi.", reply_markup=get_main_keyboard(is_admin))

@router.message(DeleteState.employee_no, F.text)
async def process_del_id(message: Message, state: FSMContext):
    if message.text in ["📝 Ro'yxatdan o'tish", "👥 Xodimlar (Admin)", "⚙️ Holat", "🗑 Xodimni o'chirish"]:
        await state.clear()
        is_admin = message.chat.id in config.CHAT_IDS
        return await message.answer("Amaliyot bekor qilindi. Boshqa menyuga o'tdingiz. Tugmani qayta bosing.", reply_markup=get_main_keyboard(is_admin))
        
    emp_no = message.text.strip()
    if not emp_no.isdigit():
        return await message.answer("Iltimos, faqat raqam kiriting (Yoki 🔙 Orqaga bosing).")
        
    await state.update_data(employee_no=emp_no)
    
    ikb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Tasdiqlash", callback_data="confirm_del")],
        [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="cancel_del")]
    ])
    await message.answer(f"Rostdan ham ID: <b>{emp_no}</b> ni barcha terminallardan o'chirasizmi?", reply_markup=ikb)

@router.callback_query(StateFilter(DeleteState.employee_no))
async def process_del_callback(query: CallbackQuery, state: FSMContext):
    if query.from_user.id not in config.CHAT_IDS:
        return await query.answer("Faqat adminlar xodimni o'chira oladi!", show_alert=True)
    await query.answer("O'chirilmoqda... Kuting")
    data = await state.get_data()
    emp_no = data.get("employee_no")
    
    await query.message.edit_reply_markup(reply_markup=None)
    
    if query.data == "confirm_del":
        await query.message.reply(f"🗑 O'chirilmoqda (ID: {emp_no}) ...", reply_markup=ReplyKeyboardRemove())
        terminals = config.get_terminals()
        del_res = await delete_user_from_all_terminals(terminals, emp_no)
        
        # users.json dan ham o'chirish (atomic save)
        users_file = config.USERS_FILE
        async with users_file_lock:
            if os.path.exists(users_file):
                try:
                    with open(users_file, "r", encoding="utf-8") as f:
                        u_map = json.load(f)
                    if str(emp_no) in u_map:
                        del u_map[str(emp_no)]
                        atomic_save_json(users_file, u_map)
                except Exception as e:
                    logger.error("users.json o'chirishda xato: %s", e)
        
        success_names = del_res.get("success", [])
        failed_names = del_res.get("failed", [])
        
        if success_names:
            msg = f"✅ Xodim (ID: {emp_no}) quyidagi turniketlardan o'chirildi:\n• " + "\n• ".join([html.escape(x) for x in success_names])
            if failed_names:
                msg += f"\n\n⚠️ Oflayn bo'lganlar: {', '.join([html.escape(x) for x in failed_names])}"
            await query.message.reply(msg)
        else:
            await query.message.reply("⚠️ Xatolik: Turniketlardan o'chira olmadim (lekin bazadan olib tashlandi).")
    else:
        await query.message.reply("❌ Bekor qilindi.", reply_markup=get_main_keyboard(True))
        
    await state.clear()


# ─── Setup ────────────────────────────────────────────────────────────────────

async def setup_commands():
    await bot.set_my_commands([
        BotCommand(command="start", description="🏠 Botni boshlash"),
        BotCommand(command="help", description="❓ Yordam"),
        BotCommand(command="subscribe", description="🔔 Xabarlarga obuna bo'lish"),
        BotCommand(command="unsubscribe", description="🔕 Obunani bekor qilish"),
        BotCommand(command="users", description="👥 Xodimlar ro'yxati (Admin)"),
        BotCommand(command="search", description="🔍 Qidirish (Admin)"),
        BotCommand(command="stats", description="📊 Statistika (Admin)"),
        BotCommand(command="status", description="📡 Turniketlar holati"),
        BotCommand(command="terminals", description="🏢 Barcha turniketlar ro'yxati"),
        BotCommand(command="net_status", description="🌐 Tarmoq umumiy holati"),
        BotCommand(command="check_loop", description="🔄 Petlya (Loop) tekshiruvi"),
        BotCommand(command="net_servers", description="🏢 Serverlar va uskunalar"),
        BotCommand(command="subscribers", description="👥 Obunachilar (Admin)"),
        BotCommand(command="getlog", description="📝 Log faylini olish (Admin)"),
        BotCommand(command="broadcast", description="📢 Xabar tarqatish (Admin)"),
        BotCommand(command="logs", description="📝 Oxirgi loglar (Admin)"),
        BotCommand(command="backup", description="📁 Bazani yuklab olish (Admin)"),
    ])


async def start_bot():
    """main.py dan chaqiriladi."""
    await setup_commands()
    real_bot = bot.get_instance() if hasattr(bot, 'get_instance') else bot
    await dp.start_polling(real_bot, allowed_updates=dp.resolve_used_update_types())
