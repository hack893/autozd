"""
LLM 账单异常检测模块
=====================
在账单处理完成后，用 LLM 检查数据是否合理：

  - 单价异常（和历史均价偏差过大）
  - 规格异常（尺寸为0、超大、超小）
  - 数量异常（超大批量）
  - 价格异常（金额过高/过低，和同工艺其他单对比）
  - 关键字段缺失

用法:
  detector = BillingAnomalyDetector(llm_config)
  anomalies = detector.check_bills(bills)
  # -> [{"bill_id": 1, "field": "amount", "level": "high",
  #      "reason": "金额异常远超同类工艺均价"}]
"""

import json
import logging

logger = logging.getLogger(__name__)

# 基础规则阈值（无LLM后备用）
_RULES = {
    "min_dim_cm": 1.0,
    "max_dim_cm": 5000.0,
    "max_quantity": 100000,
    "max_amount": 1000000.0,
    "min_unit_price": 0.01,
}


class BillingAnomalyDetector:
    """账单异常检测器

    先用统计规则做第一轮检测（快速、确定），
    再用 LLM 做第二轮语义分析（智能、灵活）。
    """

    def __init__(self, llm_config: dict | None = None):
        self.llm_config = llm_config
        self._llm = None

    def _get_llm(self):
        if self._llm is None and self.llm_config and self.llm_config.get("api_key"):
            self._llm = _AnomalyLLMClient(self.llm_config)
        return self._llm

    def check_bills(self, bills: list[dict]) -> list[dict]:
        """
        检查一批账单的异常情况

        Args:
            bills: 数据库返回的账单行列表

        Returns:
            [{"bill_id": int, "field": str, "level": str,
              "reason": str, "suggestion": str}, ...]
            level: "info" / "high" / "critical"
        """
        if not bills:
            return []

        anomalies = []

        # 第一轮：统计规则检测（所有账单）
        for b in bills:
            for a in self._rule_check(b):
                cname = b.get("customer_name", "")
                prefix = f"[{cname}] " if cname else ""
                a["reason"] = prefix + a.get("reason", "")
                anomalies.append(a)

        # 第二轮：LLM 语义检测（针对规则已标记 + 潜在遗漏）
        llm = self._get_llm()
        if llm:
            try:
                llm_results = llm.check_bills(bills, anomalies)
                existing_ids = {(a.get("bill_id"), a.get("field")) for a in anomalies}
                for a in llm_results:
                    key = (a.get("bill_id"), a.get("field"))
                    if key not in existing_ids:
                        anomalies.append(a)
                        existing_ids.add(key)
            except Exception as e:
                logger.warning(f"LLM异常检测失败，仅使用规则检测结果: {e}")

        # 按严重程度排序
        level_order = {"critical": 0, "high": 1, "info": 2}
        anomalies.sort(key=lambda a: level_order.get(a.get("level", "info"), 99))
        return anomalies

    @staticmethod
    def _rule_check(bill: dict) -> list[dict]:
        """基于统计规则的快速检测"""
        results = []
        bid = bill.get("id", 0)

        w = bill.get("width_cm")
        h = bill.get("height_cm")
        if w is None or h is None:
            results.append({
                "bill_id": bid, "field": "dimensions",
                "level": "high",
                "reason": "缺少宽/高数据",
                "suggestion": "检查文件名是否包含尺寸信息",
            })
        else:
            if w < _RULES["min_dim_cm"] or h < _RULES["min_dim_cm"]:
                results.append({
                    "bill_id": bid, "field": "dimensions",
                    "level": "critical",
                    "reason": f"尺寸异常小: {w}x{h}cm",
                    "suggestion": "确认尺寸单位是否正确（cm/mm）",
                })
            if w > _RULES["max_dim_cm"] or h > _RULES["max_dim_cm"]:
                results.append({
                    "bill_id": bid, "field": "dimensions",
                    "level": "high",
                    "reason": f"尺寸偏大: {w}x{h}cm，请确认",
                    "suggestion": "大尺寸订单建议人工复核",
                })

        qty = bill.get("quantity", 1)
        if qty > _RULES["max_quantity"]:
            results.append({
                "bill_id": bid, "field": "quantity",
                "level": "critical",
                "reason": f"数量异常: {qty}",
                "suggestion": "确认批量大小是否正确",
            })

        amount = bill.get("amount", 0)
        if amount <= 0:
            results.append({
                "bill_id": bid, "field": "amount",
                "level": "high",
                "reason": f"金额异常: {amount}",
                "suggestion": "检查定价配置和尺寸数据",
            })
        if amount > _RULES["max_amount"]:
            results.append({
                "bill_id": bid, "field": "amount",
                "level": "high",
                "reason": f"金额偏大: ¥{amount:.2f}",
                "suggestion": "大额订单建议人工确认",
            })

        unit_price = bill.get("unit_price", 0)
        if 0 < unit_price < _RULES["min_unit_price"]:
            results.append({
                "bill_id": bid, "field": "unit_price",
                "level": "high",
                "reason": f"单价异常低: ¥{unit_price}",
                "suggestion": "检查定价配置文件",
            })

        return results


class _AnomalyLLMClient:
    """LLM异常检测客户端"""

    _SYSTEM_PROMPT = """你是一个广告制品行业的账单审核助手。请检查账单数据中是否有异常。

重要 - 计价规则说明：
  总金额(amount) = 材料费(material_fee) + 加工费(process_fee)
  加工费(process_fee) = 面积(sqm) × 工艺单价(unit_price)
  材料费(material_fee) = 板材排版用量 × 材料成本
  所以总金额通常大于 面积×单价，多出来的部分是材料费，这是正常的。

每个账单有以下字段：
  - id: 账单编号
  - customer: 客户名
  - material: 材料工艺描述
  - size: 宽x高（厘米）
  - thickness: 厚度（毫米）
  - qty: 数量
  - area_sqm: 面积（平方米，约值）
  - unit_price: 加工单价（元/㎡，仅加工费，不含材料）
  - amount: 总金额 = 材料费 + 加工费

注意：金额 = 材料费 + 加工费，所以 金额 > 面积×单价 是正常现象。
只有当金额远大于或远小于正常范围时才标记异常。

已知的规则异常已附在下方，请检查是否遗漏了以下类型的异常：
  1. 同客户历史价格偏差过大
  2. 工艺和规格不匹配（如"雕刻"但厚度5mm不合理）
  3. 不同客户的同类工艺价格差异不合理
  4. 金额计算逻辑可疑（考虑材料费后仍不合理）
  5. 其他你认为异常的地方

返回格式必须是JSON数组（不要加markdown标记）：
[
  {
    "bill_id": 编号,
    "field": "amount/quantity/material_process/等",
    "level": "info 或 high 或 critical",
    "reason": "异常原因的简短描述",
    "suggestion": "处理建议"
  }
]

如果没有新增发现，返回空数组 []。"""

    _USER_TEMPLATE = """请检查以下账单数据是否有异常：

```json
{data_json}
```

已有规则标记的异常：
{existing_json}
"""

    def __init__(self, config: dict):
        self.provider = config.get("provider", "deepseek")
        self.api_key = config.get("api_key", "")
        self.model = config.get("model", "deepseek-chat")
        self.api_base = config.get("api_base", "")
        self.max_tokens = config.get("max_tokens", 1024)
        self.temperature = config.get("temperature", 0.1)
        self._headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

    def check_bills(self, bills: list[dict], existing: list[dict]) -> list[dict]:
        """调用LLM检测异常"""
        slim_bills = []
        for b in bills:
            w = b.get("width_cm") or 0
            h = b.get("height_cm") or 0
            area_sqm = round(w * h / 10000, 4) if w and h else 0
            slim_bills.append({
                "id": b.get("id", b.get("bill_id", 0)),
                "customer": b.get("customer_name", ""),
                "material": b.get("material_process", ""),
                "size": f"{w}x{h}cm" if w and h else "?",
                "area_sqm": area_sqm,
                "thickness": b.get("thickness_mm"),
                "qty": b.get("quantity", 1),
                "unit_price": b.get("unit_price", 0),
                "amount": b.get("amount", 0),
            })
        existing_slim = [{
            "bill_id": e.get("bill_id"),
            "field": e.get("field"),
            "reason": e.get("reason"),
        } for e in existing]

        user_prompt = self._USER_TEMPLATE.format(
            data_json=json.dumps(slim_bills, ensure_ascii=False, indent=2),
            existing_json=json.dumps(existing_slim, ensure_ascii=False, indent=2),
        )

        import requests
        base = self.api_base or "https://api.deepseek.com/v1"
        payload = {
            "model": self.model or "deepseek-chat",
            "messages": [
                {"role": "system", "content": self._SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "response_format": {"type": "json_object"},
        }
        resp = requests.post(
            f"{base}/chat/completions", json=payload,
            headers=self._headers, timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"].strip()
        return self._parse_response(content, existing)

    def _parse_response(self, text: str, existing: list[dict]) -> list[dict]:
        text = text.strip()
        text = text.replace("```json", "").replace("```", "").strip()
        try:
            results = json.loads(text)
            if isinstance(results, dict):
                results = results.get("anomalies", results.get("anomaly", []))
            if not isinstance(results, list):
                return []
            validated = []
            for r in results:
                if not isinstance(r, dict):
                    continue
                validated.append({
                    "bill_id": r.get("bill_id", 0),
                    "field": str(r.get("field", "unknown")),
                    "level": r.get("level", "info")
                        if r.get("level") in ("info", "high", "critical")
                        else "info",
                    "reason": str(r.get("reason", "")),
                    "suggestion": str(r.get("suggestion", "")),
                })
            return validated
        except (json.JSONDecodeError, TypeError):
            logger.warning(f"LLM返回的JSON无法解析: {text[:100]}")
            return []
