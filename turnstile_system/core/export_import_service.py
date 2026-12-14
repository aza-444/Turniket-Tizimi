"""
Excel (.xlsx) va PDF (.pdf) eksport hamda Excel/CSV import servisi.
Hisobotlar (davomat) va Kirish/Chiqish jurnali uchun.
"""

import csv
import io
import os
from datetime import date, datetime, time
from typing import Dict, Iterable, List, Optional, Tuple

from django.http import HttpResponse
from django.utils import timezone

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import AccessLog, Department, Employee, OrganizationSettings, WorkSchedule


# ╔═══════════════════════════════════════════════════════════╗
# ║                PDF UNICODE SHRIFT SOZLASH                 ║
# ╚═══════════════════════════════════════════════════════════╝

_PDF_FONT_READY = False
_PDF_FONT_REGULAR = "Helvetica"
_PDF_FONT_BOLD = "Helvetica-Bold"


def _ensure_pdf_unicode_font() -> Tuple[str, str]:
    """Kirill va O'zbek harflari to'g'ri chiqishi uchun tizimdagi Unicode TTF shriftni ro'yxatdan o'tkazadi."""
    global _PDF_FONT_READY, _PDF_FONT_REGULAR, _PDF_FONT_BOLD
    if _PDF_FONT_READY:
        return _PDF_FONT_REGULAR, _PDF_FONT_BOLD

    candidates = [
        (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf", "AppArial", "AppArialBold"),
        (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf", "AppSegoe", "AppSegoeBold"),
        (r"C:\Windows\Fonts\tahoma.ttf", r"C:\Windows\Fonts\tahomabd.ttf", "AppTahoma", "AppTahomaBold"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "AppDejaVu", "AppDejaVuBold"),
    ]
    for reg_path, bold_path, reg_name, bold_name in candidates:
        if os.path.exists(reg_path):
            try:
                pdfmetrics.registerFont(TTFont(reg_name, reg_path))
                _PDF_FONT_REGULAR = reg_name
                if os.path.exists(bold_path):
                    pdfmetrics.registerFont(TTFont(bold_name, bold_path))
                    _PDF_FONT_BOLD = bold_name
                else:
                    _PDF_FONT_BOLD = reg_name
                break
            except Exception:
                continue

    _PDF_FONT_READY = True
    return _PDF_FONT_REGULAR, _PDF_FONT_BOLD


def _get_export_org_branding(company_name_override: str = "") -> Tuple[str, Optional[str], str, str]:
    """Eksport (Excel/PDF) sarlavhasi uchun tashkilot nomi va logotip fayl yo'lini qaytaradi."""
    try:
        org = OrganizationSettings.objects.filter(pk=1).first()
    except Exception:
        org = None
    cname = (company_name_override or (org.company_name if org else "") or "").strip()
    logo_path = None
    if org and org.logo:
        try:
            p = org.logo.path
            if p and os.path.isfile(p):
                logo_path = p
        except Exception:
            logo_path = None
    phone = (org.phone if org else "") or ""
    address = (org.address if org else "") or ""
    return cname, logo_path, phone, address


def _attach_excel_org_logo(ws, logo_path: Optional[str], anchor_cell: str = "A1", max_w: int = 110, max_h: int = 34) -> bool:
    """Tashkilot logotipini Excel varag'ining sarlavha qatoriga (anchor_cell) joylashtiradi."""
    if not logo_path or not os.path.isfile(logo_path):
        return False
    try:
        from PIL import Image as PILImage
        from openpyxl.drawing.image import Image as XLImage

        with PILImage.open(logo_path) as im:
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGBA")
            im.thumbnail((max_w, max_h))
            img_buf = io.BytesIO()
            im.save(img_buf, format="PNG")
            w_px, h_px = im.size

        img_buf.seek(0)
        xl_img = XLImage(img_buf)
        xl_img.width = w_px
        xl_img.height = h_px
        ws.row_dimensions[1].height = max(float(ws.row_dimensions[1].height or 26), 36)
        ws.add_image(xl_img, anchor_cell)
        return True
    except Exception:
        return False


def _build_pdf_header_flowables(
    title_text: str,
    subtitle_text: str,
    title_style,
    sub_style,
    logo_path: Optional[str] = None,
    content_width_pt: float = 770.0,
) -> List:
    """PDF sarlavhasi uchun tashkilot logotipi va matnli sarlavhani tayyorlaydi."""
    if not logo_path or not os.path.isfile(logo_path):
        return [Paragraph(title_text, title_style), Paragraph(subtitle_text, sub_style)]

    try:
        from PIL import Image as PILImage

        with PILImage.open(logo_path) as im:
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGBA")
            orig_w, orig_h = im.size
            img_buf = io.BytesIO()
            im.save(img_buf, format="PNG")
        img_buf.seek(0)

        max_w = 34 * mm
        max_h = 14 * mm
        scale = min(max_w / max(1, orig_w), max_h / max(1, orig_h))
        w_pt = max(12.0, orig_w * scale)
        h_pt = max(12.0, orig_h * scale)

        rl_img = RLImage(img_buf, width=w_pt, height=h_pt)
        left_title = ParagraphStyle(f"{title_style.name}Left", parent=title_style, alignment=0, spaceAfter=2)
        left_sub = ParagraphStyle(f"{sub_style.name}Left", parent=sub_style, alignment=0, spaceAfter=0)

        logo_col_w = w_pt + 6 * mm
        text_col_w = max(120.0, content_width_pt - logo_col_w)
        hdr_tbl = Table(
            [[rl_img, [Paragraph(title_text, left_title), Paragraph(subtitle_text, left_sub)]]],
            colWidths=[logo_col_w, text_col_w],
        )
        hdr_tbl.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (0, 0), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ]))
        return [hdr_tbl, Spacer(1, 3.5 * mm)]
    except Exception:
        return [Paragraph(title_text, title_style), Paragraph(subtitle_text, sub_style)]


# ╔═══════════════════════════════════════════════════════════╗
# ║                   HISOBOT EKSPORT (EXCEL)                 ║
# ╚═══════════════════════════════════════════════════════════╝

def build_report_excel_bytes(
    report_data: List[Dict],
    start_date: date,
    end_date: date,
    total_work_days: int,
    department_name: str = "Barcha bo'limlar",
    company_name: str = "",
) -> bytes:
    """Davomat hisobotini formatlangan Excel (.xlsx) baytlari ko'rinishida tayyorlaydi."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Davomat hisoboti"

    title_font = Font(name="Calibri", size=14, bold=True, color="1E293B")
    subtitle_font = Font(name="Calibri", size=10, italic=True, color="475569")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    danger_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    summary_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    regular_font = Font(name="Calibri", size=10, color="0F172A")
    thin_side = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    org_name, logo_path, _, _ = _get_export_org_branding(company_name)
    title_prefix = f"{org_name} — " if org_name else ""
    ws.merge_cells("A1:K1")
    ws["A1"] = f"{title_prefix}Xodimlarning davomat hisoboti"
    ws["A1"].font = title_font
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    ws.merge_cells("A2:K2")
    ws["A2"] = (
        f"Smart Control | Davr: {start_date.strftime('%d.%m.%Y')} — {end_date.strftime('%d.%m.%Y')} | "
        f"Ish kunlari: {total_work_days} | Bo'lim: {department_name} | "
        f"Xodimlar: {len(report_data)}"
    )
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20
    _attach_excel_org_logo(ws, logo_path)

    headers = [
        "#",
        "Xodim (F.I.O.)",
        "Tabel raqami",
        "Bo'lim",
        "O'rtacha kelish",
        "O'rtacha ketish",
        "Kelgan kunlar",
        "Kelmagan kunlar",
        "Sababli / Ta'til",
        "Kechikishlar",
        "Jami soat",
    ]
    ws.append([])
    ws.append(headers)
    ws.row_dimensions[4].height = 24
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=4, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    total_work_sum = 0
    total_absent_sum = 0
    total_leave_sum = 0
    total_late_sum = 0
    total_seconds_sum = 0

    for idx, row in enumerate(report_data, start=1):
        emp = row["employee"]
        leave_days = row.get("leave_days", 0)
        total_work_sum += row["work_days"]
        total_absent_sum += row["absent_days"]
        total_leave_sum += leave_days
        total_late_sum += row["late_days"]
        total_seconds_sum += row.get("total_worked_seconds", 0)

        values = [
            idx,
            emp.full_name,
            emp.tab_number,
            emp.department_name,
            row["avg_entry"],
            row["avg_exit"],
            row["work_days"],
            row["absent_days"],
            leave_days,
            row["late_days"],
            row["total_hours"],
        ]
        ws.append(values)
        r_idx = ws.max_row
        ws.row_dimensions[r_idx].height = 20

        is_high_absent = row["absent_days"] > 5
        row_fill = danger_fill if is_high_absent else (zebra_fill if idx % 2 == 0 else None)

        for c_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.font = bold_font if c_idx in (2, 11) else regular_font
            cell.border = border
            if row_fill:
                cell.fill = row_fill
            cell.alignment = Alignment(
                horizontal="left" if c_idx in (2, 4) else "center",
                vertical="center",
            )

    tot_h = total_seconds_sum // 3600
    tot_m = (total_seconds_sum % 3600) // 60
    summary_values = [
        "",
        f"JAMI ({len(report_data)} nafar xodim)",
        "",
        "",
        "",
        "",
        total_work_sum,
        total_absent_sum,
        total_leave_sum,
        total_late_sum,
        f"{tot_h}:{tot_m:02d}",
    ]
    ws.append(summary_values)
    sum_row = ws.max_row
    ws.row_dimensions[sum_row].height = 24
    for c_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=sum_row, column=c_idx)
        cell.font = bold_font
        cell.fill = summary_fill
        cell.border = border
        cell.alignment = Alignment(
            horizontal="left" if c_idx == 2 else "center",
            vertical="center",
        )

    widths = [6, 36, 14, 22, 15, 15, 14, 15, 15, 13, 13]
    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w

    ws.freeze_panes = "A5"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


def export_report_to_excel(
    report_data: List[Dict],
    start_date: date,
    end_date: date,
    total_work_days: int,
    department_name: str = "Barcha bo'limlar",
    company_name: str = "",
) -> HttpResponse:
    """Davomat hisobotini chiroyli formatlangan Excel (.xlsx) fayl sifatida qaytaradi."""
    content = build_report_excel_bytes(
        report_data,
        start_date,
        end_date,
        total_work_days,
        department_name=department_name,
        company_name=company_name,
    )
    filename = f"davomat_hisobot_{start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}.xlsx"
    response = HttpResponse(
        content,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


# ╔═══════════════════════════════════════════════════════════╗
# ║                    HISOBOT EKSPORT (PDF)                  ║
# ╚═══════════════════════════════════════════════════════════╝

def export_report_to_pdf(
    report_data: List[Dict],
    start_date: date,
    end_date: date,
    total_work_days: int,
    department_name: str = "Barcha bo'limlar",
    company_name: str = "",
) -> HttpResponse:
    """Davomat hisobotini Unicode shriftli chiroyli PDF (A4 albom) sifatida qaytaradi."""
    font_reg, font_bold = _ensure_pdf_unicode_font()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "PdfTitle",
        parent=styles["Heading1"],
        fontName=font_bold,
        fontSize=14,
        alignment=1,
        spaceAfter=4,
        textColor=colors.HexColor("#1E293B"),
    )
    sub_style = ParagraphStyle(
        "PdfSub",
        parent=styles["Normal"],
        fontName=font_reg,
        fontSize=9,
        alignment=1,
        spaceAfter=10,
        textColor=colors.HexColor("#475569"),
    )
    cell_style = ParagraphStyle(
        "PdfCell",
        parent=styles["Normal"],
        fontName=font_reg,
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#0F172A"),
    )
    header_cell_style = ParagraphStyle(
        "PdfHeaderCell",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=8,
        leading=10,
        alignment=1,
        textColor=colors.white,
    )

    org_name, logo_path, _, _ = _get_export_org_branding(company_name)
    title_prefix = f"{org_name} — " if org_name else ""
    elements = _build_pdf_header_flowables(
        f"{title_prefix}Xodimlarning davomat hisoboti",
        f"Davr: {start_date.strftime('%d.%m.%Y')} — {end_date.strftime('%d.%m.%Y')} | "
        f"Ish kunlari: {total_work_days} | Bo'lim: {department_name} | "
        f"Xodimlar: {len(report_data)}",
        title_style,
        sub_style,
        logo_path=logo_path,
        content_width_pt=273 * mm,
    )

    headers = [
        Paragraph("#", header_cell_style),
        Paragraph("Xodim (F.I.O.)", header_cell_style),
        Paragraph("Tabel №", header_cell_style),
        Paragraph("Bo'lim", header_cell_style),
        Paragraph("O'rt. kelish", header_cell_style),
        Paragraph("O'rt. ketish", header_cell_style),
        Paragraph("Kelgan", header_cell_style),
        Paragraph("Kelmagan", header_cell_style),
        Paragraph("Sababli", header_cell_style),
        Paragraph("Kechikish", header_cell_style),
        Paragraph("Jami soat", header_cell_style),
    ]

    table_data = [headers]
    total_work_sum = 0
    total_absent_sum = 0
    total_leave_sum = 0
    total_late_sum = 0
    total_seconds_sum = 0
    danger_rows = []

    for idx, row in enumerate(report_data, start=1):
        emp = row["employee"]
        leave_days = row.get("leave_days", 0)
        total_work_sum += row["work_days"]
        total_absent_sum += row["absent_days"]
        total_leave_sum += leave_days
        total_late_sum += row["late_days"]
        total_seconds_sum += row.get("total_worked_seconds", 0)
        if row["absent_days"] > 5:
            danger_rows.append(idx)

        table_data.append([
            str(idx),
            Paragraph(emp.full_name, cell_style),
            str(emp.tab_number),
            Paragraph(emp.department_name, cell_style),
            row["avg_entry"],
            row["avg_exit"],
            str(row["work_days"]),
            str(row["absent_days"]),
            str(leave_days),
            str(row["late_days"]),
            row["total_hours"],
        ])

    tot_h = total_seconds_sum // 3600
    tot_m = (total_seconds_sum % 3600) // 60
    table_data.append([
        "",
        Paragraph(f"<b>JAMI ({len(report_data)} nafar xodim)</b>", cell_style),
        "",
        "",
        "",
        "",
        str(total_work_sum),
        str(total_absent_sum),
        str(total_leave_sum),
        str(total_late_sum),
        f"{tot_h}:{tot_m:02d}",
    ])

    col_widths = [9 * mm, 66 * mm, 17 * mm, 42 * mm, 20 * mm, 20 * mm, 17 * mm, 19 * mm, 18 * mm, 19 * mm, 22 * mm]
    tbl = Table(table_data, colWidths=col_widths, repeatRows=1)

    style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E40AF")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), font_reg),
        ("FONTSIZE", (0, 1), (-1, -1), 8),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("ALIGN", (1, 1), (1, -1), "LEFT"),
        ("ALIGN", (3, 1), (3, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#F8FAFC")]),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E2E8F0")),
        ("FONTNAME", (0, -1), (-1, -1), font_bold),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for r_idx in danger_rows:
        style_cmds.append(("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#FEE2E2")))

    tbl.setStyle(TableStyle(style_cmds))
    elements.append(tbl)
    elements.append(Spacer(1, 6))
    elements.append(
        Paragraph(
            f"Chop etilgan vaqt: {timezone.localtime(timezone.now()).strftime('%d.%m.%Y %H:%M:%S')} | Smart Control (@Aziz_555 | +998 94 002 14 44)",
            sub_style,
        )
    )

    doc.build(elements)
    buf.seek(0)

    filename = f"davomat_hisobot_{start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}.pdf"
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


# ╔═══════════════════════════════════════════════════════════╗
# ║                JURNAL EKSPORT (EXCEL VA PDF)              ║
# ╚═══════════════════════════════════════════════════════════╝

def export_logs_to_excel(logs_qs: Iterable[AccessLog], subtitle: str = "") -> HttpResponse:
    """Kirish/Chiqish jurnalini Excel (.xlsx) fayl sifatida eksport qiladi."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Kirish-Chiqish jurnali"

    title_font = Font(name="Calibri", size=14, bold=True, color="1E293B")
    subtitle_font = Font(name="Calibri", size=10, italic=True, color="475569")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    in_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    out_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    thin_side = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    org_name, logo_path, _, _ = _get_export_org_branding()
    prefix = f"{org_name} — " if org_name else ""
    ws.merge_cells("A1:I1")
    ws["A1"] = f"{prefix}Turniket kirish/chiqish jurnali"
    ws["A1"].font = title_font
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    ws.merge_cells("A2:I2")
    ws["A2"] = subtitle or f"Yaratilgan: {timezone.localtime(timezone.now()).strftime('%d.%m.%Y %H:%M')}"
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18
    _attach_excel_org_logo(ws, logo_path)

    headers = ["#", "Sana", "Vaqt", "Xodim (F.I.O.)", "Tabel №", "Bo'lim", "Harakat", "Turniket", "Izoh"]
    ws.append([])
    ws.append(headers)
    ws.row_dimensions[4].height = 22
    for c_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=4, column=c_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    for idx, log in enumerate(logs_qs, start=1):
        local_ts = timezone.localtime(log.timestamp)
        dev_name = log.device.name if log.device else ("Qo'lda" if log.is_manual else "—")
        ws.append([
            idx,
            local_ts.strftime("%d.%m.%Y"),
            local_ts.strftime("%H:%M:%S"),
            log.employee.full_name,
            log.employee.tab_number,
            log.employee.department_name,
            log.action,
            dev_name,
            log.note or "",
        ])
        r_idx = ws.max_row
        for c_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.border = border
            cell.alignment = Alignment(
                horizontal="left" if c_idx in (4, 6, 8, 9) else "center",
                vertical="center",
            )
            if c_idx == 7:
                cell.fill = in_fill if log.action == "KIRISH" else out_fill

    widths = [7, 13, 11, 34, 12, 20, 12, 28, 30]
    for idx, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
    ws.freeze_panes = "A5"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    filename = f"turniket_jurnal_{timezone.localtime(timezone.now()).strftime('%Y%m%d_%H%M')}.xlsx"
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def export_logs_to_pdf(logs_qs: Iterable[AccessLog], subtitle: str = "", max_rows: int = 3000) -> HttpResponse:
    """Kirish/Chiqish jurnalini PDF (A4 albom) sifatida eksport qiladi."""
    font_reg, font_bold = _ensure_pdf_unicode_font()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "LogPdfTitle", parent=styles["Heading1"], fontName=font_bold, fontSize=13, alignment=1, spaceAfter=4
    )
    sub_style = ParagraphStyle(
        "LogPdfSub", parent=styles["Normal"], fontName=font_reg, fontSize=8.5, alignment=1, spaceAfter=8,
        textColor=colors.HexColor("#475569"),
    )
    cell_style = ParagraphStyle(
        "LogPdfCell", parent=styles["Normal"], fontName=font_reg, fontSize=7.5, leading=9.5
    )
    hdr_style = ParagraphStyle(
        "LogPdfHdr", parent=styles["Normal"], fontName=font_bold, fontSize=7.5, alignment=1, textColor=colors.white
    )

    logs_list = list(logs_qs[:max_rows])
    truncated = len(logs_list) == max_rows

    org_name, logo_path, _, _ = _get_export_org_branding()
    prefix = f"{org_name} — " if org_name else ""
    elements = _build_pdf_header_flowables(
        f"{prefix}Turniket kirish/chiqish jurnali",
        f"{subtitle} | Yozuvlar: {len(logs_list)}" + (" (PDF uchun birinchi 3000 ta yozuv)" if truncated else ""),
        title_style,
        sub_style,
        logo_path=logo_path,
        content_width_pt=277 * mm,
    )

    headers = [
        Paragraph("#", hdr_style),
        Paragraph("Sana", hdr_style),
        Paragraph("Vaqt", hdr_style),
        Paragraph("Xodim (F.I.O.)", hdr_style),
        Paragraph("Tabel №", hdr_style),
        Paragraph("Bo'lim", hdr_style),
        Paragraph("Harakat", hdr_style),
        Paragraph("Turniket / Izoh", hdr_style),
    ]
    rows = [headers]
    for idx, log in enumerate(logs_list, start=1):
        local_ts = timezone.localtime(log.timestamp)
        dev_info = log.device.name if log.device else (log.note or ("Qo'lda" if log.is_manual else "—"))
        rows.append([
            str(idx),
            local_ts.strftime("%d.%m.%Y"),
            local_ts.strftime("%H:%M:%S"),
            Paragraph(log.employee.full_name, cell_style),
            str(log.employee.tab_number),
            Paragraph(log.employee.department_name, cell_style),
            log.action,
            Paragraph(dev_info, cell_style),
        ])

    col_widths = [10 * mm, 21 * mm, 18 * mm, 66 * mm, 18 * mm, 38 * mm, 20 * mm, 82 * mm]
    tbl = Table(rows, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F766E")),
        ("FONTNAME", (0, 0), (-1, -1), font_reg),
        ("FONTSIZE", (0, 1), (-1, -1), 7.5),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("ALIGN", (3, 1), (3, -1), "LEFT"),
        ("ALIGN", (5, 1), (5, -1), "LEFT"),
        ("ALIGN", (7, 1), (7, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(tbl)

    doc.build(elements)
    buf.seek(0)

    filename = f"turniket_jurnal_{timezone.localtime(timezone.now()).strftime('%Y%m%d_%H%M')}.pdf"
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


# ╔═══════════════════════════════════════════════════════════╗
# ║                EXCEL / CSV LOG IMPORT                     ║
# ╚═══════════════════════════════════════════════════════════╝

def _parse_datetime_flexible(date_val, time_val=None) -> Optional[datetime]:
    """Excel/CSV fayllardan sana va vaqtni moslashuvchan o'qiydi."""
    tz = timezone.get_current_timezone()

    if isinstance(date_val, datetime):
        dt = date_val
        if isinstance(time_val, time):
            dt = datetime.combine(dt.date(), time_val)
        return timezone.make_aware(dt, tz) if timezone.is_naive(dt) else dt

    if isinstance(date_val, date):
        t = time_val if isinstance(time_val, time) else time(0, 0, 0)
        if isinstance(time_val, str) and time_val.strip():
            for fmt in ("%H:%M:%S", "%H:%M"):
                try:
                    t = datetime.strptime(time_val.strip(), fmt).time()
                    break
                except ValueError:
                    pass
        return timezone.make_aware(datetime.combine(date_val, t), tz)

    raw_str = str(date_val or "").strip()
    if time_val is not None and str(time_val).strip():
        t_str = time_val.strftime("%H:%M:%S") if isinstance(time_val, (time, datetime)) else str(time_val).strip()
        if t_str not in raw_str:
            raw_str = f"{raw_str} {t_str}"

    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%d.%m.%Y %H:%M:%S",
        "%d.%m.%Y %H:%M",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
    ):
        try:
            dt = datetime.strptime(raw_str, fmt)
            return timezone.make_aware(dt, tz)
        except ValueError:
            continue
    return None


def _normalize_action(raw_action: str) -> str:
    val = str(raw_action or "").strip().lower()
    if any(k in val for k in ("chiq", "out", "exit", "вых", "уход")):
        return "CHIQISH"
    return "KIRISH"


def import_logs_from_excel(uploaded_file) -> Dict:
    """
    Excel (.xlsx) yoki CSV (.csv) fayldan kirish/chiqish loglarini bazaga import qiladi.
    Ustun nomlari moslashuvchan aniqlanadi (Tabel raqami, F.I.O., Sana, Vaqt, Harakat, Izoh).
    """
    filename = (uploaded_file.name or "").lower()
    rows_raw: List[List] = []

    if filename.endswith(".csv"):
        content = uploaded_file.read().decode("utf-8-sig", errors="replace")
        sample = content[:2048]
        delim = ";" if sample.count(";") > sample.count(",") else ","
        reader = csv.reader(io.StringIO(content), delimiter=delim)
        rows_raw = list(reader)
    elif filename.endswith(".xlsx"):
        wb = load_workbook(uploaded_file, data_only=True, read_only=True)
        ws = wb.active
        for row in ws.iter_rows(values_only=True):
            rows_raw.append(list(row))
        wb.close()
    else:
        return {"imported": 0, "skipped": 0, "errors": ["Faqat .xlsx yoki .csv fayl yuklash mumkin!"]}

    if not rows_raw:
        return {"imported": 0, "skipped": 0, "errors": ["Fayl bo'sh!"]}

    # Sarlavha qatorini topish (birinchi 5 qator ichidan)
    header_row_idx = 0
    col_map: Dict[str, int] = {}
    for r_i, row in enumerate(rows_raw[:6]):
        lowered = [str(c or "").strip().lower() for c in row]
        temp_map = {}
        for c_i, text in enumerate(lowered):
            if not text:
                continue
            if any(k in text for k in ("tabel", "табел", "emp", "id", "№")) and "tab" not in temp_map:
                if text != "#":
                    temp_map["tab"] = c_i
            elif any(k in text for k in ("f.i.o", "fio", "xodim", "ism", "ф.и.о", "сотрудник", "name")) and "name" not in temp_map:
                temp_map["name"] = c_i
            elif any(k in text for k in ("sana", "дата", "date", "timestamp")) and "date" not in temp_map:
                temp_map["date"] = c_i
            elif any(k in text for k in ("vaqt", "время", "time")) and "time" not in temp_map:
                temp_map["time"] = c_i
            elif any(k in text for k in ("harakat", "действ", "action", "direction", "yo'nalish", "статус")) and "action" not in temp_map:
                temp_map["action"] = c_i
            elif any(k in text for k in ("izoh", "примеч", "note", "turniket", "device")) and "note" not in temp_map:
                temp_map["note"] = c_i
        if ("tab" in temp_map or "name" in temp_map) and ("date" in temp_map or "time" in temp_map):
            header_row_idx = r_i
            col_map = temp_map
            break

    if not col_map:
        return {
            "imported": 0,
            "skipped": 0,
            "errors": ["Ustun sarlavhalari aniqlanmadi. Kamida 'Tabel №' (yoki 'F.I.O.') va 'Sana'/'Vaqt' ustunlari bo'lishi kerak."],
        }

    general_dept, _ = Department.objects.get_or_create(name="Umumiy bo'lim")
    default_schedule = WorkSchedule.objects.filter(is_default=True).first()
    emp_by_tab = {str(e.tab_number).strip(): e for e in Employee.objects.all()}
    emp_by_name = {e.full_name.strip().lower(): e for e in Employee.objects.all()}

    imported = 0
    skipped = 0
    errors: List[str] = []
    to_create: List[AccessLog] = []

    # Mavjud loglarni dublikat tekshirish uchun
    existing_keys = set(
        (eid, int(ts.timestamp()), act)
        for eid, ts, act in AccessLog.objects.values_list("employee_id", "timestamp", "action")
    )

    for r_i, row in enumerate(rows_raw[header_row_idx + 1:], start=header_row_idx + 2):
        if not any(row):
            continue
        tab_val = str(row[col_map["tab"]] or "").strip() if "tab" in col_map and col_map["tab"] < len(row) else ""
        name_val = str(row[col_map["name"]] or "").strip() if "name" in col_map and col_map["name"] < len(row) else ""
        date_val = row[col_map["date"]] if "date" in col_map and col_map["date"] < len(row) else None
        time_val = row[col_map["time"]] if "time" in col_map and col_map["time"] < len(row) else None
        action_val = row[col_map["action"]] if "action" in col_map and col_map["action"] < len(row) else "KIRISH"
        note_val = str(row[col_map["note"]] or "").strip() if "note" in col_map and col_map["note"] < len(row) else "Excel import"

        if not tab_val and not name_val:
            continue

        dt = _parse_datetime_flexible(date_val if date_val is not None else time_val, time_val if date_val is not None else None)
        if not dt:
            if len(errors) < 10:
                errors.append(f"{r_i}-qator: Sana/vaqt noto'g'ri formatda.")
            skipped += 1
            continue

        emp = emp_by_tab.get(tab_val) if tab_val else None
        if not emp and name_val:
            emp = emp_by_name.get(name_val.lower())
        if not emp:
            new_tab = tab_val or f"IMP-{len(emp_by_tab) + 1}"
            new_name = name_val or f"Xodim #{new_tab}"
            emp, _ = Employee.objects.get_or_create(
                tab_number=new_tab,
                defaults={
                    "full_name": new_name,
                    "card_uid": f"CARD_{new_tab}",
                    "department": general_dept,
                    "schedule": default_schedule,
                    "is_active": True,
                },
            )
            emp_by_tab[new_tab] = emp
            emp_by_name[emp.full_name.strip().lower()] = emp

        action = _normalize_action(action_val)
        key = (emp.id, int(dt.timestamp()), action)
        if key in existing_keys:
            skipped += 1
            continue

        existing_keys.add(key)
        to_create.append(
            AccessLog(
                employee=emp,
                action=action,
                timestamp=dt,
                is_manual=False,
                note=note_val[:200] or "Excel import",
            )
        )
        imported += 1

    if to_create:
        AccessLog.objects.bulk_create(to_create, batch_size=500)

    return {"imported": imported, "skipped": skipped, "errors": errors}


# ╔═══════════════════════════════════════════════════════════╗
# ║      OYLIK T-13 TABEL VA ISH HAQI EKSPORTI                ║
# ╚═══════════════════════════════════════════════════════════╝

def export_timesheet_t13_excel(t13_data: Dict, dept_name: str = "Barcha bo'limlar") -> HttpResponse:
    """Oylik T-13 tabel va ish haqi hisob-kitobini Excel (.xlsx) faylga eksport qiladi."""
    year = t13_data["year"]
    month = t13_data["month"]
    num_days = t13_data["num_days"]
    rows = t13_data["rows"]

    wb = Workbook()
    ws = wb.active
    ws.title = f"Tabel T-13 ({month:02d}.{year})"

    title_font = Font(name="Calibri", size=14, bold=True, color="0F172A")
    subtitle_font = Font(name="Calibri", size=10, italic=True, color="475569")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    present_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    late_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    absent_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    off_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    leave_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
    thin_side = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    org_name, logo_path, _, _ = _get_export_org_branding()
    prefix = f"{org_name} — " if org_name else ""
    total_cols = 4 + num_days + 9  # #, FIO, Tabel, Bolim + 1..31 + 1-15, 16-31, Keldi, Kelmadi, Kech, Soat, Jarima, OT, Jami Maosh
    last_col_letter = get_column_letter(total_cols)

    ws.merge_cells(f"A1:{last_col_letter}1")
    ws["A1"] = f"{prefix}T-13 Ish vaqti tabeli va ish haqi hisob-kitobi — {month:02d}.{year}"
    ws["A1"].font = title_font
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    ws.merge_cells(f"A2:{last_col_letter}2")
    ws["A2"] = f"Bo'lim: {dept_name} | Xodimlar: {len(rows)} | Smart Control"
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18
    _attach_excel_org_logo(ws, logo_path)

    headers = ["#", "Xodim (F.I.O.)", "Tabel №", "Bo'lim"]
    headers.extend([str(d) for d in range(1, num_days + 1)])
    headers.extend(["1–15 (Avans)", "16–31", "Keldi", "Kelmadi", "Kechikish", "Soat", "Jarima", "OT haq", "Hisoblangan maosh"])

    ws.append([])
    ws.append(headers)
    ws.row_dimensions[4].height = 26
    for c_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=4, column=c_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    for idx, row in enumerate(rows, start=1):
        emp = row["employee"]
        rep = row["report"]
        pay = row["payroll"]
        line = [idx, emp.full_name, emp.tab_number, emp.department_name]
        for cell_info in row["cells"]:
            if cell_info["code"] in ("Я", "РВ"):
                line.append(f"{cell_info['code']}\n{cell_info.get('hours_str') or cell_info['hours']}")
            else:
                line.append(cell_info["code"])
        line.extend([
            f"{row.get('half1_days', 0)}k / {row.get('half1_hours', '0:00')}",
            f"{row.get('half2_days', 0)}k / {row.get('half2_hours', '0:00')}",
            rep["work_days"],
            rep["absent_days"],
            rep["late_days"],
            rep["total_hours"],
            pay["penalty_amount"],
            pay["overtime_pay"],
            pay["net_salary"],
        ])
        ws.append(line)
        r_idx = ws.max_row
        ws.row_dimensions[r_idx].height = 26

        for c_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.border = border
            cell.font = Font(name="Calibri", size=9, bold=(c_idx == len(headers)))
            cell.alignment = Alignment(
                horizontal="left" if c_idx in (2, 4) else ("right" if c_idx >= len(headers) - 2 else "center"),
                vertical="center",
                wrap_text=True,
            )
            if c_idx >= len(headers) - 2:
                cell.number_format = "#,##0"
            if 5 <= c_idx < 5 + num_days:
                c_meta = row["cells"][c_idx - 5]
                if c_meta["css"] == "present":
                    cell.fill = present_fill
                elif c_meta["css"] == "present-late":
                    cell.fill = late_fill
                elif c_meta["css"] == "absent":
                    cell.fill = absent_fill
                elif c_meta["css"] == "leave":
                    cell.fill = leave_fill
                elif c_meta["css"] in ("off", "off-work"):
                    cell.fill = off_fill

    # Jami qatori
    totals = t13_data.get("totals", {})
    tot_line = ["", f"JAMI ({len(rows)} nafar xodim)", "", ""] + [""] * num_days + [
        "", "", totals.get("work_days", 0), totals.get("absent_days", 0), totals.get("late_days", 0),
        f"{totals.get('worked_hours', 0)} s",
        totals.get("penalty_amount", 0),
        totals.get("overtime_pay", 0),
        totals.get("net_salary", 0),
    ]
    ws.append(tot_line)
    sum_row = ws.max_row
    ws.row_dimensions[sum_row].height = 24
    for c_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=sum_row, column=c_idx)
        cell.font = Font(name="Calibri", size=9.5, bold=True)
        cell.fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
        cell.border = border
        cell.alignment = Alignment(horizontal="left" if c_idx == 2 else ("right" if c_idx >= len(headers) - 2 else "center"), vertical="center")
        if c_idx >= len(headers) - 2:
            cell.number_format = "#,##0"

    # Imzo qatorlari
    ws.append([])
    ws.append(["", "Tuzuvchi (Kadrlar bo'limi): ___________________", "", "", "", "Bosh hisobchi: ___________________", "", "", "", "", "", "Rahbar tasdiqladi: ___________________"])

    ws.column_dimensions["A"].width = 5
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 9
    ws.column_dimensions["D"].width = 16
    for d_i in range(5, 5 + num_days):
        ws.column_dimensions[get_column_letter(d_i)].width = 5.5
    tail_widths = [13, 13, 7, 8, 9, 9, 13, 13, 17]
    for off, w in enumerate(tail_widths):
        ws.column_dimensions[get_column_letter(5 + num_days + off)].width = w

    ws.freeze_panes = "E5"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"tabel_t13_{year}_{month:02d}.xlsx"
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def export_timesheet_t13_pdf(t13_data: Dict, dept_name: str = "Barcha bo'limlar") -> HttpResponse:
    """Oylik T-13 tabel va ish haqi xulosasini PDF (.pdf) faylga eksport qiladi."""
    font_reg, font_bold = _ensure_pdf_unicode_font()
    year = t13_data["year"]
    month = t13_data["month"]
    num_days = t13_data["num_days"]
    rows = t13_data["rows"]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=6 * mm,
        rightMargin=6 * mm,
        topMargin=8 * mm,
        bottomMargin=8 * mm,
        title=f"Tabel T-13 {month:02d}.{year}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "T13Title", parent=styles["Heading2"], fontName=font_bold, fontSize=12, alignment=1, spaceAfter=2
    )
    sub_style = ParagraphStyle(
        "T13Sub", parent=styles["Normal"], fontName=font_reg, fontSize=8, alignment=1, textColor=colors.HexColor("#475569"), spaceAfter=6
    )

    org_name, logo_path, _, _ = _get_export_org_branding()
    prefix = f"{org_name} — " if org_name else ""
    elements = _build_pdf_header_flowables(
        f"{prefix}T-13 Ish vaqti tabeli va ish haqi — {month:02d}.{year}",
        f"Bo'lim: {dept_name} | Xodimlar soni: {len(rows)} ta",
        title_style,
        sub_style,
        logo_path=logo_path,
        content_width_pt=285 * mm,
    )

    headers = ["#", "Xodim", "Tab"] + [str(d) for d in range(1, num_days + 1)] + ["Keldi", "Soat", "Maosh"]
    table_data = [headers]
    for idx, row in enumerate(rows, start=1):
        emp = row["employee"]
        rep = row["report"]
        pay = row["payroll"]
        short_name = emp.full_name[:22]
        line = [str(idx), short_name, str(emp.tab_number)]
        line.extend([c["code"] for c in row["cells"]])
        line.extend([str(rep["work_days"]), rep["total_hours"], f"{pay['net_salary']:,}".replace(",", " ")])
        table_data.append(line)

    totals = t13_data.get("totals", {})
    table_data.append(
        ["", f"JAMI ({len(rows)} ta)", ""]
        + [""] * num_days
        + [
            str(totals.get("work_days", 0)),
            f"{totals.get('worked_hours', 0)}s",
            totals.get("net_salary_fmt", "0"),
        ]
    )

    day_w = 5.4 * mm
    col_widths = [6 * mm, 34 * mm, 10 * mm] + [day_w] * num_days + [9 * mm, 11 * mm, 21 * mm]

    tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
    tbl_style = [
        ("FONTNAME", (0, 0), (-1, 0), font_bold),
        ("FONTNAME", (0, 1), (-1, -1), font_reg),
        ("FONTSIZE", (0, 0), (-1, 0), 6.2),
        ("FONTSIZE", (0, 1), (-1, -1), 5.8),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("ALIGN", (1, 1), (1, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 1.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 1.5),
    ]
    tbl.setStyle(TableStyle(tbl_style))
    elements.append(tbl)
    doc.build(elements)

    buf.seek(0)
    filename = f"tabel_t13_{year}_{month:02d}.pdf"
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


# ╔═══════════════════════════════════════════════════════════╗
# ║      KUNLIK KIRISH-CHIQISH VA MATRITSA EKSPORTLARI        ║
# ╚═══════════════════════════════════════════════════════════╝

def export_daily_detail_report_excel(
    daily_rows: List[Dict],
    start_date: date,
    end_date: date,
    department_name: str = "Barcha bo'limlar",
    company_name: str = "",
    title: str = "Kunlik kirish-chiqish batafsil hisoboti",
    filename_prefix: str = "kunlik_kirish_chiqish",
) -> HttpResponse:
    """Har bir kunlik kelish/ketish vaqtlarini Excel (.xlsx) formatda eksport qiladi."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Kunlik hisobot"

    title_font = Font(name="Calibri", size=14, bold=True, color="0F172A")
    subtitle_font = Font(name="Calibri", size=10, italic=True, color="475569")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
    present_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    late_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    absent_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    info_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
    thin_side = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    org_name, logo_path, _, _ = _get_export_org_branding(company_name)
    prefix = f"{org_name} — " if org_name else ""
    ws.merge_cells("A1:M1")
    ws["A1"] = f"{prefix}{title}"
    ws["A1"].font = title_font
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    ws.merge_cells("A2:M2")
    ws["A2"] = f"Smart Control | Davr: {start_date:%d.%m.%Y} — {end_date:%d.%m.%Y} | Bo'lim: {department_name} | Yozuvlar: {len(daily_rows)}"
    ws["A2"].font = subtitle_font
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18
    _attach_excel_org_logo(ws, logo_path)

    headers = [
        "#", "Sana", "Kun", "Xodim (F.I.O.)", "Tabel №", "Bo'lim",
        "Kelish vaqti", "Ketish vaqti", "Kechikish (daq)", "Erta ketish (daq)",
        "Tushlik (daq)", "Ishlangan soat", "Holat",
    ]
    ws.append([])
    ws.append(headers)
    ws.row_dimensions[4].height = 24
    for c_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=4, column=c_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    align_left = Alignment(horizontal="left", vertical="center")
    align_center = Alignment(horizontal="center", vertical="center")
    sum_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    sum_font = Font(name="Calibri", size=10, bold=True)

    total_sec = 0
    for idx, row in enumerate(daily_rows, start=1):
        emp = row["employee"]
        total_sec += int(row.get("worked_seconds", 0) or 0)
        ws.append([
            idx,
            row["date"].strftime("%d.%m.%Y"),
            row["weekday_short"],
            emp.full_name,
            emp.tab_number,
            emp.department_name,
            row["first_entry"],
            row["last_exit"],
            row["late_minutes"] if row["late_minutes"] else 0,
            row["early_leave_minutes"] if row["early_leave_minutes"] else 0,
            row["lunch_minutes"] if row["lunch_minutes"] else 0,
            row["worked_short_str"],
            row["status_label"],
        ])
        r_idx = ws.max_row
        ws.row_dimensions[r_idx].height = 20
        status_code = row["status_code"]
        status_fill = (
            present_fill if status_code in ("present", "off_worked")
            else late_fill if status_code == "late"
            else absent_fill if status_code == "absent"
            else info_fill
        )
        for c_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.border = border
            cell.alignment = align_left if c_idx in (4, 6, 13) else align_center
            if c_idx == 13:
                cell.fill = status_fill

    tot_h = total_sec // 3600
    tot_m = (total_sec % 3600) // 60
    ws.append(["", "", "", f"JAMI ({len(daily_rows)} ta qator)", "", "", "", "", "", "", "", f"{tot_h}:{tot_m:02d}", ""])
    sum_row = ws.max_row
    for c_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=sum_row, column=c_idx)
        cell.font = sum_font
        cell.border = border
        cell.fill = sum_fill
        cell.alignment = align_center

    widths = [6, 12, 6, 32, 10, 20, 12, 12, 14, 15, 12, 14, 24]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A5"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"{filename_prefix}_{start_date:%Y%m%d}_{end_date:%Y%m%d}.xlsx"
    response = HttpResponse(
        buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def export_daily_detail_report_pdf(
    daily_rows: List[Dict],
    start_date: date,
    end_date: date,
    department_name: str = "Barcha bo'limlar",
    company_name: str = "",
    title: str = "Kunlik kirish-chiqish batafsil hisoboti",
    filename_prefix: str = "kunlik_kirish_chiqish",
) -> HttpResponse:
    """Har bir kunlik kelish/ketish vaqtlarini PDF (.pdf) formatda eksport qiladi."""
    font_reg, font_bold = _ensure_pdf_unicode_font()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=8 * mm,
        rightMargin=8 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("DDTitle", parent=styles["Heading2"], fontName=font_bold, fontSize=13, alignment=1, spaceAfter=3)
    sub_style = ParagraphStyle("DDSub", parent=styles["Normal"], fontName=font_reg, fontSize=8.5, alignment=1, textColor=colors.HexColor("#475569"), spaceAfter=8)
    cell_style = ParagraphStyle("DDCell", parent=styles["Normal"], fontName=font_reg, fontSize=7.2, leading=9)
    hdr_style = ParagraphStyle("DDHdr", parent=styles["Normal"], fontName=font_bold, fontSize=7.5, alignment=1, textColor=colors.white)

    org_name, logo_path, _, _ = _get_export_org_branding(company_name)
    prefix = f"{org_name} — " if org_name else ""
    elements = _build_pdf_header_flowables(
        f"{prefix}{title}",
        f"Davr: {start_date:%d.%m.%Y} — {end_date:%d.%m.%Y} | Bo'lim: {department_name} | Qatorlar: {len(daily_rows)}",
        title_style,
        sub_style,
        logo_path=logo_path,
        content_width_pt=281 * mm,
    )

    headers = [
        Paragraph("#", hdr_style),
        Paragraph("Sana", hdr_style),
        Paragraph("Kun", hdr_style),
        Paragraph("Xodim (F.I.O.)", hdr_style),
        Paragraph("Tab", hdr_style),
        Paragraph("Bo'lim", hdr_style),
        Paragraph("Kelish", hdr_style),
        Paragraph("Ketish", hdr_style),
        Paragraph("Kech.", hdr_style),
        Paragraph("Soat", hdr_style),
        Paragraph("Holat", hdr_style),
    ]
    MAX_DAILY_PDF_ROWS = 2500
    total_count = len(daily_rows)
    truncated_pdf = total_count > MAX_DAILY_PDF_ROWS
    render_rows = daily_rows[:MAX_DAILY_PDF_ROWS]

    table_data = [headers]
    for idx, row in enumerate(render_rows, start=1):
        emp = row["employee"]
        table_data.append([
            str(idx),
            row["date"].strftime("%d.%m.%Y"),
            row["weekday_short"],
            Paragraph(emp.full_name, cell_style),
            str(emp.tab_number),
            Paragraph(emp.department_name, cell_style),
            row["first_entry"],
            row["last_exit"],
            f"+{row['late_minutes']}d" if row["late_minutes"] else "—",
            row["worked_short_str"],
            Paragraph(row["status_label"], cell_style),
        ])

    if truncated_pdf:
        table_data.append([
            "",
            "",
            "",
            Paragraph(
                f"<b>Diqqat: Jami {total_count} ta qator. PDF tezligi uchun birinchi {MAX_DAILY_PDF_ROWS} tasi ko'rsatildi; to'liq ro'yxat uchun Excel (.xlsx) dan foydalaning.</b>",
                cell_style,
            ),
            "", "", "", "", "", "", "",
        ])

    col_widths = [8 * mm, 20 * mm, 10 * mm, 52 * mm, 14 * mm, 32 * mm, 18 * mm, 18 * mm, 15 * mm, 16 * mm, 44 * mm]
    tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E40AF")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), font_reg),
        ("FONTSIZE", (0, 1), (-1, -1), 7.2),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("ALIGN", (3, 1), (3, -1), "LEFT"),
        ("ALIGN", (5, 1), (5, -1), "LEFT"),
        ("ALIGN", (10, 1), (10, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elements.append(tbl)
    doc.build(elements)

    buf.seek(0)
    filename = f"{filename_prefix}_{start_date:%Y%m%d}_{end_date:%Y%m%d}.pdf"
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def export_daily_matrix_report_excel(
    matrix_data: Dict,
    start_date: date,
    end_date: date,
    department_name: str = "Barcha bo'limlar",
    company_name: str = "",
) -> HttpResponse:
    """Kunlik matritsa (har bir sana ustunida Kirish/Chiqish) Excel eksporti."""
    days = matrix_data["days"]
    rows = matrix_data["rows"]
    num_days = len(days)

    wb = Workbook()
    ws = wb.active
    ws.title = "Kunlik matritsa"

    header_font = Font(name="Calibri", size=9, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    present_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    late_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    absent_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    leave_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
    off_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    thin_side = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    org_name, logo_path, _, _ = _get_export_org_branding(company_name)
    total_cols = 4 + num_days + 3
    last_col = get_column_letter(total_cols)
    prefix = f"{org_name} — " if org_name else ""
    ws.merge_cells(f"A1:{last_col}1")
    ws["A1"] = f"{prefix}Kunlik kirish-chiqish matritsasi ({start_date:%d.%m.%Y} — {end_date:%d.%m.%Y})"
    ws["A1"].font = Font(name="Calibri", size=13, bold=True)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24
    _attach_excel_org_logo(ws, logo_path)

    headers = ["#", "Xodim", "Tabel №", "Bo'lim"] + [d.strftime("%d.%m") for d in days] + ["Keldi", "Kech.", "Soat"]
    ws.append(headers)
    ws.row_dimensions[2].height = 22
    for c_idx in range(1, len(headers) + 1):
        c = ws.cell(row=2, column=c_idx)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border

    for idx, row in enumerate(rows, start=1):
        emp = row["employee"]
        rep = row["report"]
        line = [idx, emp.full_name, emp.tab_number, emp.department_name]
        for cell_meta in row["cells"]:
            if cell_meta["first_entry_short"] or cell_meta["last_exit_short"]:
                line.append(f"{cell_meta['first_entry_short']}\n{cell_meta['last_exit_short']}")
            else:
                line.append(cell_meta["short_label"])
        line.extend([rep["work_days"], rep["late_days"], rep["total_hours"]])
        ws.append(line)
        r_idx = ws.max_row
        ws.row_dimensions[r_idx].height = 26
        for c_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.border = border
            cell.font = Font(name="Calibri", size=8.5)
            cell.alignment = Alignment(horizontal="left" if c_idx in (2, 4) else "center", vertical="center", wrap_text=True)
            if 5 <= c_idx < 5 + num_days:
                st = row["cells"][c_idx - 5]["status_code"]
                cell.fill = (
                    present_fill if st in ("present", "early")
                    else late_fill if st == "late"
                    else absent_fill if st == "absent"
                    else leave_fill if st == "leave"
                    else off_fill
                )

    ws.column_dimensions["A"].width = 5
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["D"].width = 16
    for i in range(5, 5 + num_days):
        ws.column_dimensions[get_column_letter(i)].width = 8.5
    for off_i, w in enumerate([7, 7, 9]):
        ws.column_dimensions[get_column_letter(5 + num_days + off_i)].width = w
    ws.freeze_panes = "E3"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    filename = f"kunlik_matritsa_{start_date:%Y%m%d}_{end_date:%Y%m%d}.xlsx"
    response = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def export_daily_matrix_report_pdf(
    matrix_data: Dict,
    start_date: date,
    end_date: date,
    department_name: str = "Barcha bo'limlar",
    company_name: str = "",
) -> HttpResponse:
    """Kunlik kirish-chiqish matritsasini PDF formatda eksport qiladi."""
    font_reg, font_bold = _ensure_pdf_unicode_font()
    days = matrix_data["days"]
    rows = matrix_data["rows"]
    num_days = len(days)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=6 * mm,
        rightMargin=6 * mm,
        topMargin=8 * mm,
        bottomMargin=8 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("DMTitle", parent=styles["Heading2"], fontName=font_bold, fontSize=12, alignment=1, spaceAfter=2)
    sub_style = ParagraphStyle("DMSub", parent=styles["Normal"], fontName=font_reg, fontSize=8, alignment=1, textColor=colors.HexColor("#475569"), spaceAfter=6)

    org_name, logo_path, _, _ = _get_export_org_branding(company_name)
    prefix = f"{org_name} — " if org_name else ""
    elements = _build_pdf_header_flowables(
        f"{prefix}Kunlik kirish-chiqish matritsasi",
        f"Davr: {start_date:%d.%m.%Y} — {end_date:%d.%m.%Y} | Bo'lim: {department_name} | Xodimlar: {len(rows)}",
        title_style,
        sub_style,
        logo_path=logo_path,
        content_width_pt=285 * mm,
    )

    headers = ["#", "Xodim", "Tab"] + [d.strftime("%d.%m") for d in days] + ["Keldi", "Soat"]
    table_data = [headers]
    for idx, row in enumerate(rows, start=1):
        emp = row["employee"]
        rep = row["report"]
        line = [str(idx), emp.full_name[:20], str(emp.tab_number)]
        for c_meta in row["cells"]:
            if c_meta["first_entry_short"] or c_meta["last_exit_short"]:
                line.append(f"{c_meta['first_entry_short']}\n{c_meta['last_exit_short']}")
            else:
                line.append("—" if c_meta["status_code"] == "off" else "X" if c_meta["status_code"] == "absent" else c_meta["short_label"][:3])
        line.extend([str(rep["work_days"]), rep["total_hours"]])
        table_data.append(line)

    avail_w = 285 * mm - (6 * mm + 32 * mm + 9 * mm + 9 * mm + 11 * mm)
    day_w = max(5.2 * mm, min(14 * mm, avail_w / max(1, num_days)))
    col_widths = [6 * mm, 32 * mm, 9 * mm] + [day_w] * num_days + [9 * mm, 11 * mm]

    tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), font_bold),
        ("FONTNAME", (0, 1), (-1, -1), font_reg),
        ("FONTSIZE", (0, 0), (-1, 0), 5.8),
        ("FONTSIZE", (0, 1), (-1, -1), 5.4),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("ALIGN", (1, 1), (1, -1), "LEFT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LEFTPADDING", (0, 0), (-1, -1), 1),
        ("RIGHTPADDING", (0, 0), (-1, -1), 1),
    ]))
    elements.append(tbl)
    doc.build(elements)

    buf.seek(0)
    filename = f"kunlik_matritsa_{start_date:%Y%m%d}_{end_date:%Y%m%d}.pdf"
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
