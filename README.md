# 🏢 Hikvision Turniket Boshqarish Tizimi & Telegram Bot Platformasi

**Hikvision DS-K1T671M / DS-K1T331** (va boshqa ISAPI turniketlar) bilan to'g'ridan-to'g'ri ishlovchi **Web Boshqaruv Tizimi (Django)** hamda **Telegram Bot** yechimi.

---

## 📦 Loyiha Tarkibi

| Papka / Fayl | Vazifasi |
|---|---|
| `turnstile_system/` | **Asosiy Web Boshqaruv Tizimi** (Django + Waitress + Hikvision ISAPI): xodimlar, ish vaqti/smenalar, kelish-ketish, hisobotlar, rollar (RBAC), masofaviy eshik boshqaruvi va mustaqil `.exe` yig'ish |
| `main.py`, `bot.py`, `hikvision.py`, `http_server.py` | **Telegram Bot & HTTP Push** xizmati (turniketlardan yuz/karta hodisalarini Telegram guruh/adminlarga yuborish) |
| `setup_background.ps1`, `start_windows.bat`, `start_linux.sh` | Fon xizmatlari va avtomatik qayta ishga tushirish skriptlari |

---

## 🌐 1. Turniket Web Boshqaruv Tizimi (`turnstile_system/`)

### Asosiy Imkoniyatlar
- **Turniket Qurilmalarini Boshqarish:** Bir nechta turniket qo'shish/tahrirlash/o'chirish (`192.168.1.10`, `192.168.1.11` va h.k.), aloqani real vaqtda tekshirish (`ONLINE/OFFLINE`), vaqtni sinxronlash, **eshikni masofadan ochish / erkin o'tish / bloklash / normal holatga qaytarish**.
- **Tezkor Avto-Sinxronizatsiya va Tarmoq Himoyasi:**
  - Orqa fonda har 60 soniyada yangi xodimlar va o'tish loglarini avtomatik yuklab boradi (inkremental sinxronizatsiya `< 0.5 sek`).
  - Tarmoq yoki elektr uzilib qolsa, aloqa tiklanishi bilan avtomatik qayta ulanib uzilish vaqtidagi loglarni tiklaydi.
- **Ish Jadvallari va Tushlik Hisobi:** Smenalar yaratish (ish boshlanishi/tugashi, tushlik vaqti, kechikish va erta ketish chegaralari), har bir xodimga alohida jadval biriktirish.
- **Aniq Kelish, Ketish va Ishlangan Vaqt:** Tushlikdagi qisqa tasodifiy eshik skanerlarini xato chegirmaslik, birinchi kelish (`Kelish vaqti`), oxirgi ketish (`Ketish vaqti`), sof ishlangan soatlar va oxirgi 30 kunlik kunbay tarix.
- **Hisobotlar va Qidiruv:** Sana oralig'i, bo'lim hamda **ID, Tabel № yoki Ism-Familiya** bo'yicha tezkor qidirish va chop etish.
- **Ikki Tilli Interfeys (`UZ` / `RU`):** Barcha menyu, hisobotlar va jadvallar bir bosishda O'zbekcha va Ruschaga o'tadi.
- **Rollar (RBAC):** `Administrator`, `Kadrlar bo'limi (HR)`, `Xavfsizlik / Operator`, `Kuzatuvchi`.

### Tezkor Ishga Tushirish

#### A) Tayyor `.exe` O'rnatuvchi orqali (Windows, Python shart emas)
1. `turnstile_system/build_exe.py` orqali yig'ilgan `TurniketTizimi_Setup.exe` ni ishga tushiring (yoki `TurniketTizimi.exe --install`).
2. Dastur `C:\TurniketTizimi\` ga o'rnatiladi, **kompyuter yonganda avtomatik ishga tushadigan** Windows `SYSTEM` vazifasi (`TurniketTizimiServer`) yaratiladi, `8008`-port ochiladi va brauzerda **`http://127.0.0.1:8008/`** ochiladi.

#### B) Python orqali ishga tushirish (Development / Server)
```powershell
cd turnstile_system
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 0.0.0.0:8008
```
Yoki tayyor production server (`Waitress`):
```powershell
cd turnstile_system
python app_launcher.py
```

Batafsil qo'llanma: [`turnstile_system/README.md`](turnstile_system/README.md).

---

## 🤖 2. Telegram Bot (`main.py` / `bot.py`)

**DS-K1T671M** va **DS-K1T331** terminallaridan yuz tanish voqealarini (`HTTP Listening` -> port `6060`) qabul qilib Telegramga yuboradi.

### `.env` Sozlamalari
```powershell
copy .env.example .env
notepad .env
```
```env
BOT_TOKEN=1234567890:AAHxxxxxxxx
CHAT_IDS=123456789,987654321
ENTRY_IP=192.168.1.10
ENTRY_USER=admin
ENTRY_PASS=sizning_parolingiz
EXIT_IP=192.168.1.11
EXIT_USER=admin
EXIT_PASS=sizning_parolingiz
HTTP_SERVER_PORT=6060
```

### Ishga tushirish
```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
python main.py
```
- **Windows avto-restart bilan:** `start_windows.bat`
- **Windows startup xizmati:** `setup_background.ps1` (Administrator sifatida)
- **Linux systemd:** `hikvision-bot.service` / `start_linux.sh`

---

## 🔒 Xavfsizlik Eslatmalari
- `.env`, `db.sqlite3`, `*.log`, `terminals.json`, `users.json` fayllarini **hech qachon** ommaviy GitHub repozitoriysiga yuklamang (`.gitignore` orqali himoyalangan).
- Tizimga kirganingizdan so'ng standart `admin` parolini (`admin123`) o'zgartiring.
