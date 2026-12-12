"""
Turniket tizimi uchun universal davomat va ish vaqtini hisoblash servisi.
Hikvision ISAPI real o'tish loglari asosida kunlik va oylik ish soatlari,
kelish/ketish vaqtlari, kechikishlar, tushlik tanaffuslari va kelgan/kelmagan kunlarni aniq hisoblaydi.
"""

from datetime import date, datetime, timedelta, time
from typing import Dict, List, Optional, Iterable, Set, Tuple
from django.utils import timezone
from .models import Employee, AccessLog, Holiday, EmployeeLeave

# Bir xil harakatning qisqa vaqt ichidagi takroriy (bounce/dublikat) skanerlarini birlashtirish chegarasi (soniya)
DEBOUNCE_SECONDS = 180


def get_local_date_range_bounds(start_date: date, end_date: date) -> Tuple[datetime, datetime]:
    """Lokal vaqt zonasida (Asia/Tashkent) start_date 00:00:00 dan end_date 23:59:59.999999 gacha chegarani qaytaradi."""
    tz = timezone.get_current_timezone()
    start_dt = timezone.make_aware(datetime.combine(start_date, time.min), tz)
    end_dt = timezone.make_aware(datetime.combine(end_date, time.max), tz)
    return start_dt, end_dt


def _debounce_day_logs(sorted_logs: List[AccessLog]) -> List[AccessLog]:
    """
    Turniket kamerasi oldida ketma-ket 1-3 daqiqa ichida tushgan bir xil harakatli
    takroriy (bounce) yozuvlarni bitta mantiqiy hodisaga birlashtiradi.
    KIRISH uchun klasterdagi birinchi yozuv, CHIQISH uchun oxirgi yozuv saqlanadi.
    """
    if len(sorted_logs) <= 1:
        return list(sorted_logs)

    deduped: List[AccessLog] = [sorted_logs[0]]
    for log in sorted_logs[1:]:
        prev = deduped[-1]
        gap = (log.timestamp - prev.timestamp).total_seconds()
        if log.action == prev.action and gap <= DEBOUNCE_SECONDS:
            if log.action == "CHIQISH":
                deduped[-1] = log
            # KIRISH bo'lsa birinchi (eng erta) yozuv qoladi
        else:
            deduped.append(log)
    return deduped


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
            "worked_short_str": "0:00",
            "first_entry": "—",
            "last_exit": "—",
            "first_entry_dt": None,
            "last_exit_dt": None,
            "lunch_duration_minutes": 0,
            "logs": [],
        }

    # Loglarni vaqt bo'yicha saralash va takroriy skanerlarni birlashtirish
    sorted_logs = sorted(day_logs, key=lambda x: x.timestamp)
    clean_logs = _debounce_day_logs(sorted_logs)

    first_log = clean_logs[0]
    last_log = clean_logs[-1]
    first_local = timezone.localtime(first_log.timestamp)
    last_local = timezone.localtime(last_log.timestamp)

    # Birinchi KIRISH va oxirgi CHIQISH yozuvlarini topish
    kirish_logs = [l for l in clean_logs if l.action == "KIRISH"]
    chiqish_logs = [l for l in clean_logs if l.action == "CHIQISH"]

    first_entry_local = timezone.localtime(kirish_logs[0].timestamp) if kirish_logs else None
    last_exit_local = timezone.localtime(chiqish_logs[-1].timestamp) if chiqish_logs else None

    # 1. Ertalabki kirish o'tkazib yuborilganligini aniqlash
    # Agar kunning eng birinchi logi tushlik/peshin CHIQISH bo'lsa (>= 11:30),
    # xodim ertalab kirishda skaner qilmagan deb hisoblanadi.
    missed_morning_scan = (first_log.action == "CHIQISH" and first_local.time() >= time(11, 30))

    # Ko'rsatiladigan kelish va ketish vaqtlari
    if first_entry_local and not missed_morning_scan:
        display_first_entry = first_entry_local.strftime("%H:%M:%S")
    elif not missed_morning_scan:
        display_first_entry = first_local.strftime("%H:%M:%S")
    else:
        display_first_entry = "—"

    if last_exit_local:
        if first_entry_local and not missed_morning_scan:
            if last_exit_local > first_entry_local:
                display_last_exit = last_exit_local.strftime("%H:%M:%S")
            else:
                display_last_exit = "—"
        elif last_exit_local.time() >= time(14, 0) or (len(clean_logs) > 1 and last_log.action == "CHIQISH"):
            display_last_exit = last_exit_local.strftime("%H:%M:%S")
        else:
            display_last_exit = "—"
    else:
        display_last_exit = "—"

    # 2. Kechikishni aniqlash
    late_minutes = 0
    is_late = False
    work_start_dt = datetime.combine(target_date, ws)
    work_end_dt = datetime.combine(target_date, we)
    late_threshold = (work_start_dt + timedelta(minutes=late_tol)).time()

    if not missed_morning_scan:
        entry_check_local = first_entry_local or first_local
        entry_check_time = entry_check_local.time()
        if entry_check_time > late_threshold and entry_check_time < time(14, 0):
            is_late = True
            diff_sec = (datetime.combine(target_date, entry_check_time) - work_start_dt).total_seconds()
            late_minutes = max(0, int(diff_sec // 60))

    # 3. Tushlik vaqti hisobi (Lunch deduction)
    lunch_start_dt = datetime.combine(target_date, ls)
    lunch_end_dt = datetime.combine(target_date, le)
    planned_lunch_sec = max(0, int((lunch_end_dt - lunch_start_dt).total_seconds()))
    planned_work_sec = max(0, int((work_end_dt - work_start_dt).total_seconds()) - planned_lunch_sec)
    if planned_work_sec <= 0:
        planned_work_sec = 8 * 3600

    # Tushlik oralig'idagi (11:30..15:30) haqiqiy chiqib-kirish (>= 10 daqiqa) tanaffusini topish
    actual_lunch_sec = 0
    exit_lunch_time = None
    for l in clean_logs:
        lt = timezone.localtime(l.timestamp)
        if l.action == "CHIQISH" and (time(11, 30) <= lt.time() <= time(14, 45)):
            if exit_lunch_time is None:
                exit_lunch_time = lt
        elif l.action == "KIRISH" and exit_lunch_time is not None and lt > exit_lunch_time:
            gap_sec = int((lt - exit_lunch_time).total_seconds())
            if 600 <= gap_sec <= 3 * 3600:
                actual_lunch_sec = gap_sec
                break
            exit_lunch_time = None

    # 4. Ishlangan vaqtni aniqlash
    now_local = timezone.localtime(timezone.now())
    today = now_local.date()

    # Faqat tushlikdagi CHIQISH -> KIRISH qayd etilgan kunni aniqlash (ertalab va kechqurun skanersiz)
    is_lunch_only_pair = (
        missed_morning_scan
        and last_log.action == "KIRISH"
        and actual_lunch_sec >= 600
        and (last_local - first_local).total_seconds() <= actual_lunch_sec + 600
    )

    if len(clean_logs) == 1 or is_lunch_only_pair:
        if target_date == today:
            ref_start = timezone.make_aware(work_start_dt, timezone.get_current_timezone()) if is_lunch_only_pair else first_local
            effective_end_local = now_local if now_local > ref_start else ref_start
            total_span = effective_end_local - ref_start
            if is_lunch_only_pair:
                lunch_deduction_sec = actual_lunch_sec
            elif total_span >= timedelta(hours=5) and ref_start.time() <= ls and effective_end_local.time() >= le:
                lunch_deduction_sec = planned_lunch_sec
            else:
                lunch_deduction_sec = 0
            total_span = max(timedelta(0), total_span - timedelta(seconds=lunch_deduction_sec))
        else:
            # O'tgan kunda faqat 1 ta mantiqiy skaner yoki faqat tushlik chiqib-kirishi bo'lsa:
            # standart rejadagi sof ish vaqti (masalan 8 soat)
            total_span = timedelta(seconds=planned_work_sec)
            lunch_deduction_sec = actual_lunch_sec if is_lunch_only_pair else 0
    else:
        if target_date == today and last_log.action == "KIRISH" and now_local > last_local:
            effective_end_local = now_local
        else:
            effective_end_local = last_local

        total_span = max(timedelta(0), effective_end_local - first_local)

        if actual_lunch_sec >= 600 and total_span.total_seconds() > actual_lunch_sec + 1800:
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

    # 5. Erta ketishni aniqlash
    early_leave = False
    early_leave_minutes = 0
    early_threshold = (work_end_dt - timedelta(minutes=early_tol)).time()

    if last_log.action == "CHIQISH" and last_local.time() < early_threshold and last_local.time() > time(15, 0):
        early_leave = True
        diff_sec = (work_end_dt - datetime.combine(target_date, last_local.time())).total_seconds()
        early_leave_minutes = max(0, int(diff_sec // 60))

    # O'rtacha kelish/ketish uchun aniq qiymatlar
    valid_entry_dt = None
    if not missed_morning_scan:
        candidate_entry = first_entry_local or first_local
        if candidate_entry.time() < time(14, 0):
            valid_entry_dt = candidate_entry

    valid_exit_dt = None
    if last_exit_local:
        if valid_entry_dt and last_exit_local > valid_entry_dt and (last_exit_local - valid_entry_dt).total_seconds() >= 600:
            valid_exit_dt = last_exit_local
        elif not valid_entry_dt and last_exit_local.time() >= time(14, 0):
            valid_exit_dt = last_exit_local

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
        "first_entry_dt": valid_entry_dt,
        "last_exit_dt": valid_exit_dt,
        "lunch_duration_minutes": lunch_deduction_sec // 60,
        "logs": sorted_logs,
    }


def calculate_daily_attendance(employee: Employee, target_date: date) -> Dict:
    """
    Xodimning target_date kundagi davomatini, kelish/ketish va ishlangan vaqtini hisoblaydi.
    """
    start_dt, end_dt = get_local_date_range_bounds(target_date, target_date)
    logs = list(
        AccessLog.objects.filter(
            employee=employee,
            timestamp__gte=start_dt,
            timestamp__lte=end_dt,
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


def get_holiday_dates_in_range(start_date: date, end_date: date) -> Set[date]:
    """Sana oralig'idagi barcha bayram va dam olish kunlarini qaytaradi (takrorlanuvchi bayramlar bilan)."""
    if end_date < start_date:
        return set()
    holidays = list(Holiday.objects.all())
    if not holidays:
        return set()

    exact_dates = {h.date for h in holidays if not h.is_recurring and start_date <= h.date <= end_date}
    recurring_md = {(h.date.month, h.date.day) for h in holidays if h.is_recurring}

    result = set(exact_dates)
    if recurring_md:
        cur = start_date
        while cur <= end_date:
            if (cur.month, cur.day) in recurring_md:
                result.add(cur)
            cur += timedelta(days=1)
    return result


def get_employee_leave_dates_map(emp_ids: List[int], start_date: date, end_date: date) -> Dict[int, Set[date]]:
    """Har bir xodim uchun sana oralig'idagi ta'til/kasallik/sababli kunlar to'plamini qaytaradi."""
    res: Dict[int, Set[date]] = {eid: set() for eid in emp_ids}
    if not emp_ids or end_date < start_date:
        return res

    leaves = EmployeeLeave.objects.filter(
        employee_id__in=emp_ids,
        start_date__lte=end_date,
        end_date__gte=start_date,
    ).values_list("employee_id", "start_date", "end_date")

    for eid, ls, le in leaves:
        cur = max(start_date, ls)
        stop = min(end_date, le)
        emp_set = res.setdefault(eid, set())
        while cur <= stop:
            emp_set.add(cur)
            cur += timedelta(days=1)
    return res


def calculate_employee_attendance_report(
    employee: Employee,
    start_date: date,
    end_date: date,
    prefetched_logs: Optional[Iterable[AccessLog]] = None,
    holiday_dates: Optional[Set[date]] = None,
    leave_dates: Optional[Set[date]] = None,
) -> Dict:
    """
    Xodimning sana oralig'idagi barcha davomat ko'rsatkichlarini
    (Kelish/ketish o'rtacha vaqti, Kelgan kunlar, Kelmagan kunlar, Ta'til/Sababli, Kechikishlar, Jami soat)
    xodimning haftalik ish jadvali, bayramlar va ta'tillarni inobatga olib aniq hisoblaydi.
    """
    today = timezone.localtime(timezone.now()).date()
    effective_end = min(end_date, today)
    emp_weekdays = employee.effective_work_weekdays

    if effective_end < start_date:
        expected_days: List[date] = []
    else:
        holidays = holiday_dates if holiday_dates is not None else get_holiday_dates_in_range(start_date, effective_end)
        expected_days = [
            start_date + timedelta(days=i)
            for i in range((effective_end - start_date).days + 1)
            if (start_date + timedelta(days=i)).weekday() in emp_weekdays
            and (start_date + timedelta(days=i)) not in holidays
        ]

    if leave_dates is None:
        if effective_end >= start_date:
            emp_leaves = get_employee_leave_dates_map([employee.id], start_date, effective_end).get(employee.id, set())
        else:
            emp_leaves = set()
    else:
        emp_leaves = leave_dates

    if prefetched_logs is None:
        if effective_end >= start_date:
            start_dt, end_dt = get_local_date_range_bounds(start_date, effective_end)
            raw_logs = list(
                AccessLog.objects.filter(
                    employee=employee,
                    timestamp__gte=start_dt,
                    timestamp__lte=end_dt,
                )
                .select_related("device")
                .order_by("timestamp")
            )
        else:
            raw_logs = []
    else:
        raw_logs = list(prefetched_logs)

    logs_by_date: Dict[date, List[AccessLog]] = {}
    for l in raw_logs:
        ld = timezone.localtime(l.timestamp).date()
        if start_date <= ld <= effective_end:
            logs_by_date.setdefault(ld, []).append(l)

    active_dates = sorted(logs_by_date.keys())
    work_days_count = len(active_dates)
    worked_expected_days = len([d for d in expected_days if d in logs_by_date])
    leave_days_count = len([d for d in expected_days if d not in logs_by_date and d in emp_leaves])
    absent_days_count = max(0, len(expected_days) - worked_expected_days - leave_days_count)

    total_worked_seconds = 0
    total_late_days = 0
    total_early_leave_days = 0
    entry_seconds_list: List[int] = []
    exit_seconds_list: List[int] = []

    for d in active_dates:
        day_att = _compute_daily_metrics_from_logs(employee, d, logs_by_date[d])
        total_worked_seconds += day_att["worked_seconds"]
        if day_att["is_late"]:
            total_late_days += 1
        if day_att["early_leave"]:
            total_early_leave_days += 1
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
        "leave_days": leave_days_count,
        "planned_work_days": len(expected_days),
        "late_days": total_late_days,
        "early_leave_days": total_early_leave_days,
        "avg_entry": _format_avg_time(entry_seconds_list),
        "avg_exit": _format_avg_time(exit_seconds_list),
        "total_hours": f"{tot_h}:{tot_m:02d}",
        "total_worked_seconds": total_worked_seconds,
    }
