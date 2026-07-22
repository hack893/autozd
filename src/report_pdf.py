"""
月度对账单 PDF 生成
为每个客户生成PDF对账单，含已付/未付字段
"""

import logging
import os
from io import BytesIO
from pathlib import Path
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.enums import TA_CENTER
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer,
    HRFlowable, PageBreak, Image as RlImage,
)
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from PIL import Image as PilImage

from src.scanner import resolve_date_path

logger = logging.getLogger(__name__)

# Windows中文字体
for _fp in [
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msyh.ttf",
    "C:/Windows/Fonts/simsun.ttc",
]:
    if Path(_fp).exists():
        try:
            pdfmetrics.registerFont(TTFont("CN", _fp))
            CN = "CN"
            break
        except Exception:
            CN = "Helvetica"
else:
    CN = "Helvetica"


def _styles():
    ss = getSampleStyleSheet()
    ss.add(ParagraphStyle("T", fontName=CN, fontSize=18, alignment=TA_CENTER, spaceAfter=6*mm))
    ss.add(ParagraphStyle("H", fontName=CN, fontSize=13, spaceBefore=4*mm, spaceAfter=2*mm))
    ss.add(ParagraphStyle("B", fontName=CN, fontSize=10, spaceAfter=2*mm))
    return ss


def _get_pdf_thumbnail(bill: dict, bills_dir: str = "", size: int = 40) -> RlImage | None:
    """从账单记录生成PDF内嵌缩略图（支持多种日期目录格式）"""
    if not bills_dir or not bill.get("source_file"):
        return None
    name, ext = os.path.splitext(bill["source_file"])
    raw_name = f"{name}_done{ext}"
    date_str = bill.get("bill_date", "")
    cname = bill.get("customer_name", "")
    if not date_str or not cname:
        return None
    # 先找实际存在的日期目录（兼容 6-30 / 0630 等非标准格式）
    date_path = resolve_date_path(Path(bills_dir), date_str)
    img_path = date_path / cname / raw_name
    if not img_path.exists():
        return None
    try:
        img = PilImage.open(str(img_path))
        img.thumbnail((size, size), PilImage.LANCZOS)
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=60)
        buf.seek(0)
        return RlImage(buf, width=size, height=img.height * size // img.width if img.width else size)
    except Exception:
        return None


def generate_monthly_pdf(
    month: str, customer_name: str, bills: list[dict],
    output_path: str, paid_amount: float = 0,
    company_info: dict | None = None,
) -> str:
    """生成客户月度对账单PDF"""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    s = _styles()
    ci = company_info or {}
    bills_dir = ci.get("bills_dir", "")

    total = sum(b.get("amount", 0) for b in bills)
    unpaid = total - paid_amount

    doc = SimpleDocTemplate(str(output_path), pagesize=A4,
                            leftMargin=15*mm, rightMargin=15*mm,
                            topMargin=15*mm, bottomMargin=15*mm)
    elems = []

    elems.append(Paragraph("对 账 单", s["T"]))
    if ci.get("name"):
        elems.append(Paragraph(f"开票方: {ci['name']}", s["B"]))
    if ci.get("phone"):
        elems.append(Paragraph(f"电话: {ci['phone']}", s["B"]))
    elems.append(Spacer(1, 3*mm))
    elems.append(Paragraph(f"客户: {customer_name}", s["H"]))
    elems.append(Paragraph(f"月份: {month}", s["B"]))
    elems.append(Paragraph(f"打印: {datetime.now().strftime('%Y-%m-%d')}", s["B"]))
    elems.append(Spacer(1, 3*mm))
    elems.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#4472C4")))
    elems.append(Spacer(1, 3*mm))

    hdrs = ["图片", "日期", "原文件名", "尺寸(cm)", "厚度(mm)", "数量", "金额(元)"]
    data = [hdrs]
    for b in bills:
        thumb = _get_pdf_thumbnail(b, bills_dir)
        data.append([
            thumb if thumb else "",
            b.get("bill_date", ""),
            b.get("source_file", b.get("material_process", "")),
            f"{b.get('width_cm','')}×{b.get('height_cm','')}",
            f"{b.get('thickness_mm','')}" if b.get("thickness_mm") else "-",
            str(b.get("quantity", 1)),
            f"{b.get('amount',0):.2f}",
        ])
    data.append([""]*6+[""])
    data.append(["合计", "", "", "", "", "", f"{total:.2f}"])

    tbl = Table(data, colWidths=[14*mm, 26*mm, 46*mm, 28*mm, 16*mm, 14*mm, 26*mm], repeatRows=1)
    ts = TableStyle([
        ("FONTNAME", (0,0), (-1,-1), CN),
        ("FONTSIZE", (0,0), (-1,0), 9),
        ("FONTSIZE", (0,1), (-1,-1), 9),
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#4472C4")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("ALIGN", (0,0), (-1,-1), "CENTER"),
        ("GRID", (0,0), (-1,-1), 0.5, colors.grey),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#F2F2F2")]),
        ("TOPPADDING", (0,0), (-1,-1), 4),
        ("BOTTOMPADDING", (0,0), (-1,-1), 4),
    ])
    tr = len(data) - 1
    ts.add("BACKGROUND", (0,tr), (-1,tr), colors.HexColor("#D6E4F0"))
    ts.add("FONTSIZE", (0,tr), (-1,tr), 10)
    tbl.setStyle(ts)
    elems.append(tbl)

    elems.append(Spacer(1, 8*mm))
    elems.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey))
    elems.append(Spacer(1, 5*mm))

    pay = Table([
        ["应收金额:", f"¥ {total:.2f}"],
        ["已付金额:", f"¥ {paid_amount:.2f}"],
        ["未付金额:", f"¥ {unpaid:.2f}"],
    ], colWidths=[40*mm, 50*mm])
    pay.setStyle(TableStyle([
        ("FONTNAME", (0,0), (-1,-1), CN),
        ("FONTSIZE", (0,0), (-1,-1), 12),
        ("ALIGN", (1,0), (1,-1), "RIGHT"),
        ("LINEBELOW", (0,0), (-1,0), 0.5, colors.grey),
        ("LINEBELOW", (0,1), (-1,1), 0.5, colors.grey),
        ("TOPPADDING", (0,0), (-1,-1), 6),
        ("BOTTOMPADDING", (0,0), (-1,-1), 6),
        ("TEXTCOLOR", (0,2), (-1,2), colors.red),
        ("FONTSIZE", (0,2), (-1,2), 14),
    ]))
    elems.append(pay)
    elems.append(Spacer(1, 15*mm))
    elems.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey))
    elems.append(Paragraph("本对账单仅供核对使用，如有疑问请及时联系", s["B"]))

    doc.build(elems)
    logger.info(f"PDF: {output_path}")
    return str(output_path)
