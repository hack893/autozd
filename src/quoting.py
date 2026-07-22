"""
智能报价引擎
=============
将自然语言报价请求 → LLM解析 → BillingEngine计算 → 保存 → 报价单导出

流程:
  用户输入: "亚克力60x90x3mm做5个多少钱"
    -> LLMParser.parse()
    -> BillingEngine.calculate()
    -> db.save_quote()
    -> report_quote.generate_quote_pdf()
"""

import logging
from datetime import datetime, timedelta

from src.billing import BillingEngine
from src.llm_parser import LLMParser

logger = logging.getLogger(__name__)


class QuoteEngine:
    """报价引擎"""

    def __init__(self, llm_config: dict, pricing_config: dict, quoting_config: dict = None):
        self.llm_parser = LLMParser(llm_config)
        self.billing = BillingEngine(pricing_config)
        self.quoting_config = quoting_config or {}

    def quick_quote(self, text: str, customer_name: str = None) -> dict:
        """
        快速报价：自然语言 -> 结构化 -> 算价 -> 返回报价结果

        Args:
            text: 自然语言输入，如 "亚克力60x90x3mm做5个"
            customer_name: 可选客户名

        Returns:
            {"success": True/False, "quote": {结构化数据 + 金额}, "error": "错误信息"}
        """
        # 1. LLM 解析
        try:
            parsed = self.llm_parser.parse(text)
        except Exception as e:
            logger.error(f"报价解析失败: {e}")
            return {"success": False, "error": f"无法理解您的需求: {e}", "quote": None}

        if not parsed.get("material"):
            return {"success": False, "error": "未能识别材料工艺", "quote": None}

        # 2. 填入客户名
        if customer_name:
            parsed["customer"] = customer_name
        actual_customer = parsed.get("customer") or "（未指定）"

        # 3. BillingEngine 计算价格
        calc_input = {
            "material_process": parsed["material"],
            "width_cm": parsed["width_cm"],
            "height_cm": parsed["height_cm"],
            "thickness_mm": parsed["thickness_mm"],
            "quantity": parsed["quantity"],
        }
        try:
            calculated = self.billing.calculate(calc_input)
        except Exception as e:
            logger.error(f"计价计算失败: {e}")
            return {"success": False, "error": f"计价失败: {e}", "quote": None}

        # 4. 组装报价结果
        valid_days = self.quoting_config.get("valid_days", 7)
        today = datetime.now().strftime("%Y-%m-%d")
        valid_until = (datetime.now() + timedelta(days=valid_days)).strftime("%Y-%m-%d")

        quote = {
            "quote_date": today,
            "customer_name": actual_customer,
            "source_text": text,
            "material_process": parsed["material"],
            "width_cm": parsed["width_cm"],
            "height_cm": parsed["height_cm"],
            "thickness_mm": parsed["thickness_mm"],
            "quantity": parsed["quantity"],
            "area_cm2": calculated.get("area_cm2"),
            "unit_price": calculated.get("unit_price"),
            "amount": calculated.get("amount"),
            "pricing_type": calculated.get("pricing_type", "area"),
            "status": "pending",
            "valid_until": valid_until,
            "notes": parsed.get("notes", ""),
        }

        # 5. 保存到数据库
        from src import database as db
        try:
            db.init_db()
            quote_id = db.save_quote(quote)
            quote["id"] = quote_id
        except Exception as e:
            logger.error(f"报价保存失败: {e}")
            quote["id"] = None

        # 6. 检查客户欠款提醒（非拦截）
        debt_warning = None
        if actual_customer and actual_customer != "（未指定）":
            try:
                outs = db.get_customers_outstanding()
                for r in outs:
                    if r.get("customer_name") == actual_customer and r.get("outstanding", 0) > 0:
                        debt_warning = r["outstanding"]
                        break
            except Exception as e:
                logger.debug(f"欠款检查跳过: {e}")

        logger.info(
            f"报价 #{quote.get('id', '?')} | "
            f"{parsed['material']} {parsed.get('width_cm', '?')}x{parsed.get('height_cm', '?')} "
            f"x{parsed.get('quantity', 1)} = {calculated.get('amount', 0):.2f}元"
        )
        result = {"success": True, "error": None, "quote": quote}
        if debt_warning:
            result["debt_warning"] = debt_warning
        return result

    def format_quote_text(self, quote: dict) -> str:
        """将报价数据格式化为可读文本"""
        if not quote:
            return "（无报价数据）"

        lines = [
            f"📋 报价单 #{quote.get('id', 'N/A')}",
            f"  客户: {quote.get('customer_name', '未指定')}",
            f"  工艺: {quote.get('material_process', '?')}",
            f"  尺寸: {self._fmt_dim(quote)}",
            f"  数量: {quote.get('quantity', 1)}",
            f"  单价: {quote.get('unit_price', 0):.2f} 元",
            f"  ─────────────",
            f"  💰 总价: {quote.get('amount', 0):.2f} 元",
            f"  有效期至: {quote.get('valid_until', '?')}",
        ]
        if quote.get("notes"):
            lines.append(f"  备注: {quote['notes']}")
        return "\n".join(lines)

    @staticmethod
    def _fmt_dim(q: dict) -> str:
        w, h, t = q.get("width_cm"), q.get("height_cm"), q.get("thickness_mm")
        dim = f"{w}x{h}cm" if w and h else "?"
        if t:
            dim += f" x{t}mm"
        return dim
