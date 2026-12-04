"""Views — Turniket tizimi barcha sahifalari va API endpointlari."""

import json
from datetime import date, datetime, timedelta, time

from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.contrib import messages
from django.db.models import Q, Count, Min
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User

from .models import (
    Department, Employee, AccessLog, UserProfile, TurnstileDevice, WorkSchedule,
)
from .forms import (
    EmployeeForm, DepartmentForm, AccessLogForm, UserCreateForm, UserEditForm,
    TurnstileDeviceForm, WorkScheduleForm,
)
from .decorators import admin_required, hr_required, security_required
from .hikvision_service import (
    clear_device_auth_cooldown,
    sync_employees_from_turnstiles,
    get_auto_sync_status,
    sync_all_turnstile_logs,
    fetch_logs_from_turnstile,
    remote_door_control,
    test_terminal_connection,
    sync_device_time,
)
from .attendance_calculator import (
    calculate_daily_attendance,
    calculate_employee_attendance_report,
    _compute_daily_metrics_from_logs,
)


# ╔═══════════════════════════════════════════════════════════╗
# ║                      DASHBOARD                           ║
# ╚═══════════════════════════════════════════════════════════╝

@login_required
def dashboard(request):
    """Bosh sahifa — kunlik statistika, grafik, so'nggi yozuvlar."""
    today = timezone.localtime(timezone.now()).date()

    active_emps = {
        e.id: e
        for e in Employee.objects.filter(is_active=True).select_related("schedule", "department")
    }
    total_employees = len(active_emps)

    # Bugungi barcha loglarni bitta so'rovda yuklaymiz
    today_logs = list(
        AccessLog.objects.filter(timestamp__date=today)
        .select_related("employee", "employee__department", "device")
        .order_by("timestamp")
    )

    logs_by_emp = {}
    for l in today_logs:
        logs_by_emp.setdefault(l.employee_id, []).append(l)

    today_entries = len(logs_by_emp)
    absent_count = max(0, total_employees - today_entries)

    late_count = 0
    currently_inside = 0
    on_lunch_count = 0
    now_local_time = timezone.localtime(timezone.now()).time()

    for emp_id, emp_logs in logs_by_emp.items():
        emp = active_emps.get(emp_id) or emp_logs[0].employee
        first_log = emp_logs[0]
        last_log = emp_logs[-1]

        # Kechikkanlar — birinchi kirish > ish boshlanishi + tolerans (< 14:00)
        kirish_logs = [l for l in emp_logs if l.action == "KIRISH"]
        if kirish_logs and not (first_log.action == "CHIQISH" and timezone.localtime(first_log.timestamp).time() >= time(11, 30)):
            local_first = timezone.localtime(kirish_logs[0].timestamp)
            ws = emp.effective_work_start
            tolerance_min = emp.effective_late_tolerance
            threshold_time = (datetime.combine(today, ws) + timedelta(minutes=tolerance_min)).time()
            if threshold_time < local_first.time() < time(14, 0):
                late_count += 1

        # Hozir binoda yoki Tushlikda
        if last_log.action == "KIRISH":
            currently_inside += 1
        elif last_log.action == "CHIQISH":
            ls = emp.effective_lunch_start
            le = emp.effective_lunch_end
            last_t = timezone.localtime(last_log.timestamp).time()
            lunch_window_end = (datetime.combine(today, le) + timedelta(minutes=45)).time()
            if ls <= last_t <= le and ls <= now_local_time <= lunch_window_end:
                on_lunch_count += 1

    # So'nggi 15 ta yozuv
    recent_logs = (
        AccessLog.objects.select_related("employee", "employee__department", "device")
        .order_by("-timestamp")[:15]
    )

    # Haftalik statistika (grafik uchun)
    lang = request.session.get("lang", "uz")
    day_names = (
        ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
        if lang == "ru"
        else ["Du", "Se", "Cho", "Pa", "Ju", "Sha", "Ya"]
    )
    week_start = today - timedelta(days=6)
    week_logs = AccessLog.objects.filter(
        timestamp__date__gte=week_start,
        timestamp__date__lte=today,
    ).values_list("employee_id", "timestamp")

    week_counts = {today - timedelta(days=i): set() for i in range(7)}
    for eid, ts in week_logs:
        ld = timezone.localtime(ts).date()
        if ld in week_counts:
            week_counts[ld].add(eid)

    week_stats = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        week_stats.append({
            "date": d.strftime("%d.%m"),
            "day": day_names[d.weekday()],
            "count": len(week_counts[d]),
        })

    return render(request, "core/dashboard.html", {
        "total_employees": total_employees,
        "present_today": today_entries,
        "absent_today": absent_count,
        "late_today": late_count,
        "currently_inside": currently_inside,
        "on_lunch_count": on_lunch_count,
        "recent_logs": recent_logs,
        "week_stats": json.dumps(week_stats),
        "current_page": "dashboard",
    })


# ╔═══════════════════════════════════════════════════════════╗
# ║                      XODIMLAR                            ║
# ╚═══════════════════════════════════════════════════════════╝

@login_required
def employee_list(request):
    """Xodimlar ro'yxati — qidiruv, filtr."""
    query = request.GET.get("q", "").strip()
    department_id = request.GET.get("department", "")
    status = request.GET.get("status", "")

    employees = Employee.objects.select_related("department").all()

    if query:
        emp_filter = (
            Q(full_name__icontains=query)
            | Q(tab_number__icontains=query)
            | Q(card_uid__icontains=query)
            | Q(phone__icontains=query)
        )
        if query.isdigit():
            emp_filter |= Q(id=int(query))
        employees = employees.filter(emp_filter)
    if department_id:
        employees = employees.filter(department_id=department_id)
    if status == "active":
        employees = employees.filter(is_active=True)
    elif status == "inactive":
        employees = employees.filter(is_active=False)

    departments = Department.objects.all()

    return render(request, "core/employee_list.html", {
        "employees": employees,
        "departments": departments,
        "query": query,
        "selected_department": department_id,
        "selected_status": status,
        "current_page": "employees",
    })


@hr_required
def employee_create(request):
    """Yangi xodim qo'shish."""
    if request.method == "POST":
        form = EmployeeForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Xodim muvaffaqiyatli qo'shildi!")
            return redirect("employee_list")
    else:
        form = EmployeeForm()

    return render(request, "core/employee_form.html", {
        "form": form,
        "title": "Yangi xodim qo'shish",
        "current_page": "employees",
    })


@hr_required
def employee_edit(request, pk):
    """Xodim ma'lumotlarini tahrirlash."""
    employee = get_object_or_404(Employee, pk=pk)
    if request.method == "POST":
        form = EmployeeForm(request.POST, instance=employee)
        if form.is_valid():
            form.save()
            messages.success(request, "Xodim ma'lumotlari yangilandi!")
            return redirect("employee_detail", pk=pk)
    else:
        form = EmployeeForm(instance=employee)

    return render(request, "core/employee_form.html", {
        "form": form,
        "employee": employee,
        "title": f"Tahrirlash: {employee.full_name}",
        "current_page": "employees",
    })


@hr_required
@require_POST
def employee_delete(request, pk):
    """Xodimni o'chirish."""
    employee = get_object_or_404(Employee, pk=pk)
    name = employee.full_name
    employee.delete()
    messages.success(request, f"«{name}» o'chirildi!")
    return redirect("employee_list")


@login_required
def employee_detail(request, pk):
    """Xodim profili — davomat tarixi va statistikasi."""
    employee = get_object_or_404(Employee, pk=pk)

    filter_date = request.GET.get("date", "")
    if filter_date:
        try:
            selected_date = datetime.strptime(filter_date, "%Y-%m-%d").date()
        except ValueError:
            selected_date = date.today()
    else:
        selected_date = date.today()

    # Aniq kunlik davomat va ishlangan vaqtni hisoblash
    day_att = calculate_daily_attendance(employee, selected_date)

    # So'nggi 30 kunlik kelish/ketish va ish vaqti tarixi (1 ta tezkor so'rov)
    thirty_days_ago = date.today() - timedelta(days=30)
    recent_logs_qs = list(
        AccessLog.objects.filter(
            employee=employee,
            timestamp__date__gte=thirty_days_ago,
            timestamp__date__lte=date.today(),
        )
        .select_related("device")
        .order_by("timestamp")
    )
    logs_by_day = {}
    for l in recent_logs_qs:
        ld = timezone.localtime(l.timestamp).date()
        logs_by_day.setdefault(ld, []).append(l)

    daily_history = []
    for d in sorted(logs_by_day.keys(), reverse=True):
        daily_history.append(_compute_daily_metrics_from_logs(employee, d, logs_by_day[d]))

    attendance_days = len(logs_by_day)

    return render(request, "core/employee_detail.html", {
        "employee": employee,
        "logs": day_att["logs"],
        "selected_date": selected_date,
        "first_entry": day_att["first_entry"],
        "last_exit": day_att["last_exit"],
        "total_hours": day_att["worked_hours_str"],
        "is_late": day_att["is_late"],
        "late_minutes": day_att["late_minutes"],
        "early_leave": day_att["early_leave"],
        "early_leave_minutes": day_att["early_leave_minutes"],
        "lunch_duration": day_att["lunch_duration_minutes"],
        "was_present": day_att["was_present"],
        "attendance_days": attendance_days,
        "daily_history": daily_history,
        "current_page": "employees",
    })


# ╔═══════════════════════════════════════════════════════════╗
# ║                      TURNIKET                            ║
# ╚═══════════════════════════════════════════════════════════╝

@security_required
def turnstile_page(request):
    """Turniket sahifasi — karta skanerlash va tezkor ro'yxatdan o'tkazish."""
    today = date.today()
    recent_scans = (
        AccessLog.objects.filter(timestamp__date=today)
        .select_related("employee", "employee__department")
        .order_by("-timestamp")[:20]
    )
    departments = Department.objects.all()

    return render(request, "core/turnstile.html", {
        "recent_scans": recent_scans,
        "departments": departments,
        "current_page": "turnstile",
    })


@csrf_exempt
def scan_card(request):
    """Karta skanerlanganda chaqiriladi (AJAX POST)."""
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Faqat POST"}, status=405)

    try:
        data = json.loads(request.body)
        card_uid = data.get("card_uid", "").strip()
    except (json.JSONDecodeError, AttributeError):
        card_uid = request.POST.get("card_uid", "").strip()

    if not card_uid:
        return JsonResponse({"success": False, "error": "Karta UID kiritilmagan"})

    # Xodimni qidirish
    try:
        employee = Employee.objects.select_related("department").get(card_uid=card_uid)
    except Employee.DoesNotExist:
        if isinstance(data, dict) and data.get("auto_enroll"):
            general_dept, _ = Department.objects.get_or_create(name="Umumiy bo'lim")
            new_tab = f"T-{card_uid[-4:]}"
            employee = Employee.objects.create(
                tab_number=new_tab,
                full_name=f"Avto Xodim ({card_uid})",
                card_uid=card_uid,
                department=general_dept,
                is_active=True,
            )
        else:
            return JsonResponse({
                "success": False,
                "error": "Bu karta tizimda topilmadi",
                "not_found": True,
                "card_uid": card_uid,
            })

    if not employee.is_active:
        return JsonResponse({
            "success": False,
            "error": f"{employee.full_name} — xodim faol emas!",
        })

    # Oxirgi harakatga qarab KIRISH/CHIQISH aniqlash
    today = date.today()
    last_log = (
        AccessLog.objects.filter(employee=employee, timestamp__date=today)
        .order_by("-timestamp")
        .first()
    )

    action = "CHIQISH" if (last_log and last_log.action == "KIRISH") else "KIRISH"
    now = timezone.now()

    AccessLog.objects.create(employee=employee, action=action, timestamp=now)

    is_late = action == "KIRISH" and now.time() > employee.work_start

    return JsonResponse({
        "success": True,
        "employee": {
            "id": employee.id,
            "full_name": employee.full_name,
            "tab_number": employee.tab_number,
            "department": employee.department_name,
            "position": employee.position or "—",
        },
        "action": action,
        "action_label": "KIRISH ✅" if action == "KIRISH" else "CHIQISH 🚪",
        "time": now.strftime("%H:%M:%S"),
        "is_late": is_late,
    })


@csrf_exempt
def quick_register(request):
    """Turniketdan yangi xodimni tezkor ro'yxatdan o'tkazish (AJAX POST)."""
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Faqat POST"}, status=405)

    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Noto'g'ri ma'lumot"})

    card_uid = data.get("card_uid", "").strip()
    full_name = data.get("full_name", "").strip()
    tab_number = data.get("tab_number", "").strip()
    department_id = data.get("department_id")
    position = data.get("position", "").strip()

    if not all([card_uid, full_name, tab_number]):
        return JsonResponse({"success": False, "error": "Majburiy maydonlar to'ldirilmagan"})

    if Employee.objects.filter(card_uid=card_uid).exists():
        return JsonResponse({"success": False, "error": "Bu karta allaqachon ro'yxatdan o'tgan"})

    if Employee.objects.filter(tab_number=tab_number).exists():
        return JsonResponse({"success": False, "error": "Bu tabel raqami allaqachon mavjud"})

    employee = Employee.objects.create(
        card_uid=card_uid,
        full_name=full_name,
        tab_number=tab_number,
        department_id=department_id if department_id else None,
        position=position,
    )

    # Avtomatik kirish
    now = timezone.now()
    AccessLog.objects.create(employee=employee, action="KIRISH", timestamp=now)

    return JsonResponse({
        "success": True,
        "message": f"«{full_name}» ro'yxatdan o'tkazildi va kirish qayd etildi!",
        "employee": {
            "id": employee.id,
            "full_name": employee.full_name,
            "tab_number": employee.tab_number,
        },
    })


# ╔═══════════════════════════════════════════════════════════╗
# ║                 KIRISH/CHIQISH JURNALI                   ║
# ╚═══════════════════════════════════════════════════════════╝

@login_required
def access_log_list(request):
    """Barcha kirish/chiqish yozuvlari — sana va qidiruv filtri."""
    filter_date = request.GET.get("date", "")
    query = request.GET.get("q", "").strip()
    action_filter = request.GET.get("action", "")

    if filter_date:
        try:
            selected_date = datetime.strptime(filter_date, "%Y-%m-%d").date()
        except ValueError:
            selected_date = date.today()
    else:
        selected_date = date.today()

    logs = AccessLog.objects.filter(
        timestamp__date=selected_date,
    ).select_related("employee", "employee__department")

    if query:
        log_filter = (
            Q(employee__full_name__icontains=query)
            | Q(employee__tab_number__icontains=query)
        )
        if query.isdigit():
            log_filter |= Q(employee__id=int(query))
        logs = logs.filter(log_filter)

    if action_filter in ("KIRISH", "CHIQISH"):
        logs = logs.filter(action=action_filter)

    return render(request, "core/access_logs.html", {
        "logs": logs.order_by("-timestamp"),
        "selected_date": selected_date,
        "query": query,
        "action_filter": action_filter,
        "current_page": "logs",
    })


# ╔═══════════════════════════════════════════════════════════╗
# ║              ISH VAQTINI TO'G'IRLASH                     ║
# ╚═══════════════════════════════════════════════════════════╝

@hr_required
def attendance_edit(request, pk):
    """Xodimning tanlangan kungi kirish/chiqish vaqtlarini tahrirlash."""
    employee = get_object_or_404(Employee, pk=pk)

    filter_date = request.GET.get("date", "")
    if filter_date:
        try:
            selected_date = datetime.strptime(filter_date, "%Y-%m-%d").date()
        except ValueError:
            selected_date = date.today()
    else:
        selected_date = date.today()

    day_att = calculate_daily_attendance(employee, selected_date)
    form = AccessLogForm()

    return render(request, "core/attendance_edit.html", {
        "employee": employee,
        "logs": day_att["logs"],
        "selected_date": selected_date,
        "first_entry": day_att["first_entry"],
        "last_exit": day_att["last_exit"],
        "total_hours": day_att["worked_hours_str"],
        "form": form,
        "current_page": "employees",
    })


@hr_required
@require_POST
def attendance_add(request, pk):
    """Qo'lda yangi kirish/chiqish yozuvi qo'shish."""
    employee = get_object_or_404(Employee, pk=pk)
    redirect_date = request.POST.get("redirect_date", date.today().isoformat())

    form = AccessLogForm(request.POST)
    if form.is_valid():
        log = form.save(commit=False)
        log.employee = employee
        log.is_manual = True
        log.save()
        messages.success(request, "Yozuv muvaffaqiyatli qo'shildi!")
    else:
        messages.error(request, "Xatolik! Ma'lumotlarni tekshiring.")

    return redirect(f"/attendance/{pk}/edit/?date={redirect_date}")


@hr_required
@require_POST
def attendance_update(request, pk, log_id):
    """Mavjud yozuvni tahrirlash."""
    employee = get_object_or_404(Employee, pk=pk)
    log = get_object_or_404(AccessLog, pk=log_id, employee=employee)

    action = request.POST.get("action", "").strip()
    timestamp_str = request.POST.get("timestamp", "").strip()
    note = request.POST.get("note", "").strip()
    redirect_date = request.POST.get("redirect_date", timezone.localtime(log.timestamp).date().isoformat())

    if action in ("KIRISH", "CHIQISH") and timestamp_str:
        try:
            naive_dt = datetime.strptime(timestamp_str, "%Y-%m-%dT%H:%M")
            log.action = action
            log.timestamp = timezone.make_aware(naive_dt) if timezone.is_naive(naive_dt) else naive_dt
            log.note = note
            log.is_manual = True
            log.save()
            messages.success(request, "Yozuv yangilandi!")
        except ValueError:
            messages.error(request, "Noto'g'ri vaqt formati!")
    else:
        messages.error(request, "Majburiy maydonlar to'ldirilmagan!")

    return redirect(f"/attendance/{pk}/edit/?date={redirect_date}")


@hr_required
@require_POST
def attendance_delete_log(request, pk, log_id):
    """Yozuvni o'chirish."""
    employee = get_object_or_404(Employee, pk=pk)
    log = get_object_or_404(AccessLog, pk=log_id, employee=employee)
    redirect_date = request.POST.get("redirect_date", timezone.localtime(log.timestamp).date().isoformat())
    log.delete()
    messages.success(request, "Yozuv o'chirildi!")
    return redirect(f"/attendance/{pk}/edit/?date={redirect_date}")


# ╔═══════════════════════════════════════════════════════════╗
# ║                     HISOBOTLAR                           ║
# ╚═══════════════════════════════════════════════════════════╝

@hr_required
def reports(request):
    """Davomat hisoboti — sana oralig'i, bo'lim va xodim qidiruvi bo'yicha."""
    start_date_str = request.GET.get("start_date", "")
    end_date_str = request.GET.get("end_date", "")
    department_id = request.GET.get("department", "")
    query = request.GET.get("q", "").strip()

    today = date.today()

    try:
        start_date = datetime.strptime(start_date_str, "%Y-%m-%d").date() if start_date_str else today - timedelta(days=30)
    except ValueError:
        start_date = today - timedelta(days=30)

    try:
        end_date = datetime.strptime(end_date_str, "%Y-%m-%d").date() if end_date_str else today
    except ValueError:
        end_date = today

    emp_qs = Employee.objects.filter(is_active=True).select_related("department", "schedule")
    if department_id:
        emp_qs = emp_qs.filter(department_id=department_id)
    if query:
        q_filter = Q(full_name__icontains=query) | Q(tab_number__icontains=query)
        if query.isdigit():
            q_filter |= Q(id=int(query))
        emp_qs = emp_qs.filter(q_filter)

    employees = list(emp_qs)

    effective_end = min(end_date, today)
    if effective_end < start_date:
        total_work_days = 0
    else:
        total_work_days = sum(
            1 for i in range((effective_end - start_date).days + 1)
            if (start_date + timedelta(days=i)).weekday() < 5
        )

    # Barcha xodimlar loglarini bitta tezkor SQL so'rov bilan yuklaymiz
    emp_ids = [e.id for e in employees]
    logs_by_emp = {eid: [] for eid in emp_ids}
    if emp_ids and effective_end >= start_date:
        all_logs = (
            AccessLog.objects.filter(
                employee_id__in=emp_ids,
                timestamp__date__gte=start_date,
                timestamp__date__lte=effective_end,
            )
            .select_related("device")
            .order_by("timestamp")
        )
        for l in all_logs:
            logs_by_emp[l.employee_id].append(l)

    report_data = []
    for emp in employees:
        rep = calculate_employee_attendance_report(
            emp,
            start_date,
            end_date,
            prefetched_logs=logs_by_emp.get(emp.id, []),
        )
        report_data.append(rep)

    departments = Department.objects.all()

    return render(request, "core/reports.html", {
        "report_data": report_data,
        "start_date": start_date,
        "end_date": end_date,
        "total_work_days": total_work_days,
        "departments": departments,
        "selected_department": department_id,
        "query": query,
        "current_page": "reports",
    })


# ╔═══════════════════════════════════════════════════════════╗
# ║                      BO'LIMLAR                           ║
# ╚═══════════════════════════════════════════════════════════╝

@login_required
def department_list(request):
    """Bo'limlar ro'yxati."""
    departments = Department.objects.annotate(
        employee_count=Count("employees"),
    ).order_by("name")
    form = DepartmentForm()

    return render(request, "core/department_list.html", {
        "departments": departments,
        "form": form,
        "current_page": "departments",
    })


@admin_required
@require_POST
def department_create(request):
    """Yangi bo'lim qo'shish."""
    form = DepartmentForm(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, "Bo'lim qo'shildi!")
    else:
        messages.error(request, "Bu nomli bo'lim allaqachon mavjud.")
    return redirect("department_list")


@admin_required
@require_POST
def department_delete(request, pk):
    """Bo'limni o'chirish."""
    department = get_object_or_404(Department, pk=pk)
    name = department.name
    if department.employees.exists():
        messages.error(request, f"«{name}» bo'limida xodimlar bor — avval ularni ko'chiring!")
    else:
        department.delete()
        messages.success(request, f"«{name}» o'chirildi!")
    return redirect("department_list")


# ╔═══════════════════════════════════════════════════════════╗
# ║                     API ENDPOINTLAR                      ║
# ╚═══════════════════════════════════════════════════════════╝

from django.views.decorators.csrf import csrf_exempt
from .hikvision_service import sync_employees_from_turnstiles, get_auto_sync_status


def api_departments(request):
    """Bo'limlar ro'yxati (turniketdagi tezkor ro'yxat uchun)."""
    deps = list(Department.objects.values("id", "name").order_by("name"))
    return JsonResponse({"departments": deps})


@csrf_exempt
@hr_required
def api_sync_turnstiles(request):
    """192.168.1.10 va 192.168.1.11 dan xodimlarni sinxronizatsiya qilish API."""
    results = sync_employees_from_turnstiles()
    return JsonResponse({"success": True, "data": results})


@csrf_exempt
def api_sync_status(request):
    """Avtomatik sinxronizatsiya holati API."""
    status_data = get_auto_sync_status()
    return JsonResponse({"success": True, "status": status_data})


@csrf_exempt
def ivms_event_webhook(request):
    """
    IVMS-4200 / Hikvision / ZKTeco turniketlaridan keladigan hodisalarni qabul qilish.
    Ushbu endpoint turniket apparati yoki IVMS serveridan to'g'ridan-to'g'ri chaqirilishi mumkin.
    """
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "Faqat POST so'rovi qabul qilinadi"}, status=405)

    try:
        if request.content_type == "application/json":
            payload = json.loads(request.body.decode("utf-8"))
        else:
            payload = request.POST.dict()
    except Exception as e:
        return JsonResponse({"status": "error", "message": f"Noto'g'ri format: {str(e)}"}, status=400)

    # Turli xil IVMS / Hikvision formatlaridan card_uid va employee_id ni aniqlash
    # 1. To'g'ridan-to'g'ri card_uid
    card_uid = payload.get("card_uid") or payload.get("cardNo") or payload.get("CardNo")
    
    # 2. Hikvision ISAPI AccessControllerEvent formati
    if not card_uid and "AccessControllerEvent" in payload:
        event = payload.get("AccessControllerEvent", {})
        card_uid = event.get("cardNo")
        emp_code = event.get("employeeNoString")
    else:
        emp_code = payload.get("employee_no") or payload.get("employeeNo")

    # Xodimni karta yoki tabel raqami bo'yicha topish
    employee = None
    if card_uid:
        employee = Employee.objects.filter(card_uid=str(card_uid).strip()).first()
    if not employee and emp_code:
        employee = Employee.objects.filter(tab_number=str(emp_code).strip()).first()

    # Agar xodim bazada bo'lmasa — TURNIKETDAN AVTOMATIK OLISH VA BAZAGA QO'SHISH
    if not employee:
        emp_name = ""
        if "AccessControllerEvent" in payload and isinstance(payload["AccessControllerEvent"], dict):
            emp_name = payload["AccessControllerEvent"].get("name", "").strip()
        if not emp_name:
            emp_name = payload.get("name") or payload.get("employee_name") or f"Turniket Xodimi #{emp_code or card_uid}"

        assigned_tab = str(emp_code).strip() if emp_code else f"T-{str(card_uid).strip()[-6:]}"
        assigned_card = str(card_uid).strip() if card_uid else f"CARD-{assigned_tab}"

        general_dept, _ = Department.objects.get_or_create(name="Umumiy bo'lim")
        employee, created = Employee.objects.get_or_create(
            card_uid=assigned_card,
            defaults={
                "tab_number": assigned_tab,
                "full_name": emp_name,
                "department": general_dept,
                "is_active": True,
            },
        )

    # Yo'nalishni aniqlash (in/out yoki avtomatik aniqlash)
    direction = (payload.get("direction") or payload.get("type") or "").upper()
    today = date.today()

    if direction in ("IN", "KIRISH", "ENTER"):
        action = "KIRISH"
    elif direction in ("OUT", "CHIQISH", "EXIT"):
        action = "CHIQISH"
    else:
        # Avtomatik aniqlash: agar oxirgi harakat KIRISH bo'lsa -> CHIQISH, aks holda KIRISH
        last_log = (
            AccessLog.objects.filter(employee=employee, timestamp__date=today)
            .order_by("-timestamp")
            .first()
        )
        action = "CHIQISH" if (last_log and last_log.action == "KIRISH") else "KIRISH"

    event_time_str = payload.get("time") or payload.get("dateTime")
    if event_time_str:
        try:
            # ISO format: 2026-11-20T08:55:00
            event_dt = datetime.fromisoformat(event_time_str.replace("Z", "+00:00"))
            if timezone.is_naive(event_dt):
                event_dt = timezone.make_aware(event_dt)
        except Exception:
            event_dt = timezone.now()
    else:
        event_dt = timezone.now()

    device_name = payload.get("device_name") or payload.get("deviceName") or "Turniket"
    log = AccessLog.objects.create(
        employee=employee,
        action=action,
        timestamp=event_dt,
        is_manual=False,
        note=f"{device_name} orqali",
    )

    return JsonResponse({
        "status": "success",
        "message": f"{employee.full_name} — {action} qayd etildi",
        "log_id": log.id,
        "employee": employee.full_name,
        "action": action,
        "time": event_dt.strftime("%H:%M:%S"),
    })


# ╔═══════════════════════════════════════════════════════════╗
# ║                  AUTENTIFIKATSIYA                         ║
# ╚═══════════════════════════════════════════════════════════╝

def user_login(request):
    """Tizimga kirish sahifasi."""
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "").strip()
        user = authenticate(request, username=username, password=password)
        if user is not None:
            if user.is_active:
                login(request, user)
                messages.success(request, f"Xush kelibsiz, {user.first_name or user.username}!")
                next_url = request.GET.get("next") or request.POST.get("next") or "dashboard"
                return redirect(next_url)
            else:
                messages.error(request, "Ushbu hisob nofaol qilingan. Administrator bilan bog'laning.")
        else:
            messages.error(request, "Login yoki parol noto'g'ri!")

    return render(request, "core/login.html")


def user_logout(request):
    """Tizimdan chiqish."""
    logout(request)
    messages.info(request, "Tizimdan chiqdingiz.")
    return redirect("login")


# ╔═══════════════════════════════════════════════════════════╗
# ║              FOYDALANUVCHILAR VA ROLLAR                   ║
# ╚═══════════════════════════════════════════════════════════╝

@admin_required
def user_list(request):
    """Foydalanuvchilar va ularning rollari ro'yxati (faqat Admin uchun)."""
    users = User.objects.select_related("profile").order_by("-is_superuser", "username")
    return render(request, "core/user_list.html", {
        "users": users,
        "current_page": "users",
    })


@admin_required
def user_create(request):
    """Yangi foydalanuvchi yaratish va ro'l biriktirish (faqat Admin)."""
    if request.method == "POST":
        form = UserCreateForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            password = form.cleaned_data["password"]
            user.set_password(password)
            user.save()

            role = form.cleaned_data["role"]
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.role = role
            profile.save()

            messages.success(request, f"«{user.username}» foydalanuvchisi ({profile.get_role_display()}) yaratildi!")
            return redirect("user_list")
    else:
        form = UserCreateForm()

    return render(request, "core/user_form.html", {
        "form": form,
        "title": "Yangi foydalanuvchi qo'shish",
        "current_page": "users",
    })


@admin_required
def user_edit(request, pk):
    """Foydalanuvchi ma'lumotlari va rolini tahrirlash (faqat Admin)."""
    target_user = get_object_or_404(User, pk=pk)
    target_profile, _ = UserProfile.objects.get_or_create(user=target_user)

    if request.method == "POST":
        form = UserEditForm(request.POST, instance=target_user)
        if form.is_valid():
            user = form.save(commit=False)
            new_password = form.cleaned_data.get("new_password")
            if new_password:
                user.set_password(new_password)
            user.save()

            target_profile.role = form.cleaned_data["role"]
            target_profile.save()

            messages.success(request, f"«{user.username}» ma'lumotlari va roli yangilandi!")
            return redirect("user_list")
    else:
        form = UserEditForm(
            instance=target_user,
            initial={"role": target_profile.role},
        )

    return render(request, "core/user_form.html", {
        "form": form,
        "target_user": target_user,
        "title": f"Tahrirlash: {target_user.username}",
        "current_page": "users",
    })


@admin_required
@require_POST
def user_delete(request, pk):
    """Foydalanuvchini o'chirish (o'zini o'zi o'chirish taqiqlanadi)."""
    target_user = get_object_or_404(User, pk=pk)
    if target_user == request.user:
        messages.error(request, "O'zingizning shaxsiy hisobingizni o'chira olmaysiz!")
        return redirect("user_list")

    username = target_user.username
    target_user.delete()
    messages.success(request, f"«{username}» foydalanuvchisi o'chirildi!")
    return redirect("user_list")


# ╔═══════════════════════════════════════════════════════════╗
# ║             TURNIKET QURILMALARINI BOSHQARISH             ║
# ╚═══════════════════════════════════════════════════════════╝

@security_required
def turnstile_device_list(request):
    """Turniketlar ro'yxati va real vaqtdagi holati."""
    from concurrent.futures import ThreadPoolExecutor

    devices = list(TurnstileDevice.objects.all().order_by("ip_address"))

    def _probe(dev):
        return test_terminal_connection(
            dev.ip_address, dev.username, dev.password, dev.port, timeout=2, respect_ip_lock=True
        )

    probe_results = []
    if devices:
        with ThreadPoolExecutor(max_workers=min(8, len(devices))) as pool:
            probe_results = list(pool.map(_probe, devices))

    device_statuses = []
    online_count = 0

    for dev, (is_ok, msg, info) in zip(devices, probe_results):
        if is_ok:
            online_count += 1
            status_text = "ONLINE (200 OK)"
            if info.get("model") and not dev.model_name:
                dev.model_name = info["model"]
            if info.get("serialNumber") and not dev.serial_number:
                dev.serial_number = info["serialNumber"]
        else:
            status_text = "OFFLINE"

        dev.last_status = status_text
        dev.save(update_fields=["last_status", "model_name", "serial_number"])

        today_logs = AccessLog.objects.filter(device=dev, timestamp__date=date.today()).count()

        device_statuses.append({
            "device": dev,
            "is_online": is_ok,
            "status_message": msg,
            "info": info,
            "today_logs": today_logs,
        })

    total_logs_count = AccessLog.objects.count()

    return render(request, "core/turnstile_devices.html", {
        "device_statuses": device_statuses,
        "total_devices": len(devices),
        "online_count": online_count,
        "total_logs_count": total_logs_count,
        "current_page": "turnstiles",
    })


@admin_required
def turnstile_device_create(request):
    """Yangi turniket qurilmasi qo'shish."""
    if request.method == "POST":
        form = TurnstileDeviceForm(request.POST)
        if form.is_valid():
            dev = form.save()
            clear_device_auth_cooldown(dev.ip_address, dev.port)
            # Avtomatik ulanish va modelni tekshirish
            is_ok, msg, info = test_terminal_connection(dev.ip_address, dev.username, dev.password, dev.port)
            if is_ok:
                dev.last_status = "ONLINE (200 OK)"
                dev.model_name = info.get("model", "")
                dev.serial_number = info.get("serialNumber", "")
                dev.save()
                messages.success(request, f"«{dev.name}» muvaffaqiyatli qo'shildi va aloqa o'rnatildi!")
            else:
                messages.warning(request, f"«{dev.name}» qo'shildi, lekin qurilma bilan aloqa yo'q: {msg}")
            return redirect("turnstile_device_list")
    else:
        form = TurnstileDeviceForm()

    return render(request, "core/turnstile_device_form.html", {
        "form": form,
        "title": "Yangi turniket qo'shish",
        "current_page": "turnstiles",
    })


@admin_required
def turnstile_device_edit(request, pk):
    """Turniket sozlamalarini tahrirlash."""
    device = get_object_or_404(TurnstileDevice, pk=pk)
    if request.method == "POST":
        form = TurnstileDeviceForm(request.POST, instance=device)
        if form.is_valid():
            dev = form.save()
            clear_device_auth_cooldown(dev.ip_address, dev.port)
            is_ok, msg, info = test_terminal_connection(dev.ip_address, dev.username, dev.password, dev.port)
            dev.last_status = "ONLINE (200 OK)" if is_ok else "OFFLINE"
            if is_ok and info.get("model"):
                dev.model_name = info["model"]
            if is_ok and info.get("serialNumber"):
                dev.serial_number = info["serialNumber"]
            dev.save()
            if is_ok:
                messages.success(request, f"«{dev.name}» sozlamalari yangilandi va aloqa o'rnatildi!")
            else:
                messages.warning(request, f"«{dev.name}» saqlandi, lekin aloqa yo'q: {msg}")
            return redirect("turnstile_device_list")
    else:
        form = TurnstileDeviceForm(instance=device)

    return render(request, "core/turnstile_device_form.html", {
        "form": form,
        "device": device,
        "title": f"Turniketni tahrirlash: {device.name}",
        "current_page": "turnstiles",
    })


@admin_required
@require_POST
def turnstile_device_delete(request, pk):
    """Turniketni o'chirish."""
    device = get_object_or_404(TurnstileDevice, pk=pk)
    name = device.name
    device.delete()
    messages.success(request, f"«{name}» turniketi tizimdan o'chirildi!")
    return redirect("turnstile_device_list")


@security_required
@require_POST
def turnstile_remote_control_view(request, pk):
    """Turniket eshigini masofadan boshqarish (ochish, yopish, erkin o'tish, bloklash)."""
    device = get_object_or_404(TurnstileDevice, pk=pk)
    cmd = request.POST.get("cmd", "open").strip()

    ok, msg = remote_door_control(device, cmd)

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.content_type == "application/json":
        return JsonResponse({"success": ok, "message": msg, "device": device.name})

    if ok:
        messages.success(request, f"[{device.name}]: {msg}")
    else:
        messages.error(request, f"[{device.name}]: {msg}")

    return redirect("turnstile_device_list")


@security_required
@require_POST
def turnstile_sync_device_view(request, pk):
    """Muayyan turniketdan xodimlar yoki loglarni yuklash."""
    device = get_object_or_404(TurnstileDevice, pk=pk)
    sync_type = request.POST.get("sync_type", "both")

    messages_list = []
    if sync_type in ("users", "both"):
        user_res = sync_employees_from_turnstiles(device_id=device.id)
        imported = user_res.get("imported_count", 0)
        messages_list.append(f"Xodimlar: {imported} ta yangi qo'shildi")

    if sync_type in ("logs", "both"):
        log_res = fetch_logs_from_turnstile(device, days_back=None)
        saved = log_res.get("saved", 0)
        messages_list.append(f"Loglar: {saved} ta yangi o'tish yuklandi")

    device.last_sync_time = timezone.now()
    device.save(update_fields=["last_sync_time"])

    messages.success(request, f"[{device.name}] " + "; ".join(messages_list))
    return redirect("turnstile_device_list")


@security_required
@require_POST
def turnstile_sync_all_logs_view(request):
    """Barcha turniketlardan loglarni bir bosishda tezkor yuklash."""
    days_val = request.POST.get("days", "").strip()
    days = int(days_val) if days_val.isdigit() else None
    res = sync_all_turnstile_logs(days_back=days)
    total_saved = res.get("total_saved", 0)
    if total_saved > 0:
        messages.success(request, f"Turniketlardan {total_saved} ta yangi o'tish logi tezkorlik bilan muvaffaqiyatli yuklandi!")
    else:
        messages.info(request, "Barcha yangi loglar allaqachon yuklangan. Yangi o'tishlar topilmadi.")
    return redirect(request.META.get("HTTP_REFERER", "access_log_list"))


@admin_required
@require_POST
def turnstile_sync_time_view(request, pk):
    """Turniket soatini server vaqti bilan sinxronlash."""
    device = get_object_or_404(TurnstileDevice, pk=pk)
    ok, msg = sync_device_time(device)
    if ok:
        messages.success(request, f"[{device.name}] {msg}")
    else:
        messages.error(request, f"[{device.name}] {msg}")
    return redirect("turnstile_device_list")


@security_required
def turnstile_test_connection_view(request, pk):
    """Qurilma bilan aloqani tekshirish (AJAX)."""
    device = get_object_or_404(TurnstileDevice, pk=pk)
    clear_device_auth_cooldown(device.ip_address, device.port)
    ok, msg, info = test_terminal_connection(device.ip_address, device.username, device.password, device.port)
    device.last_status = "ONLINE (200 OK)" if ok else "OFFLINE"
    if ok and info.get("model"):
        device.model_name = info["model"]
    if ok and info.get("serialNumber"):
        device.serial_number = info["serialNumber"]
    device.save()

    return JsonResponse({
        "success": ok,
        "message": msg,
        "status": device.last_status,
        "info": info,
    })


# ╔═══════════════════════════════════════════════════════════╗
# ║                  TILNI O'ZGARTIRISH                       ║
# ╚═══════════════════════════════════════════════════════════╝

def set_language_view(request):
    """Foydalanuvchi interfeys tilini (uz / ru) o'zgartirish."""
    lang = request.GET.get("lang", "uz").strip().lower()
    if lang not in ("uz", "ru"):
        lang = "uz"

    request.session["lang"] = lang
    redirect_url = request.META.get("HTTP_REFERER") or "/"
    response = redirect(redirect_url)
    response.set_cookie("lang", lang, max_age=365 * 24 * 3600)
    return response


# ╔═══════════════════════════════════════════════════════════╗
# ║             ISH JADVALLARI VA SMENA BOSHQARUVI            ║
# ╚═══════════════════════════════════════════════════════════╝

@hr_required
def work_schedule_list(request):
    """Ish jadvallari va smenalar ro'yxati."""
    schedules = WorkSchedule.objects.annotate(
        employee_count=Count("employees")
    ).order_by("-is_default", "name")

    return render(request, "core/work_schedules.html", {
        "schedules": schedules,
        "current_page": "schedules",
    })


@hr_required
def work_schedule_create(request):
    """Yangi ish jadvali qo'shish."""
    if request.method == "POST":
        form = WorkScheduleForm(request.POST)
        if form.is_valid():
            sch = form.save()
            if sch.is_default:
                WorkSchedule.objects.exclude(id=sch.id).update(is_default=False)
            messages.success(request, f"«{sch.name}» ish jadvali muvaffaqiyatli yaratildi!")
            return redirect("work_schedule_list")
    else:
        form = WorkScheduleForm()

    return render(request, "core/work_schedule_form.html", {
        "form": form,
        "title": "Yangi ish jadvali qo'shish",
        "current_page": "schedules",
    })


@hr_required
def work_schedule_edit(request, pk):
    """Ish jadvalini tahrirlash."""
    schedule = get_object_or_404(WorkSchedule, pk=pk)
    if request.method == "POST":
        form = WorkScheduleForm(request.POST, instance=schedule)
        if form.is_valid():
            sch = form.save()
            if sch.is_default:
                WorkSchedule.objects.exclude(id=sch.id).update(is_default=False)
            messages.success(request, f"«{sch.name}» jadvali yangilandi!")
            return redirect("work_schedule_list")
    else:
        form = WorkScheduleForm(instance=schedule)

    return render(request, "core/work_schedule_form.html", {
        "form": form,
        "schedule": schedule,
        "title": f"Jadvalni tahrirlash: {schedule.name}",
        "current_page": "schedules",
    })


@hr_required
@require_POST
def work_schedule_delete(request, pk):
    """Ish jadvalini o'chirish."""
    schedule = get_object_or_404(WorkSchedule, pk=pk)
    name = schedule.name
    if schedule.employees.exists():
        messages.error(request, f"«{name}» jadvalida {schedule.employees.count()} ta xodim biriktirilgan! Avval ularni boshqa jadvalga o'tkazing.")
    else:
        schedule.delete()
        messages.success(request, f"«{name}» ish jadvali tizimdan o'chirildi!")
    return redirect("work_schedule_list")




