"""
Hikvision NVR Video Downloader Tool
Muallif: Antigravity
NVR Model: DS-7608NI-K2
"""

import os
import sys
import argparse
import requests
from requests.auth import HTTPDigestAuth
import xmltodict
from datetime import datetime
from tqdm import tqdm

DEFAULT_IP = "192.168.1.17"
DEFAULT_USER = "admin"
DEFAULT_PASS = "u1z2b3*Z"

class HikvisionDownloader:
    def __init__(self, ip=DEFAULT_IP, user=DEFAULT_USER, password=DEFAULT_PASS):
        self.base_url = f"http://{ip}"
        self.auth = HTTPDigestAuth(user, password)

    def get_channels(self):
        url = f"{self.base_url}/ISAPI/ContentMgmt/InputProxy/channels"
        try:
            r = requests.get(url, auth=self.auth, timeout=10)
            if r.status_code != 200:
                print(f"[!] Xatolik: Kameralarni olib bo'lmadi (HTTP {r.status_code})")
                return []
            data = xmltodict.parse(r.text)
            channels = data.get("InputProxyChannelList", {}).get("InputProxyChannel", [])
            if isinstance(channels, dict):
                channels = [channels]
            res = []
            for ch in channels:
                res.append({
                    "id": ch.get("id"),
                    "track_id": int(ch.get("id")) * 100 + 1,
                    "name": ch.get("name"),
                    "ip": ch.get("sourceInputPortDescriptor", {}).get("ipAddress")
                })
            return res
        except Exception as e:
            print(f"[!] Ulanishda xatolik: {e}")
            return []

    def search_recordings(self, track_id, start_time, end_time, max_results=50):
        url = f"{self.base_url}/ISAPI/ContentMgmt/search"
        search_xml = f"""<?xml version="1.0" encoding="utf-8"?>
<CMSearchDescription>
    <searchID>C8592925-5BF4-4348-8C64-4FF02DA0414B</searchID>
    <trackList>
        <trackID>{track_id}</trackID>
    </trackList>
    <timeSpanList>
        <timeSpan>
            <startTime>{start_time}</startTime>
            <endTime>{end_time}</endTime>
        </timeSpan>
    </timeSpanList>
    <maxResults>{max_results}</maxResults>
    <searchResultPostion>0</searchResultPostion>
    <metadataList>
        <metadataDescriptor>//recordType.meta.std-cgi.com</metadataDescriptor>
    </metadataList>
</CMSearchDescription>"""

        headers = {"Content-Type": "application/xml"}
        try:
            r = requests.post(url, data=search_xml, headers=headers, auth=self.auth, timeout=15)
            if r.status_code != 200:
                print(f"[!] Qidiruv xatosi: HTTP {r.status_code}")
                return []
            data = xmltodict.parse(r.text)
            match_list = data.get("CMSearchResult", {}).get("matchList", {})
            if not match_list:
                return []
            items = match_list.get("searchMatchItem", [])
            if isinstance(items, dict):
                items = [items]
            
            results = []
            for it in items:
                ts = it.get("timeSpan", {})
                desc = it.get("mediaSegmentDescriptor", {})
                playback_uri = desc.get("playbackURI")
                results.append({
                    "start": ts.get("startTime"),
                    "end": ts.get("endTime"),
                    "codec": desc.get("codecType"),
                    "playbackURI": playback_uri
                })
            return results
        except Exception as e:
            print(f"[!] Qidiruvda xatolik: {e}")
            return []

    def download_file(self, playback_uri, save_path):
        url = f"{self.base_url}/ISAPI/ContentMgmt/download"
        download_xml = f"""<?xml version="1.0" encoding="utf-8"?>
<downloadRequest>
    <playbackURI>{playback_uri}</playbackURI>
</downloadRequest>"""

        headers = {"Content-Type": "application/xml"}
        try:
            with requests.post(url, data=download_xml, headers=headers, auth=self.auth, stream=True, timeout=30) as r:
                if r.status_code != 200:
                    print(f"\n[!] Yuklab olishda xatolik yuz berdi (HTTP {r.status_code})")
                    return False
                
                total_size = int(r.headers.get("Content-Length", 0))
                os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
                
                with open(save_path, "wb") as f, tqdm(
                    desc=os.path.basename(save_path),
                    total=total_size,
                    unit="B",
                    unit_scale=True,
                    unit_divisor=1024,
                ) as bar:
                    for chunk in r.iter_content(chunk_size=1024 * 512):
                        if chunk:
                            f.write(chunk)
                            bar.update(len(chunk))
                return True
        except Exception as e:
            print(f"\n[!] Yuklash to'xtatildi yoki xatolik: {e}")
            return False

def interactive_mode():
    client = HikvisionDownloader()
    print("=" * 60)
    print("   HIKVISION NVR (DS-7608NI-K2) VIDEO KO'CHIRISH DASTURI")
    print("=" * 60)
    
    channels = client.get_channels()
    if not channels:
        print("Kameralar topilmadi yoki NVR bilan aloqa yo'q.")
        return

    print("\nMavjud kameralar:")
    for ch in channels:
        print(f"  [{ch['id']}] {ch['name']} (IP: {ch['ip']})")

    cam_id = input("\nQaysi kamera kerak? (Raqamini yozing, masalan: 1): ").strip()
    selected_ch = next((c for c in channels if str(c['id']) == cam_id), None)
    if not selected_ch:
        print("Bunday kamera tanlanmadi!")
        return

    date_str = input("Sana (Format: YYYY-MM-DD, masalan 2026-10-21): ").strip()
    if not date_str:
        date_str = datetime.now().strftime("%Y-%m-%d")

    start_h = input("Boshlanish vaqti (HH:MM, masalan 09:00): ").strip() or "00:00"
    end_h = input("Tugash vaqti (HH:MM, masalan 18:00): ").strip() or "23:59"

    start_iso = f"{date_str}T{start_h}:00Z"
    end_iso = f"{date_str}T{end_h}:59Z"

    print(f"\n[+] Qidirilmoqda: {selected_ch['name']} ({start_iso} dan {end_iso} gacha)...")
    records = client.search_recordings(selected_ch['track_id'], start_iso, end_iso)

    if not records:
        print("[!] Ushbu vaqt oralig'ida yozuvlar topilmadi.")
        return

    print(f"\n[+] Topilgan yozuv bo'laklari ({len(records)} ta):")
    for idx, rec in enumerate(records, 1):
        print(f"  [{idx}] {rec['start']}  -->  {rec['end']}")

    choice = input("\nQaysi birini yuklab olmoqchisiz? (Raqamni yozing, yoki 'all' barchasini): ").strip()
    
    save_dir = os.path.join(os.getcwd(), "Yuklangan_Videolar", f"Kamera_{selected_ch['id']}_{date_str}")
    
    to_download = []
    if choice.lower() == 'all':
        to_download = records
    else:
        try:
            val = int(choice)
            if 1 <= val <= len(records):
                to_download = [records[val - 1]]
        except:
            print("Noto'g'ri tanlov.")
            return

    for rec in to_download:
        safe_start = rec['start'].replace(':', '-').replace('T', '_').replace('Z', '')
        safe_end = rec['end'].replace(':', '-').replace('T', '_').replace('Z', '')
        filename = f"{selected_ch['name']}_{safe_start}_to_{safe_end}.mp4"
        out_path = os.path.join(save_dir, filename)
        
        print(f"\nYuklanmoqda: {filename}")
        success = client.download_file(rec['playbackURI'], out_path)
        if success:
            print(f"[OK] Saqlandi: {out_path}")

    print("\n[+] Barcha amallar yakunlandi!")

def main():
    parser = argparse.ArgumentParser(description="Hikvision NVR Video Downloader")
    parser.add_argument("--list", action="store_true", help="Kameralar ro'yxatini ko'rsatish")
    parser.add_argument("--cam", type=str, help="Kamera ID si (masalan, 1)")
    parser.add_argument("--date", type=str, help="Sana YYYY-MM-DD (standart: bugungi sana)")
    parser.add_argument("--start", type=str, default="00:00", help="Boshlanish vaqti HH:MM (standart: 00:00)")
    parser.add_argument("--end", type=str, default="23:59", help="Tugash vaqti HH:MM (standart: 23:59)")
    parser.add_argument("--download", type=str, help="Yuklash: 'all' yoki yozuv indeksi (1, 2, ...)")
    parser.add_argument("--out", type=str, help="Videolar saqlanadigan papka")
    parser.add_argument("--ip", type=str, default=DEFAULT_IP, help="NVR IP manzili")
    parser.add_argument("--user", type=str, default=DEFAULT_USER, help="NVR login")
    parser.add_argument("--password", type=str, default=DEFAULT_PASS, help="NVR parol")
    parser.add_argument("-i", "--interactive", action="store_true", help="Interaktiv rejimda ishga tushirish")

    if len(sys.argv) == 1:
        interactive_mode()
        return

    args = parser.parse_args()

    if args.interactive:
        interactive_mode()
        return

    client = HikvisionDownloader(ip=args.ip, user=args.user, password=args.password)
    channels = client.get_channels()
    if not channels:
        print("[!] Kameralar topilmadi yoki NVR bilan aloqa yo'q.")
        return

    if args.list or not args.cam:
        print("Mavjud kameralar:")
        for ch in channels:
            print(f"  [{ch['id']}] {ch['name']} (IP: {ch['ip']})")
        if not args.cam:
            return

    selected_ch = next((c for c in channels if str(c['id']) == str(args.cam)), None)
    if not selected_ch:
        print(f"[!] Kamera ID {args.cam} topilmadi!")
        return

    date_str = args.date or datetime.now().strftime("%Y-%m-%d")
    start_iso = f"{date_str}T{args.start}:00Z"
    end_iso = f"{date_str}T{args.end}:59Z"

    print(f"\n[+] Qidirilmoqda: {selected_ch['name']} ({start_iso} dan {end_iso} gacha)...")
    records = client.search_recordings(selected_ch['track_id'], start_iso, end_iso)

    if not records:
        print("[!] Ushbu vaqt oralig'ida yozuvlar topilmadi.")
        return

    print(f"\n[+] Topilgan yozuv bo'laklari ({len(records)} ta):")
    for idx, rec in enumerate(records, 1):
        print(f"  [{idx}] {rec['start']}  -->  {rec['end']}")

    if not args.download:
        print("\n[i] Yuklab olish uchun --download 'all' yoki yozuv raqamini ko'rsating.")
        return

    save_dir = args.out or os.path.join(os.getcwd(), "Yuklangan_Videolar", f"Kamera_{selected_ch['id']}_{date_str}")

    to_download = []
    if args.download.lower() == 'all':
        to_download = records
    else:
        try:
            val = int(args.download)
            if 1 <= val <= len(records):
                to_download = [records[val - 1]]
            else:
                print(f"[!] Noto'g'ri raqam: {val}. Mavjud oraliq: 1-{len(records)}")
                return
        except ValueError:
            print("[!] --download parametri 'all' yoki butun son bo'lishi kerak.")
            return

    for rec in to_download:
        safe_start = rec['start'].replace(':', '-').replace('T', '_').replace('Z', '')
        safe_end = rec['end'].replace(':', '-').replace('T', '_').replace('Z', '')
        filename = f"{selected_ch['name']}_{safe_start}_to_{safe_end}.mp4"
        out_path = os.path.join(save_dir, filename)

        print(f"\nYuklanmoqda: {filename}")
        success = client.download_file(rec['playbackURI'], out_path)
        if success:
            print(f"[OK] Saqlandi: {out_path}")

    print("\n[+] Barcha amallar yakunlandi!")

if __name__ == "__main__":
    main()

