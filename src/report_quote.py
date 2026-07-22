"""
报价单PDF生成模块
=================
为每个报价生成专业PDF报价单，含明细、总价、有效期
复用 report_pdf.py 的样式和字体配置
"""

import logging
from pathlib import Path
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer,
    HRFlowable,
)

from src.report_pdf import _styles as get_pdf_styles

logger = logging.getLogger(__name__)


def generate_quote_pdf(quote: dict, output_path: str, company_info: dict = None) -> str:
    """
    生成报价单PDF

    Args:
        quote: 报价数据（来自 QuoteEngine.quick_quote 的 quote 字段）
        output_path: 输出文件路径
        company_info: 开票方信息 {name, phone, address}

    Returns:
        输出文件路径
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ci = company_info or {}
    s = get_pdf_styles()

    doc = SimpleDocTemplate(str(output_path), pagesize=A4,
                            leftMargin=15*mm, rightMargin=15*mm,
                            topMargin=15*mm, bottomMargin=15*mm)
    elems = []

    # 标题
    elems.append(Paragraph("报 价 单", s["T"]))
    elems.append(Spacer(1, 2*mm))

    # 公司信息
    if ci.get("name"):
        elems.append(Paragraph(f"报价方: {ci['name']}", s["B"]))
    if ci.get("phone"):
        elems.append(Paragraph(f"电话: {ci['phone']}", s["B"]))
    if ci.get("address"):
        elems.append(Paragraph(f"地址: {ci['address']}", s["B"]))
    elems.append(Spacer(1, 3*mm))

    # 报价头部信息
    quote_id = quote.get("id", "N/A")
    quote_date = quote.get("quote_date", datetime.now().strftime("%Y-%m-%d"))
    valid_until = quote.get("valid_until", "")
    customer = quote.get("customer_name", "未指定")

    header_data = [
        [f"报价编号: Q-{quote_id}", f"日期: {quote_date}"],
        [f"客户: {customer}", f"有效期至: {valid_until}"],
    ]
    header_tbl = Table(header_data, colWidths=[80*mm, 80*mm])
    header_tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "CN"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    elems.append(header_tbl)
    elems.append(Spacer(1, 3*mm))
    elems.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#4472C4")))
    elems.append(Spacer(1, 3*mm))

    # 报价明细表
    hdrs = ["材料工艺", "尺寸(cm)", "厚度(mm)", "数量", "单价(元)", "金额(元)"]

    w = quote.get("width_cm", "")
    h = quote.get("height_cm", "")
    dim = f"{w}x{h}" if w and h else "-"
    thick = f"{quote.get('thickness_mm', '-')}" if quote.get("thickness_mm") else "-"

    data = [hdrs]
    data.append([
        quote.get("material_process", ""),
        dim,
        thick,
        str(quote.get("quantity", 1)),
        f"{quote.get('unit_price', 0):.2f}",
        f"{quote.get('amount', 0):.2f}",
    ])

    tbl = Table(data, colWidths=[40*mm, 30*mm, 20*mm, 15*mm, 25*mm, 30*mm], repeatRows=1)
    ts = TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "CN"),
        ("FONTSIZE", (0, 0), (-1, 0), 10),
        ("FONTSIZE", (0, 1), (-1, -1), 10),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4472C4")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("ALIGN", (4, 0), (5, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ])
    tbl.setStyle(ts)
    elems.append(tbl)
    elems.append(Spacer(1, 6*mm))

    # 总金额
    total = quote.get("amount", 0)
    total_tbl = Table([
        ["合计金额:", f"¥ {total:.2f}"],
    ], colWidths=[120*mm, 40*mm])
    total_tbl.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "CN"),
        ("FONTSIZE", (0, 0), (-1, -1), 14),
        ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#D6E4F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    elems.append(total_tbl)
    elems.append(Spacer(1, 8*mm))
    elems.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey))
    elems.append(Spacer(1, 5*mm))

    # 备注和说明
    notes = quote.get("notes", "")
    if notes:
        elems.append(Paragraph(f"备注: {notes}", s["B"]))
        elems.append(Spacer(1, 3*mm))

    # 有效期说明
    elems.append(Paragraph(f"本报价单有效期至 {valid_until}", s["B"]))
    elems.append(Paragraph("此报价仅供核对使用，最终价格以实际订单为准", s["B"]))
    elems.append(Spacer(1, 15*mm))
    elems.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey))

    # 落款
    right_style = ParagraphStyle("R", fontName="CN", fontSize=10, alignment=TA_RIGHT)
    elems.append(Spacer(1, 5*mm))
    elems.append(Paragraph("报价确认人: ________________", right_style))
    elems.append(Paragraph("客户确认人: ________________", right_style))

    doc.build(elems)
    logger.info(f"报价单PDF: {output_path}")
    return str(output_path)
