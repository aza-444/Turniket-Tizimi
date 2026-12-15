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

        test_day = date(2025, 11, 20)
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
        self.assertNotContains(login_res, "Aziz B")
        self.assertNotContains(login_res, "@Aziz_555")
        self.assertNotContains(login_res, "+998 94 002 14 44")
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
        dt1 = timezone.make_aware(datetime(2025, 12, 5, 9, 0, 0), tz)
        dt2 = timezone.make_aware(datetime(2025, 12, 5, 18, 0, 0), tz)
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
            self.assertEqual(dates_map.get("2025-12-05"), 2)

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

        # 2025-12-08 (Du) -> kelgan; 2025-12-09 (Se) -> bayram; 2025-12-10 (Cho) -> ta'til;
        # 2025-12-11..13 (Pa, Ju, Sha) -> 3 kun kelmagan.
        tz = timezone.get_current_timezone()
        AccessLog.objects.create(
            employee=self.employee,
            action="KIRISH",
            timestamp=timezone.make_aware(datetime(2025, 12, 8, 8, 55), tz),
        )
        AccessLog.objects.create(
            employee=self.employee,
            action="CHIQISH",
            timestamp=timezone.make_aware(datetime(2025, 12, 8, 18, 5), tz),
        )
        Holiday.objects.create(date=date(2025, 12, 9), name="Konstitutsiya kuni")
        EmployeeLeave.objects.create(
            employee=self.employee,
            leave_type="TATIL",
            start_date=date(2025, 12, 10),
            end_date=date(2025, 12, 10),
        )

        rep = calculate_employee_attendance_report(self.employee, date(2025, 12, 8), date(2025, 12, 13))
        self.assertEqual(rep["planned_work_days"], 5)  # 6 kun (Du-Sha) minus 1 bayram = 5
        self.assertEqual(rep["work_days"], 1)
        self.assertEqual(rep["leave_days"], 1)
        self.assertEqual(rep["absent_days"], 3)

    def test_organization_logo_feature_removed(self):
        """Tashkilot & Logo bo'limi to'liq olib tashlanganligi va web/eksport faqat Smart Control brendi bilan ishlashi."""
        import io
        from openpyxl import load_workbook

        self.client.force_login(self.admin_user)

        self.assertEqual(self.client.get("/settings/organization/").status_code, 404)
        self.assertEqual(self.client.get("/organization/logo/").status_code, 404)

        dash = self.client.get(reverse("dashboard"))
        self.assertEqual(dash.status_code, 200)
        self.assertContains(dash, "Smart Control")
        self.assertNotContains(dash, "/settings/organization/")
        self.assertNotContains(dash, "Tashkilot &amp; Logo")

        for xl_url in (
            reverse("reports_export_excel") + "?start_date=2025-11-01&end_date=2025-11-05",
            reverse("timesheet_t13_export_excel") + "?month=2025-11",
            reverse("access_logs_export_excel"),
        ):
            xl_res = self.client.get(xl_url)
            self.assertEqual(xl_res.status_code, 200)
            wb = load_workbook(io.BytesIO(xl_res.content))
            ws = wb.active
            self.assertEqual(len(getattr(ws, "_images", [])), 0)

        for pdf_url in (
            reverse("reports_export_pdf") + "?start_date=2025-11-01&end_date=2025-11-05",
            reverse("timesheet_t13_export_pdf") + "?month=2025-11",
            reverse("access_logs_export_pdf"),
        ):
            pdf_res = self.client.get(pdf_url)
            self.assertEqual(pdf_res.status_code, 200)
            self.assertEqual(pdf_res["Content-Type"], "application/pdf")

        self.client.logout()
        login_res = self.client.get(reverse("login"))
        self.assertContains(login_res, "Smart Control")
        self.assertNotContains(login_res, "/organization/logo/")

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


class SmartControlV2FeaturesTests(TestCase):
    """Smart Control v2.0 (1-7) yangi funksiyalar testi."""

    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_superuser(
            username="v2_admin", password="StrongPassword!1", email="v2@test.com"
        )
        UserProfile.objects.update_or_create(
            user=self.admin_user,
            defaults={"role": UserProfile.ROLE_ADMIN, "must_change_password": False},
        )
        self.dept = Department.objects.create(name="Ishlab chiqarish")
        self.emp = Employee.objects.create(
            tab_number="501",
            full_name="Karimov Dilshod",
            department=self.dept,
            card_uid="88776655",
            is_active=True,
            salary_type="MONTHLY",
            base_salary=6000000,
            late_penalty_per_min=1000,
            overtime_multiplier=1.5,
        )

    @patch("core.hikvision_service._isapi_request")
    def test_hikvision_employee_push_and_delete(self, mock_isapi):
        """1. Xodimni turniketga yuborish (ISAPI) va o'chirish."""
        import requests
        from core.hikvision_service import push_employee_to_all_turnstiles, delete_employee_from_all_turnstiles

        ok_resp = requests.Response()
        ok_resp.status_code = 200
        ok_resp._content = b'{"statusCode": 1, "statusString": "OK"}'
        mock_isapi.return_value = ok_resp

        TurnstileDevice.objects.create(
            name="Kirish 1", ip_address="192.168.1.10", port=80, username="admin", password="123", is_active=True
        )
        push_res = push_employee_to_all_turnstiles(self.emp)
        self.assertEqual(push_res["success"], 1)
        self.assertTrue(push_res["details"][0]["card_synced"])

        self.client.force_login(self.admin_user)
        resp = self.client.post(reverse("employee_push_turnstiles", kwargs={"pk": self.emp.id}))
        self.assertEqual(resp.status_code, 302)

        del_res = delete_employee_from_all_turnstiles("501")
        self.assertEqual(del_res["success"], 1)

    def test_dashboard_clickable_stat_lists(self):
        """2. Dashboard kartochkalarini bosganda chiqadigan jonli xodim ro'yxatlari."""
        now_local = timezone.localtime(timezone.now())
        AccessLog.objects.create(employee=self.emp, action="KIRISH", timestamp=now_local)

        self.client.force_login(self.admin_user)
        res = self.client.get(reverse("dashboard"))
        self.assertEqual(res.status_code, 200)
        lists = json.loads(res.context["dashboard_lists_json"])
        self.assertEqual(len(lists["all"]), 1)
        self.assertEqual(len(lists["present"]), 1)
        self.assertEqual(len(lists["inside"]), 1)
        self.assertEqual(lists["present"][0]["tab_number"], "501")

    def test_t13_timesheet_payroll_and_exports(self):
        """3. Oylik T-13 buxgalteriya tabeli, maosh hisobi va Excel/PDF eksport."""
        from core.attendance_calculator import build_monthly_timesheet_t13

        d = date(2025, 11, 3)  # Dushanba
        tz = timezone.get_current_timezone()
        AccessLog.objects.create(
            employee=self.emp,
            action="KIRISH",
            timestamp=timezone.make_aware(datetime.combine(d, time(9, 30)), tz),  # +30 min kechikish
        )
        AccessLog.objects.create(
            employee=self.emp,
            action="CHIQISH",
            timestamp=timezone.make_aware(datetime.combine(d, time(18, 0)), tz),
        )

        data = build_monthly_timesheet_t13([self.emp], 2025, 11)
        self.assertEqual(data["num_days"], 30)
        row = data["rows"][0]
        self.assertEqual(row["report"]["work_days"], 1)
        self.assertEqual(row["payroll"]["total_late_minutes"], 30)
        self.assertEqual(row["payroll"]["penalty_amount"], 30000)

        self.client.force_login(self.admin_user)
        self.assertEqual(self.client.get(reverse("timesheet_t13") + "?month=2025-11").status_code, 200)
        xl = self.client.get(reverse("timesheet_t13_export_excel") + "?month=2025-11")
        self.assertEqual(xl.status_code, 200)
        self.assertIn("spreadsheetml", xl["Content-Type"])
        pdf = self.client.get(reverse("timesheet_t13_export_pdf") + "?month=2025-11")
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf["Content-Type"], "application/pdf")

    def test_night_shift_and_rotating_2_2_schedule(self):
        """4. Tungi smena (20:00-08:00) va 2/2 almashinuvchan jadval hisobi."""
        from core.models import WorkSchedule
        from core.attendance_calculator import calculate_employee_attendance_report

        anchor = date(2025, 11, 1)
        night_sch = WorkSchedule.objects.create(
            name="Tungi 2/2",
            work_start=time(20, 0),
            work_end=time(8, 0),
            lunch_start=time(1, 0),
            lunch_end=time(2, 0),
            is_night_shift=True,
            shift_pattern="ROT_2_2",
            pattern_anchor_date=anchor,
        )
        self.assertTrue(night_sch.is_working_day(date(2025, 11, 1)))
        self.assertTrue(night_sch.is_working_day(date(2025, 11, 2)))
        self.assertFalse(night_sch.is_working_day(date(2025, 11, 3)))
        self.assertFalse(night_sch.is_working_day(date(2025, 11, 4)))
        self.assertTrue(night_sch.is_working_day(date(2025, 11, 5)))
        self.assertEqual(night_sch.total_work_hours, 11.0)

        night_emp = Employee.objects.create(
            tab_number="502", full_name="Tungi Xodim", schedule=night_sch, card_uid="502502"
        )
        tz = timezone.get_current_timezone()
        AccessLog.objects.create(
            employee=night_emp, action="KIRISH", timestamp=timezone.make_aware(datetime(2025, 11, 1, 20, 5), tz)
        )
        AccessLog.objects.create(
            employee=night_emp, action="CHIQISH", timestamp=timezone.make_aware(datetime(2025, 11, 2, 8, 5), tz)
        )
        rep = calculate_employee_attendance_report(night_emp, date(2025, 11, 1), date(2025, 11, 4))
        self.assertEqual(rep["work_days"], 1)
        self.assertEqual(rep["late_days"], 0)
        self.assertEqual(rep["total_hours"], "11:00")

    def test_audit_log_recorded_and_list_view(self):
        """5. Audit jurnali yozilishi va ko'rinishi."""
        from core.models import AuditLog

        self.client.force_login(self.admin_user)
        res = self.client.post(
            reverse("attendance_add", kwargs={"pk": self.emp.id}),
            {"action": "KIRISH", "timestamp": "2025-11-05T09:05", "note": "Audit test", "redirect_date": "2025-11-05"},
        )
        self.assertEqual(res.status_code, 302)
        self.assertTrue(AuditLog.objects.filter(model_name="AccessLog", action="CREATE").exists())

        list_res = self.client.get(reverse("audit_log_list"))
        self.assertEqual(list_res.status_code, 200)
        self.assertContains(list_res, "v2_admin")

    def test_license_trial_expiry_and_hwid_activation(self):
        """6. 14 kunlik sinov muddati tugashi, HWID litsenziya yaratish va faollashtirish."""
        import io
        from django.core.management import call_command
        from core.models import LicenseSettings
        from core.license_service import get_machine_hwid, generate_license_key, get_current_license_status

        lic = LicenseSettings.get_solo()
        lic.installed_at = timezone.now() - timedelta(days=20)
        lic.is_active = False
        lic.save()

        self.client.force_login(self.admin_user)
        blocked_res = self.client.get(reverse("employee_list"))
        self.assertRedirects(blocked_res, reverse("license_settings"))

        out = io.StringIO()
        call_command("generate_license", hwid=get_machine_hwid(), to="Test Zavod", stdout=out)
        gen_key = out.getvalue().strip()
        self.assertTrue(gen_key.startswith("SC1."))

        act_res = self.client.post(reverse("license_settings"), {"license_key": gen_key})
        self.assertEqual(act_res.status_code, 302)
        self.assertEqual(get_current_license_status()["mode"], "LICENSED")
        self.assertEqual(self.client.get(reverse("employee_list")).status_code, 200)

    @patch("core.update_service.requests.get")
    def test_system_update_checker_mock(self, mock_get):
        """7. Avto-yangilanish tekshiruvi GitHub Releases mock bilan."""
        import requests
        from core.update_service import check_for_updates

        r = requests.Response()
        r.status_code = 200
        r._content = json.dumps({
            "tag_name": "v2.5.0",
            "name": "Smart Control v2.5.0",
            "body": "Yangi imkoniyatlar",
            "html_url": "https://github.com/aza-444/Turniket-Tizimi/releases/tag/v2.5.0",
            "published_at": "2026-12-12T10:00:00Z",
            "assets": [{"name": "TurniketTizimi_Setup.exe", "size": 26214400, "browser_download_url": "https://example.com/setup.exe"}],
        }).encode("utf-8")
        mock_get.return_value = r

        info = check_for_updates()
        self.assertTrue(info["ok"])
        self.assertTrue(info["has_update"])
        self.assertEqual(info["latest_version"], "2.5.0")

        self.client.force_login(self.admin_user)
        res = self.client.post(reverse("system_update"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "v2.5.0")

    def test_report_variants_daily_matrix_discipline_and_exports(self):
        """Hisobotning 4 ta varianti (summary, daily_detail, daily_matrix, late_absent) + Excel/PDF."""
        tz = timezone.get_current_timezone()
        d1 = date(2025, 11, 3)  # Du - vaqtida kelgan
        d2 = date(2025, 11, 4)  # Se - kechikkan (+25 daqiqa)
        AccessLog.objects.create(
            employee=self.emp, action="KIRISH", timestamp=timezone.make_aware(datetime.combine(d1, time(8, 55, 10)), tz)
        )
        AccessLog.objects.create(
            employee=self.emp, action="CHIQISH", timestamp=timezone.make_aware(datetime.combine(d1, time(18, 4, 20)), tz)
        )
        AccessLog.objects.create(
            employee=self.emp, action="KIRISH", timestamp=timezone.make_aware(datetime.combine(d2, time(9, 25, 30)), tz)
        )
        AccessLog.objects.create(
            employee=self.emp, action="CHIQISH", timestamp=timezone.make_aware(datetime.combine(d2, time(18, 10, 40)), tz)
        )

        self.client.force_login(self.admin_user)
        base_qs = "?start_date=2025-11-03&end_date=2025-11-05"

        # 1. Summary
        r_sum = self.client.get(reverse("reports") + base_qs + "&report_type=summary")
        self.assertEqual(r_sum.status_code, 200)

        # 2. Kunlik kirish-chiqish (exact HH:MM:SS)
        r_daily = self.client.get(reverse("reports") + base_qs + "&report_type=daily_detail")
        self.assertEqual(r_daily.status_code, 200)
        self.assertContains(r_daily, "08:55:10")
        self.assertContains(r_daily, "18:04:20")
        self.assertContains(r_daily, "09:25:30")
        self.assertContains(r_daily, "18:10:40")

        # 3. Kunlik matritsa (HH:MM)
        r_matrix = self.client.get(reverse("reports") + base_qs + "&report_type=daily_matrix")
        self.assertEqual(r_matrix.status_code, 200)
        self.assertContains(r_matrix, "08:55")
        self.assertContains(r_matrix, "18:04")

        # 4. Intizom (faqat kechikish/kelmagan)
        r_disc = self.client.get(reverse("reports") + base_qs + "&report_type=late_absent")
        self.assertEqual(r_disc.status_code, 200)
        self.assertContains(r_disc, "09:25:30")
        self.assertNotContains(r_disc, "08:55:10")

        # Excel & PDF exports for new variants
        for rt in ("summary", "daily_detail", "daily_matrix", "late_absent"):
            xl = self.client.get(reverse("reports_export_excel") + base_qs + f"&report_type={rt}")
            self.assertEqual(xl.status_code, 200)
            self.assertIn("spreadsheetml", xl["Content-Type"])
            pdf = self.client.get(reverse("reports_export_pdf") + base_qs + f"&report_type={rt}")
            self.assertEqual(pdf.status_code, 200)
            self.assertEqual(pdf["Content-Type"], "application/pdf")

    def test_alfa_savdo_removed_and_russian_translations(self):
        """Alfa Savdo olib tashlanganligi hamda barcha sahifalar RU tilida to'liq tarjima qilinishi."""
        tz = timezone.get_current_timezone()
        AccessLog.objects.create(
            employee=self.emp, action="KIRISH", timestamp=timezone.make_aware(datetime.combine(timezone.localdate(), time(9, 0)), tz)
        )

        self.client.force_login(self.admin_user)
        self.client.get(reverse("set_language") + "?lang=ru")

        r_dash = self.client.get(reverse("dashboard"))
        self.assertNotContains(r_dash, "Alfa Savdo")
        self.assertContains(r_dash, "Smart Control")

        r_hol = self.client.get(reverse("holidays_leaves"))
        self.assertContains(r_hol, "Добавить праздник")
        self.assertContains(r_hol, "Список отпусков и больничных")

        r_emp = self.client.get(reverse("employee_detail", kwargs={"pk": self.emp.id}))
        self.assertContains(r_emp, "Обновить фото")
        self.assertContains(r_emp, "Посещаемость за 30 дней")

    def test_name_ru_crud_and_full_ru_pages(self):
        """UZ/RU lug'at pariteti, barcha sahifalar RU tarjimasi va name_ru kiritilishi/ko'rinishi."""
        from core.models import Department, WorkSchedule, TurnstileDevice
        from core.translations import TRANSLATIONS

        self.assertEqual(set(TRANSLATIONS["uz"].keys()), set(TRANSLATIONS["ru"].keys()))

        self.client.force_login(self.admin_user)
        # Department, WorkSchedule, TurnstileDevice with name_ru
        r_dept = self.client.post(reverse("department_create"), {"name": "Moliya", "name_ru": "Финансы"})
        self.assertEqual(r_dept.status_code, 302)
        dept = Department.objects.get(name="Moliya")
        self.assertEqual(dept.name_ru, "Финансы")
        self.assertEqual(dept.display_name("uz"), "Moliya")
        self.assertEqual(dept.display_name("ru"), "Финансы")

        sch = WorkSchedule.objects.create(name="Kunduzgi", name_ru="Дневная смена")
        self.assertEqual(sch.display_name("ru"), "Дневная смена")

        dev = TurnstileDevice.objects.create(
            name="Asosiy kirish",
            name_ru="Главный вход",
            ip_address="192.168.99.55",
            port=80,
            username="admin",
            password="secret12",
            direction="KIRISH",
        )
        self.assertEqual(dev.display_name("ru"), "Главный вход")

        self.client.get(reverse("set_language") + "?lang=ru")

        r_depts = self.client.get(reverse("department_list"))
        self.assertContains(r_depts, "Финансы")
        self.assertContains(r_depts, "Название на русском (необязательно)")

        r_schs = self.client.get(reverse("work_schedule_list"))
        self.assertContains(r_schs, "Дневная смена")

        with patch("core.views.test_terminal_connection", return_value=(True, "Aloqa mavjud (200 OK)", {"model": "DS-K1T671M", "serialNumber": "SN-TEST-01"})):
            r_ts = self.client.get(reverse("turnstile_device_list"))
            self.assertContains(r_ts, "Главный вход")
            self.assertContains(r_ts, "Пароль:")
            self.assertContains(r_ts, "симв.")
            self.assertContains(r_ts, "Связь установлена (200 OK)")
            self.assertNotContains(r_ts, "Aloqa mavjud (200 OK)")

        # Reports (matrix & daily_detail)
        r_mat = self.client.get(reverse("reports") + "?report_type=daily_matrix")
        self.assertEqual(r_mat.status_code, 200)
        self.assertContains(r_mat, "Пришли:")
        self.assertContains(r_mat, "Отсутствуют:")
        self.assertContains(r_mat, "Приш.")
        self.assertContains(r_mat, "Опозд.")
        self.assertContains(r_mat, "Часы")
        self.assertNotContains(r_mat, "Kelgan:")
        self.assertNotContains(r_mat, "Kelmagan:")

        r_det = self.client.get(reverse("reports") + "?report_type=daily_detail")
        self.assertContains(r_det, "Время прихода")
        self.assertContains(r_det, "Статус")
        self.assertNotContains(r_det, "Kelish vaqti")

        # T-13, Org, Backup, Telegram, Audit, License in RU
        r_t13 = self.client.get(reverse("timesheet_t13"))
        self.assertContains(r_t13, "Ежемесячный бухгалтерский табель Т-13")
        self.assertContains(r_t13, "ИТОГО")
        self.assertContains(r_t13, "Штрафы / Сверхурочные")
        self.assertContains(r_t13, "Фонд оплаты труда")
        self.assertNotContains(r_t13, "Jarima / OT haq")

        r_bak = self.client.get(reverse("backup_settings"))
        self.assertContains(r_bak, "Место хранения и расписание копирования")
        self.assertNotContains(r_bak, "Zaxira saqlash joyi va jadvali")

        r_tg = self.client.get(reverse("telegram_settings"))
        self.assertContains(r_tg, "Включить Telegram-уведомления")
        self.assertNotContains(r_tg, "Telegram xabarnomalarini yoqish")

        r_aud = self.client.get(reverse("audit_log_list"))
        self.assertContains(r_aud, "Пользователь")
        self.assertNotContains(r_aud, "Foydalanuvchi")

        r_lic = self.client.get(reverse("license_settings"))
        self.assertContains(r_lic, "Статус лицензии")
        self.assertContains(r_lic, "Организация / Срок:")
        self.assertNotContains(r_lic, "Tashkilot / Muddat:")

        # Switch back to UZ and check dept shows UZ name
        self.client.get(reverse("set_language") + "?lang=uz")
        r_depts_uz = self.client.get(reverse("department_list"))
        self.assertContains(r_depts_uz, "Moliya")

    @patch("core.hikvision_service.fetch_event_photo_from_device", return_value=b"\xff\xd8\xff\xe0MOCKJPG\xff\xd9")
    @patch("core.telegram_service._telegram_api_request", return_value=(True, {"ok": True}, ""))
    @patch("core.hikvision_service._session_isapi_call")
    def test_unknown_person_detection_and_telegram_alert(self, mock_isapi, mock_tg, mock_photo):
        """Turniketdan bazada yo'q noma'lum shaxs o'tganda rasm bilan Telegramga yuborilishi."""
        import requests
        from core.models import TelegramBotSettings, UnknownAccessEvent
        from core.hikvision_service import fetch_logs_from_turnstile
        from core.telegram_service import _dispatch_unknown_events_sync

        tg = TelegramBotSettings.get_solo()
        tg.is_enabled = True
        tg.bot_token = "123456:UNKNOWNTEST"
        tg.chat_ids = "-100111222333"
        tg.notify_unknown_persons = True
        tg.send_photo = True
        tg.save()

        dev = TurnstileDevice.objects.create(
            name="Kirish 1", ip_address="192.168.1.10", port=80, username="admin", password="123"
        )
        now_dt = timezone.localtime(timezone.now())
        resp = requests.Response()
        resp.status_code = 200
        resp._content = json.dumps({
            "AcsEvent": {
                "responseStatusStrg": "OK",
                "InfoList": [
                    {
                        "time": now_dt.isoformat(timespec="seconds"),
                        "minor": 22,  # Door Locked — begona shaxs hisoblanmasligi kerak!
                        "cardNo": "",
                    },
                    {
                        "time": now_dt.isoformat(timespec="seconds"),
                        "minor": 76,
                        "cardNo": "",
                        "pictureURL": "/ISAPI/Streaming/channels/1/picture?snapShotImageID=999",
                    },
                ],
            }
        }).encode("utf-8")
        mock_isapi.return_value = resp

        emp_before = Employee.objects.count()
        res = fetch_logs_from_turnstile(dev, start_override=now_dt - timedelta(minutes=1), end_override=now_dt + timedelta(minutes=1))
        self.assertEqual(res["saved"], 1)
        self.assertEqual(Employee.objects.count(), emp_before)  # begona shaxs xodim sifatida qo'shilmaydi
        self.assertEqual(UnknownAccessEvent.objects.count(), 1)
        self.assertFalse(UnknownAccessEvent.objects.filter(event_minor=22).exists())
        sent_cond = mock_isapi.call_args_list[0][1]["json"]["AcsEventCond"]
        self.assertTrue(sent_cond.get("picEnable"))

        ev = UnknownAccessEvent.objects.first()
        self.assertIsNotNone(ev)
        self.assertEqual(ev.event_minor, 76)

        _dispatch_unknown_events_sync(
            [ev.id],
            enforce_recency=False,
            photo_bytes_map={ev.id: b"\xff\xd8\xff\xe0SESSIONJPG\xff\xd9"},
        )
        ev.refresh_from_db()
        self.assertTrue(ev.notified_telegram)
        mock_tg.assert_called()
        self.assertEqual(mock_tg.call_args[0][1], "sendPhoto")

        # Turniket Monitor orqali topilmagan karta skanerlanganda ham yoziladi
        self.client.force_login(self.admin_user)
        scan_r = self.client.post(
            reverse("scan_card"),
            data=json.dumps({"card_uid": "UNKNOWN999"}),
            content_type="application/json",
        )
        self.assertEqual(scan_r.status_code, 200)
        self.assertTrue(UnknownAccessEvent.objects.filter(card_no="UNKNOWN999").exists())

    def test_t13_upgrade_halves_totals_and_inline_salary(self):
        """T-13 yarim oylik (1-15/16-31), JAMI qatori va modal orqali maoshni tezkor tahrirlash."""
        from core.attendance_calculator import build_monthly_timesheet_t13

        tz = timezone.get_current_timezone()
        d1 = date(2025, 11, 3)   # 1-15
        d2 = date(2025, 11, 18)  # 16-30
        for d in (d1, d2):
            AccessLog.objects.create(employee=self.emp, action="KIRISH", timestamp=timezone.make_aware(datetime.combine(d, time(9, 0)), tz))
            AccessLog.objects.create(employee=self.emp, action="CHIQISH", timestamp=timezone.make_aware(datetime.combine(d, time(18, 0)), tz))

        data = build_monthly_timesheet_t13([self.emp], 2025, 11, lang="uz")
        row = data["rows"][0]
        self.assertEqual(row["half1_days"], 1)
        self.assertEqual(row["half2_days"], 1)
        self.assertEqual(data["totals"]["work_days"], 2)

        self.client.force_login(self.admin_user)
        upd = self.client.post(
            reverse("timesheet_t13_update_salary", kwargs={"pk": self.emp.id}),
            {
                "salary_type": "HOURLY",
                "base_salary": "50000",
                "late_penalty_per_min": "500",
                "overtime_multiplier": "2.0",
                "month": "2025-11",
            },
        )
        self.assertEqual(upd.status_code, 302)
        self.emp.refresh_from_db()
        self.assertEqual(self.emp.salary_type, "HOURLY")
        self.assertEqual(int(self.emp.base_salary), 50000)

        xl = self.client.get(reverse("timesheet_t13_export_excel") + "?month=2025-11")
        self.assertEqual(xl.status_code, 200)
        pdf = self.client.get(reverse("timesheet_t13_export_pdf") + "?month=2025-11")
        self.assertEqual(pdf.status_code, 200)

    def test_standalone_license_keygen_script(self):
        """Tashqi license_keygen.py generatori yaratgan kalit tizim tomonidan qabul qilinishi."""
        import importlib.util
        from pathlib import Path
        from core.license_service import get_machine_hwid, verify_license_key

        keygen_path = Path(__file__).resolve().parent.parent.parent / "license_keygen.py"
        if not keygen_path.is_file():
            self.skipTest("license_keygen.py is a local developer-only script (gitignored)")
        spec = importlib.util.spec_from_file_location("license_keygen", str(keygen_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        hwid = get_machine_hwid()
        key = mod.generate_license_key(hwid=hwid, licensed_to="Smart Client", expires_at="2099-12-31", max_employees=250)
        ok, payload, msg = verify_license_key(key, hwid)
        self.assertTrue(ok, msg)
        self.assertEqual(payload["to"], "Smart Client")
        self.assertEqual(payload["max_emp"], 250)

    def test_logo_assets_and_rendering(self):
        """Smart Control PNG/ICO logo fayllari mavjudligi va shablonda chiqishi."""
        from pathlib import Path
        img_dir = Path(__file__).resolve().parent / "static" / "core" / "img"
        self.assertTrue((img_dir / "smart_control_logo.png").is_file())
        self.assertTrue((img_dir / "smart_control_logo_64.png").is_file())
        self.assertTrue((img_dir / "smart_control.ico").is_file())

        self.client.force_login(self.admin_user)
        dash = self.client.get(reverse("dashboard"))
        self.assertContains(dash, "smart_control_logo.png")
        self.client.logout()
        login_res = self.client.get(reverse("login"))
        self.assertContains(login_res, "smart_control_logo.png")

    def test_large_daily_pdf_export_cap(self):
        """2500 dan ortiq qatorda kunlik PDF eksporti qotmasdan cheklangan holda qaytishi."""
        from core.export_import_service import export_daily_detail_report_pdf

        sample_rows = [
            {
                "date": date(2025, 11, 3),
                "weekday_short": "Du",
                "employee": self.emp,
                "first_entry": "09:00:00",
                "last_exit": "18:00:00",
                "late_minutes": 0,
                "worked_short_str": "8:00",
                "status_label": "Kelgan",
            }
            for _ in range(2600)
        ]
        pdf_res = export_daily_detail_report_pdf(sample_rows, date(2025, 1, 1), date(2025, 12, 12))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res["Content-Type"], "application/pdf")

    def test_app_launcher_imports_cleanly(self):
        """app_launcher.py sintaksisi va o'rnatish GUI oynasi xatosiz yaratilishi."""
        import importlib.util
        import logging
        import re
        import tkinter as tk
        from pathlib import Path

        launcher_path = Path(__file__).resolve().parent.parent / "app_launcher.py"
        src = launcher_path.read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"font=\([^)]*\.\d", src),
            "Tkinter float font size (masalan 8.5/9.5) TclError keltirib chiqaradi!",
        )

        spec = importlib.util.spec_from_file_location("app_launcher_qa", str(launcher_path))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertTrue(callable(mod._run_install_gui))
        self.assertTrue(callable(mod.create_desktop_shortcut))

        try:
            mod._run_install_gui(logging.getLogger("test_gui"), _dry_run=True)
        except tk.TclError as exc:
            if "no display name" not in str(exc).lower():
                raise

    def test_license_clock_rollback_protection(self):
        """Soatni orqaga burishga qarshi himoya (last_seen_at va oxirgi turniket logi bilan solishtirish)."""
        from core.models import LicenseSettings
        from core.license_service import (
            get_machine_hwid,
            generate_license_key,
            activate_license_key,
            get_current_license_status,
        )

        hwid = get_machine_hwid()
        future_exp = (timezone.localdate() + timedelta(days=3)).isoformat()
        key = generate_license_key(hwid=hwid, licensed_to="AntiRollback", expires_at=future_exp)
        ok, msg, _ = activate_license_key(key)
        self.assertTrue(ok, msg)

        # 1. Turniketdan kelgan log sanasi litsenziya muddatidan keyingi sana bo'lsa (soat orqaga burilgan holat)
        AccessLog.objects.create(
            employee=self.emp,
            action="KIRISH",
            timestamp=timezone.now() + timedelta(days=10),
        )
        st_log = get_current_license_status()
        self.assertFalse(st_log["valid"])
        self.assertEqual(st_log["mode"], "INVALID")
        self.assertIn("Turniket oxirgi log sanasi", st_log["error"])

        # 2. Kompyuter sanasi oldingi qayd etilgan last_seen_at dan >24 soat orqada bo'lsa
        AccessLog.objects.all().delete()
        lic = LicenseSettings.get_solo()
        lic.last_seen_at = timezone.now() + timedelta(days=5)
        lic.save(update_fields=["last_seen_at"])

        st_tamper = get_current_license_status()
        self.assertFalse(st_tamper["valid"])
        self.assertEqual(st_tamper["mode"], "CLOCK_TAMPERED")

        self.client.force_login(self.admin_user)
        resp = self.client.get(reverse("employee_list"))
        self.assertRedirects(resp, reverse("license_settings"))

    @patch("core.update_service._launch_windows_installer", return_value=(True, "O'rnatuvchi ishga tushirildi!"))
    @patch("core.update_service.requests.get")
    @patch("core.update_service.check_for_updates")
    def test_one_click_update_install_and_status_endpoints(self, mock_check, mock_get, mock_launch):
        """1 bosishda yangilanishni yuklab olish (oddiy rejim UAC + SYSTEM xizmat jim rejimi) va endpointlar."""
        from pathlib import Path
        from core.update_service import download_and_launch_update, get_update_install_status

        mock_check.return_value = {
            "ok": True,
            "current_version": "2.0.0",
            "latest_version": "2.5.0",
            "has_update": True,
            "release_name": "Smart Control v2.5.0",
            "release_notes": "New features",
            "html_url": "https://github.com/aza-444/Turniket-Tizimi/releases/tag/v2.5.0",
            "published_at": "2026-12-12",
            "assets": [
                {
                    "name": "TurniketTizimi.exe",
                    "size_mb": 26.0,
                    "download_url": "https://github.com/aza-444/Turniket-Tizimi/releases/download/v2.5.0/TurniketTizimi.exe",
                },
                {
                    "name": "TurniketTizimi_Setup.exe",
                    "size_mb": 25.0,
                    "download_url": "https://github.com/aza-444/Turniket-Tizimi/releases/download/v2.5.0/TurniketTizimi_Setup.exe",
                },
            ],
            "error": "",
        }

        stream_resp = MagicMock()
        stream_resp.status_code = 200
        stream_resp.headers = {"Content-Length": "10"}
        stream_resp.iter_content.return_value = [b"MZ12345678"]
        stream_resp.__enter__.return_value = stream_resp
        stream_resp.__exit__.return_value = False
        mock_get.return_value = stream_resp

        # 1. Oddiy (non-admin) holat -> Setup.exe + UAC
        with patch("core.update_service._is_running_as_admin", return_value=False):
            ok, msg = download_and_launch_update()
            self.assertTrue(ok, msg)
            st = get_update_install_status()
            self.assertEqual(st["stage"], "done")
            self.assertEqual(st["progress"], 100)
            dl_path = Path(st["file_path"])
            self.assertTrue(dl_path.is_file())
            self.assertEqual(dl_path.name, "TurniketTizimi_Setup.exe")
            mock_launch.assert_called_with(dl_path, silent_mode=False, is_iexpress_setup=True)
            if dl_path.exists():
                dl_path.unlink()

        # 2. Windows Service (SYSTEM / Admin) holat -> mustaqil exe + jim yangilash (restarting)
        mock_launch.reset_mock()
        with patch("core.update_service._is_running_as_admin", return_value=True):
            ok2, msg2 = download_and_launch_update()
            self.assertTrue(ok2, msg2)
            st2 = get_update_install_status()
            self.assertEqual(st2["stage"], "restarting")
            self.assertEqual(st2["progress"], 98)
            dl_path2 = Path(st2["file_path"])
            self.assertTrue(dl_path2.is_file())
            self.assertEqual(dl_path2.name, "SmartControl_Updater.exe")
            mock_launch.assert_called_once_with(dl_path2, silent_mode=True, is_iexpress_setup=False)
            if dl_path2.exists():
                dl_path2.unlink()

        # Endpointlar ruxsati va javoblari
        hr_user = User.objects.create_user(username="hr_upd", password="StrongPassword!1")
        UserProfile.objects.update_or_create(user=hr_user, defaults={"role": UserProfile.ROLE_HR, "must_change_password": False})
        self.client.force_login(hr_user)
        self.assertEqual(self.client.post(reverse("system_update_install")).status_code, 302)
        self.assertEqual(self.client.get(reverse("system_update_status")).status_code, 302)

        self.client.force_login(self.admin_user)
        with patch("core.views.start_one_click_update_install", return_value=(True, "Yuklab olish boshlandi...")):
            inst_res = self.client.post(reverse("system_update_install"), {"reinstall": "0"})
            self.assertEqual(inst_res.status_code, 200)
            self.assertTrue(inst_res.json()["ok"])

        status_res = self.client.get(reverse("system_update_status"))
        self.assertEqual(status_res.status_code, 200)
        self.assertIn("progress", status_res.json())

    def test_silent_updater_task_scheduler_and_fallback(self):
        """Windows SYSTEM xizmati uchun mustaqil SmartControlUpdater vazifasi va Popen zaxira usuli."""
        from pathlib import Path
        from core.update_service import _launch_windows_installer, UPDATER_TASK_NAME

        with patch("core.update_service.os.name", "nt"):
            with patch("core.update_service.subprocess.run") as mock_srun:
                mock_srun.return_value = MagicMock(returncode=0)
                ok_t, msg_t = _launch_windows_installer(Path("C:/Temp/SmartControl_Updater.exe"), silent_mode=True, is_iexpress_setup=False)
                self.assertTrue(ok_t, msg_t)
                self.assertEqual(mock_srun.call_count, 2)
                self.assertIn(UPDATER_TASK_NAME, mock_srun.call_args_list[0][0][0])
                self.assertEqual(mock_srun.call_args_list[1][0][0], ["schtasks.exe", "/Run", "/TN", UPDATER_TASK_NAME])

            with patch("core.update_service.subprocess.run", return_value=MagicMock(returncode=1)):
                with patch("core.update_service.subprocess.Popen") as mock_popen:
                    ok_f, _ = _launch_windows_installer(Path("C:/Temp/SmartControl_Updater.exe"), silent_mode=True, is_iexpress_setup=False)
                    self.assertTrue(ok_f)
                    spawned_cmd = mock_popen.call_args[0][0]
                    self.assertNotIn("cmd.exe", spawned_cmd[0].lower())
                    self.assertEqual(spawned_cmd[1:], ["--install", "--silent"])

    @patch("core.hikvision_service._session_isapi_call")
    def test_fdsearch_face_photo_and_refresh_endpoint(self, mock_sess_call):
        """FDLib/FDSearch -> faceURL orqali xodim rasmini yuklash va POST /photo/refresh/ xatosiz ishlashi."""
        import requests
        from core.hikvision_service import fetch_employee_face_photo

        TurnstileDevice.objects.create(
            name="Kirish FD", ip_address="192.168.1.10", port=80, username="admin", password="123", is_active=True
        )
        r_search = requests.Response()
        r_search.status_code = 200
        r_search._content = json.dumps({
            "MatchList": [{"FPID": "501", "faceURL": "http://192.168.1.10/LOCALS/pic/enrlFace/0/test.jpg@WEB1"}]
        }).encode("utf-8")

        fake_jpg = b"\xff\xd8\xff\xe0" + (b"X" * 600) + b"\xff\xd9"
        r_img = requests.Response()
        r_img.status_code = 200
        r_img._content = fake_jpg

        mock_sess_call.side_effect = [r_search, r_img]
        got = fetch_employee_face_photo(self.emp.tab_number)
        self.assertEqual(got, fake_jpg)

        self.client.force_login(self.admin_user)
        with patch("core.views.fetch_employee_face_photo", return_value=fake_jpg):
            res_ok = self.client.post(reverse("employee_refresh_photo", kwargs={"pk": self.emp.id}))
            self.assertRedirects(res_ok, reverse("employee_detail", kwargs={"pk": self.emp.id}))
            self.emp.refresh_from_db()
            self.assertTrue(bool(self.emp.photo))
            self.emp.photo.delete(save=False)

        with patch("core.views.fetch_employee_face_photo", return_value=None):
            res_missing = self.client.post(reverse("employee_refresh_photo", kwargs={"pk": self.emp.id}))
            self.assertRedirects(res_missing, reverse("employee_detail", kwargs={"pk": self.emp.id}))

    def test_employee_detail_full_30_day_history_statuses(self):
        """Xodim profilidagi 30 kunlik tarix barcha 30 kunni va holatlarni to'g'ri chiqarishi."""
        from core.models import Holiday, EmployeeLeave

        tz = timezone.get_current_timezone()
        d_on_time = date(2025, 11, 3)   # Dushanba - vaqtida
        d_late = date(2025, 11, 4)      # Seshanba - kechikkan
        d_holiday = date(2025, 11, 5)   # Chorshanba - bayram
        d_leave = date(2025, 11, 6)     # Payshanba - ta'til
        # 2025-11-07 Juma - kelmagan; 2025-11-08 Shanba - dam olish

        AccessLog.objects.create(
            employee=self.emp, action="KIRISH", timestamp=timezone.make_aware(datetime.combine(d_on_time, time(8, 55)), tz)
        )
        AccessLog.objects.create(
            employee=self.emp, action="CHIQISH", timestamp=timezone.make_aware(datetime.combine(d_on_time, time(18, 5)), tz)
        )
        AccessLog.objects.create(
            employee=self.emp, action="KIRISH", timestamp=timezone.make_aware(datetime.combine(d_late, time(9, 25)), tz)
        )
        Holiday.objects.create(date=d_holiday, name="Test bayrami")
        EmployeeLeave.objects.create(employee=self.emp, leave_type="TATIL", start_date=d_leave, end_date=d_leave)

        self.client.force_login(self.admin_user)
        res = self.client.get(reverse("employee_detail", kwargs={"pk": self.emp.id}) + "?date=2025-11-10")
        self.assertEqual(res.status_code, 200)
        hist = res.context["daily_history"]
        self.assertEqual(len(hist), 30)
        by_date = {row["date"]: row for row in hist}
        self.assertEqual(by_date[d_on_time]["status_kind"], "on_time")
        self.assertEqual(by_date[d_late]["status_kind"], "late")
        self.assertEqual(by_date[d_holiday]["status_kind"], "holiday")
        self.assertEqual(by_date[d_leave]["status_kind"], "leave")
        self.assertEqual(by_date[date(2025, 11, 7)]["status_kind"], "absent")
        self.assertEqual(by_date[date(2025, 11, 8)]["status_kind"], "weekend")

    def test_build_exe_set_setup_icon(self):
        """IExpress wextract.exe / Setup.exe fayliga Smart Control ikonkasi biriktirilishi."""
        import ctypes
        import ctypes.wintypes as wt
        import importlib.util
        import os
        import shutil
        import struct
        import tempfile
        from pathlib import Path

        if os.name != "nt":
            self.skipTest("Windows UpdateResource testi faqat Windowsda ishlaydi")

        wextract = Path(r"C:\Windows\System32\wextract.exe")
        if not wextract.is_file():
            self.skipTest("wextract.exe topilmadi")

        build_py = Path(__file__).resolve().parent.parent / "build_exe.py"
        ico_path = Path(__file__).resolve().parent / "static" / "core" / "img" / "smart_control.ico"
        self.assertTrue(ico_path.is_file())
        _, _, expected_count = struct.unpack_from("<HHH", ico_path.read_bytes(), 0)

        spec = importlib.util.spec_from_file_location("build_exe_qa", str(build_py))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_exe = Path(tmpdir) / "Setup_Test.exe"
            shutil.copy2(wextract, tmp_exe)
            ok = mod.set_exe_icon(tmp_exe, ico_path)
            self.assertTrue(ok)

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.LoadLibraryExW.argtypes = [wt.LPCWSTR, wt.HANDLE, wt.DWORD]
            k32.LoadLibraryExW.restype = wt.HMODULE
            k32.FindResourceExW.argtypes = [wt.HMODULE, ctypes.c_void_p, ctypes.c_void_p, wt.WORD]
            k32.FindResourceExW.restype = wt.HRSRC
            k32.SizeofResource.argtypes = [wt.HMODULE, wt.HRSRC]
            k32.SizeofResource.restype = wt.DWORD
            k32.FreeLibrary.argtypes = [wt.HMODULE]

            hmod = k32.LoadLibraryExW(str(tmp_exe), None, 2)
            self.assertTrue(hmod)
            try:
                hrsrc = k32.FindResourceExW(hmod, ctypes.c_void_p(14), ctypes.c_void_p(3000), 0x0409)
                self.assertTrue(hrsrc)
                sz = k32.SizeofResource(hmod, hrsrc)
                self.assertEqual(sz, 6 + 14 * expected_count)
            finally:
                k32.FreeLibrary(hmod)

    def test_prepare_face_jpeg_bytes_resizes_progressive_and_rgba(self):
        """200 KB dan katta progressive JPEG va RGBA PNG baseline <= 180 KB JPEG ga aylanadi."""
        import io
        import os
        import random
        import tempfile
        from PIL import Image
        from core.hikvision_service import _prepare_face_jpeg_bytes

        with tempfile.TemporaryDirectory() as tmpdir:
            # 1. > 200 KB progressive JPEG yaratish (shovqinli piksellar siqilmaydigan)
            rng = random.Random(42)
            w, h = 1000, 1200
            raw_rgb = bytes(rng.getrandbits(8) for _ in range(w * h * 3))
            im = Image.frombytes("RGB", (w, h), raw_rgb)
            prog_path = os.path.join(tmpdir, "progressive.jpg")
            im.save(prog_path, format="JPEG", quality=98, progressive=True)
            self.assertGreater(os.path.getsize(prog_path), 200 * 1024)

            prepared_jpg = _prepare_face_jpeg_bytes(prog_path)
            self.assertLessEqual(len(prepared_jpg), 180 * 1024)
            with Image.open(io.BytesIO(prepared_jpg)) as out_im:
                self.assertEqual(out_im.format, "JPEG")
                self.assertEqual(out_im.mode, "RGB")
                self.assertFalse(out_im.info.get("progressive"))

            # 2. RGBA PNG + EXIF orientatsiya
            rgba_im = Image.new("RGBA", (900, 700), (20, 120, 220, 180))
            png_path = os.path.join(tmpdir, "avatar.png")
            rgba_im.save(png_path, format="PNG")
            prepared_png = _prepare_face_jpeg_bytes(png_path)
            self.assertLessEqual(len(prepared_png), 180 * 1024)
            with Image.open(io.BytesIO(prepared_png)) as out_png:
                self.assertEqual(out_png.format, "JPEG")
                self.assertEqual(out_png.mode, "RGB")
                self.assertFalse(out_png.info.get("progressive"))

            # 3. EXIF Orientation=6 (90° burilgan) -> eni va bo'yi almashadi
            rot_im = Image.new("RGB", (400, 200), (10, 200, 30))
            exif = rot_im.getexif()
            exif[274] = 6
            exif_path = os.path.join(tmpdir, "exif_rot.jpg")
            rot_im.save(exif_path, format="JPEG", exif=exif)
            prepared_exif = _prepare_face_jpeg_bytes(exif_path)
            with Image.open(io.BytesIO(prepared_exif)) as out_exif:
                self.assertEqual(out_exif.size, (200, 400))

    @patch("core.hikvision_service._isapi_request")
    def test_push_employee_face_uses_fdsetup_put_img(self, mock_isapi):
        """Xodim rasmi bo'lganda FDSetUp (PUT) va multipart 'img' maydoni ishlatiladi."""
        import io
        import tempfile
        import requests
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from core.hikvision_service import push_employee_to_device

        def _ok_resp():
            r = requests.Response()
            r.status_code = 200
            r._content = b'{"statusCode": 1, "statusString": "OK", "subStatusCode": "ok"}'
            return r

        mock_isapi.side_effect = [_ok_resp(), _ok_resp(), _ok_resp()]
        dev = TurnstileDevice.objects.create(
            name="Kirish 1", ip_address="192.168.1.10", port=80, username="admin", password="123", is_active=True
        )

        buf = io.BytesIO()
        Image.new("RGB", (300, 300), (50, 100, 150)).save(buf, format="JPEG")

        with tempfile.TemporaryDirectory() as tmpdir, override_settings(MEDIA_ROOT=tmpdir):
            self.emp.photo = SimpleUploadedFile("face.jpg", buf.getvalue(), content_type="image/jpeg")
            self.emp.save()

            res = push_employee_to_device(dev, self.emp)
            self.assertTrue(res["ok"])
            self.assertTrue(res["user_synced"])
            self.assertTrue(res["has_photo"])
            self.assertTrue(res["face_synced"])

            face_call = mock_isapi.call_args_list[-1]
            self.assertEqual(face_call.args[0], "PUT")
            self.assertIn("/ISAPI/Intelligent/FDLib/FDSetUp?format=json", face_call.args[1])
            files_arg = face_call.kwargs["files"]
            self.assertIn("FaceDataRecord", files_arg)
            self.assertIn("img", files_arg)
            self.assertNotIn("FaceImage", files_arg)

    @patch("core.hikvision_service._isapi_request")
    def test_push_employee_face_falls_back_to_delete_and_facedatarecord(self, mock_isapi):
        """FDSetUp notSupport qaytarsa, FDSearch/Delete + POST FaceDataRecord ishlatiladi."""
        import io
        import tempfile
        import requests
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from core.hikvision_service import push_employee_to_device

        def _resp(status, payload):
            r = requests.Response()
            r.status_code = status
            r._content = payload
            return r

        mock_isapi.side_effect = [
            _resp(200, b'{"statusCode": 1, "statusString": "OK", "subStatusCode": "ok"}'),  # UserInfo
            _resp(200, b'{"statusCode": 1, "statusString": "OK", "subStatusCode": "ok"}'),  # CardInfo
            _resp(404, b'{"statusCode": 4, "subStatusCode": "notSupport"}'),                 # FDSetUp PUT
            _resp(200, b'{"statusCode": 1, "subStatusCode": "ok"}'),                         # FDSearch/Delete
            _resp(200, b'{"statusCode": 1, "statusString": "OK", "subStatusCode": "ok"}'),  # FaceDataRecord POST
        ]
        dev = TurnstileDevice.objects.create(
            name="Eski Terminal", ip_address="192.168.1.12", port=80, username="admin", password="123", is_active=True
        )

        buf = io.BytesIO()
        Image.new("RGB", (300, 300), (80, 90, 100)).save(buf, format="JPEG")

        with tempfile.TemporaryDirectory() as tmpdir, override_settings(MEDIA_ROOT=tmpdir):
            self.emp.photo = SimpleUploadedFile("face.jpg", buf.getvalue(), content_type="image/jpeg")
            self.emp.save()

            res = push_employee_to_device(dev, self.emp)
            self.assertTrue(res["ok"])
            self.assertTrue(res["face_synced"])
            urls = [c.args[1] for c in mock_isapi.call_args_list]
            self.assertTrue(any("/ISAPI/Intelligent/FDLib/FDSetUp?format=json" in u for u in urls))
            self.assertTrue(any("/ISAPI/Intelligent/FDLib/FDSearch/Delete?format=json" in u for u in urls))
            self.assertTrue(any("/ISAPI/Intelligent/FDLib/FaceDataRecord?format=json" in u for u in urls))

    @patch("core.hikvision_service._isapi_request")
    def test_push_employee_face_failure_is_not_silent_and_shows_warning(self, mock_isapi):
        """Yuz rasmi rad etilganda (faceDetectFail) ok=False qaytadi va UI da ogohlantirish chiqadi."""
        import io
        import tempfile
        import requests
        from PIL import Image
        from django.contrib.messages import get_messages
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from core.hikvision_service import push_employee_to_device

        def _resp(status, payload):
            r = requests.Response()
            r.status_code = status
            r._content = payload
            return r

        # 1-chaqiruv (direct push_employee_to_device) va 2-chaqiruv (view POST) uchun javoblar
        mock_isapi.side_effect = [
            _resp(200, b'{"statusCode": 1, "subStatusCode": "ok"}'),
            _resp(200, b'{"statusCode": 1, "subStatusCode": "ok"}'),
            _resp(400, b'{"statusCode": 6, "subStatusCode": "faceDetectFail", "errorMsg": "No face detected"}'),
            _resp(200, b'{"statusCode": 1, "subStatusCode": "ok"}'),
            _resp(200, b'{"statusCode": 1, "subStatusCode": "ok"}'),
            _resp(400, b'{"statusCode": 6, "subStatusCode": "faceDetectFail", "errorMsg": "No face detected"}'),
        ]
        dev = TurnstileDevice.objects.create(
            name="Kirish 1", ip_address="192.168.1.10", port=80, username="admin", password="123", is_active=True
        )

        buf = io.BytesIO()
        Image.new("RGB", (300, 300), (10, 10, 10)).save(buf, format="JPEG")

        with tempfile.TemporaryDirectory() as tmpdir, override_settings(MEDIA_ROOT=tmpdir):
            self.emp.photo = SimpleUploadedFile("bad_face.jpg", buf.getvalue(), content_type="image/jpeg")
            self.emp.save()

            res = push_employee_to_device(dev, self.emp)
            self.assertFalse(res["ok"])
            self.assertTrue(res["user_synced"])
            self.assertFalse(res["face_synced"])
            self.assertIn("faceDetectFail", res["face_error"])
            self.assertIn("Yuz rasmi yuklanmadi", res["error"])

            self.client.force_login(self.admin_user)
            resp = self.client.post(reverse("employee_push_turnstiles", kwargs={"pk": self.emp.id}), follow=True)
            msgs = [str(m) for m in get_messages(resp.wsgi_request)]
            self.assertTrue(any("faceDetectFail" in m or "Yuz rasmi yuklanmadi" in m for m in msgs), msgs)










