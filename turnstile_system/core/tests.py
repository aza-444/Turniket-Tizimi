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

    def test_smart_control_branding_and_default_password_flow(self):
        """Login sahifasida Smart Control brendi, admin123 majburiy almashtirish va keyin yashirilishi."""
        default_admin = User.objects.create_superuser("admin", "admin@example.com", "admin123")
        prof, _ = UserProfile.objects.get_or_create(user=default_admin)
        prof.role = UserProfile.ROLE_ADMIN
        prof.save()

        # 1. Parol hali admin123 bo'lsa login sahifasida dastlabki kirish ko'rinadi, IVMS-4200 yo'q
        login_res = self.client.get(reverse("login"))
        self.assertEqual(login_res.status_code, 200)
        self.assertContains(login_res, "Smart Control")
        self.assertContains(login_res, "@Aziz_555")
        self.assertContains(login_res, "+998 94 002 14 44")
        self.assertContains(login_res, "admin123")
        self.assertNotContains(login_res, "IVMS-4200")
        self.assertNotContains(login_res, "hr_manager")
        self.assertNotContains(login_res, "security_guard")

        # 2. admin123 bilan kirganda parolni almashtirish sahifasiga majburiy yo'naltiriladi
        post_login = self.client.post(reverse("login"), {"username": "admin", "password": "admin123"})
        self.assertEqual(post_login.status_code, 302)
        self.assertIn("/change-password/", post_login.url)

        # 3. Parolni o'zgartirmasdan /reports/ ga kirishga ruxsat yo'q
        rep_blocked = self.client.get(reverse("reports"))
        self.assertEqual(rep_blocked.status_code, 302)
        self.assertIn("/change-password/", rep_blocked.url)

        # 4. Yana admin123 qo'yishga urinish rad etiladi
        bad_pwd = self.client.post(reverse("change_password"), {
            "current_password": "admin123",
            "new_password": "admin123",
            "confirm_password": "admin123",
        })
        self.assertEqual(bad_pwd.status_code, 200)
        default_admin.refresh_from_db()
        self.assertTrue(default_admin.profile.must_change_password)

        # 5. Yangi xavfsiz parol qo'ygach dashboardga o'tadi va login sahifasida admin123 ko'rinmaydi
        good_pwd = self.client.post(reverse("change_password"), {
            "current_password": "admin123",
            "new_password": "MySecretPassword!2026",
            "confirm_password": "MySecretPassword!2026",
        })
        self.assertEqual(good_pwd.status_code, 302)
        self.assertEqual(good_pwd.url, reverse("dashboard"))

        default_admin.refresh_from_db()
        self.assertFalse(default_admin.profile.must_change_password)
        self.assertEqual(self.client.get(reverse("reports")).status_code, 200)

        self.client.logout()
        login_after = self.client.get(reverse("login"))
        self.assertEqual(login_after.status_code, 200)
        self.assertNotContains(login_after, "admin123")

    def test_calendar_available_dates_json_in_context(self):
        """Hisobot, jurnal va xodim sahifalarida ma'lumot bor sanalar JSON ko'rinishida uzatilishi."""
        tz = timezone.get_current_timezone()
        dt1 = timezone.make_aware(datetime(2026, 12, 5, 9, 0, 0), tz)
        dt2 = timezone.make_aware(datetime(2026, 12, 5, 18, 0, 0), tz)
        AccessLog.objects.create(employee=self.employee, action="KIRISH", timestamp=dt1)
        AccessLog.objects.create(employee=self.employee, action="CHIQISH", timestamp=dt2)

        self.client.force_login(self.admin_user)
        for url in (
            reverse("reports"),
            reverse("access_log_list"),
            reverse("employee_detail", kwargs={"pk": self.employee.id}),
            reverse("attendance_edit", kwargs={"pk": self.employee.id}),
        ):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200)
            dates_map = json.loads(res.context["available_dates_json"])
            self.assertEqual(dates_map.get("2026-12-05"), 2)

    def test_turniket_monitor_not_frozen_and_accepts_tab_number(self):
        """Turniket Monitor sahifasida .scan-card CSS, getCookie borligi va tabel № ('200') skaneri ishlashi."""
        emp200 = Employee.objects.create(
            tab_number="200",
            full_name="Monitor Test Xodim",
            department=self.department,
            card_uid="CARD_200",
            is_active=True,
        )
        self.client.force_login(self.admin_user)
        page_res = self.client.get(reverse("turnstile_page"))
        self.assertEqual(page_res.status_code, 200)
        self.assertContains(page_res, ".scan-card")
        self.assertContains(page_res, "function getCookie")

        scan_res = self.client.post(
            reverse("scan_card"),
            data=json.dumps({"card_uid": "200"}),
            content_type="application/json",
        )
        self.assertEqual(scan_res.status_code, 200)
        data = scan_res.json()
        self.assertTrue(data["success"])
        self.assertEqual(data["employee"]["id"], emp200.id)
        self.assertEqual(data["action"], "KIRISH")

    def test_holidays_leaves_and_6_day_schedule_in_reports(self):
        """6/1 ish jadvali, bayram kunlari va xodim ta'tillari hisobotda to'g'ri ayrilishi."""
        from core.models import WorkSchedule, Holiday, EmployeeLeave
        from core.attendance_calculator import calculate_employee_attendance_report

        sch_6_1 = WorkSchedule.objects.create(
            name="6/1 Jadval",
            work_days="0,1,2,3,4,5",
        )
        self.employee.schedule = sch_6_1
        self.employee.save()

        # 2026-12-07 (Du) -> kelgan; 2026-12-08 (Se) -> bayram; 2026-12-09 (Cho) -> ta'til;
        # 2026-12-10..12 (Pa, Ju, Sha) -> 3 kun kelmagan.
        tz = timezone.get_current_timezone()
        AccessLog.objects.create(
            employee=self.employee,
            action="KIRISH",
            timestamp=timezone.make_aware(datetime(2026, 12, 7, 8, 55), tz),
        )
        AccessLog.objects.create(
            employee=self.employee,
            action="CHIQISH",
            timestamp=timezone.make_aware(datetime(2026, 12, 7, 18, 5), tz),
        )
        Holiday.objects.create(date=date(2026, 12, 8), name="Konstitutsiya kuni")
        EmployeeLeave.objects.create(
            employee=self.employee,
            leave_type="TATIL",
            start_date=date(2026, 12, 9),
            end_date=date(2026, 12, 9),
        )

        rep = calculate_employee_attendance_report(self.employee, date(2026, 12, 7), date(2026, 12, 12))
        self.assertEqual(rep["planned_work_days"], 5)  # 6 kun (Du-Sha) minus 1 bayram = 5
        self.assertEqual(rep["work_days"], 1)
        self.assertEqual(rep["leave_days"], 1)
        self.assertEqual(rep["absent_days"], 3)

    def test_organization_dual_logo_and_settings_page(self):
        """Asosiy Smart Control logo yonida mijoz tashkiloti nomi va logotipi chiqishi."""
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core.models import OrganizationSettings

        self.client.force_login(self.admin_user)
        png_1x1 = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00"
            b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        logo_file = SimpleUploadedFile("client_logo.png", png_1x1, content_type="image/png")
        res = self.client.post(reverse("organization_settings"), {
            "company_name": "Yangi Zavod MChJ",
            "phone": "+998 71 200 00 00",
            "address": "Toshkent",
            "logo": logo_file,
        })
        self.assertEqual(res.status_code, 302)
        org = OrganizationSettings.get_solo()
        self.assertEqual(org.company_name, "Yangi Zavod MChJ")

        logo_resp = self.client.get(reverse("organization_logo"))
        self.assertEqual(logo_resp.status_code, 200)
        logo_resp.close()

        dash = self.client.get(reverse("dashboard"))
        self.assertContains(dash, "Smart Control")
        self.assertContains(dash, "Yangi Zavod MChJ")
        self.assertContains(dash, reverse("organization_logo"))

        # Faylni testdan keyin tozalash
        if org.logo:
            org.logo.delete(save=False)

    def test_database_backup_to_custom_folder_and_download(self):
        """Tanlangan papkaga zaxira nusxa olish, ro'yxatdan ko'rish va yuklab olish."""
        import sqlite3
        import tempfile
        from pathlib import Path
        from core.models import BackupSettings
        from core.backup_service import create_database_backup, list_backup_files

        with tempfile.TemporaryDirectory() as tmpdir:
            src_file = Path(tmpdir) / "test_src.sqlite3"
            c = sqlite3.connect(str(src_file))
            c.execute("CREATE TABLE demo (id INTEGER PRIMARY KEY, val TEXT)")
            c.execute("INSERT INTO demo (val) VALUES ('smart_control')")
            c.commit()
            c.close()

            backup_folder = Path(tmpdir) / "my_backups"
            cfg = BackupSettings.get_solo()
            cfg.backup_dir = str(backup_folder)
            cfg.keep_count = 3
            cfg.save()

            ok, msg, bpath = create_database_backup(cfg, send_telegram=False, source_db_path=src_file)
            self.assertTrue(ok, msg)
            self.assertIsNotNone(bpath)
            self.assertTrue(bpath.exists())

            files = list_backup_files(cfg)
            self.assertEqual(len(files), 1)

            self.client.force_login(self.admin_user)
            dl = self.client.get(reverse("backup_download", kwargs={"filename": bpath.name}))
            self.assertEqual(dl.status_code, 200)
            dl.close()

    @patch("core.telegram_service._telegram_api_request", return_value=(True, {"ok": True}, ""))
    @patch("core.views.fetch_employee_face_photo", return_value=b"\xff\xd8\xff\xe0TESTJPEG\xff\xd9")
    def test_daily_telegram_report_and_employee_photo_endpoint(self, mock_face, mock_tg):
        """Kunlik Telegram xulosa hisoboti va xodim rasmi endpointi ishlashi."""
        from core.models import TelegramBotSettings
        from core.telegram_service import send_daily_summary_report

        tg_cfg = TelegramBotSettings.get_solo()
        tg_cfg.is_enabled = True
        tg_cfg.bot_token = "123456:TESTTOKEN"
        tg_cfg.chat_ids = "-100999888777"
        tg_cfg.daily_report_enabled = True
        tg_cfg.save()

        ok, msg = send_daily_summary_report(force=True)
        self.assertTrue(ok, msg)
        mock_tg.assert_called()

        self.client.force_login(self.admin_user)
        photo_res = self.client.get(reverse("employee_photo", kwargs={"pk": self.employee.id}))
        self.assertEqual(photo_res.status_code, 200)
        self.assertEqual(photo_res["Content-Type"], "image/jpeg")
        self.employee.refresh_from_db()
        if self.employee.photo:
            self.employee.photo.delete(save=False)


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

        today_iso = timezone.localtime(timezone.now()).strftime("%Y-%m-%d")
        batch_items = [
            {"employeeNoString": "201", "name": "Ali", "time": f"{today_iso}T09:00:00+05:00", "attendanceStatus": "checkIn"},
            {"employeeNoString": "201", "name": "Ali", "time": f"{today_iso}T18:00:00+05:00", "attendanceStatus": "checkOut"},
            {"employeeNo": 202, "name": "Vali", "time": f"{today_iso}T09:05:00+05:00"},
            {"employeeNo": 202, "name": "Vali", "time": f"{today_iso}T18:05:00+05:00"},
            {"cardNo": "99887766", "name": "Sardor", "time": f"{today_iso}T09:10:00+05:00"},
        ]
        # 30 taga to'ldiramiz, responseStatusStrg="OK" pagination to'xtatishini tekshirish uchun
        for i in range(25):
            batch_items.append({
                "employeeNoString": str(300 + i),
                "name": f"User {i}",
                "time": f"{today_iso}T09:15:{i:02d}+05:00",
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





