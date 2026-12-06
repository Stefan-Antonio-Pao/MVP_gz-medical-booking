import re
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.errors import ValidationError
from app.services.audit_service import write_operation_log


EXPORT_HEADERS = [
    "序号",
    "姓名",
    "人员编号",
    "部门",
    "联系电话",
    "体检日期",
    "开始时间",
    "结束时间",
    "备注",
    "登记时间",
    "操作员",
    "状态",
]


def _validate_filters(filters):
    cleaned = dict(filters)
    for key in ("date", "date_from", "date_to"):
        value = (cleaned.get(key) or "").strip()
        if value:
            try:
                parsed = datetime.strptime(value, "%Y-%m-%d")
            except ValueError:
                raise ValidationError("导出日期必须使用 YYYY-MM-DD 格式")
            if parsed.strftime("%Y-%m-%d") != value:
                raise ValidationError("导出日期无效")
        cleaned[key] = value
    if cleaned["date_from"] and cleaned["date_to"] and cleaned["date_from"] > cleaned["date_to"]:
        raise ValidationError("导出开始日期不能晚于结束日期")
    limits = {"department": 100, "name": 50, "identifier": 50}
    for key, maximum in limits.items():
        value = (cleaned.get(key) or "").strip()
        if len(value) > maximum:
            raise ValidationError("导出筛选条件过长")
        cleaned[key] = value
    cleaned["include_voided"] = bool(cleaned.get("include_voided"))
    return cleaned


def _query_bookings(connection, filters):
    where = []
    params = []
    if filters.get("date"):
        where.append("d.date = ?")
        params.append(filters["date"])
    if filters.get("date_from"):
        where.append("d.date >= ?")
        params.append(filters["date_from"])
    if filters.get("date_to"):
        where.append("d.date <= ?")
        params.append(filters["date_to"])
    if filters.get("department"):
        where.append("b.department = ?")
        params.append(filters["department"])
    if filters.get("name"):
        where.append("b.patient_name LIKE ? ESCAPE '\\'")
        escaped = filters["name"].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.append("%%%s%%" % escaped)
    if filters.get("identifier"):
        where.append("b.patient_identifier = ?")
        params.append(filters["identifier"])
    if not filters.get("include_voided"):
        where.append("b.status = 'CONFIRMED'")
    sql = (
        "SELECT b.*, s.start_time, s.end_time, d.date FROM booking b "
        "JOIN time_slot s ON s.id = b.slot_id JOIN schedule_day d ON d.id = s.schedule_day_id"
    )
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY d.date, s.start_time, b.id"
    return connection.execute(sql, params).fetchall()


def safe_export_filename(label):
    cleaned = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", label).strip(" ._")
    if not cleaned:
        cleaned = "全部登记"
    return "体检登记表_%s.xlsx" % cleaned[:80]


def create_export(
    connection,
    exports_dir,
    filters,
    operator,
    ip_address="",
    now=None,
):
    filters = _validate_filters(filters)
    export_time = (now or datetime.now()).replace(microsecond=0)
    rows = _query_bookings(connection, filters)
    label = filters.get("date") or (
        "%s至%s" % (filters.get("date_from") or "开始", filters.get("date_to") or "结束")
        if filters.get("date_from") or filters.get("date_to")
        else export_time.strftime("%Y%m%d_%H%M%S")
    )
    filename = safe_export_filename(label)
    export_root = Path(exports_dir).resolve()
    path = (export_root / filename).resolve()
    if path.parent != export_root:
        raise ValidationError("导出文件名无效")

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "体检登记表"
    sheet.append(EXPORT_HEADERS)
    for index, row in enumerate(rows, 1):
        sheet.append(
            [
                index,
                row["patient_name"],
                row["patient_identifier"],
                row["department"],
                row["phone"],
                datetime.strptime(row["date"], "%Y-%m-%d").date(),
                datetime.strptime(row["start_time"], "%H:%M").time(),
                datetime.strptime(row["end_time"], "%H:%M").time(),
                row["remarks"],
                datetime.strptime(row["confirmed_at"], "%Y-%m-%d %H:%M:%S"),
                row["submitted_operator"],
                "已确认" if row["status"] == "CONFIRMED" else "已作废",
            ]
        )
    if not rows:
        sheet.append(["无符合条件的登记记录"] + [""] * (len(EXPORT_HEADERS) - 1))
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(EXPORT_HEADERS))

    thin = Side(style="thin", color="B7B7B7")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.border = border
            cell.alignment = Alignment(
                horizontal="center" if cell.column in (1, 6, 7, 8, 10, 12) else "left",
                vertical="center",
                wrap_text=cell.column == 9,
            )
    for row_number in range(2, sheet.max_row + 1):
        sheet.cell(row=row_number, column=6).number_format = "yyyy-mm-dd"
        sheet.cell(row=row_number, column=7).number_format = "hh:mm"
        sheet.cell(row=row_number, column=8).number_format = "hh:mm"
        sheet.cell(row=row_number, column=10).number_format = "yyyy-mm-dd hh:mm:ss"
    widths = [8, 14, 18, 18, 16, 14, 12, 12, 30, 21, 16, 12]
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = "A1:L%d" % max(1, sheet.max_row)
    sheet.sheet_view.showGridLines = False
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.print_title_rows = "1:1"
    sheet.page_margins.left = 0.25
    sheet.page_margins.right = 0.25
    sheet.page_margins.top = 0.5
    sheet.page_margins.bottom = 0.5
    sheet.oddFooter.center.text = "导出时间：%s" % export_time.strftime("%Y-%m-%d %H:%M:%S")
    workbook.properties.creator = "体检时间登记系统"
    workbook.properties.created = export_time
    workbook.save(str(path))

    write_operation_log(
        connection,
        operator,
        "EXPORT_XLSX",
        "export",
        filename,
        {"filters": filters, "result_count": len(rows)},
        ip_address,
        export_time.strftime("%Y-%m-%d %H:%M:%S"),
    )
    connection.commit()
    return path, len(rows)


def resolve_export_path(exports_dir, filename):
    if filename != Path(filename).name:
        raise ValidationError("导出文件名无效")
    root = Path(exports_dir).resolve()
    path = (root / filename).resolve()
    if path.parent != root or not path.is_file() or path.suffix.lower() != ".xlsx":
        raise ValidationError("导出文件不存在或路径无效")
    return path
