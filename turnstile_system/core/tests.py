"""Turniket tizimi va Foydalanuvchilar Rollari (RBAC) uchun to'liq testlar to'plami."""

import json
from datetime import date, datetime, time, timedelta
from unittest.mock import MagicMock, patch

from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth import get_user_model

from core.models import Department, Employee, AccessLog, TurnstileDevice, UserProfile

User = get_user_model()


class TurnstileSystemTests(TestCase):
    def setUp(self):
        self.client = Client()

        # Foydalanuvchilar va Rollar
        self.admin_user = User.objects.create_superuser(
            username="admin_test", password="password123", email="admin@test.com"
        )
        self.admin_profile, _ = UserProfile.objects.get_or_create(user=self.admin_user)
        self.admin_profile.role = UserProfile.ROLE_ADMIN
        self.admin_profile.save()

        self.hr_user = User.objects.create_user(
            username="hr_test", password="password123", email="hr@test.com"
        )
        self.hr_profile, _ = UserProfile.objects.get_or_create(user=self.hr_user)
        self.hr_profile.role = UserProfile.ROLE_HR
        self.hr_profile.save()

        self.security_user = User.objects.create_user(
            username="security_test", password="password123"
        )
        self.security_profile, _ = UserProfile.objects.get_or_create(user=self.security_user)
        self.security_profile.role = UserProfile.ROLE_SECURITY
        self.security_profile.save()

        # Bo'lim va demo xodim
        self.department = Department.objects.create(name="IT bo'limi")
        self.employee = Employee.objects.create(
            tab_number="101",
            full_name="Test Xodim",
            department=self.department,
            position="Dasturchi",
            phone="+998901112233",
            card_uid="TEST_CARD_123",
            work_start=time(9, 0),
            work_end=time(18, 0),
        )

    def test_unauthenticated_redirect_to_login(self):
        """Tizimga kirmagan foydalanuvchi login sahifasiga yo'naltirilishi kerak."""
        res = self.client.get(reverse("dashboard"))
        self.assertEqual(res.status_code, 302)
        self.assertTrue("/login/" in res.url)

    def test_dashboard_status_code_for_authenticated(self):
        """Kirgan foydalanuvchi dashboardni ko'ra olishi."""
        self.client.login(username="admin_test", password="password123")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Bosh sahifa")
        self.assertEqual(response.context["total_employees"], 1)

    def test_role_permissions_admin_vs_hr(self):
        """Admin barcha huquqlarga ega, HR esa faqat o'ziga tegishli huquqlarga ega bo'lishi."""
        # 1. HR foydalanuvchilar boshqaruviga (/users/) kira olmasligi kerak (Admin-only)
        self.client.login(username="hr_test", password="password123")
        res_hr_users = self.client.get(reverse("user_list"))
        self.assertEqual(res_hr_users.status_code, 302)  # Dashboardga redirect

        # 2. Admin esa /users/ sahifasiga to'liq kira oladi
        self.client.login(username="admin_test", password="password123")
        res_admin_users = self.client.get(reverse("user_list"))
        self.assertEqual(res_admin_users.status_code, 200)
        self.assertContains(res_admin_users, "Foydalanuvchilar va Rollar")

    def test_hr_can_manage_employees_and_attendance(self):
        """Otdel kadr xodimlar va ish vaqtlarini to'g'irlash sahifasiga kira oladi."""
        self.client.login(username="hr_test", password="password123")

        # Xodimlar ro'yxati
        res_emp = self.client.get(reverse("employee_list"))
        self.assertEqual(res_emp.status_code, 200)

        # Ish vaqtini to'g'irlash sahifasi
        res_att = self.client.get(reverse("attendance_edit", kwargs={"pk": self.employee.id}))
        self.assertEqual(res_att.status_code, 200)

        # Hisobotlar
        res_rep = self.client.get(reverse("reports"))
        self.assertEqual(res_rep.status_code, 200)

    def test_security_role_limitations(self):
        """Qorovul turniketga kira oladi, lekin hisobotlar yoki foydalanuvchilarga kira olmaydi."""
        self.client.login(username="security_test", password="password123")

        # Turniket sahifasiga ruxsat bor
        res_turn = self.client.get(reverse("turnstile_page"))
        self.assertEqual(res_turn.status_code, 200)

        # Lekin hisobotlar va foydalanuvchilarga ruxsat yo'q
        res_rep = self.client.get(reverse("reports"))
        self.assertEqual(res_rep.status_code, 302)

        res_users = self.client.get(reverse("user_list"))
        self.assertEqual(res_users.status_code, 302)

    def test_turnstile_scan_entry_and_exit(self):
        """Karta birinchi skanerlanganda KIRISH, ikkinchisida CHIQISH bo'lishi (CSRF exempt)."""
        res1 = self.client.post(
            reverse("scan_card"),
            data=json.dumps({"card_uid": "TEST_CARD_123"}),
            content_type="application/json",
        )
        self.assertEqual(res1.status_code, 200)
        data1 = res1.json()
        self.assertTrue(data1["success"])
        self.assertEqual(data1["action"], "KIRISH")

        res2 = self.client.post(
            reverse("scan_card"),
            data=json.dumps({"card_uid": "TEST_CARD_123"}),
            content_type="application/json",
        )
        self.assertEqual(res2.status_code, 200)
        data2 = res2.json()
        self.assertTrue(data2["success"])
        self.assertEqual(data2["action"], "CHIQISH")

    def test_attendance_manual_add_and_update(self):
        """Xodimning ish vaqtini qo'lda to'g'irlash (HR huquqi bilan)."""
        self.client.login(username="hr_test", password="password123")
        today = date.today()
        sample_time = timezone.make_aware(datetime.combine(today, time(9, 15)))

        res_add = self.client.post(
            reverse("attendance_add", kwargs={"pk": self.employee.id}),
            data={
                "action": "KIRISH",
                "timestamp": sample_time.strftime("%Y-%m-%dT%H:%M"),
                "note": "Kechikish sababi: Tirbandlik",
                "redirect_date": today.isoformat(),
            },
        )
        self.assertEqual(res_add.status_code, 302)

        added_log = AccessLog.objects.filter(employee=self.employee).first()
        self.assertIsNotNone(added_log)
        self.assertTrue(added_log.is_manual)

        updated_time = timezone.make_aware(datetime.combine(today, time(9, 0)))
        res_update = self.client.post(
            reverse("attendance_update", kwargs={"pk": self.employee.id, "log_id": added_log.id}),
            data={
                "action": "KIRISH",
                "timestamp": updated_time.strftime("%Y-%m-%dT%H:%M"),
                "note": "Rahbar buyrug'i bilan tuzatildi",
                "redirect_date": today.isoformat(),
            },
        )
        self.assertEqual(res_update.status_code, 302)

        added_log.refresh_from_db()
        local_ts = timezone.localtime(added_log.timestamp)
        self.assertEqual(local_ts.hour, 9)
        self.assertEqual(local_ts.minute, 0)

    def test_ivms_event_webhook(self):
        """IVMS / Hikvision webhook orqali kirish qayd etilishi."""
        payload = {
            "cardNo": "TEST_CARD_123",
            "direction": "IN",
            "device_name": "Turniket №1",
            "dateTime": timezone.now().isoformat(),
        }
        res = self.client.post(
            reverse("ivms_event_webhook"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["action"], "KIRISH")

    def test_ivms_auto_enroll_new_employee(self):
        """Turniketdan yangi noma'lum xodim o'tganda uni AVTOMATIK BAZAGA QO'SHISH."""
        payload = {
            "AccessControllerEvent": {
                "cardNo": "AUTO_CARD_777",
                "employeeNoString": "999",
                "name": "Avto Xodim Hikvision",
            },
            "device_name": "Turniket-192.168.1.10",
        }
        res = self.client.post(
            reverse("ivms_event_webhook"),
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "success")

        # Xodim avtomatik yaratildimi?
        auto_emp = Employee.objects.filter(card_uid="AUTO_CARD_777").first()
        self.assertIsNotNone(auto_emp)
        self.assertEqual(auto_emp.full_name, "Avto Xodim Hikvision")
        self.assertEqual(auto_emp.tab_number, "999")

    def test_api_sync_status(self):
        """Sinxronizatsiya holati API ishlashi."""
        res = self.client.get(reverse("api_sync_status"))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["success"])
        self.assertIn("status", res.json())

    def test_turnstile_device_crud_and_permissions(self):
        """Turniket qurilmalarini qo'shish, ko'rish va o'chirish huquqlari."""
        from core.models import TurnstileDevice

        # 1. Admin turniket ro'yxatiga kira oladi
        self.client.login(username="admin_test", password="password123")
        res = self.client.get(reverse("turnstile_device_list"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Turniketlar va Qurilmalar Boshqaruvi")

        # 2. Yangi turniket yaratish
        create_res = self.client.post(reverse("turnstile_device_create"), data={
            "name": "Yangi Test Turniket",
            "ip_address": "192.168.1.99",
            "port": 80,
            "username": "admin",
            "password": "password123",
            "direction": "KIRISH",
            "door_number": 1,
            "is_active": True,
        })
        self.assertEqual(create_res.status_code, 302)
        new_dev = TurnstileDevice.objects.filter(ip_address="192.168.1.99").first()
        self.assertIsNotNone(new_dev)
        self.assertEqual(new_dev.name, "Yangi Test Turniket")

        # 3. Turniketni o'chirish
        del_res = self.client.post(reverse("turnstile_device_delete", kwargs={"pk": new_dev.id}))
        self.assertEqual(del_res.status_code, 302)
        self.assertFalse(TurnstileDevice.objects.filter(ip_address="192.168.1.99").exists())

    def test_work_schedule_crud_and_lunch_tracking(self):
        """Ish jadvallari, tushlik vaqti va kechikish toleransi testlari."""
        from core.models import WorkSchedule

        self.client.login(username="hr_test", password="password123")

        # 1. Yangi ish jadvali yaratish
        res_create = self.client.post(reverse("work_schedule_create"), data={
            "name": "Smena 2 (08:30 - 17:30)",
            "work_start": "08:30",
            "work_end": "17:30",
            "lunch_start": "12:30",
            "lunch_end": "13:30",
            "late_tolerance_minutes": 10,
            "early_leave_tolerance_minutes": 10,
            "is_default": False,
            "description": "Ikkinchi smena",
        })
        self.assertEqual(res_create.status_code, 302)

        sch = WorkSchedule.objects.filter(name="Smena 2 (08:30 - 17:30)").first()
        self.assertIsNotNone(sch)
        self.assertEqual(sch.total_work_hours, 8.0)

        # 2. Xodimga ushbu jadvalni biriktirish
        self.employee.schedule = sch
        self.employee.save()

        self.assertEqual(self.employee.effective_work_start, time(8, 30))
        self.assertEqual(self.employee.effective_lunch_start, time(12, 30))
        self.assertEqual(self.employee.effective_late_tolerance, 10)

        # 3. Ro'yxat sahifasiga kirish
        res_list = self.client.get(reverse("work_schedule_list"))
        self.assertEqual(res_list.status_code, 200)
        self.assertContains(res_list, "Smena 2 (08:30 - 17:30)")

    def test_language_switch_uz_and_ru(self):
        """Tizim tilini O'zbekcha va Ruschaga o'zgartirish testi."""
        # 1. Rus tiliga o'tkazish
        res_ru = self.client.get(reverse("set_language") + "?lang=ru")
        self.assertEqual(res_ru.status_code, 302)
        self.assertEqual(self.client.session.get("lang"), "ru")

        # 2. Rus tilida dashboardni ochish
        self.client.login(username="admin_test", password="password123")
        res_dash_ru = self.client.get(reverse("dashboard"))
        self.assertEqual(res_dash_ru.status_code, 200)
        self.assertContains(res_dash_ru, "Панель управления")
        self.assertContains(res_dash_ru, "Сотрудники")

        # 3. O'zbek tiliga qaytarish
        res_uz = self.client.get(reverse("set_language") + "?lang=uz")
        self.assertEqual(res_uz.status_code, 302)
        self.assertEqual(self.client.session.get("lang"), "uz")

        res_dash_uz = self.client.get(reverse("dashboard"))
        self.assertEqual(res_dash_uz.status_code, 200)
        self.assertContains(res_dash_uz, "Bosh sahifa")
        self.assertContains(res_dash_uz, "Xodimlar")

    def test_reports_search_by_id_tab_and_name(self):
        """Hisobotlarda ID, tabel raqami va F.I.O. bo'yicha qidirish testi."""
        self.client.login(username="hr_test", password="password123")
        emp2 = Employee.objects.create(
            full_name="Karimov Dilshod",
            tab_number="999",
            card_uid="CARD_999",
            department=self.department,
            is_active=True,
        )

        res_name = self.client.get(reverse("reports") + "?q=Karimov")
        self.assertEqual(res_name.status_code, 200)
        self.assertContains(res_name, "Karimov Dilshod")
        self.assertNotContains(res_name, self.employee.full_name)

        res_tab = self.client.get(reverse("reports") + "?q=999")
        self.assertEqual(res_tab.status_code, 200)
        self.assertContains(res_tab, "Karimov Dilshod")

        res_id = self.client.get(reverse("reports") + f"?q={emp2.id}")
        self.assertEqual(res_id.status_code, 200)
        self.assertContains(res_id, "Karimov Dilshod")

    def test_attendance_calculator_lunch_bounce_and_arrival_departure(self):
        """1 daqiqalik tasodifiy eshik skaneri tushlik deb hisoblanmasligi va kelish/ketish vaqti."""
        from core.attendance_calculator import calculate_daily_attendance

        test_day = date(2026, 11, 20)
        tz = timezone.get_current_timezone()

        for hh, mm, act in [
            (9, 2, "KIRISH"),
            (12, 31, "CHIQISH"),
            (12, 32, "KIRISH"),
            (18, 3, "CHIQISH"),
        ]:
            ts = timezone.make_aware(datetime.combine(test_day, time(hh, mm)), tz)
            AccessLog.objects.create(employee=self.employee, action=act, timestamp=ts)

        att = calculate_daily_attendance(self.employee, test_day)
        self.assertTrue(att["was_present"])
        self.assertEqual(att["first_entry"], "09:02:00")
        self.assertEqual(att["last_exit"], "18:03:00")
        self.assertEqual(att["lunch_duration_minutes"], 60)
        self.assertEqual(att["worked_hours_str"], "8 soat 1 daqiqa")


class HikvisionMultiModelTests(TestCase):
    """Turli Hikvision modellar, auth protokollari va UNIVERSAL rejim uchun testlar."""

    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_superuser(
            username="admin_hv", password="password123", email="hv@test.com"
        )
        UserProfile.objects.update_or_create(
            user=self.admin_user, defaults={"role": UserProfile.ROLE_ADMIN}
        )
        self.department = Department.objects.create(name="Test bo'lim")

    def test_device_base_url_http_https_and_strip(self):
        from core.hikvision_service import _device_base_url

        self.assertEqual(_device_base_url(" 192.168.1.10 ", 80), "http://192.168.1.10:80")
        self.assertEqual(_device_base_url("192.168.1.10", 443), "https://192.168.1.10:443")
        self.assertEqual(_device_base_url("10.0.0.5", 8080), "http://10.0.0.5:8080")

    def test_format_401_message_variants(self):
        from core.hikvision_service import _format_401_message
        import requests

        r_lock = requests.Response()
        r_lock.status_code = 401
        r_lock._content = b"<ResponseStatus><subStatusCode>lock</subStatusCode><unlockTime>300</unlockTime></ResponseStatus>"
        self.assertIn("bloklagan", _format_401_message(r_lock))
        self.assertIn("300s", _format_401_message(r_lock))

        r_sub = requests.Response()
        r_sub.status_code = 401
        r_sub._content = b"<userCheck><subStatusCode>badAuthorization</subStatusCode></userCheck>"
        self.assertEqual(_format_401_message(r_sub), "Login yoki parol noto'g'ri (401 (badAuthorization))")

        r_plain = requests.Response()
        r_plain.status_code = 401
        r_plain._content = b"Unauthorized"
        self.assertEqual(_format_401_message(r_plain), "Login yoki parol noto'g'ri (401)")

    @patch("core.hikvision_service.requests.Session")
    def test_isapi_request_digest_to_basic_and_trust_env_false(self, mock_session_cls):
        from core.hikvision_service import _isapi_request
        import requests

        sess = MagicMock()
        mock_session_cls.return_value = sess

        r_401 = requests.Response()
        r_401.status_code = 401
        r_401.headers["WWW-Authenticate"] = 'Basic realm="Hikvision"'
        r_401._content = b""

        r_200 = requests.Response()
        r_200.status_code = 200
        r_200._content = b"<DeviceInfo><model>DS-K1T341AMF</model></DeviceInfo>"

        sess.request.side_effect = [r_401, r_200]
        res = _isapi_request("GET", "http://192.168.1.20:80/ISAPI/System/deviceInfo", " admin ", "pass")

        self.assertEqual(res.status_code, 200)
        self.assertFalse(sess.trust_env)
        self.assertEqual(sess.request.call_count, 2)

    @patch("core.hikvision_service._try_hikvision_session_login", return_value=True)
    @patch("core.hikvision_service.requests.Session")
    def test_isapi_request_digest_to_session_login_fallback(self, mock_session_cls, mock_sess_login):
        from core.hikvision_service import _isapi_request
        import requests

        sess = MagicMock()
        sess.cookies = {}
        sess.auth = None
        mock_session_cls.return_value = sess

        r_401 = requests.Response()
        r_401.status_code = 401
        r_401.headers["WWW-Authenticate"] = 'Digest realm="DS", qop="auth"'
        r_401._content = b"<userCheck><statusValue>401</statusValue></userCheck>"

        r_200 = requests.Response()
        r_200.status_code = 200
        r_200._content = b"<DeviceInfo><model>DS-K1T673</model></DeviceInfo>"

        sess.request.side_effect = [r_401, r_200]
        res = _isapi_request("GET", "http://192.168.1.30:80/ISAPI/System/deviceInfo", "admin", "secret")

        self.assertEqual(res.status_code, 200)
        mock_sess_login.assert_called_once()

    @patch("core.hikvision_service.requests.Session")
    def test_fetch_logs_multimodel_identifiers_universal_pagination_and_dedup(self, mock_session_cls):
        from core.hikvision_service import fetch_logs_from_turnstile
        import requests

        dev = TurnstileDevice.objects.create(
            name="Universal Terminal",
            ip_address="192.168.1.99",
            port=80,
            username="admin",
            password="secret",
            direction="UNIVERSAL",
            is_active=True,
        )

        # Page 1: 30 ta yozuv (responseStatusStrg="OK" -> darhol to'xtashi kerak), turli ID turlari va attendanceStatus
        sess = MagicMock()
        mock_session_cls.return_value = sess

        batch_items = [
            {"employeeNoString": "201", "name": "Ali", "time": "2026-12-04T09:00:00+05:00", "attendanceStatus": "checkIn"},
            {"employeeNoString": "201", "name": "Ali", "time": "2026-12-04T18:00:00+05:00", "attendanceStatus": "checkOut"},
            {"employeeNo": 202, "name": "Vali", "time": "2026-12-04T09:05:00+05:00"},
            {"employeeNo": 202, "name": "Vali", "time": "2026-12-04T18:05:00+05:00"},
            {"cardNo": "99887766", "name": "Sardor", "time": "2026-12-04T09:10:00+05:00"},
        ]
        # 30 taga to'ldiramiz, responseStatusStrg="OK" pagination to'xtatishini tekshirish uchun
        for i in range(25):
            batch_items.append({
                "employeeNoString": str(300 + i),
                "name": f"User {i}",
                "time": f"2026-12-04T09:15:{i:02d}+05:00",
                "attendanceStatus": "checkIn",
            })

        resp = MagicMock(spec=requests.Response)
        resp.status_code = 200
        resp.json.return_value = {"AcsEvent": {"responseStatusStrg": "OK", "InfoList": batch_items}}
        sess.request.return_value = resp

        res1 = fetch_logs_from_turnstile(dev, days_back=1)
        self.assertIsNone(res1["error"])
        self.assertEqual(res1["found"], 30)
        self.assertEqual(res1["saved"], 30)
        self.assertEqual(sess.request.call_count, 1)  # OK statusida 2-sahifaga o'tmaydi

        ali_logs = list(AccessLog.objects.filter(employee__tab_number="201").order_by("timestamp"))
        self.assertEqual([l.action for l in ali_logs], ["KIRISH", "CHIQISH"])

        vali_logs = list(AccessLog.objects.filter(employee__tab_number="202").order_by("timestamp"))
        self.assertEqual([l.action for l in vali_logs], ["KIRISH", "CHIQISH"])

        self.assertTrue(Employee.objects.filter(tab_number="99887766").exists())

        # Qayta sinxronizatsiyada dublikat yozilmasligi kerak
        res2 = fetch_logs_from_turnstile(dev, days_back=1)
        self.assertEqual(res2["saved"], 0)
        self.assertEqual(res2["skipped"], 30)

    def test_turnstile_form_security_and_trim(self):
        self.client.force_login(self.admin_user)
        get_res = self.client.get(reverse("turnstile_device_create"))
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, 'autocomplete="new-password"')
        self.assertContains(get_res, "toggleTurnstilePassword")

        with patch("core.views.test_terminal_connection", return_value=(False, "Login yoki parol noto'g'ri (401)", {})):
            post_res = self.client.post(reverse("turnstile_device_create"), {
                "name": "Yangi Terminal",
                "ip_address": " 192.168.1.55 ",
                "port": 80,
                "username": " admin ",
                "password": "secret",
                "direction": "KIRISH",
                "door_number": 1,
                "is_active": True,
            })
            self.assertEqual(post_res.status_code, 302)
            dev = TurnstileDevice.objects.get(name="Yangi Terminal")
            self.assertEqual(dev.ip_address, "192.168.1.55")
            self.assertEqual(dev.username, "admin")

    @patch("core.hikvision_service.requests.Session")
    def test_empty_password_and_lock_cooldown_prevent_hammering(self, mock_session_cls):
        from core.hikvision_service import (
            clear_device_auth_cooldown,
            sync_all_turnstile_logs,
            test_terminal_connection,
        )
        import requests

        clear_device_auth_cooldown()
        # 1. Bo'sh parol umuman tarmoq so'rovi yubormasligi kerak
        ok, msg, _ = test_terminal_connection("192.168.1.10", "admin", "", 80)
        self.assertFalse(ok)
        self.assertIn("Parol kiritilmagan", msg)
        mock_session_cls.assert_not_called()

        # 2. 401 lock javobidan keyin background/list probe qayta so'rov yubormasdan kutishni ko'rsatadi
        sess = MagicMock()
        sess.cookies = {}
        sess.auth = None
        mock_session_cls.return_value = sess

        r_lock = requests.Response()
        r_lock.status_code = 401
        r_lock.headers["WWW-Authenticate"] = 'Digest realm="DS", qop="auth"'
        r_lock._content = b"<userCheck><subStatusCode>lock</subStatusCode><lockStatus>lock</lockStatus><unlockTime>1775</unlockTime></userCheck>"
        sess.request.return_value = r_lock

        ok1, msg1, _ = test_terminal_connection("192.168.1.88", "admin", "secret123", 80, respect_ip_lock=True)
        self.assertFalse(ok1)
        self.assertIn("1775s", msg1)
        self.assertEqual(sess.request.call_count, 1)

        # Ikkinchi passiv chaqiruv tarmoqqa bormaydi (Hikvision taymerini cho'zmaydi)
        ok2, msg2, _ = test_terminal_connection("192.168.1.88", "admin", "secret123", 80, respect_ip_lock=True)
        self.assertFalse(ok2)
        self.assertIn("bloklagan", msg2)
        self.assertEqual(sess.request.call_count, 1)

        TurnstileDevice.objects.create(
            name="Locked Terminal", ip_address="192.168.1.88", port=80, username="admin", password="secret123"
        )
        res_bg = sync_all_turnstile_logs(respect_cooldown=True)
        self.assertEqual(sess.request.call_count, 1)
        self.assertIn("bloklagan", res_bg["details"][0]["error"])

        clear_device_auth_cooldown("192.168.1.88", 80)
        clear_device_auth_cooldown()




