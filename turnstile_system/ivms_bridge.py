"""
IVMS-4200 / Hikvision / ZKTeco Turniket Bridge (Ko'prik).
Turniket apparatlari yoki IVMS dasturidan real vaqt rejimida signallarni qabul qilib,
Django serveriga yo'naltiruvchi servis.
"""

import sys
import time
import json
import argparse
from http.server import HTTPServer, BaseHTTPRequestHandler
import urllib.request
import urllib.error

DJANGO_ENDPOINT = "http://127.0.0.1:8000/api/ivms/event/"


class TurnstileEventHandler(BaseHTTPRequestHandler):
    """IVMS yoki turniket apparatidan kelgan HTTP so'rovlarni qabul qiluvchi handler."""

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        post_data = self.rfile.read(content_length)

        try:
            event_payload = json.loads(post_data.decode("utf-8"))
            print(f"[IVMS-BRIDGE] Yangi hodisa qabul qilindi: {event_payload}")

            # Django serveriga yo'naltirish
            req = urllib.request.Request(
                DJANGO_ENDPOINT,
                data=post_data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                resp_body = response.read().decode("utf-8")
                print(f"[IVMS-BRIDGE] Django javobi: {resp_body}")

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        except Exception as e:
            print(f"[IVMS-BRIDGE] Xatolik: {e}")
            self.send_response(500)
            self.end_headers()

    def log_message(self, format, *args):
        # Sukut bo'yicha ortiqcha loglarni kamaytirish
        return


def run_bridge(port=9090):
    server_address = ("", port)
    httpd = HTTPServer(server_address, TurnstileEventHandler)
    print(f"============================================================")
    print(f"  Turniket (IVMS) Bridge tinglovchisi ishga tushdi: port {port}")
    print(f"  IVMS-4200 / Hikvision 'Alarm Notification' manzilini")
    print(f"  http://<IP>:{port}/ qilib sozlang.")
    print(f"============================================================")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[IVMS-BRIDGE] To'xtatildi.")


def simulate_scan(card_uid, direction="AUTO", device="Turniket-Asosiy"):
    """Terminal orqali sinov tariqasida signal yuborish."""
    payload = {
        "cardNo": card_uid,
        "direction": direction,
        "device_name": device,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        DJANGO_ENDPOINT,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            res = response.read().decode("utf-8")
            print(f"[TEST SCAN] Natija: {res}")
    except urllib.error.URLError as e:
        print(f"[TEST SCAN XATOLIK] Django serveri ishga tushganmi? {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="IVMS Turniket Bridge")
    parser.add_argument("--listen", action="store_true", help="IVMS signallarini tinglash serveri")
    parser.add_argument("--port", type=int, default=9090, help="Tinglash porti (default: 9090)")
    parser.add_argument("--test-card", type=str, help="Sinov uchun karta UID yuborish (masalan: A1B2C3D4)")
    parser.add_argument("--direction", type=str, default="AUTO", choices=["IN", "OUT", "AUTO"])

    args = parser.parse_args()

    if args.test_card:
        simulate_scan(args.test_card, args.direction)
    else:
        run_bridge(args.port)
