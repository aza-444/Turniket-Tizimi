import asyncio
import logging
import json
import requests
import os
from requests.auth import HTTPDigestAuth
from typing import Optional

import config

logger = logging.getLogger(__name__)

def _make_digest_request(method: str, url: str, username: str, password: str, json_data: dict = None, xml_data: str = None, multipart_files: dict = None) -> Optional[requests.Response]:
    """Sinxron HTTP so'rov Hikvision Digest Auth bilan yuboriladi."""
    auth = HTTPDigestAuth(username, password)
    
    headers = {}
    if json_data:
        headers["Content-Type"] = "application/json"
        
    try:
        if method == "GET":
            return requests.get(url, auth=auth, timeout=10)
        elif method == "POST":
            if multipart_files:
                return requests.post(url, auth=auth, files=multipart_files, timeout=(15, 30))
            if json_data:
                return requests.post(url, auth=auth, json=json_data, timeout=10)
            elif xml_data:
                headers["Content-Type"] = "application/xml"
                return requests.post(url, auth=auth, data=xml_data, headers=headers, timeout=10)
            return requests.post(url, auth=auth, timeout=10)
        elif method == "PUT":
            if multipart_files:
                return requests.put(url, auth=auth, files=multipart_files, timeout=(10, 15))
            if json_data:
                return requests.put(url, auth=auth, json=json_data, timeout=10)
            elif xml_data:
                headers["Content-Type"] = "application/xml"
                return requests.put(url, auth=auth, data=xml_data, headers=headers, timeout=10)
            return requests.put(url, auth=auth, timeout=10)
    except Exception as e:
        logger.error("[ISAPI] Tarmoq xatosi %s: %s", url, e)
        return None
        
    return None


async def get_users(ip: str, user: str, pasw: str) -> list[dict]:
    """Barcha xodimlarni olish (UserInfoSearch). ID larni ro'yxatini qaytaradi."""
    def _run():
        url = f"http://{ip}/ISAPI/AccessControl/UserInfo/Search?format=json"
        all_users = []
        position = 0
        max_results = 30
        
        while True:
            payload = {
                "UserInfoSearchCond": {
                    "searchID": "1",
                    "searchResultPosition": position,
                    "maxResults": max_results,
                }
            }
            res = _make_digest_request("POST", url, user, pasw, json_data=payload)
            if not res or res.status_code != 200:
                logger.error("[ISAPI] get_users xato (IP:%s): %s", ip, res.text if res else "Tarmoq xato")
                break
                
            try:
                data = res.json()
                users_list = data.get("UserInfoSearch", {}).get("UserInfo", [])
                all_users.extend(users_list)
                
                # Agar kelgan xodimlar soni so'ralganidan kam bo'lsa, demak oxiri
                if len(users_list) < max_results:
                    break
                    
                position += max_results
            except Exception as e:
                logger.error("[ISAPI] get_users pagination error: %s", e)
                break
                
        return all_users

    return await asyncio.to_thread(_run)


async def get_next_free_id(terminals: list[dict] | None = None, *args, **kwargs) -> str:
    """Barcha terminallardagi eng katta ID ni olib, undan keyingisini (bo'sh raqamni) beradi."""
    if terminals is None:
        terminals = config.get_terminals()
    elif isinstance(terminals, str):
        # Legacy chaqiriq: (entry_ip, entry_user, entry_pass, exit_ip, exit_user, exit_pass)
        legacy_terminals = [{"ip": terminals, "user": args[0] if len(args) > 0 else "admin", "pass": args[1] if len(args) > 1 else ""}]
        if len(args) >= 5:
            legacy_terminals.append({"ip": args[2], "user": args[3], "pass": args[4]})
        terminals = legacy_terminals

    # Barcha terminallardan parallel ravishda foydalanuvchilar olinadi
    tasks = [get_users(t["ip"], t.get("user", "admin"), t.get("pass", "")) for t in terminals if t.get("ip")]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    all_ids = []
    for user_list in results:
        if isinstance(user_list, list):
            for u in user_list:
                try:
                    val = int(u.get("employeeNo", 0))
                    all_ids.append(val)
                except Exception:
                    pass
            
    # Har doim users.json dan eng katta ID ni qidiramiz, chunki qurilmalar o'chib ketgan/wiped bo'lishi mumkin
    users_file = config.USERS_FILE
    if os.path.exists(users_file):
        try:
            with open(users_file, "r", encoding="utf-8") as f:
                u_map = json.load(f)
                for k in u_map.keys():
                    if k.isdigit():
                        all_ids.append(int(k))
        except Exception as e:
            logger.error("users.json o'qishda xato: %s", e)
                
    if not all_ids:
        return "1"
        
    return str(max(all_ids) + 1)


async def add_user(ip: str, user: str, pasw: str, employee_no: str, name: str) -> bool:
    """Terminalga xodim ID si va ismini biriktirish."""
    def _run():
        url = f"http://{ip}/ISAPI/AccessControl/UserInfo/Record?format=json"
        payload = {
            "UserInfo": {
                "employeeNo": str(employee_no),
                "name": name,
                "userType": "normal",
                "closeDelayEnabled": False,
                "Valid": {
                    "enable": True,
                    "beginTime": "2020-01-01T00:00:00",
                    "endTime": "2035-12-31T23:59:59",
                    "timeType": "local"
                },
                "doorRight": "1",
                "RightPlan": [
                    {
                        "doorNo": 1,
                        "planTemplateNo": "1"
                    }
                ]
            }
        }
        res = _make_digest_request("POST", url, user, pasw, json_data=payload)
        if not res or res.status_code != 200:
            logger.error("[ISAPI] add_user xato (IP:%s): %s", ip, res.text if res else "Tarmoq xato")
            return False
        return True

    return await asyncio.to_thread(_run)


def import_json_to_bytes(data: dict) -> bytes:
    import json
    return json.dumps(data).encode("utf-8")


async def add_face(ip: str, user: str, pasw: str, employee_no: str, image_bytes: bytes) -> bool:
    """Xodim rasmini FaceDataRecord orqali terminalga yetkazish."""
    def _run():
        url = f"http://{ip}/ISAPI/Intelligent/FDLib/FaceDataRecord?format=json"
        
        json_data = {
            "faceLibType": "blackFD",
            "FDID": "1",
            "FPID": str(employee_no)
        }
        
        files = {
            'FaceDataRecord': ('FaceDataRecord', import_json_to_bytes(json_data), 'application/json'),
            'FaceImage': ('face.jpg', image_bytes, 'image/jpeg')
        }
        
        res = _make_digest_request("POST", url, user, pasw, multipart_files=files)
        if not res or res.status_code != 200:
            logger.error("[ISAPI] add_face xato (IP:%s): %s", ip, res.text if res else "Tarmoq xato")
            return False
        return True

    return await asyncio.to_thread(_run)


async def delete_user(ip: str, user: str, pasw: str, employee_no: str) -> bool:
    """Xodimni va uning rasmini o'chirish."""
    def _run():
        url = f"http://{ip}/ISAPI/AccessControl/UserInfoDetail/Delete?format=json"
        payload = {
            "UserInfoDetail": {
                "mode": "byEmployeeNo",
                "EmployeeNoList": [{"employeeNo": str(employee_no)}]
            }
        }
        res = _make_digest_request("PUT", url, user, pasw, json_data=payload)
        if not res or res.status_code != 200:
            logger.error("[ISAPI] delete_user xato (IP:%s): %s", ip, res.text if res else "Tarmoq xato")
            return False
        return True
        
    return await asyncio.to_thread(_run)


async def get_face_image(ip: str, user: str, pasw: str, employee_no: str) -> Optional[bytes]:
    """
    Xodimning bazadagi profil rasmini olish (fallback uchun).
    ISAPI /Intelligent/FDLib/FaceDataRecord orqali.
    """
    def _run():
        # format=json parametrini olib tashlaymiz, chunki rasm o'zi multipart qaytadi
        url = f"http://{ip}/ISAPI/Intelligent/FDLib/FaceDataRecord?FPID={employee_no}&FDID=1"
        res = _make_digest_request("GET", url, user, pasw)
        
        if not res or res.status_code != 200:
            return None
            
        content_type = res.headers.get("Content-Type", "")
        if "multipart" in content_type:
            # Multipart javobdan rasmni qidiramiz
            from requests_toolbelt.multipart import decoder
            try:
                multipart_data = decoder.MultipartDecoder.from_response(res)
                for part in multipart_data.parts:
                    p_content_type = part.headers.get(b'Content-Type', b'').decode()
                    if "image/jpeg" in p_content_type or "image" in p_content_type:
                        return part.content
            except Exception as e:
                logger.error("[ISAPI] Multipart rasm parse xatosi: %s", e)
        
        # Agar oddiy rasm qaytsa (ba'zi proshivkalarda)
        if "image/jpeg" in content_type:
            return res.content
            
        return None

    return await asyncio.to_thread(_run)


async def add_user_to_all_terminals(terminals: list[dict], employee_no: str, name: str, face_bytes: bytes) -> dict:
    """Yangi xodimni barcha turniketlarga parallel yuklash."""
    results = {"success": [], "failed": [], "face_failed": []}
    
    async def _add_one(t):
        t_name = t.get("name") or t.get("ip", "Noma'lum")
        ip = t.get("ip", "")
        user = t.get("user", "admin")
        pasw = t.get("pass", "")
        if not ip:
            return
            
        u_ok = await add_user(ip, user, pasw, employee_no, name)
        if not u_ok:
            results["failed"].append(t_name)
            return
            
        f_ok = await add_face(ip, user, pasw, employee_no, face_bytes)
        if not f_ok:
            results["face_failed"].append(t_name)
        else:
            results["success"].append(t_name)
            
    await asyncio.gather(*[_add_one(t) for t in terminals], return_exceptions=True)
    return results


async def delete_user_from_all_terminals(terminals: list[dict], employee_no: str) -> dict:
    """Xodimni barcha turniketlardan parallel o'chirish."""
    results = {"success": [], "failed": []}
    
    async def _del_one(t):
        t_name = t.get("name") or t.get("ip", "Noma'lum")
        ip = t.get("ip", "")
        user = t.get("user", "admin")
        pasw = t.get("pass", "")
        if not ip:
            return
        
        ok = await delete_user(ip, user, pasw, employee_no)
        if ok:
            results["success"].append(t_name)
        else:
            results["failed"].append(t_name)
            
    await asyncio.gather(*[_del_one(t) for t in terminals], return_exceptions=True)
    return results


async def get_face_image_from_any_terminal(terminals: list[dict], employee_no: str) -> Optional[bytes]:
    """Barcha turniketlarni tekshirib, xodimning profil rasmini topib qaytaradi."""
    for t in terminals:
        ip = t.get("ip", "")
        user = t.get("user", "admin")
        pasw = t.get("pass", "")
        if ip:
            try:
                pic = await get_face_image(ip, user, pasw, employee_no)
                if pic:
                    return pic
            except Exception:
                pass
    return None

