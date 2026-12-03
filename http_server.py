"""
http_server.py — Hikvision terminallaridan HTTP Monitoring (push) orqali
voqealarni qabul qiladigan aiohttp webhook serveri.

Ko'p turniketli (Multi-Terminal), bir joyda juft turgan yoki alohida binolardagi
turniketlarni to'liq qo'llab-quvvatlaydi.
Barcha kirish turlarini (Yuz, Barmoq izi, Karta, QR-kod, PIN, Pult) taniy oladi.
"""

import logging
import asyncio
import json
from datetime import datetime, timezone, timedelta
from typing import Callable, Awaitable, Optional

from aiohttp import web
import xmltodict
import config

logger = logging.getLogger(__name__)

# Callback turi: async funksiya, event dict qabul qiladi
EventCallback = Callable[[dict], Awaitable[None]]

# ─── Hikvision ISAPI SubEventType — Kirish Turlari va Natijalari Lug'ati ───────
SUB_EVENT_MAP = {
    # 1. Karta / RFID brelok
    1: ("💳 Karta / RFID brelok", "✅ Muvaffaqiyatli", "success"),
    2: ("💳 Karta + 🔢 PIN", "✅ Muvaffaqiyatli", "success"),
    3: ("💳 Karta + 👆 Barmoq izi", "✅ Muvaffaqiyatli", "success"),
    4: ("💳 Karta + 👆 Barmoq + 🔢 PIN", "✅ Muvaffaqiyatli", "success"),
    5: ("💳 Karta + 👁️ Yuz tanish", "✅ Muvaffaqiyatli", "success"),
    113: ("💳 Karta / RFID", "✅ Muvaffaqiyatli", "success"),

    # 2. Barmoq izi (Fingerprint)
    38: ("👆 Barmoq izi", "✅ Muvaffaqiyatli", "success"),
    39: ("👆 Barmoq izi", "❌ Barmoq izi tanilmadi", "fail"),
    40: ("👆 Barmoq izi", "🚫 Barmoq iziga ruxsat yo'q", "deny"),
    7: ("👆 Barmoq + 🔢 PIN-kod", "✅ Muvaffaqiyatli", "success"),
    8: ("👆 Barmoq + 👁️ Yuz tanish", "✅ Muvaffaqiyatli", "success"),
    114: ("👆 Barmoq izi", "✅ Muvaffaqiyatli", "success"),

    # 3. Yuz tanish (Face Recognition)
    75: ("👁️ Yuz tanish (Biometriya)", "✅ Muvaffaqiyatli", "success"),
    76: ("👁️ Yuz tanish", "❌ Yuz tanilmadi / Mos kelmadi", "fail"),
    77: ("👁️ Yuz tanish", "🚫 Ushbu yuzga ruxsat yo'q", "deny"),
    78: ("👁️ Yuz + 💳 Karta", "✅ Muvaffaqiyatli", "success"),
    79: ("👁️ Yuz + 🔢 PIN", "✅ Muvaffaqiyatli", "success"),
    6: ("👁️ Yuz + 🔢 PIN", "✅ Muvaffaqiyatli", "success"),
    115: ("👁️ Yuz tanish", "✅ Muvaffaqiyatli", "success"),

    # 4. QR kod va Mobil / Bluetooth
    120: ("📱 QR-kod orqali", "✅ Muvaffaqiyatli", "success"),
    121: ("📱 QR-kod orqali", "❌ QR-kod eskirgan yoki xato", "fail"),
    122: ("📲 Mobil ilova / Bluetooth", "✅ Muvaffaqiyatli", "success"),

    # 5. Pult / Tugma / Masofadan ochish (Button / Remote)
    33: ("🔘 Pult / Chiqish tugmasi", "✅ Eshik ochildi", "button"),
    34: ("🚪 Eshik holati", "Eshik yopildi", "info"),
    35: ("💻 Dasturiy buyruq", "✅ Masofadan ochildi", "remote"),

    # 6. Ogohlantirishlar, Xatolar va Rad etishlar (Alarms & Denials)
    9: ("🚨 Xavfsizlik signali", "🛑 QORA RO'YXATDAGI SHAXS (Bloklangan!)", "alarm"),
    10: ("💳 Karta", "🚫 Bazada yo'q karta (Noma'lum)", "deny"),
    11: ("💳 Karta", "⏳ Karta muddati tugagan", "deny"),
    12: ("💳 Karta", "⏰ Vaqt bo'yicha ruxsat yo'q (Jadvaldan tashqari)", "deny"),
    13: ("💳 Karta", "🚪 Bu eshikka ruxsat yo'q", "deny"),
    14: ("🔢 PIN-kod", "❌ PIN-kod noto'g'ri terildi", "fail"),
    15: ("💳 Karta", "⚠️ Karta hali faollashtirilmagan", "deny"),
    16: ("🔄 Xavfsizlik qoidasi", "⚠️ Anti-passback xatosi (Qayta o'tish)", "deny"),
    22: ("🆘 TAHID OSTIDA OCHISH", "🚨 Duress kod terildi! (Xavf signali)", "alarm"),
    23: ("⚠️ Qoida buzilishi", "⚠️ Orqadan yopishib o'tish (Tailgating)", "deny"),
    140: ("😷 Niqob tekshiruvi", "❌ Niqobsiz kirish taqiqlangan!", "deny"),
    141: ("🌡️ Termal nazorat", "🚨 Yuqori tana harorati aniqlandi!", "alarm"),
}


def _identify_terminal(request: web.Request, terminals: list[dict]) -> tuple[str, dict | None]:
    """So'rov yuborgan IP manzilini barcha sozlangan terminallar bilan solishtirib, ma'lumotlarini qaytaradi."""
    source_ip = request.remote or ""
    clean_source = source_ip.split(":")[0].strip()

    for t in terminals:
        t_ip = t.get("ip", "").split(":")[0].strip()
        if clean_source == t_ip:
            return source_ip, t

    if clean_source in ("127.0.0.1", "::1"):
        return source_ip, {
            "id": "local_test",
            "name": "Lokal Test (127.0.0.1)",
            "direction": "BOTH",
            "location": "Lokal Server",
            "lane": "Test Yo'lak"
        }
    return source_ip, None


def _parse_event_dict(data: dict, terminal_info: dict) -> dict | None:
    """JSON yoki XML dan kelgan voqea ma'lumotlarini to'liq parse qiladi."""
    
    if "EventNotificationAlert" in data:
        data = data["EventNotificationAlert"]
    
    ac_event = data.get("AccessControllerEvent", {}) or {}
    
    event_type = data.get("eventType", "").strip()
    if not event_type and ac_event:
        event_type = "AccessControllerEvent"
        
    sub_code = 0
    if ac_event:
        try:
            sub_code = int(ac_event.get("subEventType", 0))
        except Exception:
            sub_code = 0
            
    if sub_code > 0:
        event_type = f"AccessControllerEvent_{sub_code}"

    # Ignored events (shovqinli / foydasiz signallar)
    ignored_sub_codes = (112, 121, 122, 21, 34)
    if sub_code in ignored_sub_codes or event_type in ("heartbeat", "status"):
        return None

    # Shaxs ma'lumotlari
    name = ac_event.get("name", "")
    employee_no = ac_event.get("employeeNoString", "") or ac_event.get("employeeNo", "")
    card_no = ac_event.get("cardNo", "") or ac_event.get("cardNoString", "")
    
    if not employee_no and "employeeNoString" in data:
        employee_no = data["employeeNoString"]
    if not name and "name" in data:
        name = data["name"]

    # Kirish turi va natijasini xaritalash
    if sub_code in SUB_EVENT_MAP:
        method, result_text, result_status = SUB_EVENT_MAP[sub_code]
    elif "passed" in event_type.lower() or "recognized" in event_type.lower():
        method, result_text, result_status = "Biometrik / Tizim", "✅ Muvaffaqiyatli", "success"
    elif "failed" in event_type.lower():
        method, result_text, result_status = "Biometrik / Tizim", "❌ Tanilmadi", "fail"
    else:
        method, result_text, result_status = "Turniket orqali", f"ℹ️ {event_type}", "info"

    # Yo'nalishni aniqlash
    t_direction = terminal_info.get("direction", "AUTO").upper()
    attendance_status = (ac_event.get("attendanceStatus") or "").lower()
    
    if t_direction == "IN":
        direction = "IN"
    elif t_direction == "OUT":
        direction = "OUT"
    elif "in" in attendance_status or "checkin" in attendance_status:
        direction = "IN"
    elif "out" in attendance_status or "checkout" in attendance_status:
        direction = "OUT"
    elif "kirish" in terminal_info.get("name", "").lower():
        direction = "IN"
    elif "chiqish" in terminal_info.get("name", "").lower():
        direction = "OUT"
    else:
        direction = "BOTH"

    # Sensorlar: Niqob va Harorat
    mask_val = ac_event.get("mask")
    mask_str = "yes" if mask_val == 1 else ("no" if mask_val == 2 else None)
    
    temp_val = ac_event.get("currTemperature")
    try:
        temp_val = round(float(temp_val), 1) if temp_val is not None and float(temp_val) > 20 else None
    except Exception:
        temp_val = None

    # Vaqt
    event_time_raw = data.get("dateTime", "")
    try:
        dt_str = event_time_raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(dt_str)
        local_event_time = dt.astimezone(timezone(timedelta(hours=5)))
        
        # 3 daqiqadan eski voqealarni o'tkazib yuborish
        now_local = datetime.now(timezone(timedelta(hours=5)))
        diff = (now_local - local_event_time).total_seconds()
        if diff > 180:
            logger.debug("[HTTP] Eski voqea o'tkazib yuborildi: %s (%.0f s oldin)", event_time_raw, diff)
            return None
        event_time = local_event_time.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        event_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    return {
        "terminal_info": terminal_info,
        "terminal_name": terminal_info.get("name", "Turniket"),
        "direction": direction,
        "location": terminal_info.get("location", ""),
        "lane": terminal_info.get("lane", ""),
        "event_type": event_type,
        "sub_event_type": sub_code,
        "verification_method": method,
        "result_text": result_text,
        "result_status": result_status,
        "name": str(name),
        "employee_no": str(employee_no),
        "card_no": str(card_no) if card_no else None,
        "mask": mask_str,
        "temperature": temp_val,
        "event_time": event_time,
        "raw": data,
    }


def make_app(
    callback: EventCallback,
    terminals: list[dict] | None = None,
) -> web.Application:
    """aiohttp Application yaratadi."""

    app = web.Application(client_max_size=10 * 1024 * 1024)

    async def handle_event(request: web.Request) -> web.Response:
        current_terminals = config.get_terminals() if terminals is None else terminals
        source_ip, terminal_info = _identify_terminal(request, current_terminals)
        
        if not terminal_info:
            logger.warning("[SECURITY] Noma'lum/ruxsatsiz IP dan kelgan so'rov rad etildi: %s", source_ip)
            return web.Response(status=403, text="Forbidden")
        
        terminal_name = terminal_info.get("name", source_ip)
        json_payload = None
        picture_data = None
        
        # 1. Multipart/form-data o'qish
        if request.content_type.startswith('multipart/'):
            try:
                reader = await request.multipart()
                while True:
                    part = await reader.next()
                    if part is None: break
                    
                    p_name = (part.name or "").lower()
                    p_content_type = part.headers.get('Content-Type', '').lower()
                    
                    is_payload = (
                        p_name in ("accesscontrollerevent", "event_log", "event_notification_alert", "event_notification") or 
                        "json" in p_content_type or 
                        "xml" in p_content_type
                    )
                    
                    if is_payload:
                        data = await part.read()
                        content_str = data.decode("utf-8", errors="ignore").strip()
                        try:
                            if content_str.startswith('{'):
                                json_payload = json.loads(content_str)
                            elif content_str.startswith('<'):
                                json_payload = xmltodict.parse(content_str)
                        except Exception:
                            pass
                    
                    # Rasm qismini qidirish
                    image_names = (
                        "picture", "facedata", "faceimage", "facepic", "capturepic", 
                        "snappic", "pic", "imagedata", "snap", "photo", "image", 
                        "thumbnail", "face"
                    )
                    is_image = p_name in image_names or "image" in p_content_type
                    
                    if is_image:
                        picture_data = await part.read()
                        logger.debug("[HTTP] Rasm qismi o'qildi: name='%s', size=%d bytes", p_name, len(picture_data))
                    
                    if not is_payload and not is_image:
                        await part.read()
            except Exception as e:
                logger.error("[HTTP] Multipart parse xatosi: %s", e)
        
        # 2. Agar multipart bo'lmasa, body'ni to'liq o'qiymiz
        if not json_payload:
            try:
                body = await request.read()
                content = body.decode("utf-8", errors="ignore").strip()
                if not content:
                    return web.Response(status=200, text="Empty Body")

                if content.startswith('{'):
                    json_payload = json.loads(content)
                elif content.startswith('<'):
                    json_payload = xmltodict.parse(content)
            except Exception as e:
                logger.error("[HTTP] Body parse xatosi: %s", e)

        if json_payload:
            event = _parse_event_dict(json_payload, terminal_info)
            if event:
                if picture_data:
                    event["picture"] = picture_data

                logger.info(
                    "[HTTP] Voqea: %s | %s | xodim=%s | ism=%s (Usul: %s, Rasm: %s)",
                    terminal_name, event.get("direction", ""), event["employee_no"], event["name"],
                    event.get("verification_method", ""), "Bor" if picture_data else "Yo'q"
                )
                asyncio.create_task(callback(event))

        return web.Response(status=200, text="OK")

    app.router.add_route("*", "/event", handle_event)
    app.router.add_route("*", "/", handle_event) 

    return app


async def start_http_server(
    callback: EventCallback,
    terminals: list[dict] | None = None,
    port: int = 6060,
    **kwargs,
):
    """HTTP push serverini ishga tushiradi."""
    current_terminals = config.get_terminals() if terminals is None else terminals
    app = make_app(callback, current_terminals)
    
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info("[HTTP] Push server 0.0.0.0:%d portida ishga tushdi ✓", port)
    logger.info("[HTTP] %d ta turniket uchun xabarlar kuzatilmoqda.", len(current_terminals))
