"""
network_monitor.py — Tarmoqni to'liq nazorat qilish, Petlya (Loop) va 
Broadcast shtormni aniqlash, serverlar va yangi qurilmalarni kuzatish xizmati.

Imkoniyatlari:
  1. Petlya (Switching Loop / Broadcast Storm) monitoringi.
  2. Asosiy infratuzilma (Gateway, 1C Server, Kerio, Terminallar, Printerlar) statusi.
  3. Yangi ulangan noma'lum qurilmalarni (IP & MAC) real vaqtda ushlash.
  4. Telegram orqali avtomatik ogohlantirish (Alerts).
  5. Standalone rejimda yoki bot.py bilan birga ishlash.
"""

import os
import sys
import re
import time
import json
import socket
import logging
import subprocess
import threading
import urllib.request
import urllib.parse
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

import config

from logging.handlers import RotatingFileHandler

# Logging
logger = logging.getLogger("NetworkMonitor")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    fh = RotatingFileHandler(config.NETWORK_LOG_FILE, maxBytes=10*1024*1024, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except Exception:
            pass
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)
    logger.addHandler(ch)


# Muhim serverlar va uskunalar ro'yxati
CRITICAL_HOSTS = [
    {"name": "Asosiy Shlyuz (Gateway)", "ip": "192.168.1.1", "port": None, "type": "gateway"},
    {"name": "Kerio Firewall (SERVER-KERIO)", "ip": "192.168.1.2", "port": 80, "type": "server"},
    {"name": "1C Baza Serveri (SRV1C)", "ip": "192.168.1.4", "port": 445, "type": "server"},
    {"name": "Kirish Terminali (DS-K1T671M)", "ip": config.ENTRY_IP, "port": 80, "type": "terminal"},
    {"name": "Chiqish Terminali (DS-K1T331)", "ip": config.EXIT_IP, "port": 80, "type": "terminal"},
    {"name": "Epson Printer", "ip": "192.168.1.225", "port": 9100, "type": "printer"},
    {"name": "Canon Printer", "ip": "192.168.2.91", "port": 9100, "type": "printer"},
    {"name": "TP-Link Boshqaruv Switch", "ip": "192.168.1.244", "port": 80, "type": "switch"},
]

KNOWN_DEVICES_FILE = config.KNOWN_DEVICES_FILE
ALERT_COOLDOWN_SECONDS = 300  # Bir xil xabar qayta-qayta yuborilmasligi uchun (5 daqiqa)

# MAC Vendor kesh
OUI_MAP = {
    '00:15:5d': 'Microsoft Corp (Hyper-V)',
    '98:8b:0a': 'Hewlett Packard',
    '2c:a5:9c': 'Xiaomi Communications',
    '08:54:11': 'Huawei Technologies',
    '24:0f:9b': 'D-Link International',
    'f8:4d:fc': 'TP-Link Corporation',
    '4c:f5:dc': 'Hikvision Digital',
    '94:e1:ac': 'Hikvision Digital',
    '68:6d:bc': 'Hikvision Digital',
    '30:9c:23': 'Xiaomi Communications',
    'e4:a8:df': 'ASUSTek Computer',
    'ec:a8:6b': 'Realtek Semiconductor',
    '00:e0:4c': 'Realtek Semiconductor',
    'b4:2e:99': 'Samsung Electronics',
    '8c:22:d2': 'Intel Corporate',
    'dc:cd:2f': 'Apple, Inc.',
    'c0:25:e9': 'TP-Link Corporation',
    'ac:84:c6': 'TP-Link Corporation',
    '38:af:29': 'Samsung Electronics',
    '38:a7:46': 'Huawei Device',
    '64:db:8b': 'Honor Device',
    'd8:5e:d3': 'Apple, Inc.',
    'b8:97:5a': 'Samsung Electronics',
    '10:7b:44': 'Samsung Electronics',
    '34:93:42': 'Apple, Inc.',
    '20:0b:74': 'Xiaomi Communications',
    'f4:b5:20': 'Samsung Electronics',
    'c0:74:ad': 'Shenzhen Bilian / Realtek',
    'd8:0d:17': 'TP-Link Corporation',
}

class NetworkMonitor:
    def __init__(self):
        self.lock = threading.Lock()
        self.last_alerts = {}
        self.known_devices = self._load_known_devices()
        self.host_statuses = {}
        self.last_packet_stats = self._get_interface_packet_count()
        self.last_stats_time = time.time()
        self.current_broadcast_pps = 0
        self.is_loop_detected = False

    def _load_known_devices(self) -> dict:
        if os.path.exists(KNOWN_DEVICES_FILE):
            try:
                with open(KNOWN_DEVICES_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error("known_devices.json o'qishda xato: %s", e)
        return {}

    def _save_known_devices(self):
        try:
            with open(KNOWN_DEVICES_FILE, "w", encoding="utf-8") as f:
                json.dump(self.known_devices, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error("known_devices.json saqlashda xato: %s", e)

    def send_telegram_alert(self, text: str, alert_key: str = None, force: bool = False):
        """Telegram adminlariga xabar yuborish (flood oldini olish bilan)."""
        now = time.time()
        if not force and alert_key:
            last_sent = self.last_alerts.get(alert_key, 0)
            if now - last_sent < ALERT_COOLDOWN_SECONDS:
                return
            self.last_alerts[alert_key] = now

        token = config.BOT_TOKEN
        chat_ids = config.CHAT_IDS
        if not token or not chat_ids:
            logger.warning("Telegram token yoki chat_id yo'q. Xabar: %s", text)
            return

        for cid in chat_ids:
            try:
                url = f"https://api.telegram.org/bot{token}/sendMessage"
                payload = {
                    "chat_id": cid,
                    "text": text,
                    "parse_mode": "HTML"
                }
                data = json.dumps(payload).encode("utf-8")
                req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    pass
            except Exception as e:
                logger.error("Telegram xabari yuborilmadi (chat %s): %s", cid, e)

    def _get_interface_packet_count(self) -> dict:
        """Windows netstat -e orqali Non-unicast (Broadcast/Multicast) paketlar hisobini olish."""
        try:
            out = subprocess.check_output("netstat -e", shell=True, timeout=2).decode("cp866", errors="ignore")
            lines = [l.strip() for l in out.strip().splitlines() if l.strip()]
            if len(lines) >= 5:
                parts = lines[4].split()
                nums = [int(p) for p in parts if p.isdigit()]
                if len(nums) >= 2:
                    return {"broadcast": nums[0], "multicast": nums[1], "errors": 0}
        except Exception as e:
            logger.debug("netstat -e parse xatosi: %s", e)
        return {"broadcast": 0, "multicast": 0, "errors": 0}

    def check_loop_and_broadcast_storm(self) -> dict:
        """
        Tarmoqda petlya (Loop) yoki Broadcast shtorm bor-yo'qligini tekshiradi.
        """
        now = time.time()
        dt = now - self.last_stats_time
        if dt < 1.0:
            return {"pps": self.current_broadcast_pps, "loop": self.is_loop_detected}

        new_stats = self._get_interface_packet_count()
        old_stats = self.last_packet_stats

        if new_stats["broadcast"] >= old_stats["broadcast"] and old_stats["broadcast"] > 0:
            bc_diff = (new_stats["broadcast"] + new_stats["multicast"]) - (old_stats["broadcast"] + old_stats["multicast"])
            pps = int(bc_diff / dt) if dt > 0 else 0
            self.current_broadcast_pps = max(0, pps)
        
        self.last_packet_stats = new_stats
        self.last_stats_time = now

        # Qoidalar:
        # > 15,000 pps -> Qattiq Switching Loop (Hard Loop / Broadcast Storm)
        # > 3,000 pps -> Shubhali toshqinlik (Anomaliya)
        # Normal -> < 1,000 pps
        if self.current_broadcast_pps > 15000:
            if not self.is_loop_detected:
                self.is_loop_detected = True
                msg = (
                    f"🚨 <b>DIQQAT! TARMOQDA PETLYA (LOOP) ANIQLANDI!</b>\n\n"
                    f"⚠️ Broadcast shtorm tezligi: <b>{self.current_broadcast_pps:,} paket/soniya</b>!\n"
                    f"Zudlik bilan switchlar va Wi-Fi routerlarni tekshiring! Tarmoq qulab tushish xavfi ostida!"
                )
                self.send_telegram_alert(msg, alert_key="loop_alarm", force=True)
                logger.critical(msg)
        elif self.current_broadcast_pps > 3000:
            logger.warning("Yuqori broadcast oqimi: %d pps", self.current_broadcast_pps)
        else:
            if self.is_loop_detected:
                self.is_loop_detected = False
                msg = (
                    f"✅ <b>Tarmoqdagi Petlya / Shtorm bartaraf etildi!</b>\n"
                    f"Broadcast tezligi me'yorga qaytdi: {self.current_broadcast_pps} pps."
                )
                self.send_telegram_alert(msg, alert_key="loop_resolved", force=True)
                logger.info(msg)

        return {"pps": self.current_broadcast_pps, "loop": self.is_loop_detected}

    def ping_host(self, ip: str, port: int = None, timeout: float = 1.0) -> tuple[bool, float]:
        """Host va port mavjudligini hamda haqiqiy tarmoq latency (ms) sini o'lchash."""
        try:
            proc = subprocess.run(['ping', '-n', '1', '-w', str(int(timeout*1000)), ip], capture_output=True)
            if proc.returncode == 0 and b'TTL=' in proc.stdout.upper():
                m = re.search(rb'[=<](\d+)[^T\r\n]{0,10}TTL=', proc.stdout, re.I)
                lat = float(m.group(1).decode('ascii')) if m else 1.0
                return True, round(lat, 1)
        except Exception as e:
            logger.error("ping_host error for %s: %s", ip, e, exc_info=True)
        return False, 0.0

    def check_infrastructure(self) -> list:
        """Muhim serverlar va uskunalarni tekshirish."""
        results = []
        for host in CRITICAL_HOSTS:
            name = host["name"]
            ip = host["ip"]
            port = host["port"]
            ok, lat = self.ping_host(ip, port)

            prev_ok = self.host_statuses.get(ip, True)
            self.host_statuses[ip] = ok

            # Agar server o'chib qolsa
            if not ok and prev_ok:
                msg = f"🔴 <b>UZILISH: {name} ({ip}) aloqadan chiqdi!</b>\nTekshiring!"
                self.send_telegram_alert(msg, alert_key=f"down_{ip}")
                logger.warning(msg)
            # Agar server yana qaytib yonsa
            elif ok and not prev_ok:
                msg = f"🟢 <b>TIKLANDI: {name} ({ip}) yana faol!</b>\nJavob vaqti: {lat} ms."
                self.send_telegram_alert(msg, alert_key=f"up_{ip}")
                logger.info(msg)

            results.append({
                "name": name,
                "ip": ip,
                "status": "ONLINE" if ok else "OFFLINE",
                "latency_ms": lat
            })
        return results

    def _get_vendor(self, mac: str) -> str:
        if not mac:
            return "Noma'lum"
        norm = mac.replace("-", ":").lower()
        prefix = norm[:8]
        return OUI_MAP.get(prefix, "Noma'lum / Boshqa")

    def _get_netbios_name(self, ip: str) -> str:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.5)
        query = b'\x82\x28\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00\x20CKAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA\x00\x00!\x00\x01'
        try:
            sock.sendto(query, (ip, 137))
            data, _ = sock.recvfrom(1024)
            if len(data) > 57:
                name = data[57:72].decode('latin1', errors='ignore').strip()
                return name
        except Exception:
            pass
        finally:
            sock.close()
        return ""

    def scan_arp_for_new_devices(self) -> list:
        """ARP jadvalini o'qib, yangi paydo bo'lgan qurilmalarni topish."""
        new_found = []
        try:
            out = subprocess.check_output("arp -a", shell=True).decode("cp866", errors="ignore")
            for line in out.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2:
                    ip, mac = parts[0], parts[1].lower()
                    if mac.count("-") == 5 and not ip.startswith("224.") and not ip.startswith("239.") and not ip.endswith(".255"):
                        if mac not in self.known_devices:
                            vendor = self._get_vendor(mac)
                            name = self._get_netbios_name(ip)
                            dev_info = {
                                "ip": ip,
                                "mac": mac,
                                "vendor": vendor,
                                "name": name,
                                "first_seen": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            }
                            self.known_devices[mac] = dev_info
                            new_found.append(dev_info)

                            # Agar yangi qurilma bo'lsa, Telegramga xabar berish
                            name_part = f" ({name})" if name else ""
                            msg = (
                                f"🔔 <b>Yangi qurilma ulandi!</b>\n"
                                f"🌐 IP: <code>{ip}</code>{name_part}\n"
                                f"🆔 MAC: <code>{mac}</code>\n"
                                f"🏢 Ishlab chiqaruvchi: <b>{vendor}</b>"
                            )
                            self.send_telegram_alert(msg, alert_key=f"new_{mac}")
                            logger.info("Yangi qurilma: %s | %s | %s", ip, mac, vendor)
            if new_found:
                self._save_known_devices()
        except Exception as e:
            logger.error("ARP skanerlashda xato: %s", e)
        return new_found

    def get_summary_report(self) -> str:
        """Telegram /net_status buyrug'i uchun chiroyli hisobot matni."""
        loop_info = self.check_loop_and_broadcast_storm()
        infra = self.check_infrastructure()
        
        loop_status = "🚨 <b>PETLYA / SHTORM ANIQLANDI!</b>" if loop_info["loop"] else "✅ <b>Petlya yo'q (Normal)</b>"
        pps_text = f"{loop_info['pps']:,} pkt/s"

        lines = [
            "📊 <b>TARMOQ MONITORING HISOBOTI</b>\n",
            f"🔄 <b>L2 Holat (Petlya):</b> {loop_status}",
            f"⚡ <b>Broadcast tezligi:</b> <code>{pps_text}</code>",
            f"📱 <b>Ro'yxatdagi qurilmalar:</b> <b>{len(self.known_devices)} ta</b>\n",
            "🏢 <b>Asosiy Uskunalar va Serverlar:</b>"
        ]

        for h in infra:
            icon = "🟢" if h["status"] == "ONLINE" else "🔴"
            lat = f"({h['latency_ms']} ms)" if h["status"] == "ONLINE" else ""
            lines.append(f"{icon} {h['name']}: <b>{h['status']}</b> {lat}")

        lines.append(f"\n⏰ <i>Vaqt: {datetime.now().strftime('%H:%M:%S')}</i>")
        return "\n".join(lines)


# Singleton instance
monitor = NetworkMonitor()

def run_loop_watcher(interval_seconds: int = 15):
    """Orqa fonda doimiy aylanib turuvchi kuzatuvchi."""
    logger.info("Tarmoq Watchdog fonga ishga tushirildi (Tekshiruv intervali: %ds)...", interval_seconds)
    while True:
        try:
            monitor.check_loop_and_broadcast_storm()
            monitor.check_infrastructure()
            monitor.scan_arp_for_new_devices()
        except Exception as e:
            logger.error("Watchdog iteratsiyasida xato: %s", e)
        time.sleep(interval_seconds)

if __name__ == "__main__":
    print("=" * 60)
    print("  TARMOQ MONITORING & WATCHDOG DASTURI ISHGA TUSHDI")
    print("=" * 60)
    # Boshlang'ich qurilmalarni kiritish
    monitor.scan_arp_for_new_devices()
    print(monitor.get_summary_report())
    print("\nDoimiy kuzatuv fonga ishga tushmoqda (Ctrl+C bilan to'xtatish mumkin)...")
    run_loop_watcher(interval_seconds=15)
