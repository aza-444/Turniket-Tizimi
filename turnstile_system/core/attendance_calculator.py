"""
Turniket tizimi uchun universal davomat va ish vaqtini hisoblash servisi.
Hikvision ISAPI real o'tish loglari asosida kunlik va oylik ish soatlari,
kelish/ketish vaqtlari, kechikishlar, tushlik tanaffuslari va kelgan/kelmagan kunlarni aniq hisoblaydi.
"""

from calendar import monthrange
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
    is_night = employee.is_night_shift_employee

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

    tz = timezone.get_current_timezone()
    work_start_dt = datetime.combine(target_date, ws)
    work_end_dt = datetime.combine(target_date + (timedelta(days=1) if is_night else timedelta(0)), we)
    work_start_aware = timezone.make_aware(work_start_dt, tz)
    work_end_aware = timezone.make_aware(work_end_dt, tz)
    lunch_start_dt = datetime.combine(target_date + (timedelta(days=1) if is_night and ls < ws else timedelta(0)), ls)
    lunch_end_dt = datetime.combine(target_date + (timedelta(days=1) if is_night and le < ls else timedelta(0)), le)
    if is_night and le < ws and lunch_end_dt < lunch_start_dt:
        lunch_end_dt += timedelta(days=1)

    if is_night:
        missed_morning_scan = (
            first_log.action == "CHIQISH"
            and first_local >= work_start_aware + timedelta(hours=3)
        )
    else:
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
        elif is_night or last_exit_local.time() >= time(14, 0) or (len(clean_logs) > 1 and last_log.action == "CHIQISH"):
            display_last_exit = last_exit_local.strftime("%H:%M:%S")
        else:
            display_last_exit = "—"
    else:
        display_last_exit = "—"

    # 2. Kechikishni aniqlash
    late_minutes = 0
    is_late = False
    late_threshold = (work_start_dt + timedelta(minutes=late_tol)).time()

    if not missed_morning_scan:
        entry_check_local = first_entry_local or first_local
        if is_night:
            late_threshold_aware = work_start_aware + timedelta(minutes=late_tol)
            if entry_check_local > late_threshold_aware and entry_check_local < work_start_aware + timedelta(hours=6):
                is_late = True
                diff_sec = (entry_check_local - work_start_aware).total_seconds()
                late_minutes = max(0, int(diff_sec // 60))
        else:
            entry_check_time = entry_check_local.time()
            if entry_check_time > late_threshold and entry_check_time < time(14, 0):
                is_late = True
                diff_sec = (datetime.combine(target_date, entry_check_time) - work_start_dt).total_seconds()
                late_minutes = max(0, int(diff_sec // 60))

    # 3. Tushlik vaqti hisobi (Lunch deduction)
    planned_lunch_sec = max(0, int((lunch_end_dt - lunch_start_dt).total_seconds()))
    planned_work_sec = max(0, int((work_end_dt - work_start_dt).total_seconds()) - planned_lunch_sec)
    if planned_work_sec <= 0:
        planned_work_sec = 8 * 3600

    # Tushlik oralig'idagi (11:30..15:30) haqiqiy chiqib-kirish (>= 10 daqiqa) tanaffusini topish
    actual_lunch_sec = 0
    exit_lunch_time = None
    if not is_night:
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
        not is_night
        and missed_morning_scan
        and last_log.action == "KIRISH"
        and actual_lunch_sec >= 600
        and (last_local - first_local).total_seconds() <= actual_lunch_sec + 600
    )

    if len(clean_logs) == 1 or is_lunch_only_pair:
        if target_date == today or (is_night and now_local <= work_end_aware + timedelta(hours=2)):
            ref_start = timezone.make_aware(work_start_dt, tz) if is_lunch_only_pair else first_local
            effective_end_local = now_local if now_local > ref_start else ref_start
            total_span = effective_end_local - ref_start
            if is_lunch_only_pair:
                lunch_deduction_sec = actual_lunch_sec
            elif (
                not is_night
                and total_span >= timedelta(hours=5)
                and ref_start.time() <= ls
                and effective_end_local.time() >= le
            ):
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
        if (target_date == today or (is_night and now_local <= work_end_aware + timedelta(hours=2))) and last_log.action == "KIRISH" and now_local > last_local:
            effective_end_local = now_local
        else:
            effective_end_local = last_local

        total_span = max(timedelta(0), effective_end_local - first_local)

        if actual_lunch_sec >= 600 and total_span.total_seconds() > actual_lunch_sec + 1800:
            lunch_deduction_sec = actual_lunch_sec
        elif is_night:
            lunch_deduction_sec = planned_lunch_sec if (planned_lunch_sec > 0 and total_span >= timedelta(hours=5)) else 0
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

    if is_night:
        early_threshold_aware = work_end_aware - timedelta(minutes=early_tol)
        if last_log.action == "CHIQISH" and last_local < early_threshold_aware and last_local > work_start_aware + timedelta(hours=4):
            early_leave = True
            early_leave_minutes = max(0, int((work_end_aware - last_local).total_seconds() // 60))
    elif last_log.action == "CHIQISH" and last_local.time() < early_threshold and last_local.time() > time(15, 0):
        early_leave = True
        diff_sec = (work_end_dt - datetime.combine(target_date, last_local.time())).total_seconds()
        early_leave_minutes = max(0, int(diff_sec // 60))

    # O'rtacha kelish/ketish uchun aniq qiymatlar
    valid_entry_dt = None
    if not missed_morning_scan:
        candidate_entry = first_entry_local or first_local
        if is_night or candidate_entry.time() < time(14, 0):
            valid_entry_dt = candidate_entry

    valid_exit_dt = None
    if last_exit_local:
        if valid_entry_dt and last_exit_local > valid_entry_dt and (last_exit_local - valid_entry_dt).total_seconds() >= 600:
            valid_exit_dt = last_exit_local
        elif not valid_entry_dt and (is_night or last_exit_local.time() >= time(14, 0)):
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


def _group_logs_by_shift_date(
    employee: Employee,
    raw_logs: List[AccessLog],
    start_date: date,
    end_date: date,
) -> Dict[date, List[AccessLog]]:
    """Loglarni xodim smenasi bo'yicha (tungi smena yarim tundan oshishini hisobga olib) guruhlaydi."""
    is_night = employee.is_night_shift_employee
    ws = employee.effective_work_start
    logs_by_date: Dict[date, List[AccessLog]] = {}

    for l in raw_logs:
        local_ts = timezone.localtime(l.timestamp)
        ld = local_ts.date()
        shift_d = ld
        if is_night:
            prev_d = ld - timedelta(days=1)
            if ws >= time(14, 0) and local_ts.time() < time(13, 0):
                shift_d = prev_d
            elif ws < time(14, 0) and local_ts.time() < time(12, 0):
                if l.action == "CHIQISH" or (employee.is_working_day(prev_d) and not employee.is_working_day(ld)):
                    shift_d = prev_d
        if start_date <= shift_d <= end_date:
            logs_by_date.setdefault(shift_d, []).append(l)

    return logs_by_date


def calculate_daily_attendance(employee: Employee, target_date: date) -> Dict:
    """
    Xodimning target_date kundagi davomatini, kelish/ketish va ishlangan vaqtini hisoblaydi.
    """
    fetch_end = target_date + (timedelta(days=1) if employee.is_night_shift_employee else timedelta(0))
    start_dt, end_dt = get_local_date_range_bounds(target_date, fetch_end)
    raw_logs = list(
        AccessLog.objects.filter(
            employee=employee,
            timestamp__gte=start_dt,
            timestamp__lte=end_dt,
        )
        .select_related("device")
        .order_by("timestamp")
    )
    grouped = _group_logs_by_shift_date(employee, raw_logs, target_date, target_date)
    return _compute_daily_metrics_from_logs(employee, target_date, grouped.get(target_date, []))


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

    if effective_end < start_date:
        expected_days: List[date] = []
    else:
        holidays = holiday_dates if holiday_dates is not None else get_holiday_dates_in_range(start_date, effective_end)
        expected_days = [
            start_date + timedelta(days=i)
            for i in range((effective_end - start_date).days + 1)
            if employee.is_working_day(start_date + timedelta(days=i))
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
            fetch_end = effective_end + (timedelta(days=1) if employee.is_night_shift_employee else timedelta(0))
            start_dt, end_dt = get_local_date_range_bounds(start_date, fetch_end)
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

    logs_by_date = _group_logs_by_shift_date(employee, raw_logs, start_date, effective_end)

    active_dates = sorted(logs_by_date.keys())
    work_days_count = len(active_dates)
    worked_expected_days = len([d for d in expected_days if d in logs_by_date])
    leave_days_count = len([d for d in expected_days if d not in logs_by_date and d in emp_leaves])
    absent_days_count = max(0, len(expected_days) - worked_expected_days - leave_days_count)

    total_worked_seconds = 0
    total_late_days = 0
    total_late_minutes = 0
    total_early_leave_days = 0
    entry_seconds_list: List[int] = []
    exit_seconds_list: List[int] = []

    for d in active_dates:
        day_att = _compute_daily_metrics_from_logs(employee, d, logs_by_date[d])
        total_worked_seconds += day_att["worked_seconds"]
        if day_att["is_late"]:
            total_late_days += 1
            total_late_minutes += int(day_att.get("late_minutes", 0) or 0)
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
        "total_late_minutes": total_late_minutes,
        "early_leave_days": total_early_leave_days,
        "avg_entry": _format_avg_time(entry_seconds_list),
        "avg_exit": _format_avg_time(exit_seconds_list),
        "total_hours": f"{tot_h}:{tot_m:02d}",
        "total_worked_seconds": total_worked_seconds,
    }


def calculate_employee_payroll(employee: Employee, report_data: Dict) -> Dict:
    """
    Xodimning davomat hisoboti va maosh sozlamalari asosida ish haqi,
    ortiqcha ish haqi (overtime) va kechikish jarimasini hisoblaydi.
    """
    salary_type = getattr(employee, "salary_type", "MONTHLY") or "MONTHLY"
    base_salary = float(getattr(employee, "base_salary", 0) or 0)
    penalty_per_min = float(getattr(employee, "late_penalty_per_min", 0) or 0)
    ot_mult = float(getattr(employee, "overtime_multiplier", 1.5) or 1.5)

    planned_days = int(report_data.get("planned_work_days", 0) or 0)
    work_days = int(report_data.get("work_days", 0) or 0)
    worked_sec = int(report_data.get("total_worked_seconds", 0) or 0)
    late_minutes = int(report_data.get("total_late_minutes", 0) or 0)

    daily_plan_sec = max(3600, employee.planned_daily_work_seconds)
    planned_total_sec = planned_days * daily_plan_sec
    overtime_sec = max(0, worked_sec - planned_total_sec) if planned_total_sec > 0 else 0

    if salary_type == "HOURLY":
        hourly_rate = base_salary
        regular_sec = min(worked_sec, planned_total_sec) if planned_total_sec > 0 else worked_sec
        base_earned = (regular_sec / 3600.0) * hourly_rate
        overtime_pay = (overtime_sec / 3600.0) * hourly_rate * ot_mult
    else:
        effective_planned = max(1, planned_days)
        hourly_rate = (base_salary / (effective_planned * daily_plan_sec)) * 3600.0 if base_salary > 0 else 0.0
        payable_days = min(work_days, planned_days) if planned_days > 0 else work_days
        base_earned = (payable_days / effective_planned) * base_salary if base_salary > 0 else 0.0
        overtime_pay = (overtime_sec / 3600.0) * hourly_rate * ot_mult

    penalty_amount = round(late_minutes * penalty_per_min)
    net_salary = max(0, round(base_earned + overtime_pay - penalty_amount))

    return {
        "salary_type": salary_type,
        "base_salary": round(base_salary),
        "base_earned": round(base_earned),
        "overtime_hours": round(overtime_sec / 3600.0, 1),
        "overtime_pay": round(overtime_pay),
        "total_late_minutes": late_minutes,
        "penalty_amount": penalty_amount,
        "net_salary": net_salary,
    }


def _fmt_money(amount: float) -> str:
    return f"{int(round(amount or 0)):,}".replace(",", " ")


def build_monthly_timesheet_t13(
    employees: Iterable[Employee],
    year: int,
    month: int,
    lang: str = "uz",
) -> Dict:
    """
    Buxgalteriya uchun oylik T-13 tabel va ish haqi hisob-kitobini tuzadi.
    Kodlar:
      Я  - Ishlagan kun
      РВ - Dam olish / bayram kunida ishlagan
      НН - Sababsiz kelmagan
      В  - Dam olish / Bayram kuni
      ОТ - Mehnat ta'tili
      Б  - Kasallik varaqasi
      К  - Xizmat safari
      ОЖ - Sababli ruxsat
    """
    emp_list = list(employees)
    num_days = monthrange(year, month)[1]
    start_date = date(year, month, 1)
    end_date = date(year, month, num_days)
    days = [date(year, month, d) for d in range(1, num_days + 1)]
    today = timezone.localtime(timezone.now()).date()
    w_names = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"] if lang == "ru" else ["Du", "Se", "Cho", "Pa", "Ju", "Sha", "Ya"]

    holidays = get_holiday_dates_in_range(start_date, end_date)
    day_headers = [
        {
            "day": d.day,
            "date": d,
            "weekday": w_names[d.weekday()],
            "is_off_day": (d in holidays) or (d.weekday() >= 5),
        }
        for d in days
    ]
    emp_ids = [e.id for e in emp_list]

    leave_code_map = {
        "TATIL": "ОТ",
        "KASALLIK": "Б",
        "XIZMAT": "К",
        "SABABLI": "ОЖ",
    }
    emp_leave_types: Dict[int, Dict[date, str]] = {eid: {} for eid in emp_ids}
    emp_leave_dates: Dict[int, Set[date]] = {eid: set() for eid in emp_ids}
    if emp_ids:
        for lv in EmployeeLeave.objects.filter(
            employee_id__in=emp_ids,
            start_date__lte=end_date,
            end_date__gte=start_date,
        ):
            code = leave_code_map.get(lv.leave_type, "ОЖ")
            cur = max(start_date, lv.start_date)
            stop = min(end_date, lv.end_date)
            while cur <= stop:
                emp_leave_types[lv.employee_id][cur] = code
                emp_leave_dates[lv.employee_id].add(cur)
                cur += timedelta(days=1)

    logs_by_emp: Dict[int, List[AccessLog]] = {eid: [] for eid in emp_ids}
    if emp_ids:
        start_dt, end_dt = get_local_date_range_bounds(start_date, end_date + timedelta(days=1))
        for log in (
            AccessLog.objects.filter(
                employee_id__in=emp_ids,
                timestamp__gte=start_dt,
                timestamp__lte=end_dt,
            )
            .select_related("device")
            .order_by("timestamp")
        ):
            logs_by_emp.setdefault(log.employee_id, []).append(log)

    rows = []
    totals = {
        "employees": len(emp_list),
        "planned_days": 0,
        "work_days": 0,
        "absent_days": 0,
        "late_days": 0,
        "worked_hours": 0.0,
        "penalty_amount": 0,
        "overtime_pay": 0,
        "net_salary": 0,
    }

    for emp in emp_list:
        raw_logs = logs_by_emp.get(emp.id, [])
        grouped = _group_logs_by_shift_date(emp, raw_logs, start_date, end_date)
        report = calculate_employee_attendance_report(
            emp,
            start_date,
            end_date,
            prefetched_logs=raw_logs,
            holiday_dates=holidays,
            leave_dates=emp_leave_dates.get(emp.id, set()),
        )
        payroll = calculate_employee_payroll(emp, report)
        payroll["base_salary_fmt"] = _fmt_money(payroll["base_salary"])
        payroll["penalty_fmt"] = _fmt_money(payroll["penalty_amount"])
        payroll["overtime_pay_fmt"] = _fmt_money(payroll["overtime_pay"])
        payroll["net_salary_fmt"] = _fmt_money(payroll["net_salary"])

        half1_days = 0
        half1_sec = 0
        half2_days = 0
        half2_sec = 0
        off_work_days = 0

        cells = []
        for d in days:
            day_logs = grouped.get(d, [])
            if day_logs:
                metrics = _compute_daily_metrics_from_logs(emp, d, day_logs)
                sec = int(metrics["worked_seconds"] or 0)
                hrs = round(sec / 3600.0, 1)
                is_off = (d in holidays) or (not emp.is_working_day(d))
                if is_off:
                    off_work_days += 1
                if d.day <= 15:
                    half1_days += 1
                    half1_sec += sec
                else:
                    half2_days += 1
                    half2_sec += sec
                cells.append({
                    "date": d,
                    "day": d.day,
                    "code": "РВ" if is_off else "Я",
                    "hours": hrs,
                    "hours_str": f"{hrs:.1f}",
                    "is_late": metrics["is_late"],
                    "late_minutes": metrics["late_minutes"],
                    "css": "present-late" if metrics["is_late"] else ("off-work" if is_off else "present"),
                })
            elif d in emp_leave_types.get(emp.id, {}):
                code = emp_leave_types[emp.id][d]
                cells.append({
                    "date": d,
                    "day": d.day,
                    "code": code,
                    "hours": 0,
                    "hours_str": "",
                    "is_late": False,
                    "late_minutes": 0,
                    "css": "leave",
                })
            elif (d in holidays) or (not emp.is_working_day(d)):
                cells.append({
                    "date": d,
                    "day": d.day,
                    "code": "В",
                    "hours": 0,
                    "hours_str": "",
                    "is_late": False,
                    "late_minutes": 0,
                    "css": "off",
                })
            elif d <= today:
                cells.append({
                    "date": d,
                    "day": d.day,
                    "code": "НН",
                    "hours": 0,
                    "hours_str": "",
                    "is_late": False,
                    "late_minutes": 0,
                    "css": "absent",
                })
            else:
                cells.append({
                    "date": d,
                    "day": d.day,
                    "code": "—",
                    "hours": 0,
                    "hours_str": "",
                    "is_late": False,
                    "late_minutes": 0,
                    "css": "future",
                })

        totals["planned_days"] += int(report.get("planned_work_days", 0) or 0)
        totals["work_days"] += int(report["work_days"])
        totals["absent_days"] += int(report["absent_days"])
        totals["late_days"] += int(report["late_days"])
        totals["worked_hours"] += round(report["total_worked_seconds"] / 3600.0, 1)
        totals["penalty_amount"] += int(payroll["penalty_amount"])
        totals["overtime_pay"] += int(payroll["overtime_pay"])
        totals["net_salary"] += int(payroll["net_salary"])

        rows.append({
            "employee": emp,
            "cells": cells,
            "report": report,
            "payroll": payroll,
            "half1_days": half1_days,
            "half1_hours": f"{half1_sec // 3600}:{(half1_sec % 3600) // 60:02d}",
            "half2_days": half2_days,
            "half2_hours": f"{half2_sec // 3600}:{(half2_sec % 3600) // 60:02d}",
            "off_work_days": off_work_days,
        })

    totals["worked_hours"] = round(totals["worked_hours"], 1)
    totals["penalty_fmt"] = _fmt_money(totals["penalty_amount"])
    totals["overtime_pay_fmt"] = _fmt_money(totals["overtime_pay"])
    totals["net_salary_fmt"] = _fmt_money(totals["net_salary"])

    return {
        "year": year,
        "month": month,
        "num_days": num_days,
        "start_date": start_date,
        "end_date": end_date,
        "days": days,
        "day_headers": day_headers,
        "holidays": holidays,
        "rows": rows,
        "totals": totals,
    }


_WEEKDAY_SHORT_UZ = ["Du", "Se", "Cho", "Pa", "Ju", "Sha", "Ya"]
_WEEKDAY_SHORT_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def build_daily_detail_report(
    employees: Iterable[Employee],
    start_date: date,
    end_date: date,
    logs_by_emp: Optional[Dict[int, List[AccessLog]]] = None,
    holiday_dates: Optional[Set[date]] = None,
    leaves_map: Optional[Dict[int, Set[date]]] = None,
    status_filter: str = "",
    discipline_only: bool = False,
    lang: str = "uz",
) -> List[Dict]:
    """
    Tanlangan sana oralig'i bo'yicha har bir xodimning HAR BIR KUNLIK
    kelish va ketish vaqtini, kechikish/erta ketish va ishlangan soatini qaytaradi.
    """
    today = timezone.localtime(timezone.now()).date()
    effective_end = min(end_date, today)
    emp_list = list(employees)
    if not emp_list or effective_end < start_date:
        return []

    holidays = holiday_dates if holiday_dates is not None else get_holiday_dates_in_range(start_date, effective_end)
    emp_ids = [e.id for e in emp_list]
    if leaves_map is None:
        leaves_map = get_employee_leave_dates_map(emp_ids, start_date, effective_end)

    if logs_by_emp is None:
        logs_by_emp = {eid: [] for eid in emp_ids}
        start_dt, end_dt = get_local_date_range_bounds(start_date, effective_end + timedelta(days=1))
        for log in (
            AccessLog.objects.filter(
                employee_id__in=emp_ids,
                timestamp__gte=start_dt,
                timestamp__lte=end_dt,
            )
            .select_related("device")
            .order_by("timestamp")
        ):
            logs_by_emp.setdefault(log.employee_id, []).append(log)

    num_days = (effective_end - start_date).days + 1
    days = [start_date + timedelta(days=i) for i in range(num_days)]
    is_ru = (lang == "ru")
    wd_names = _WEEKDAY_SHORT_RU if is_ru else _WEEKDAY_SHORT_UZ

    rows: List[Dict] = []
    for emp in sorted(emp_list, key=lambda e: (e.full_name or "").lower()):
        raw_logs = logs_by_emp.get(emp.id, [])
        grouped = _group_logs_by_shift_date(emp, raw_logs, start_date, effective_end)
        emp_leaves = leaves_map.get(emp.id, set())
        schedule_str = f"{emp.effective_work_start:%H:%M}–{emp.effective_work_end:%H:%M}"

        for d in days:
            day_logs = grouped.get(d, [])
            is_off = (d in holidays) or (not emp.is_working_day(d))

            if day_logs:
                metrics = _compute_daily_metrics_from_logs(emp, d, day_logs)
                if metrics["is_late"] and metrics["early_leave"]:
                    status_code = "late"
                    status_label = (
                        f"Опоздание (+{metrics['late_minutes']}м) / Уход (-{metrics['early_leave_minutes']}м)"
                        if is_ru
                        else f"Kechikish (+{metrics['late_minutes']}d) / Erta (-{metrics['early_leave_minutes']}d)"
                    )
                    badge_css = "warning"
                elif metrics["is_late"]:
                    status_code = "late"
                    status_label = (
                        f"Опоздание (+{metrics['late_minutes']} мин)"
                        if is_ru
                        else f"Kechikish (+{metrics['late_minutes']} daq)"
                    )
                    badge_css = "warning"
                elif metrics["early_leave"]:
                    status_code = "early_leave"
                    status_label = (
                        f"Ранний уход (-{metrics['early_leave_minutes']} мин)"
                        if is_ru
                        else f"Erta ketish (-{metrics['early_leave_minutes']} daq)"
                    )
                    badge_css = "info"
                elif is_off:
                    status_code = "off_worked"
                    status_label = "Работа в выходной" if is_ru else "Dam olishda ishlagan"
                    badge_css = "primary"
                else:
                    status_code = "present"
                    status_label = "Пришёл (Вовремя)" if is_ru else "Kelgan (Vaqtida)"
                    badge_css = "success"

                row = {
                    "date": d,
                    "weekday_short": wd_names[d.weekday()],
                    "employee": emp,
                    "was_present": True,
                    "first_entry": metrics["first_entry"],
                    "last_exit": metrics["last_exit"],
                    "is_late": metrics["is_late"],
                    "late_minutes": metrics["late_minutes"],
                    "early_leave": metrics["early_leave"],
                    "early_leave_minutes": metrics["early_leave_minutes"],
                    "lunch_minutes": metrics["lunch_duration_minutes"],
                    "worked_seconds": metrics["worked_seconds"],
                    "worked_short_str": metrics["worked_short_str"],
                    "status_code": status_code,
                    "status_label": status_label,
                    "badge_css": badge_css,
                    "schedule_str": schedule_str,
                }
            elif d in emp_leaves:
                row = {
                    "date": d,
                    "weekday_short": wd_names[d.weekday()],
                    "employee": emp,
                    "was_present": False,
                    "first_entry": "—",
                    "last_exit": "—",
                    "is_late": False,
                    "late_minutes": 0,
                    "early_leave": False,
                    "early_leave_minutes": 0,
                    "lunch_minutes": 0,
                    "worked_seconds": 0,
                    "worked_short_str": "0:00",
                    "status_code": "leave",
                    "status_label": "Уваж. / Отпуск" if is_ru else "Sababli / Ta'til",
                    "badge_css": "info",
                    "schedule_str": schedule_str,
                }
            elif is_off:
                continue
            else:
                row = {
                    "date": d,
                    "weekday_short": wd_names[d.weekday()],
                    "employee": emp,
                    "was_present": False,
                    "first_entry": "—",
                    "last_exit": "—",
                    "is_late": False,
                    "late_minutes": 0,
                    "early_leave": False,
                    "early_leave_minutes": 0,
                    "lunch_minutes": 0,
                    "worked_seconds": 0,
                    "worked_short_str": "0:00",
                    "status_code": "absent",
                    "status_label": "Не пришёл" if is_ru else "Kelmagan",
                    "badge_css": "danger",
                    "schedule_str": schedule_str,
                }

            if discipline_only and not (row["is_late"] or row["early_leave"] or row["status_code"] == "absent"):
                continue

            if status_filter == "present" and not row["was_present"]:
                continue
            if status_filter == "absent" and row["status_code"] != "absent":
                continue
            if status_filter == "late" and not row["is_late"]:
                continue
            if status_filter == "early_leave" and not row["early_leave"]:
                continue

            rows.append(row)

    return rows


def build_daily_matrix_report(
    employees: Iterable[Employee],
    start_date: date,
    end_date: date,
    logs_by_emp: Optional[Dict[int, List[AccessLog]]] = None,
    holiday_dates: Optional[Set[date]] = None,
    leaves_map: Optional[Dict[int, Set[date]]] = None,
    status_filter: str = "",
    max_days: int = 31,
    page: int = 1,
    lang: str = "uz",
) -> Dict:
    """
    Gorizontal kunlik matritsa: har bir xodim qatorida tanlangan davrdagi
    har bir kun ustunida aynan o'sha kungi Kirish / Chiqish (HH:MM) vaqti ko'rsatiladi.
    31 kundan uzun davrlar sahifalarga (bo'limlarga) bo'linadi.
    """
    today = timezone.localtime(timezone.now()).date()
    effective_end = min(end_date, today)
    emp_list = list(employees)
    is_ru = (lang == "ru")
    wd_names = _WEEKDAY_SHORT_RU if is_ru else _WEEKDAY_SHORT_UZ
    if effective_end < start_date:
        return {
            "days": [],
            "day_headers": [],
            "truncated": False,
            "rows": [],
            "page": 1,
            "total_pages": 1,
            "chunk_start": start_date,
            "chunk_end": start_date,
            "has_prev": False,
            "has_next": False,
            "prev_page": 1,
            "next_page": 1,
            "pages": [],
        }

    total_span_days = (effective_end - start_date).days + 1
    truncated = total_span_days > max_days
    total_pages = max(1, (total_span_days + max_days - 1) // max_days)
    current_page = max(1, min(page, total_pages))

    chunk_start = start_date + timedelta(days=(current_page - 1) * max_days)
    chunk_end = min(effective_end, chunk_start + timedelta(days=max_days - 1))
    days = [chunk_start + timedelta(days=i) for i in range((chunk_end - chunk_start).days + 1)]

    pages = []
    for p_idx in range(1, total_pages + 1):
        p_start = start_date + timedelta(days=(p_idx - 1) * max_days)
        p_end = min(effective_end, p_start + timedelta(days=max_days - 1))
        pages.append({
            "num": p_idx,
            "start": p_start,
            "end": p_end,
            "active": p_idx == current_page,
        })

    holidays = holiday_dates if holiday_dates is not None else get_holiday_dates_in_range(chunk_start, chunk_end)
    emp_ids = [e.id for e in emp_list]
    if leaves_map is None:
        leaves_map = get_employee_leave_dates_map(emp_ids, chunk_start, chunk_end)

    if logs_by_emp is None:
        logs_by_emp = {eid: [] for eid in emp_ids}
        start_dt, end_dt = get_local_date_range_bounds(chunk_start, chunk_end + timedelta(days=1))
        for log in (
            AccessLog.objects.filter(
                employee_id__in=emp_ids,
                timestamp__gte=start_dt,
                timestamp__lte=end_dt,
            )
            .select_related("device")
            .order_by("timestamp")
        ):
            logs_by_emp.setdefault(log.employee_id, []).append(log)

    rows = []
    for emp in sorted(emp_list, key=lambda e: (e.full_name or "").lower()):
        raw_logs = logs_by_emp.get(emp.id, [])
        emp_leaves = leaves_map.get(emp.id, set())
        grouped = _group_logs_by_shift_date(emp, raw_logs, chunk_start, chunk_end)
        report = calculate_employee_attendance_report(
            emp,
            chunk_start,
            chunk_end,
            prefetched_logs=raw_logs,
            holiday_dates=holidays,
            leave_dates=emp_leaves,
        )

        if status_filter == "present" and report["work_days"] == 0:
            continue
        if status_filter == "absent" and report["work_days"] > 0:
            continue
        if status_filter == "late" and report["late_days"] == 0:
            continue
        if status_filter == "early_leave" and report["early_leave_days"] == 0:
            continue

        cells = []
        for d in days:
            day_logs = grouped.get(d, [])
            is_off = (d in holidays) or (not emp.is_working_day(d))
            if day_logs:
                m = _compute_daily_metrics_from_logs(emp, d, day_logs)
                fe_short = m["first_entry"][:5] if m["first_entry"] != "—" else "—"
                le_short = m["last_exit"][:5] if m["last_exit"] != "—" else "—"
                css = "late" if m["is_late"] else ("early" if m["early_leave"] else "present")
                cells.append({
                    "date": d,
                    "first_entry_short": fe_short,
                    "last_exit_short": le_short,
                    "worked_short_str": m["worked_short_str"],
                    "is_late": m["is_late"],
                    "late_minutes": m["late_minutes"],
                    "status_code": css,
                    "short_label": f"{fe_short}/{le_short}",
                    "css": css,
                })
            elif d in emp_leaves:
                cells.append({
                    "date": d,
                    "first_entry_short": "",
                    "last_exit_short": "",
                    "worked_short_str": "",
                    "is_late": False,
                    "late_minutes": 0,
                    "status_code": "leave",
                    "short_label": "Отпуск" if is_ru else "Ta'til",
                    "css": "leave",
                })
            elif is_off:
                cells.append({
                    "date": d,
                    "first_entry_short": "",
                    "last_exit_short": "",
                    "worked_short_str": "",
                    "is_late": False,
                    "late_minutes": 0,
                    "status_code": "off",
                    "short_label": "Вых" if is_ru else "Dam",
                    "css": "off",
                })
            else:
                cells.append({
                    "date": d,
                    "first_entry_short": "",
                    "last_exit_short": "",
                    "worked_short_str": "",
                    "is_late": False,
                    "late_minutes": 0,
                    "status_code": "absent",
                    "short_label": "Не пришёл" if is_ru else "Kelmadi",
                    "css": "absent",
                })

        rows.append({
            "employee": emp,
            "report": report,
            "cells": cells,
        })

    day_headers = [{"date": d, "weekday_short": wd_names[d.weekday()]} for d in days]
    return {
        "days": days,
        "day_headers": day_headers,
        "truncated": truncated,
        "rows": rows,
        "page": current_page,
        "total_pages": total_pages,
        "chunk_start": chunk_start,
        "chunk_end": chunk_end,
        "has_prev": current_page > 1,
        "has_next": current_page < total_pages,
        "prev_page": current_page - 1,
        "next_page": current_page + 1,
        "pages": pages,
    }
