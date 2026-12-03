import os
import requests
import json
from requests.auth import HTTPDigestAuth

TURNSTILE_USER = os.environ.get("TURNSTILE_USER", "admin")
TURNSTILE_PASSWORD = os.environ.get("TURNSTILE_PASSWORD", "")

devices = [
    ("192.168.1.10", "Kirish (DS-K1T671M)"),
    ("192.168.1.11", "Chiqish (DS-K1T331)"),
]

for ip, name in devices:
    print(f"\n==========================================")
    print(f"Tekshirilmoqda: {name} ({ip})")
    print(f"==========================================")

    url = f"http://{ip}/ISAPI/AccessControl/UserInfo/Search?format=json"
    payload = {
        "UserInfoSearchCond": {
            "searchID": "1",
            "searchResultPosition": 0,
            "maxResults": 30,
        }
    }
    try:
        r = requests.post(url, auth=HTTPDigestAuth(TURNSTILE_USER, TURNSTILE_PASSWORD), json=payload, timeout=6)
        print(f"Status kod: {r.status_code}")
        if r.status_code == 200:
            data = r.json()
            search_data = data.get("UserInfoSearch", {})
            users = search_data.get("UserInfo", [])
            total = search_data.get("totalMatches", len(users))
            print(f"Turniketda jami xodimlar: {total}")
            for u in users[:15]:
                emp_no = u.get("employeeNo")
                emp_name = u.get("name", "Nomsiz")
                valid = u.get("Valid", {})
                print(f"  * ID: {emp_no} | Ism: {emp_name}")
        else:
            print(f"Javob: {r.text[:200]}")
    except Exception as e:
        print(f"Xatolik: {e}")
