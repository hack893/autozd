"""
客户信用风控分析引擎
=====================
自动识别客户账期类型（现金/月结/年结），评估风险等级和健康分。

用法:
    analyzer = CreditAnalyzer()
    results = analyzer.assess_all()
    # -> [ {customer_id, customer_name, payment_type, confidence,
    #       risk_level, risk_reason, health_score, ...}, ... ]

    detail = analyzer.get_detail(customer_id)
    # -> 含账期判断依据、交易历史、风险轨迹的完整详情
"""

import logging
from collections import defaultdict
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)


class CreditAnalyzer:
    """信用分析入口，编排各子模块"""

    def __init__(self):
        from src import database as db
        self.db = db

    def assess_all(self) -> list[dict]:
        """评估所有有交易的客户"""
        outstanding = self.db.get_customers_outstanding()
        results = []
        for row in outstanding:
            cid = row["customer_id"]
            result = self._assess_one(cid)
            result["customer_name"] = row.get("customer_name", "?")
            result["current_balance"] = row.get("outstanding", 0)
            self.db.save_credit_assessment(cid, result)
            results.append(result)
        return results

    def assess_one(self, customer_id: int) -> dict:
        """评估单个客户"""
        result = self._assess_one(customer_id)
        self.db.save_credit_assessment(customer_id, result)
        return result

    def _assess_one(self, customer_id: int) -> dict:
        """单个客户的完整评估流程"""
        bills = self._get_bills(customer_id)
        payments = self._get_payments(customer_id)
        classifier = PaymentClassifier()
        type_result = classifier.classify(bills, payments)
        scorer = HealthScorer()
        health = scorer.score(bills, payments, type_result["payment_type"])
        assessor = RiskAssessor()
        risk = assessor.assess(customer_id, type_result, health, bills, payments)
        return {
            "payment_type": type_result["payment_type"],
            "confidence": type_result["confidence"],
            "risk_level": risk["level"],
            "risk_reason": risk["reason"],
            "health_score": health["score"],
            "credit_limit": risk.get("credit_limit", 0),
            "assessed_by": "system",
        }

    def get_detail(self, customer_id: int) -> dict:
        """客户详情（含所有判断依据）"""
        bills = self._get_bills(customer_id)
        payments = self._get_payments(customer_id)
        credit = self.db.get_or_create_credit(customer_id)
        history = self.db.get_credit_history(customer_id)
        cust = self.db.search_customers("")
        cust_info = next((c for c in cust if c["id"] == customer_id), {})
        classifier = PaymentClassifier()
        type_result = classifier.classify(bills, payments)
        scorer = HealthScorer()
        health = scorer.score(bills, payments, type_result["payment_type"])
        assessor = RiskAssessor()
        risk = assessor.assess(customer_id, type_result, health, bills, payments)
        return {
            "customer": cust_info,
            "credit": credit,
            "payment_type": type_result,
            "health_score": health,
            "risk": risk,
            "history": history,
            "bills": bills,
            "payments": payments,
        }

    def get_redline_customers(self) -> list[dict]:
        """获取所有红线客户"""
        return self.db.get_all_credit(risk_level="red")

    def get_monthly_report(self, month: str = None) -> dict:
        """生成月度风控报告"""
        if not month:
            month = datetime.now().strftime("%Y-%m")
        all_credit = self.db.get_all_credit()
        red = [c for c in all_credit if c.get("risk_level") == "red"]
        yellow = [c for c in all_credit if c.get("risk_level") == "yellow"]
        green = [c for c in all_credit if c.get("risk_level") == "normal"]
        outstanding = self.db.get_customers_outstanding()
        total_outstanding = sum(r.get("outstanding", 0) for r in outstanding)
        red_outstanding = sum(
            r.get("outstanding", 0) for r in outstanding
            if r.get("customer_id") in {c["customer_id"] for c in red}
        )
        return {
            "month": month,
            "total_customers": len(all_credit),
            "red_count": len(red),
            "yellow_count": len(yellow),
            "green_count": len(green),
            "total_outstanding": total_outstanding,
            "red_outstanding": red_outstanding,
            "red_customers": red,
            "yellow_customers": yellow,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }

    def correct_payment_type(self, customer_id: int, new_type: str,
                             reason: str = "", operator: str = "user") -> bool:
        """用户手动修正账期类型，记录学习"""
        old = self.db.get_or_create_credit(customer_id)
        old_type = old.get("payment_type", "unknown")
        if old_type == new_type:
            return True
        self.db.save_credit_assessment(customer_id, {
            "payment_type": new_type, "confidence": 100, "assessed_by": operator,
        })
        self.db.save_credit_history(
            customer_id, "payment_type", old_type, new_type,
            reason or f"用户手动修正: {old_type} -> {new_type}", operator
        )
        logger.info(f"客户{customer_id}账期修正: {old_type} -> {new_type}")
        return True

    def _get_bills(self, customer_id: int) -> list[dict]:
        conn = self.db.get_connection()
        rows = conn.execute(
            "SELECT * FROM bills WHERE customer_id = ? ORDER BY bill_date",
            (customer_id,)
        ).fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def _get_payments(self, customer_id: int) -> list[dict]:
        conn = self.db.get_connection()
        rows = conn.execute(
            "SELECT p.*, c.name as customer_name FROM payments p "
            "JOIN customers c ON p.customer_id = c.id "
            "WHERE p.customer_id = ? ORDER BY p.payment_date",
            (customer_id,)
        ).fetchall()
        conn.close()
        return [dict(r) for r in rows]


class PaymentClassifier:
    """账期类型识别器 - 根据交易数据分析付款习惯"""

    CASH_GAP_DAYS = 3
    MONTHLY_GAP_MIN = 15
    MONTHLY_GAP_MAX = 45
    YEARLY_MONTHS = {11, 12, 1}

    def classify(self, bills: list[dict], payments: list[dict]) -> dict:
        if not bills or len(bills) < 1:
            return {"payment_type": "unknown", "confidence": 0,
                    "evidence": ["无交易记录"]}
        if len(bills) < 3:
            return {"payment_type": "观察", "confidence": 30,
                    "evidence": [f"仅{len(bills)}笔交易，数据不足，暂标待观察"]}

        evidence = []
        features = self._extract_features(bills, payments)
        scores = [
            ("cash", self._score_cash(features), "现金客户"),
            ("monthly", self._score_monthly(features), "月结客户"),
            ("yearly", self._score_yearly(features), "年结客户"),
        ]
        scores.sort(key=lambda x: x[1], reverse=True)
        best_type, best_score, best_label = scores[0]

        if best_type == "cash":
            evidence.append(f"大部分订单付款间隔≤{self.CASH_GAP_DAYS}天")
            if features.get("avg_gap_days", 99) <= self.CASH_GAP_DAYS:
                evidence.append(f"平均付款间隔{features['avg_gap_days']:.0f}天")
        elif best_type == "monthly":
            evidence.append("存在按月汇总付款模式")
            if features.get("monthly_count", 0) > 0:
                evidence.append(f"有{features['monthly_count']}次集中月结记录")
        elif best_type == "yearly":
            evidence.append("付款集中在年底")
            if features.get("yearly_payment_ratio", 0) > 0:
                evidence.append(f"年底付款占比{features['yearly_payment_ratio']:.0f}%")

        max_score, second_score = scores[0][1], scores[1][1]
        confidence = min(95, int(50 + (max_score - second_score) * 5))
        if len(bills) < 6:
            confidence = min(confidence, 70)
            evidence.append("数据不足6个月，置信度受限")
        if second_score > 50:
            evidence.append(f"混合特征: 同时存在{scores[1][2]}特征")

        return {
            "payment_type": best_type,
            "confidence": max(0, min(100, confidence)),
            "evidence": evidence,
        }

    def _extract_features(self, bills: list[dict], payments: list[dict]) -> dict:
        features = {}
        payment_dates = sorted(set(p["payment_date"] for p in payments if p.get("payment_date")))
        bill_dates = sorted(set(b["bill_date"] for b in bills if b.get("bill_date")))

        gaps = []
        for pd in payment_dates:
            for bd in bill_dates:
                if pd >= bd:
                    gap = (datetime.strptime(pd, "%Y-%m-%d") -
                           datetime.strptime(bd, "%Y-%m-%d")).days
                    if 0 <= gap <= 365:
                        gaps.append(gap)
                        break
        features["avg_gap_days"] = sum(gaps) / len(gaps) if gaps else 999
        features["gap_count"] = len(gaps)
        features["immediate_count"] = sum(1 for g in gaps if g <= self.CASH_GAP_DAYS)
        features["immediate_ratio"] = features["immediate_count"] / len(gaps) if gaps else 0
        features["avg_amount"] = sum(b.get("amount", 0) for b in bills) / len(bills) if bills else 0

        # 月结特征
        if payment_dates:
            pay_months = defaultdict(list)
            for pd in payment_dates:
                m = pd[:7]
                for p in payments:
                    if p.get("payment_date") == pd:
                        pay_months[m].append(p.get("amount", 0))
            features["monthly_count"] = len(pay_months)

        # 年结特征
        year_pay = total_pay = 0
        for p in payments:
            if p.get("payment_date"):
                m = int(p["payment_date"][5:7])
                if m in self.YEARLY_MONTHS:
                    year_pay += p.get("amount", 0)
                total_pay += p.get("amount", 0)
        features["yearly_payment_ratio"] = (year_pay / total_pay * 100) if total_pay else 0
        return features

    def _score_cash(self, f: dict) -> int:
        score = 0
        if f.get("immediate_ratio", 0) >= 0.8: score += 60
        elif f.get("immediate_ratio", 0) >= 0.5: score += 30
        if f.get("avg_amount", 9999) < 5000: score += 20
        if f.get("avg_gap_days", 999) <= self.CASH_GAP_DAYS: score += 20
        return score

    def _score_monthly(self, f: dict) -> int:
        score = 0
        if f.get("monthly_count", 0) >= 2: score += 50
        elif f.get("monthly_count", 0) >= 1: score += 25
        if self.MONTHLY_GAP_MIN <= f.get("avg_gap_days", 0) <= self.MONTHLY_GAP_MAX: score += 30
        if f.get("gap_count", 0) >= 3: score += 20
        return score

    def _score_yearly(self, f: dict) -> int:
        score = 0
        if f.get("yearly_payment_ratio", 0) >= 50: score += 50
        elif f.get("yearly_payment_ratio", 0) >= 30: score += 25
        if f.get("avg_amount", 0) > 5000: score += 20
        if f.get("gap_count", 0) >= 5: score += 15
        return score


class HealthScorer:
    """客户健康分计算器 0-100"""

    def score(self, bills: list[dict], payments: list[dict],
              payment_type: str) -> dict:
        if not bills:
            return {"score": 0, "details": {"reason": "无交易记录"}}
        punctuality = self._punctuality_score(bills, payments, payment_type)
        frequency = self._frequency_score(bills)
        duration = self._duration_score(bills)
        total = punctuality + frequency + duration
        return {
            "score": min(100, max(0, total)),
            "details": {
                "punctuality": punctuality,
                "frequency": frequency,
                "duration": duration,
            },
        }

    def _punctuality_score(self, bills, payments, payment_type) -> int:
        if not payments or not bills:
            return 0
        timely = total_gaps = 0
        for p in payments:
            if not p.get("payment_date"):
                continue
            pd = p["payment_date"]
            for b in bills:
                if not b.get("bill_date") or b["bill_date"] > pd:
                    continue
                gap = (datetime.strptime(pd, "%Y-%m-%d") -
                       datetime.strptime(b["bill_date"], "%Y-%m-%d")).days
                total_gaps += 1
                if payment_type == "cash" and gap <= 3: timely += 1
                elif payment_type == "monthly" and gap <= 35: timely += 1
                elif payment_type == "yearly" or True: timely += 1
                break
        ratio = timely / max(total_gaps, 1)
        return int(ratio * 50)

    def _frequency_score(self, bills) -> int:
        dates = sorted(set(b["bill_date"] for b in bills if b.get("bill_date")))
        if len(dates) < 2:
            return 5
        first = datetime.strptime(dates[0], "%Y-%m-%d")
        last = datetime.strptime(dates[-1], "%Y-%m-%d")
        months = max(1, (last - first).days / 30)
        ops = len(dates) / months
        if ops >= 8: return 30
        elif ops >= 4: return 25
        elif ops >= 2: return 20
        elif ops >= 1: return 15
        return 10

    def _duration_score(self, bills) -> int:
        dates = [b["bill_date"] for b in bills if b.get("bill_date")]
        if not dates:
            return 0
        first = datetime.strptime(min(dates), "%Y-%m-%d")
        years = (datetime.now() - first).days / 365
        if years >= 2: return 20
        elif years >= 1.5: return 15
        elif years >= 1: return 10
        elif years >= 0.5: return 5
        return 2


class RiskAssessor:
    """风险评估器 - 绿(正常)/黄(关注)/红(红线)"""

    def __init__(self):
        from src import database as db
        self.db = db

    def assess(self, customer_id, type_result, health, bills, payments) -> dict:
        payment_type = type_result["payment_type"]
        health_score = health.get("score", 0)
        triggers = []
        outstanding = self._get_outstanding(customer_id)

        if self._check_red(payment_type, outstanding, bills, triggers):
            return {"level": "red", "reason": "；".join(triggers[:3]), "credit_limit": 0}
        if self._check_yellow(payment_type, outstanding, health_score, bills, triggers):
            return {"level": "yellow", "reason": "；".join(triggers[:2]),
                    "credit_limit": self._calc_limit(customer_id, payment_type)}
        return {"level": "normal", "reason": f"健康分{health_score}",
                "credit_limit": self._calc_limit(customer_id, payment_type)}

    def _check_red(self, pt, outstanding, bills, triggers) -> bool:
        if pt == "cash" and outstanding > 0:
            triggers.append("现金客户有未清款项")
            return True
        if pt == "monthly" and outstanding > 0:
            triggers.append(f"月结客户欠款¥{outstanding:.0f}")
            return True
        if outstanding > 0 and not self._recent_orders(bills, 90):
            triggers.append("连续3月无新订单且旧账未清")
            return True
        return False

    def _check_yellow(self, pt, outstanding, health, bills, triggers) -> bool:
        if health < 40:
            triggers.append(f"健康分{health}")
            return True
        if 0 < outstanding < 5000:
            triggers.append(f"有欠款¥{outstanding:.0f}")
            return True
        if pt == "cash" and not self._recent_orders(bills, 60):
            triggers.append("近期无新订单")
            return True
        if len(bills) < 6:
            triggers.append("数据不足")
            return True
        return False

    def _recent_orders(self, bills, days) -> bool:
        cutoff = datetime.now() - timedelta(days=days)
        for b in bills:
            if b.get("bill_date"):
                try:
                    if datetime.strptime(b["bill_date"], "%Y-%m-%d") >= cutoff:
                        return True
                except ValueError:
                    continue
        return False

    def _get_outstanding(self, customer_id) -> float:
        for r in self.db.get_customers_outstanding():
            if r.get("customer_id") == customer_id:
                return r.get("outstanding", 0)
        return 0

    def _calc_limit(self, customer_id, pt) -> float:
        return {"cash": 0, "monthly": 20000, "yearly": 100000}.get(pt, 5000)
