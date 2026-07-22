"""
Excel报表生成模块 - 每日账单Excel
"""

import logging
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill

logger = logging.getLogger(__name__)

HEADER_FONT_WHITE = Font(name="微软雅黑", bold=True, size=10, color="FFFFFF")
HEADER_FILL = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
TITLE_FONT = Font(name="微软雅黑", bold=True, size=14)
NORMAL_FONT = Font(name="微软雅黑", size=10)
BOLD_FONT = Font(name="微软雅黑", bold=True, size=10)
MONEY_FMT = '#,##0.00'
THIN_BORDER = Border(
    left=Side("thin"), right=Side("thin"),
    top=Side("thin"), bottom=Side("thin")
)

HEADERS = ["序号", "材料工艺", "宽(cm)", "高(cm)", "面积(cm²)",
           "厚度(mm)", "数量", "单价", "金额(元)", "原文件名"]


def _style_header(ws, row, ncols):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = HEADER_FONT_WHITE
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = THIN_BORDER


def _style_cell(ws, row, col, money=False):
    cell = ws.cell(row=row, column=col)
    cell.font = NORMAL_FONT
    cell.alignment = Alignment(horizontal="center", vertical="center")
    cell.border = THIN_BORDER
    if money:
        cell.number_format = MONEY_FMT


def generate_daily_excel(bills: list[dict], output_path: str) -> str:
    """生成每日账单Excel"""
    wb = Workbook()
    default_ws = wb.active

    customers = {}
    for b in bills:
        customers.setdefault(b["customer_name"], []).append(b)

    first = True
    grand_total = grand_count = 0

    for cust_name in sorted(customers):
        cust_bills = customers[cust_name]
        ws = default_ws if first else wb.create_sheet(title=cust_name[:31])
        if first:
            ws.title = cust_name[:31]
            first = False

        # 标题
        ws.cell(row=1, column=1, value=f"{cust_name} - {bills[0]['bill_date']}").font = TITLE_FONT
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(HEADERS))

        # 表头
        for ci, h in enumerate(HEADERS, 1):
            ws.cell(row=3, column=ci, value=h)
        _style_header(ws, 3, len(HEADERS))

        # 数据
        row = 4
        cust_total = 0
        for i, b in enumerate(cust_bills, 1):
            data = [i, b.get("material_process", ""),
                    b.get("width_cm"), b.get("height_cm"),
                    b.get("area_cm2"), b.get("thickness_mm"),
                    b.get("quantity", 1), b.get("unit_price", 0), b.get("amount", 0),
                    b.get("source_file", "")]
            for ci, v in enumerate(data, 1):
                ws.cell(row=row, column=ci, value=v)
                _style_cell(ws, row, ci, ci in (8, 9))
            cust_total += b.get("amount", 0)
            row += 1

        # 小计
        ws.cell(row=row, column=1, value="小计").font = BOLD_FONT
        ws.cell(row=row, column=9, value=round(cust_total, 2)).font = BOLD_FONT
        ws.cell(row=row, column=9).number_format = MONEY_FMT
        for c in (1, 9):
            ws.cell(row=row, column=c).border = THIN_BORDER

        grand_total += cust_total
        grand_count += len(cust_bills)

        for col, w in zip("ABCDEFGHIJ", [8, 22, 10, 10, 12, 10, 8, 10, 12, 28]):
            ws.column_dimensions[col].width = w

    # 汇总页
    ws_s = wb.create_sheet(title="汇总")
    ws_s.cell(row=1, column=1, value=f"汇总 - {bills[0]['bill_date']}").font = TITLE_FONT
    ws_s.merge_cells(start_row=1, start_column=1, end_row=1, end_column=4)
    for ci, h in enumerate(["客户", "单数", "金额(元)", "状态"], 1):
        ws_s.cell(row=3, column=ci, value=h)
    _style_header(ws_s, 3, 4)

    status = bills[0].get("status", "draft") if bills else "draft"
    row = 4
    for cust_name in sorted(customers):
        ct = sum(b.get("amount", 0) for b in customers[cust_name])
        ws_s.cell(row=row, column=1, value=cust_name)
        ws_s.cell(row=row, column=2, value=len(customers[cust_name]))
        ws_s.cell(row=row, column=3, value=round(ct, 2))
        ws_s.cell(row=row, column=3).number_format = MONEY_FMT
        ws_s.cell(row=row, column=4, value="✅已确认" if status == "confirmed" else "⏳待确认")
        for c in range(1, 5):
            _style_cell(ws_s, row, c)
        row += 1

    ws_s.cell(row=row, column=1, value="总计").font = BOLD_FONT
    ws_s.cell(row=row, column=2, value=grand_count)
    ws_s.cell(row=row, column=3, value=round(grand_total, 2))
    ws_s.cell(row=row, column=3).number_format = MONEY_FMT
    for c in range(1, 5):
        ws_s.cell(row=row, column=c).border = THIN_BORDER
    for col, w in zip("ABCD", [16, 10, 14, 14]):
        ws_s.column_dimensions[col].width = w

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    logger.info(f"Excel: {output_path}")
    return output_path
