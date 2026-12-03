"""
Turniket tizimi uchun universal davomat va ish vaqtini hisoblash servisi.
Hikvision ISAPI real o'tish loglari asosida kunlik va oylik ish soatlari,
kelish/ketish vaqtlari, kechikishlar, tushlik tanaffuslari va kelgan/kelmagan kunlarni aniq hisoblaydi.
"""

from datetime import date, datetime, timedelta, time
from typing import Dict, List, Optional, Iterable
from django.utils import timezone
from .models import Employee, AccessLog


def _compute_daily_metrics_from_logs(
    employee: Employee,
    target_date: date,
    day_logs: List[AccessLog],
) -> Dict:
    """
    Berilgan kun uchun tayyor loglar ro'yxati asosida kelish, ketish,
    kechikish, tushlik va sof ishlangan vaqtni hisoblaydi.
    """
    ws = employee.effective_work_start   # masalan 09:00
    we = employee.effective_work_end     # masalan 18:00
    ls = employee.effective_lunch_start  # masalan 13:00
    le = employee.effective_lunch_end    # masalan 14:00
    late_tol = employee.effective_late_tolerance
    early_tol = employee.effective_early_tolerance

    if not day_logs:
        return {
            "date": target_date,
            "was_present": False,
            "is_late": False,
            "late_minutes": 0,
            "early_leave": False,
            "early_leave_minutes": 0,
            "worked_seconds": 0,
            "worked_hours_str": "0 soat 0 daqiqa",
            "first_entry": "—",
            "last_exit": "—",
            "first_entry_dt": None,
            "last_exit_dt": None,
            "lunch_duration_minutes": 0,
            "logs": [],
        }

    # Loglarni vaqt bo'yicha saralash
    sorted_logs = sorted(day_logs, key=lambda x: x.timestamp)
    first_log = sorted_logs[0]
    last_log = sorted_logs[-1]
    first_local = timezone.localtime(first_log.timestamp)
    last_local = timezone.localtime(last_log.timestamp)

    # Birinchi KIRISH va oxirgi CHIQISH yozuvlarini topish
    kirish_logs = [l for l in sorted_logs if l.action == "KIRISH"]
    chiqish_logs = [l for l in sorted_logs if l.action == "CHIQISH"]

    first_entry_local = timezone.localtime(kirish_logs[0].timestamp) if kirish_logs else first_local
    last_exit_local = timezone.localtime(chiqish_logs[-1].timestamp) if chiqish_logs else None

    # Agar oxirgi harakat CHIQISH bo'lsa ketish vaqti aniq; KIRISH bo'lsa va hali ishda bo'lsa "—"
    display_first_entry = first_local.strftime("%H:%M:%S")
    if last_log.action == "CHIQISH" and last_log.id != first_log.id:
        display_last_exit = last_local.strftime("%H:%M:%S")
    elif last_exit_local and last_exit_local > first_entry_local:
        display_last_exit = last_exit_local.strftime("%H:%M:%S")
    else:
        display_last_exit = "—"

    # 1. Kechikishni aniqlash
    # Agar kunning eng birinchi logi tushlikdagi CHIQISH bo'lsa (11:30 dan keyin),
    # bu xodim ertalab kelib kirishda skaner qilmagan deb hisoblanadi va 4 soat kechikish qo'yilmaydi.
    late_minutes = 0
    is_late = False
    work_start_dt = datetime.combine(target_date, ws)
    late_threshold = (work_start_dt + timedelta(minutes=late_tol)).time()

    missed_morning_scan = (first_log.action == "CHIQISH" and first_local.time() >= time(11, 30))
    if not missed_morning_scan:
        entry_check_time = first_entry_local.time()
        if entry_check_time > late_threshold and entry_check_time < time(14, 0):
            is_late = True
            diff_sec = (datetime.combine(target_date, entry_check_time) - work_start_dt).total_seconds()
            late_minutes = max(0, int(diff_sec // 60))

    # 2. Tushlik vaqti hisobi (Lunch deduction)
    lunch_start_dt = datetime.combine(target_date, ls)
    lunch_end_dt = datetime.combine(target_date, le)
    planned_lunch_sec = max(0, int((lunch_end_dt - lunch_start_dt).total_seconds()))

    # Tushlik oralig'idagi (11:30..15:30) haqiqiy chiqib-kirish (>= 10 daqiqa) tanaffusini topish
    actual_lunch_sec = 0
    exit_lunch_time = None
    for l in sorted_logs:
        lt = timezone.localtime(l.timestamp)
        if l.action == "CHIQISH" and (time(11, 30) <= lt.time() <= time(14, 45)):
            if exit_lunch_time is None:
                exit_lunch_time = lt
        elif l.action == "KIRISH" and exit_lunch_time is not None and lt > exit_lunch_time:
            gap_sec = int((lt - exit_lunch_time).total_seconds())
            if 600 <= gap_sec <= 3 * 3600:
                actual_lunch_sec = gap_sec
                break
            # 10 daqiqadan qisqa eshik oldi o'tishi bo'lsa bekor qilamiz
            exit_lunch_time = None

    # 3. Ishlangan vaqtni aniqlash
    now_local = timezone.localtime(timezone.now())
    today = now_local.date()

    if len(sorted_logs) == 1:
        if target_date == today:
            effective_end_local = now_local if now_local > first_local else first_local
            total_span = effective_end_local - first_local
            if total_span >= timedelta(hours=5) and first_local.time() <= ls and effective_end_local.time() >= le:
                lunch_deduction_sec = planned_lunch_sec
            else:
                lunch_deduction_sec = 0
            total_span = max(timedelta(0), total_span - timedelta(seconds=lunch_deduction_sec))
        else:
            # O'tgan kunda faqat 1 ta skaner bo'lsa: standart reja (masalan 8 soat)
            planned_sec = max(0, int((datetime.combine(target_date, we) - work_start_dt).total_seconds()) - planned_lunch_sec)
            total_span = timedelta(seconds=planned_sec if planned_sec > 0 else 8 * 3600)
            lunch_deduction_sec = 0
    else:
        if target_date == today and last_log.action == "KIRISH" and now_local > last_local:
            effective_end_local = now_local
        else:
            effective_end_local = last_local

        total_span = max(timedelta(0), effective_end_local - first_local)

        if actual_lunch_sec >= 600:
            lunch_deduction_sec = actual_lunch_sec
        elif (
            total_span >= timedelta(hours=4, minutes=30)
            and first_local.time() <= ls
            and effective_end_local.time() >= le
        ):
            lunch_deduction_sec = planned_lunch_sec
        else:
            lunch_deduction_sec = 0

        total_span = max(timedelta(0), total_span - timedelta(seconds=lunch_deduction_sec))

    worked_seconds = int(total_span.total_seconds())
    h = worked_seconds // 3600
    m = (worked_seconds % 3600) // 60

    # 4. Erta ketishni aniqlash
    early_leave = False
    early_leave_minutes = 0
    work_end_dt = datetime.combine(target_date, we)
    early_threshold = (work_end_dt - timedelta(minutes=early_tol)).time()

    if last_log.action == "CHIQISH" and last_local.time() < early_threshold and last_local.time() > time(15, 0):
        early_leave = True
        diff_sec = (work_end_dt - datetime.combine(target_date, last_local.time())).total_seconds()
        early_leave_minutes = max(0, int(diff_sec // 60))

    return {
        "date": target_date,
        "was_present": True,
        "is_late": is_late,
        "late_minutes": late_minutes,
        "early_leave": early_leave,
        "early_leave_minutes": early_leave_minutes,
        "worked_seconds": worked_seconds,
        "worked_hours_str": f"{h} soat {m} daqiqa",
        "worked_short_str": f"{h}:{m:02d}",
        "first_entry": display_first_entry,
        "last_exit": display_last_exit,
        "first_entry_dt": first_entry_local if not missed_morning_scan else None,
        "last_exit_dt": last_exit_local if (last_exit_local and last_exit_local > first_entry_local) else None,
        "lunch_duration_minutes": lunch_deduction_sec // 60,
        "logs": sorted_logs,
    }


def calculate_daily_attendance(employee: Employee, target_date: date) -> Dict:
    """
    Xodimning target_date kundagi davomatini, kelish/ketish va ishlangan vaqtini hisoblaydi.
    """
    logs = list(
        AccessLog.objects.filter(
            employee=employee,
            timestamp__date=target_date,
        )
        .select_related("device")
        .order_by("timestamp")
    )
    return _compute_daily_metrics_from_logs(employee, target_date, logs)


def _format_avg_time(seconds_list: List[int]) -> str:
    """Kun boshidan o'tgan soniyalar ro'yxatidan o'rtacha HH:MM vaqtini chiqaradi."""
    if not seconds_list:
        return "—"
    avg_sec = int(sum(seconds_list) / len(seconds_list))
    return f"{avg_sec // 3600:02d}:{(avg_sec % 3600) // 60:02d}"


def calculate_employee_attendance_report(
    employee: Employee,
    start_date: date,
    end_date: date,
    prefetched_logs: Optional[Iterable[AccessLog]] = None,
) -> Dict:
    """
    Xodimning sana oralig'idagi barcha davomat ko'rsatkichlarini
    (Kelish/ketish o'rtacha vaqti, Kelgan kunlar, Kelmagan kunlar, Kechikishlar, Jami soat)
    bitta tezkor so'rov orqali aniq hisoblaydi.
    """
    today = timezone.localtime(timezone.now()).date()
    effective_end = min(end_date, today)

    if effective_end < start_date:
        total_business_days = 0
    else:
        total_business_days = sum(
            1 for i in range((effective_end - start_date).days + 1)
            if (start_date + timedelta(days=i)).weekday() < 5
        )

    if prefetched_logs is None:
        raw_logs = list(
            AccessLog.objects.filter(
                employee=employee,
                timestamp__date__gte=start_date,
                timestamp__date__lte=effective_end,
            )
            .select_related("device")
            .order_by("timestamp")
        )
    else:
        raw_logs = list(prefetched_logs)

    logs_by_date: Dict[date, List[AccessLog]] = {}
    for l in raw_logs:
        ld = timezone.localtime(l.timestamp).date()
        if start_date <= ld <= effective_end:
            logs_by_date.setdefault(ld, []).append(l)

    active_dates = sorted(logs_by_date.keys())
    work_days_count = len(active_dates)
    worked_business_days = len([d for d in active_dates if d.weekday() < 5])
    absent_days_count = max(0, total_business_days - worked_business_days)

    total_worked_seconds = 0
    total_late_days = 0
    entry_seconds_list: List[int] = []
    exit_seconds_list: List[int] = []

    for d in active_dates:
        day_att = _compute_daily_metrics_from_logs(employee, d, logs_by_date[d])
        total_worked_seconds += day_att["worked_seconds"]
        if day_att["is_late"]:
            total_late_days += 1
        if day_att["first_entry_dt"]:
            t = day_att["first_entry_dt"].time()
            entry_seconds_list.append(t.hour * 3600 + t.minute * 60 + t.second)
        if day_att["last_exit_dt"]:
            t = day_att["last_exit_dt"].time()
            exit_seconds_list.append(t.hour * 3600 + t.minute * 60 + t.second)

    tot_h = total_worked_seconds // 3600
    tot_m = (total_worked_seconds % 3600) // 60

    return {
        "employee": employee,
        "work_days": work_days_count,
        "absent_days": absent_days_count,
        "late_days": total_late_days,
        "avg_entry": _format_avg_time(entry_seconds_list),
        "avg_exit": _format_avg_time(exit_seconds_list),
        "total_hours": f"{tot_h}:{tot_m:02d}",
        "total_worked_seconds": total_worked_seconds,
    }
