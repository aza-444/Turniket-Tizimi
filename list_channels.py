import requests
from requests.auth import HTTPDigestAuth
import xmltodict
import json
from datetime import datetime

NVR_IP = "192.168.1.17"
USER = "admin"
PASS = "u1z2b3*Z"
auth = HTTPDigestAuth(USER, PASS)
base_url = f"http://{NVR_IP}"

def get_channels():
    r = requests.get(f"{base_url}/ISAPI/ContentMgmt/InputProxy/channels", auth=auth)
    data = xmltodict.parse(r.text)
    channels = data.get("InputProxyChannelList", {}).get("InputProxyChannel", [])
    if isinstance(channels, dict):
        channels = [channels]
    print("=== ULANAN KAMERALAR RO'YXATI ===")
    for ch in channels:
        ch_id = ch.get("id")
        name = ch.get("name")
        ip = ch.get("sourceInputPortDescriptor", {}).get("ipAddress")
        print(f"Kamera ID: {ch_id} | Nomi: {name} | IP: {ip}")
    return channels

def get_time():
    r = requests.get(f"{base_url}/ISAPI/System/time", auth=auth)
    print("\n=== NVR VAQTI ===")
    print(r.text)

if __name__ == "__main__":
    get_channels()
    get_time()
