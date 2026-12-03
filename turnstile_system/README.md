# 🏢 Turniket va Xodimlarni Boshqarish Tizimi (Hikvision ISAPI + Django)

Tashkilotlardagi **Hikvision** (`DS-K1T671M`, `DS-K1T331` va boshqa ISAPI) turniket qurilmalarini real vaqtda boshqarish, xodimlarning kelish-ketish vaqtlarini, tushlik tanaffuslarini va oylik ish soatlarini aniq hisoblash tizimi.

---

## 🌟 Asosiy Imkoniyatlar

1. **Real Turniket Qurilmalari Boshqaruvi (`/turnstiles/`):**
   - Yangi turniket qo'shish, tahrirlash, o'chirish (`Kirish`, `Chiqish` yoki `Universal`).
   - Jonli ulanish holati (`ONLINE / OFFLINE`) va apparat soatini server vaqti bilan sinxronlash.
   - **Masofaviy eshik boshqaruvi:** Eshikni bir marta ochish (`open`), erkin o'tish (`alwaysOpen`), bloklash (`alwaysClose`) va oddiy rejim (`close`).

2. **Tezkor Avto-Sinxronizatsiya va Tarmoq Uzilishidan Tiklanish:**
   - Server ishga tushishi bilan orqa fonda har **60 soniyada** faol turniketlardan yangi xodimlar va o'tish loglarini avtomatik yuklab boradi.
   - **Inkremental yuklash:** faqat so'nggi log vaqtidan keyingi yangi o'tishlarni oladi (`~0.15 sek`), dublikatlar avtomatik filtrlanadi.
   - **Tarmoq himoyasi:** internet/lokal tarmoq uzilganda xizmat to'xtab qolmaydi — har 15 soniyada tekshiradi va aloqa tiklanishi bilan uzilish vaqtidagi o'tishlarni yuklab oladi.

3. **Ish Jadvallari, Smena va Tushlik Boshqaruvi (`/schedules/`):**
   - Cheksiz ish jadvallari yaratish (`Standart 09:00-18:00`, `Ertalabki 08:00-17:00`, `Shanbalik` va h.k.).
   - Ish boshlanishi/tugashi, tushlik vaqti (`lunch_start` – `lunch_end`), kechikish va erta ketish chegaralarini (`daqiqa`) sozlash.
   - Har bir xodimga alohida smena yoki shaxsiy tushlik vaqti biriktirish.

4. **Aniq Kelish, Ketish va Ishlangan Vaqt Hisobi (`/employees/<id>/`, `/reports/`, `/attendance/<id>/edit/`):**
   - Xodim profilida: **Kelish vaqti**, **Ketish vaqti**, **Ishlangan vaqt**, kechikish holati hamda **Oxirgi 30 kunlik kunbay kelish-ketish jadvali**.
   - Tushlik paytida eshik oldida 10 daqiqadan kam tasodifiy chiqib-kirishlar tanaffus sifatida noto'g'ri ayrilmaydi.
   - **Davomat hisoboti (`/reports/`):** Sana oralig'i, bo'lim hamda **ID, Tabel № yoki Ism-Familiya** bo'yicha qidirish; o'rtacha kelish/ketish, kelgan/kelmagan kunlar, kechikishlar va jami soatlar.

5. **To'liq Ikki Tilli Interfeys (`🇺🇿 O'zbekcha` / `🇷🇺 Русский`):**
   - Yuqori paneldagi `UZ | RU` tugmasi orqali barcha sahifa, jadval va grafiklar darhol o'zgaradi.

6. **Foydalanuvchilar va Rollar (`RBAC`) (`/users/`):**
   - **Administrator** (`admin`): To'liq huquq — foydalanuvchilar, rollar, turniketlar, bo'limlar va barcha hisobotlar.
   - **Kadrlar bo'limi** (`hr_manager`): Xodimlar, ish jadvallari, vaqtlarni qo'lda to'g'irlash, hisobotlar.
   - **Xavfsizlik / Operator** (`security_guard`): Turniket monitor, qurilmalar boshqaruvi, eshikni ochish, jurnal.
   - **Kuzatuvchi** (`viewer_user`): Bosh sahifa, jurnal va xodimlarni ko'rish.

---

## 🚀 Tizimni Ishga Tushirish Usullari

### 1-usul: To'liq Avtomatik O'rnatuvchi — `INSTALL_ALL.bat` (Toza Windows kompyuter uchun)
Loyiha ildiz papkasidagi **`INSTALL_ALL.bat`** ni ikki marta bosing:
- Agar **Python 3.11** o'rnatilmagan bo'lsa, internetdan avtomatik yuklab olib jim rejimda o'rnatadi;
- `.venv` virtual muhiti va barcha paketlarni (`requirements.txt`) o'zi o'rnatadi;
- Baza migratsiyasini o'tkazib, **`TurniketTizimi.exe`** va **`TurniketTizimi_Setup.exe`** ni yig'adi;
- `C:\TurniketTizimi\` ga o'rnatib, **kompyuter yonganda avtomatik ishga tushadigan** Windows `SYSTEM` vazifasini (`TurniketTizimiServer`) yoqadi va brauzerda **`http://127.0.0.1:8008/`** ni ochadi.

### 2-usul: Tayyor Windows `.exe` va Avto-Start O'rnatuvchi (Python va internet shart emas)
Python o'rnatilmagan kompyuterlarda ham to'liq ishlaydi.

#### `.exe` faylni yig'ish:
```powershell
cd turnstile_system
pip install -r requirements.txt
python build_exe.py
```
Natijada `dist/` papkasida quyidagi fayllar yaratiladi:
- **`TurniketTizimi_Setup.exe`** — Yagona o'rnatuvchi. Ikki marta bosilganda:
  - Dasturni `C:\TurniketTizimi\` ga o'rnatadi (mavjud `db.sqlite3` bo'lsa o'chirib yubormaydi).
  - Windows Task Scheduler da **`TurniketTizimiServer`** (`NT AUTHORITY\SYSTEM`, `AtStartup`) vazifasini yaratadi — **kompyuter o'chib yonganda ham o'zi avtomatik ishga tushadi**.
  - Windows Firewall da `8008`-portni ochadi va Ish stoliga yorliq chiqaradi.
- **`TurniketTizimi.exe`** — Mustaqil `.exe` dastur:
  - `TurniketTizimi.exe` — Serverni ishga tushiradi va brauzerni ochadi (allaqachon ishlayotgan bo'lsa faqat brauzerni ochadi).
  - `TurniketTizimi.exe --background` — Yashirin fon xizmati rejimi.
  - `TurniketTizimi.exe --install` — `C:\TurniketTizimi\` ga o'rnatish va Windows avto-startini yoqish.
  - `TurniketTizimi.exe --uninstall` — Windows avto-startini o'chirish.

---

### 2-usul: Python orqali ishga tushirish (Dasturchi / Server rejimi)

1. Kutubxonalarni o'rnating:
```powershell
cd turnstile_system
pip install -r requirements.txt
```

2. Ma'lumotlar bazasini tayyorlang va boshlang'ich adminni yarating:
```powershell
python manage.py migrate
python manage.py setup_initial
```
*(Yoki `python app_launcher.py` ishga tushirilsa migratsiya va boshlang'ich admin/jadval avtomatik yaratiladi.)*

3. Serverni ishga tushiring:
```powershell
# Development server (8008-port):
python manage.py runserver 0.0.0.0:8008

# Yoki Waitress Production server:
python app_launcher.py
```

Brauzerda oching: **`http://127.0.0.1:8008/`**

---

## ⚙️ Terminal Buyruqlari (Management Commands)

```powershell
# Turniketlardan xodimlar va loglarni darhol yuklash
python manage.py sync_turnstiles --days 7

# Alohida mustaqil avto-sinxronizatsiya jarayoni
python manage.py run_autosync --interval 60
```

---

## 🔑 Standart Kirish Ma'lumotlari (Ilk o'rnatishda)

| Rol | Login | Standart Parol |
|---|---|---|
| 👑 Administrator | `admin` | `admin123` |

> Tizimga kirgach **Foydalanuvchilar & Rollar** (`/users/`) bo'limidan yangi foydalanuvchilar yaratish va parollarni o'zgartirish mumkin.

---

## 🧪 Avtomatlashtirilgan Testlar

Barcha 15 ta tizim testini ishga tushirish:
```powershell
cd turnstile_system
python manage.py test core
```
Natija: `Ran 15 tests ... OK` (RBAC rollar, CRUD, ish jadvallari, tushlik/kelish-ketish kalkulyatori, UZ/RU tillar va qidiruv testlari).
