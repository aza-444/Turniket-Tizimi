"""
config.py — .env va terminals.json fayllaridan barcha sozlamalarni o'qiydi.
Ko'p turniketli (Multi-Terminal), alohida binolardagi yoki bir joyda
juft turgan turniketlarni to'liq qo'llab-quvvatlaydi.
"""
import sys
if hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
import os
import json
import tempfile
from dotenv import load_dotenv

# ─── Asosiy papka (BASE_DIR) aniqlash ──────────────────────────────────────────
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Dasturning joriy ishchi papkasini doimo BASE_DIR ga qotiramiz
try:
    os.chdir(BASE_DIR)
except Exception:
    pass

# Tizim fayllari uchun to'liq (absolute) yo'llar
ENV_FILE = os.path.join(BASE_DIR, ".env")
TERMINALS_FILE = os.path.join(BASE_DIR, "terminals.json")
USERS_FILE = os.path.join(BASE_DIR, "users.json")
PENDING_FILE = os.path.join(BASE_DIR, "pending.json")
SUBSCRIBERS_FILE = os.path.join(BASE_DIR, "subscribers.json")
KNOWN_DEVICES_FILE = os.path.join(BASE_DIR, "known_devices.json")
TERMINAL_LOG_FILE = os.path.join(BASE_DIR, "terminal.log")
NETWORK_LOG_FILE = os.path.join(BASE_DIR, "network_monitor.log")

def _parse_chat_ids(val: str | None) -> list[int]:
    """ .env dagi CHAT_ID ni (vergullar bilan) int ro'yxatiga o'zgartiradi """
    if not val:
        return []
    val = val.split("#")[0].strip()
    result = []
    for part in val.split(","):
        part = part.strip()
        if part:
            try:
                result.append(int(part))
            except ValueError:
                pass
    return result

# ─── Global Sozlamalar ────────────────────────────────────────────────────────
BOT_TOKEN: str = ""
CHAT_IDS: list[int] = []
HTTP_SERVER_PORT: int = 6060
RECONNECT_DELAY: int = 5
REQUEST_TIMEOUT: int = 60

# Eski .env fayllari bilan orqaga moslik (backward compatibility) uchun
ENTRY_IP: str = "192.168.1.10"
ENTRY_USER: str = "admin"
ENTRY_PASS: str = ""
EXIT_IP: str = "192.168.1.11"
EXIT_USER: str = "admin"
EXIT_PASS: str = ""


def get_terminals() -> list[dict]:
    """
    Barcha sozlangan turniketlar/terminallar ro'yxatini qaytaradi.
    Agar terminals.json mavjud bo'lsa, undan o'qiydi.
    Aks holda, .env dagi ENTRY_IP va EXIT_IP dan avtomatik terminals.json yaratadi.
    """
    if os.path.exists(TERMINALS_FILE):
        try:
            with open(TERMINALS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list) and len(data) > 0:
                    return data
        except Exception:
            pass

    # .env dagi qiymatlardan avtomatik dastlabki turniketlarni shakllantirish
    defaults = []
    if ENTRY_IP:
        defaults.append({
            "id": "terminal_1",
            "name": "Kirish turniketi (DS-K1T671M)",
            "ip": ENTRY_IP,
            "user": ENTRY_USER or "admin",
            "pass": ENTRY_PASS or "",
            "direction": "IN",              # IN (Kirish), OUT (Chiqish), BOTH (Ikki tomonlama)
            "location": "Bosh darvoza",      # Bino / Post nomi
            "lane": "1-Yo'lak",              # Bir joyda bir nechta turniket bo'lsa yo'lak nomi
            "model": "DS-K1T671M"
        })
    if EXIT_IP and EXIT_IP != ENTRY_IP:
        defaults.append({
            "id": "terminal_2",
            "name": "Chiqish turniketi (DS-K1T331)",
            "ip": EXIT_IP,
            "user": EXIT_USER or "admin",
            "pass": EXIT_PASS or "",
            "direction": "OUT",
            "location": "Bosh darvoza",
            "lane": "2-Yo'lak",
            "model": "DS-K1T331"
        })

    if defaults:
        try:
            save_terminals(defaults)
        except Exception:
            pass

    return defaults


def save_terminals(terminals_list: list[dict]):
    """Terminallar ro'yxatini terminals.json ga atomik xavfsiz saqlash."""
    dir_name = os.path.dirname(os.path.abspath(TERMINALS_FILE))
    fd, tmp_path = tempfile.mkstemp(dir=dir_name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(terminals_list, f, indent=4, ensure_ascii=False)
        os.replace(tmp_path, TERMINALS_FILE)
    except Exception as e:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise e


def reload_config():
    global BOT_TOKEN, CHAT_IDS, ENTRY_IP, ENTRY_USER, ENTRY_PASS
    global EXIT_IP, EXIT_USER, EXIT_PASS, HTTP_SERVER_PORT, RECONNECT_DELAY, REQUEST_TIMEOUT
    
    if os.path.exists(ENV_FILE):
        load_dotenv(ENV_FILE, override=True)
        
    BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
    CHAT_IDS = _parse_chat_ids(os.getenv("CHAT_ID") or os.getenv("CHAT_IDS"))
    
    ENTRY_IP = os.getenv("ENTRY_IP", "192.168.1.10").strip()
    ENTRY_USER = os.getenv("ENTRY_USER", "admin").strip()
    ENTRY_PASS = os.getenv("ENTRY_PASS", "").strip()
    
    EXIT_IP = os.getenv("EXIT_IP", "192.168.1.11").strip()
    EXIT_USER = os.getenv("EXIT_USER", "admin").strip()
    EXIT_PASS = os.getenv("EXIT_PASS", "").strip()
    
    try:
        HTTP_SERVER_PORT = int(os.getenv("HTTP_SERVER_PORT", "6060").strip())
    except ValueError:
        HTTP_SERVER_PORT = 6060
        
    RECONNECT_DELAY = 5
    REQUEST_TIMEOUT = 60

# Boshlang'ich yuklash
reload_config()


def validate() -> list[str]:
    """Dastur ishga tushishidan oldin muhim sozlamalarni tekshiradi."""
    errors = []
    if not BOT_TOKEN:
        errors.append("BOT_TOKEN ko'rsatilmagan!")
    if not CHAT_IDS:
        errors.append("CHAT_ID ko'rsatilmagan! Yoki xato formatda.")
        
    terms = get_terminals()
    if not terms:
        errors.append("Hech qanday terminal/turniket sozlanmagan!")
    else:
        for idx, t in enumerate(terms, 1):
            if not t.get("ip"):
                errors.append(f"{idx}-terminalning IP manzili kiritilmagan!")
            if not t.get("pass"):
                errors.append(f"'{t.get('name', f'{idx}-terminal')}' paroli kiritilmagan!")
    return errors


def setup_windows_autostart(enable: bool = True) -> bool:
    """Windows Startup papkasiga botni avtomatik ishga tushishini qo'shish yoki olib tashlash."""
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return False
        
    startup_dir = os.path.join(appdata, r"Microsoft\Windows\Start Menu\Programs\Startup")
    if not os.path.exists(startup_dir):
        return False
        
    vbs_path = os.path.join(startup_dir, "HikvisionTerminalBot.vbs")
    
    if not enable:
        if os.path.exists(vbs_path):
            try:
                os.remove(vbs_path)
                print("ℹ️ Windows Startup'dan olib tashlandi.")
            except Exception:
                pass
        return True
        
    if getattr(sys, 'frozen', False):
        target_path = sys.executable
    else:
        target_path = os.path.join(BASE_DIR, "start_windows.bat")
        
    vbs_content = f'''Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "{BASE_DIR}"
WshShell.Run Chr(34) & "{target_path}" & Chr(34), 0, False
'''
    try:
        with open(vbs_path, "w", encoding="utf-8") as f:
            f.write(vbs_content)
        print("✅ Windows Startup muvaffaqiyatli sozlandi! (Kompyuter yoqilganda avtomatik ishga tushadi)")
        return True
    except Exception as e:
        print(f"⚠️ Startup sozlashda ogohlantirish: {e}")
        return False


def _safe_input(prompt: str) -> str:
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        print("\n\nSozlash bekor qilindi.")
        sys.exit(0)


def run_setup_wizard():
    """
    Python'dan xabari bo'lmagan mijozlar uchun universal interaktiv sozlash ustasi.
    Istalgancha turniketlarni (1 ta, 2 ta, 10 ta...) sozlash imkonini beradi.
    """
    print("\n" + "=" * 70)
    print("      HIKVISION TERMINAL BOT — UNIVERSAL SOZLASH USTASI")
    print("=" * 70)
    print("Ko'p turniketli tizimlarni qo'llab-quvvatlaydi.")
    print("Qavs ichidagi [qiymat] — odatiy qiymat. Shunchaki Enter bossangiz o'sha olinadi.\n")
    
    # 1. BOT_TOKEN
    token = BOT_TOKEN
    while True:
        prompt = "1. Telegram Bot Token (@BotFather'dan olingan)"
        if token:
            prompt += f" [Hozirgi: {token[:8]}...{token[-4:]}]"
        prompt += ":\n   > "
        val = _safe_input(prompt).strip()
        if not val and token:
            break
        if ":" in val and len(val) > 20:
            token = val
            break
        print("   ❌ Xato: Token formati '123456789:ABCdef...' ko'rinishida bo'ladi!")

    # 2. CHAT_IDS
    chat_ids_str = ",".join(str(x) for x in CHAT_IDS) if CHAT_IDS else ""
    while True:
        prompt = "2. Admin Telegram Chat ID (bir nechta bo'lsa vergul bilan)"
        if chat_ids_str:
            prompt += f" [Hozirgi: {chat_ids_str}]"
        prompt += ":\n   > "
        val = _safe_input(prompt).strip()
        if not val and chat_ids_str:
            break
        parsed = _parse_chat_ids(val)
        if parsed:
            chat_ids_str = ",".join(str(x) for x in parsed)
            break
        print("   ❌ Xato: Kamida bitta raqamli Chat ID kiriting! (Masalan: 123456789)")

    # 3. HTTP Server Porti
    val = _safe_input(f"3. HTTP Push xabarlarni qabul qilish porti [{HTTP_SERVER_PORT}]:\n   > ").strip()
    port = val if val.isdigit() else str(HTTP_SERVER_PORT)

    # 4. Turniketlar soni va ro'yxati
    current_terms = get_terminals()
    def_count = str(len(current_terms)) if current_terms else "2"
    val = _safe_input(f"\n4. Nechta turniket / terminal ulamoqchisiz? [{def_count}]:\n   > ").strip()
    try:
        t_count = int(val) if val.isdigit() and int(val) > 0 else int(def_count)
    except Exception:
        t_count = 2

    new_terminals = []
    print(f"\n--- {t_count} ta turniket ma'lumotlarini kiritish ---")
    
    for i in range(1, t_count + 1):
        old_t = current_terms[i - 1] if i <= len(current_terms) else {}
        print(f"\n🔹 {i}-TURNIKET SOZLAMALARI:")
        
        # Nomi
        def_name = old_t.get("name") or ("Kirish turniketi" if i == 1 else ("Chiqish turniketi" if i == 2 else f"{i}-Turniket"))
        val_name = _safe_input(f"   Turniket nomi [{def_name}]:\n   > ").strip() or def_name
        
        # IP
        def_ip = old_t.get("ip") or (f"192.168.1.{9 + i}")
        val_ip = _safe_input(f"   IP manzili [{def_ip}]:\n   > ").strip() or def_ip
        
        # Login
        def_user = old_t.get("user") or "admin"
        val_user = _safe_input(f"   Terminal logini [{def_user}]:\n   > ").strip() or def_user
        
        # Parol
        def_pass = old_t.get("pass") or ""
        while True:
            pass_prompt = f"   Terminal paroli"
            if def_pass:
                pass_prompt += " [Hozirgisini qoldirish uchun Enter]"
            pass_prompt += ":\n   > "
            val_pass = _safe_input(pass_prompt).strip()
            if not val_pass and def_pass:
                val_pass = def_pass
                break
            elif val_pass:
                break
            print("   ❌ Parol bo'sh bo'lishi mumkin emas!")
            
        # Yo'nalishi
        def_dir = old_t.get("direction") or ("IN" if i == 1 else ("OUT" if i == 2 else "BOTH"))
        print(f"   Turniket yo'nalishi:")
        print(f"     1 - Faqat KIRISH (IN)")
        print(f"     2 - Faqat CHIQISH (OUT)")
        print(f"     3 - IKKI TOMONLAMA (BOTH)")
        val_dir_input = _safe_input(f"   Tanlang (1/2/3) [{1 if def_dir=='IN' else (2 if def_dir=='OUT' else 3)}]:\n   > ").strip()
        if val_dir_input == "1": val_dir = "IN"
        elif val_dir_input == "2": val_dir = "OUT"
        elif val_dir_input == "3": val_dir = "BOTH"
        else: val_dir = def_dir

        # Joylashuvi (Bino / Post)
        def_loc = old_t.get("location") or "Bosh bino"
        val_loc = _safe_input(f"   Joylashgan joyi/posti [{def_loc}]:\n   > ").strip() or def_loc

        # Yo'lak (agar bir joyda 2 ta tursa)
        def_lane = old_t.get("lane") or f"{i}-Yo'lak"
        val_lane = _safe_input(f"   Turniket yo'lagi [{def_lane}]:\n   > ").strip() or def_lane

        new_terminals.append({
            "id": f"terminal_{i}",
            "name": val_name,
            "ip": val_ip,
            "user": val_user,
            "pass": val_pass,
            "direction": val_dir,
            "location": val_loc,
            "lane": val_lane,
        })

    # terminals.json ga saqlash
    save_terminals(new_terminals)

    # .env ga saqlash (birinchi ikkitasini ENTRY/EXIT IP ga ham moslashtirib qo'yamiz)
    first_ip = new_terminals[0]["ip"] if len(new_terminals) > 0 else "192.168.1.10"
    first_user = new_terminals[0]["user"] if len(new_terminals) > 0 else "admin"
    first_pass = new_terminals[0]["pass"] if len(new_terminals) > 0 else ""

    second_ip = new_terminals[1]["ip"] if len(new_terminals) > 1 else first_ip
    second_user = new_terminals[1]["user"] if len(new_terminals) > 1 else first_user
    second_pass = new_terminals[1]["pass"] if len(new_terminals) > 1 else first_pass

    env_content = f"""# ============================================================
# Hikvision Terminal Bot Sozlamalari
# Universal Sozlash Ustasi tomonidan yaratildi
# ============================================================

BOT_TOKEN={token}
CHAT_ID={chat_ids_str}
HTTP_SERVER_PORT={port}

# Asosiy terminallar (terminals.json dagi 1 va 2-turniket)
ENTRY_IP={first_ip}
ENTRY_USER={first_user}
ENTRY_PASS={first_pass}

EXIT_IP={second_ip}
EXIT_USER={second_user}
EXIT_PASS={second_pass}
"""
    try:
        with open(ENV_FILE, "w", encoding="utf-8") as f:
            f.write(env_content)
        print("\n✅ Sozlamalar muvaffaqiyatli saqlandi! (.env va terminals.json)")
    except Exception as e:
        print(f"\n❌ .env saqlashda xato: {e}")

    # Windows Autostart so'rash
    try:
        ans = _safe_input("\n5. Kompyuter yoqilganda bot avtomatik orqa fonda ishga tushsinmi? (ha/yo'q) [ha]:\n   > ").strip().lower()
        if ans in ("", "h", "ha", "y", "yes", "1"):
            setup_windows_autostart(True)
    except Exception as e:
        print(f"⚠️ Startup sozlashda ogohlantirish: {e}")

    print("=" * 70 + "\n")
    reload_config()


def ensure_configured():
    """
    Agar sozlamalar yetishmasa, foydalanuvchini xatolik bilan qoldirmay,
    konsolda interaktiv Sozlash Ustasini ishga tushiradi.
    """
    errors = validate()
    if errors or not os.path.exists(ENV_FILE):
        run_setup_wizard()
