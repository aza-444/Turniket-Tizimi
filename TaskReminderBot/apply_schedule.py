import sqlite3
import pandas as pd

USER_ID = 5441726257
DB_PATH = "C:/Users/AZA/Desktop/Terminal/TaskReminderBot/bot.db"
CSV_PATH = "C:/Users/AZA/Desktop/Terminal/TaskReminderBot/schedule.csv"

# Comprehensive 4-stage study plan from Nov 17 to Nov 30
NEW_SCHEDULE = [
    # --- 1-bosqich: SIEM, Loglar va Threat Hunting (17 – 20-noyabr) ---
    # 17-noyabr (15 soat)
    {
        "date": "2026-11-17", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "Kunni tetik boshlash, sprintga tayyorgarlik",
        "comment": "1-bosqich: SIEM, Loglar va Threat Hunting start!"
    },
    {
        "date": "2026-11-17", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Security Monitoring & SIEM Fundamentals (Easy, 9h) — to‘liq tugatish",
        "desc": "SIEM arxitekturasi, log turlari, hodisalarni korrelyatsiya qilish, SIEM dashboardlari va monitoring asoslarini to'liq o'rganish.",
        "comment": "17-noyabr: 1-qism (9 soat)"
    },
    {
        "date": "2026-11-17", "time": "16:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam olish",
        "desc": "Ovqatlanish va aqliy hordiq",
        "comment": "Ekrandan uzoqlashish"
    },
    {
        "date": "2026-11-17", "time": "16:30", "priority": "high", "status": "pending",
        "title": "Windows Event Logs & Finding Evil (Medium, 11h) — dastlabki 6 soat",
        "desc": "Event IDlar (4624, 4625, 4688, 4720), Security/System loglar va Sysmon asoslari (Event ID 1, 3, 7, 11).",
        "comment": "17-noyabr: 2-qism (6 soat)"
    },
    {
        "date": "2026-11-17", "time": "22:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (15 soat yakuni)",
        "desc": "Bugun o'rganilgan mavzular xulosasi va ertangi reja",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-17", "time": "23:00", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Uyqu va to'liq qayta tiklanish",
        "comment": "Uyqu 7 soatdan kam bo'lmasin"
    },

    # 18-noyabr (15 soat)
    {
        "date": "2026-11-18", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "Yaxshi nonushta va sprint 2-kuni",
        "comment": "18-noyabr start"
    },
    {
        "date": "2026-11-18", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Windows Event Logs & Finding Evil — qolgan 5 soatini tugatish",
        "desc": "Sysmon bilan hujumlarni aniqlash, Event Viewer va PowerShell yordamida chuqur log tahlili, modulni to'liq yakunlash.",
        "comment": "18-noyabr: 1-qism (5 soat)"
    },
    {
        "date": "2026-11-18", "time": "12:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Tushlik va quvvat yig'ish",
        "comment": "30 daqiqa tanaffus"
    },
    {
        "date": "2026-11-18", "time": "12:30", "priority": "high", "status": "pending",
        "title": "Intro to Threat Hunting & Hunting With Elastic (Medium, 18h) — dastlabki 10 soat",
        "desc": "Threat Hunting metodologiyasi, KQL (Kibana Query Language), Kibana vizualizatsiya va Elastic orqali tahdidlarni ovlash.",
        "comment": "18-noyabr: 2-qism (10 soat)"
    },
    {
        "date": "2026-11-18", "time": "22:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (15 soat yakuni)",
        "desc": "Elastic & Sysmon xulosalari, ertangi reja",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-18", "time": "23:00", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Uyqu 7 soatdan kam bo'lmasin",
        "comment": "Miyani dam oldirish"
    },

    # 19-noyabr (14 soat)
    {
        "date": "2026-11-19", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "Ertalabki nonushta va reja",
        "comment": "19-noyabr start"
    },
    {
        "date": "2026-11-19", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Intro to Threat Hunting & Hunting With Elastic — qolgan 8 soatini tugatish",
        "desc": "Elastic Stack yordamida ilg'or hunting senariylari, detection rules va laboratoriya mashqlarini to'liq yakunlash.",
        "comment": "19-noyabr: 1-qism (8 soat)"
    },
    {
        "date": "2026-11-19", "time": "15:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Tushlik va charchoqni chiqarish",
        "comment": "30 daqiqa tanaffus"
    },
    {
        "date": "2026-11-19", "time": "15:30", "priority": "high", "status": "pending",
        "title": "Understanding Log Sources & Investigating With Splunk (Medium, 18h) — dastlabki 6 soati",
        "desc": "SPL (Search Processing Language) sintaksisi, log manbalari, asosiy buyruqlar (stats, eval, table, dedup) bilan tergov boshlash.",
        "comment": "19-noyabr: 2-qism (6 soat)"
    },
    {
        "date": "2026-11-19", "time": "21:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (14 soat yakuni)",
        "desc": "Elastic yakuni va Splunk SPL asoslari xulosasi",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-19", "time": "22:30", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish va quvvat yig'ish",
        "comment": "Ertaga 12 soatlik Splunk amaliyoti kutmoqda"
    },

    # 20-noyabr (15 soat)
    {
        "date": "2026-11-20", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "Sprint 4-kuni, 1-bosqich finali",
        "comment": "20-noyabr start"
    },
    {
        "date": "2026-11-20", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Understanding Log Sources & Investigating With Splunk — qolgan 12 soatini to‘liq tugatish",
        "desc": "Splunk orqali chuqur tergov, alert va dashboardlar yaratish, assessment laboratoriyasini to'liq yakunlash.",
        "comment": "1-bosqich yakuni: 12 soatlik katta Splunk amaliyoti"
    },
    {
        "date": "2026-11-20", "time": "13:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Tushlik va qisqa sayr",
        "comment": "30 daqiqa"
    },
    {
        "date": "2026-11-20", "time": "21:30", "priority": "high", "status": "pending",
        "title": "🎉 1-bosqich yakuni: SIEM, Loglar va Threat Hunting to'liq topshirildi!",
        "desc": "SIEM, Event Logs, Elastic va Splunk modullari 100% tayyor. 2-bosqich rejasini ko'rib chiqish.",
        "comment": "1-bosqich to'liq yakunlandi"
    },
    {
        "date": "2026-11-20", "time": "22:30", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish",
        "comment": "2-bosqichga tayyorlanish"
    },

    # --- 2-bosqich: Tarmoq tahlili va Hujum/Himoya (21 – 24-noyabr) ---
    # 21-noyabr (14 soat)
    {
        "date": "2026-11-21", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "2-bosqich start: Tarmoq tahlili va Hujum/Himoya",
        "comment": "21-noyabr start"
    },
    {
        "date": "2026-11-21", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Windows Attacks & Defense (Medium, 20h) — 1-qism: 14 soat",
        "desc": "Active Directory arxitekturasi, AD hujumlari: Kerberoasting, AS-REP roasting, DCSync tahlili va mudofaa choralari.",
        "comment": "2-bosqich: 14 soatlik AD sprint"
    },
    {
        "date": "2026-11-21", "time": "13:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Tushlik va quvvat",
        "comment": "Tanaffus"
    },
    {
        "date": "2026-11-21", "time": "21:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (14 soat yakuni)",
        "desc": "Kerberoasting & AS-REP roasting bo'yicha konspekt",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-21", "time": "22:30", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish",
        "comment": "Uyqu 7 soat"
    },

    # 22-noyabr (14 soat)
    {
        "date": "2026-11-22", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "Kunni boshlash",
        "comment": "22-noyabr start"
    },
    {
        "date": "2026-11-22", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Windows Attacks & Defense — qolgan 6 soatini tugatish",
        "desc": "Lateral movement (Pass-the-Hash, PsExec), privilege escalation va Windows Attacks modulini to'liq yakunlash.",
        "comment": "22-noyabr: 1-qism (6 soat)"
    },
    {
        "date": "2026-11-22", "time": "13:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Tushlik va dam",
        "comment": "Tanaffus"
    },
    {
        "date": "2026-11-22", "time": "13:30", "priority": "high", "status": "pending",
        "title": "Intro to Network Traffic Analysis (Medium, 20h) — dastlabki 8 soat",
        "desc": "Wireshark filtrlari, TCP/IP oqimlari (Follow TCP Stream), DNS/HTTP paketlar tahlili va tarmoq anomaliyalari.",
        "comment": "22-noyabr: 2-qism (8 soat)"
    },
    {
        "date": "2026-11-22", "time": "21:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (14 soat yakuni)",
        "desc": "AD mudofaasi va Wireshark asoslari bo'yicha xulosa",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-22", "time": "22:30", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish",
        "comment": "Uyqu 7 soat"
    },

    # 23-noyabr (15 soat)
    {
        "date": "2026-11-23", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "Kunni boshlash",
        "comment": "23-noyabr start"
    },
    {
        "date": "2026-11-23", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Intro to Network Traffic Analysis — qolgan 12 soatini tugatish",
        "desc": "Tshark va Wireshark bilan murakkab PCAP tahlili, hujum belgilarini aniqlash va modulni to'liq yakunlash.",
        "comment": "23-noyabr: 1-qism (12 soat)"
    },
    {
        "date": "2026-11-23", "time": "13:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Tushlik",
        "comment": "Tanaffus"
    },
    {
        "date": "2026-11-23", "time": "19:30", "priority": "high", "status": "pending",
        "title": "Intermediate Network Traffic Analysis (Easy, 7h) — dastlabki 3 soat",
        "desc": "Shifrlangan trafik (TLS/SSL) va tunnel protokollari (DNS tunneling, ICMP exfiltration) tahlili.",
        "comment": "23-noyabr: 2-qism (3 soat)"
    },
    {
        "date": "2026-11-23", "time": "22:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (15 soat yakuni)",
        "desc": "Network Traffic Analysis xulosalari",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-23", "time": "23:00", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish",
        "comment": "Uyqu 7 soat"
    },

    # 24-noyabr (15 soat)
    {
        "date": "2026-11-24", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "2-bosqich final kuni",
        "comment": "24-noyabr start"
    },
    {
        "date": "2026-11-24", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Intermediate Network Traffic Analysis — qolgan 4 soatini tugatish",
        "desc": "Ilg'or PCAP tergovi, amaliy laboratoriyalar va modulni to'liq yakunlash.",
        "comment": "24-noyabr: 1-qism (4 soat)"
    },
    {
        "date": "2026-11-24", "time": "11:00", "priority": "high", "status": "pending",
        "title": "Tanaffus va dam",
        "desc": "Qisqa tanaffus",
        "comment": "30 daqiqa"
    },
    {
        "date": "2026-11-24", "time": "11:30", "priority": "high", "status": "pending",
        "title": "Working With IDS/IPS (Medium, 14h) — 11 soatini o‘tish",
        "desc": "Snort / Suricata qoidalarini yozish (rule syntax), alert tahlili va tarmoq hujumlarini aniqlash/bloklash.",
        "comment": "24-noyabr: 2-qism (11 soat)"
    },
    {
        "date": "2026-11-24", "time": "22:30", "priority": "high", "status": "pending",
        "title": "🎉 2-bosqich yakuni: Tarmoq tahlili va Hujum/Himoya yakunlandi!",
        "desc": "Wireshark, Tshark va IDS/IPS asoslari to'liq o'zlashtirildi. Ertaga 3-bosqich (Forensika va Malware).",
        "comment": "2-bosqich yakuni"
    },
    {
        "date": "2026-11-24", "time": "23:00", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish",
        "comment": "Uyqu 7 soat"
    },

    # --- 3-bosqich: Forensika, Skriptlar va Zararli dasturlar (25 – 28-noyabr) ---
    # 25-noyabr (14 soat)
    {
        "date": "2026-11-25", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "3-bosqich start: Forensika, Skriptlar va Zararli dasturlar",
        "comment": "25-noyabr start"
    },
    {
        "date": "2026-11-25", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Working With IDS/IPS — qolgan 3 soatini tugatish",
        "desc": "IDS/IPS amaliy laboratoriyalari va modul assessmentini to'liq yakunlash.",
        "comment": "25-noyabr: 1-qism (3 soat)"
    },
    {
        "date": "2026-11-25", "time": "10:00", "priority": "high", "status": "pending",
        "title": "Qisqa tanaffus",
        "desc": "30 daqiqa dam",
        "comment": "Dam olish"
    },
    {
        "date": "2026-11-25", "time": "10:30", "priority": "high", "status": "pending",
        "title": "JavaScript Deobfuscation (Easy, 6h) — to‘liq tugatish",
        "desc": "SOC uchun tezkor skript tahlili: DevTools, eval/unescape, base64, hex, packer va obfuscated JS kodlarni deobfuskatsiya qilish.",
        "comment": "25-noyabr: 2-qism (6 soat)"
    },
    {
        "date": "2026-11-25", "time": "16:30", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Ovqatlanish va dam",
        "comment": "30 daqiqa"
    },
    {
        "date": "2026-11-25", "time": "17:00", "priority": "high", "status": "pending",
        "title": "YARA & Sigma For SOC Analysts (Easy, 10h) — dastlabki 5 soat",
        "desc": "YARA rule yozish: strings, condition, hex patterns, regex va yarGen orqali qoida yaratish.",
        "comment": "25-noyabr: 3-qism (5 soat)"
    },
    {
        "date": "2026-11-25", "time": "22:00", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (14 soat yakuni)",
        "desc": "IDS/IPS, JS Deobfuscation va YARA xulosalari",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-25", "time": "22:30", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish",
        "comment": "Uyqu 7 soat"
    },

    # 26-noyabr (14 soat)
    {
        "date": "2026-11-26", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "Kunni boshlash",
        "comment": "26-noyabr start"
    },
    {
        "date": "2026-11-26", "time": "07:00", "priority": "high", "status": "pending",
        "title": "YARA & Sigma For SOC Analysts — qolgan 5 soatini tugatish",
        "desc": "Sigma qoidalari yozish, SIEM konvertatsiyasi (sigmac / pySigma) va modulni to'liq yakunlash.",
        "comment": "26-noyabr: 1-qism (5 soat)"
    },
    {
        "date": "2026-11-26", "time": "12:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Tushlik",
        "comment": "30 daqiqa"
    },
    {
        "date": "2026-11-26", "time": "12:30", "priority": "high", "status": "pending",
        "title": "Introduction to Digital Forensics (Medium, 14h) — dastlabki 9 soat",
        "desc": "Xotira (RAM) va disk tahlili, Autopsy, Volatility buyruqlari, Windows artefaktlari (Prefetch, Shimcache, Registry).",
        "comment": "26-noyabr: 2-qism (9 soat)"
    },
    {
        "date": "2026-11-26", "time": "21:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (14 soat yakuni)",
        "desc": "Sigma qoidalari va Forensics artefaktlari xulosasi",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-26", "time": "22:30", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish",
        "comment": "Uyqu 7 soat"
    },

    # 27-noyabr (15 soat)
    {
        "date": "2026-11-27", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "Kunni boshlash",
        "comment": "27-noyabr start"
    },
    {
        "date": "2026-11-27", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Introduction to Digital Forensics — qolgan 5 soatini tugatish",
        "desc": "Forensika amaliy tergovi, timeline tahlili va modulni to'liq yakunlash.",
        "comment": "27-noyabr: 1-qism (5 soat)"
    },
    {
        "date": "2026-11-27", "time": "12:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Tushlik",
        "comment": "30 daqiqa"
    },
    {
        "date": "2026-11-27", "time": "12:30", "priority": "high", "status": "pending",
        "title": "Introduction to Malware Analysis (Hard, 34h) — dastlabki 10 soat",
        "desc": "Eng katta modul boshlandi! Statik tahlil: PE headerlar (CFF Explorer), hashlash, strings, import/export jadvallari, packing.",
        "comment": "27-noyabr: 2-qism (10 soat)"
    },
    {
        "date": "2026-11-27", "time": "22:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (15 soat yakuni)",
        "desc": "Forensics yakuni va Malware statik tahlili konspekti",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-27", "time": "23:00", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish",
        "comment": "Uyqu 7 soat"
    },

    # 28-noyabr (14 soat)
    {
        "date": "2026-11-28", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "Kunni boshlash",
        "comment": "28-noyabr start"
    },
    {
        "date": "2026-11-28", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Introduction to Malware Analysis — 11-dan 24-soatgacha bo‘lgan qism",
        "desc": "Dinamik tahlil, Sandboxing (Any.run, Hybrid Analysis), Procmon, Process Hacker, Regshot, API monitoring va xatti-harakat tahlili.",
        "comment": "28-noyabr: Malware dinamik tahlil (14 soat)"
    },
    {
        "date": "2026-11-28", "time": "13:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa dam",
        "desc": "Tushlik",
        "comment": "Tanaffus"
    },
    {
        "date": "2026-11-28", "time": "21:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + konspekt (14 soat yakuni)",
        "desc": "Malware dinamik tahlili natijalari va ertangi yakuniy reja",
        "comment": "Kunlik konspekt"
    },
    {
        "date": "2026-11-28", "time": "22:30", "priority": "high", "status": "pending",
        "title": "UXLASH (7+ soat) - telefon boshqa xonada",
        "desc": "Dam olish",
        "comment": "Uyqu 7 soat"
    },

    # --- 4-bosqich: Yakuniy Splunk, Hisobot va Finish (29 – 30-noyabr) ---
    # 29-noyabr (14 soat)
    {
        "date": "2026-11-29", "time": "06:30", "priority": "high", "status": "pending",
        "title": "Uyg'onish + Nonushta",
        "desc": "4-bosqich: Yakuniy bosqich boshlandi",
        "comment": "29-noyabr start"
    },
    {
        "date": "2026-11-29", "time": "07:00", "priority": "high", "status": "pending",
        "title": "Introduction to Malware Analysis — qolgan 10 soatini tugatish",
        "desc": "Malware amaliy namunalari, IOC (Indicators of Compromise) yig'ish va 34 soatlik eng og'ir modulni to'liq yakunlash!",
        "comment": "29-noyabr: 1-qism (10 soat)"
    },
    {
        "date": "2026-11-29", "time": "17:00", "priority": "high", "status": "pending",
        "title": "Qisqa dam olish",
        "desc": "Tanaffus",
        "comment": "30 daqiqa"
    },
    {
        "date": "2026-11-29", "time": "17:30", "priority": "high", "status": "pending",
        "title": "Security Incident Reporting (Easy, 4h) — to‘liq tugatish",
        "desc": "Professional insident hisobotini yozish: Executive summary, IoClar, tavsiyalar va mitigatsiyalar. Modulni to'liq tugatish.",
        "comment": "29-noyabr: 2-qism (4 soat)"
    },
    {
        "date": "2026-11-29", "time": "21:30", "priority": "high", "status": "pending",
        "title": "Kunlik xulosa + Ertangi 19 soatlik FINAL SPRINTga tayyorgarlik",
        "desc": "Malware & Reporting to'liq yakunlandi. Ertaga 05:00 da CDSA Finishi boshlanadi!",
        "comment": "Ertangi 19h sprintga ruhiy va jismoniy tayyorlanish"
    },
    {
        "date": "2026-11-29", "time": "22:30", "priority": "high", "status": "pending",
        "title": "UXLASH (Erta yotish) - telefon boshqa xonada",
        "desc": "Ertaga 05:00 da turish kerak!",
        "comment": "Uyqu va to'liq dam"
    },

    # 30-noyabr (19 soat FINAL SPRINT!)
    {
        "date": "2026-11-30", "time": "05:00", "priority": "high", "status": "pending",
        "title": "🔥 Detecting Windows Attacks With Splunk (Medium, 19h) — to‘liq tugatish (FINAL SPRINT)",
        "desc": "FINAL SPRINT (19 soat)! Sysmon + Splunk orqali murakkab hujumlarni deteksiya qilish, correlation searches, alerting va CDSA marafonini 100% yakunlash!",
        "comment": "30-noyabr: FINAL SPRINT (19 soat uzluksiz g'alaba sari!)"
    },
    {
        "date": "2026-11-30", "time": "12:00", "priority": "high", "status": "pending",
        "title": "Tushlik + Qisqa nafas rostlash",
        "desc": "Sprint o'rtasida quvvat to'plash",
        "comment": "30 daqiqa"
    },
    {
        "date": "2026-11-30", "time": "18:00", "priority": "high", "status": "pending",
        "title": "Kechki yengil ovqat / Choy",
        "desc": "Final cho'qqisiga chiqish oldidan quvvat",
        "comment": "Tanaffus"
    },
    {
        "date": "2026-11-30", "time": "23:59", "priority": "high", "status": "pending",
        "title": "🏆 CDSA BOOTCAMP MARAFONI G'ALABASI!",
        "desc": "Barcha 4 ta bosqich, 11 ta murakkab modul va 210 soatlik shafqatsiz o'quv sprinti 100% muvaffaqiyat bilan zabt etildi! Sen buni uddalading!",
        "comment": "G'ALABA VA YAKUN!"
    }
]

def update_db_and_csv():
    # 1. Update SQLite DB
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Find max existing ID in tasks table to assign clean new IDs
    cursor.execute("SELECT max(id) FROM tasks")
    max_id = cursor.fetchone()[0] or 1400

    # Delete old generated tasks for Nov 17 - Nov 30 (except user manual tasks with id > 1600 if any, but clean up the old schedule rows)
    cursor.execute("""
        DELETE FROM tasks
        WHERE user_id = ? AND remind_date >= '2026-11-17' AND remind_date <= '2026-11-30'
    """, (USER_ID,))
    deleted_count = cursor.rowcount
    print(f"Eski vazifalar o'chirildi: {deleted_count} ta")

    next_id = max_id + 1
    inserted_rows = []
    for item in NEW_SCHEDULE:
        task_id = next_id
        next_id += 1
        cursor.execute("""
            INSERT INTO tasks (id, user_id, title, description, remind_date, remind_time, priority, is_nagging, status, comment)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
        """, (
            task_id, USER_ID, item["title"], item["desc"],
            item["date"], item["time"], item["priority"],
            item["status"], item["comment"]
        ))
        inserted_rows.append({
            "ID": task_id,
            "Sana (Date)": item["date"],
            "Vaqt (Time)": item["time"],
            "Muhimlik (Priority)": item["priority"],
            "Holat (Status)": item["status"],
            "Nomi (Title)": item["title"],
            "Ta'rif (Description)": item["desc"],
            "Izoh/Sabab (Comment)": item["comment"]
        })

    conn.commit()
    conn.close()
    print(f"Baza yangilandi! Yangi kiritilgan vazifalar soni: {len(inserted_rows)}")

    # 2. Update schedule.csv
    try:
        df_old = pd.read_csv(CSV_PATH)
        # Filter out rows between 2026-11-17 and 2026-11-30
        df_kept = df_old[~df_old["Sana (Date)"].astype(str).str.strip().between("2026-11-17", "2026-11-30")]
        df_new = pd.DataFrame(inserted_rows)
        df_combined = pd.concat([df_kept, df_new], ignore_index=True)
        df_combined.to_csv(CSV_PATH, index=False)
        print(f"schedule.csv muvaffaqiyatli yangilandi! Jami qatorlar: {len(df_combined)}")
    except Exception as e:
        print(f"CSV yangilashda xato: {e}")

if __name__ == "__main__":
    update_db_and_csv()
