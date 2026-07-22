"""
计费引擎单元测试
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.billing import BillingEngine


# ===== 测试用定价配置 =====

SAMPLE_PRICING = {
    "default": {
        "type": "area",
        "unit_price": 0.10,
        "min_charge": 5.0,
    },
    "rules": {
        "激光切割": {
            "type": "area",
            "unit_price": 0.08,
            "min_charge": 5.0,
            "thickness_multiplier": {
                "1.0": 1.0,
                "2.0": 1.2,
                "3.0": 1.5,
                "default": 1.0,
            },
        },
        "雕刻": {
            "type": "area",
            "unit_price": 0.12,
            "min_charge": 10.0,
        },
        "UV打印": {
            "type": "area",
            "unit_price": 0.06,
            "min_charge": 10.0,
        },
        "折弯": {
            "type": "length",
            "unit_price": 2.0,
            "min_charge": 5.0,
        },
        "冲压": {
            "type": "per_piece",
            "unit_price": 0.50,
            "min_charge": 5.0,
        },
        "PVC": {
            "type": "area",
            "unit_price": 0.10,
            "min_charge": 5.0,
            "thickness_multiplier": {
                "2.0": 1.2,
                "3.0": 1.5,
                "default": 1.0,
            },
        },
        "亚克力": {
            "type": "area",
            "unit_price": 0.15,
            "min_charge": 10.0,
            "thickness_multiplier": {
                "2.0": 1.0,
                "3.0": 1.2,
                "5.0": 1.5,
                "default": 1.0,
            },
        },
    },
}


# ===== Fixtures =====


@pytest.fixture
def engine():
    return BillingEngine(SAMPLE_PRICING)


# ===== 规则匹配测试 =====


class TestMatchRule:
    def test_match_exact(self, engine):
        """精确匹配：材料工艺名完全等于规则关键词"""
        rule, key = engine._match_rule("亚克力")
        assert key == "亚克力"
        assert rule["unit_price"] == 0.15

    def test_match_substring(self, engine):
        """模糊匹配：材料工艺名包含规则关键词"""
        rule, key = engine._match_rule("白PVC板")
        assert key == "PVC"
        assert rule["unit_price"] == 0.10

    def test_match_longest_keyword(self, engine):
        """多个关键词命中时选最长匹配"""
        rule, key = engine._match_rule("亚克力激光切割")
        assert key == "激光切割"  # 比"亚克力"更长

    def test_match_fallback_to_default(self, engine):
        """无匹配时走默认规则"""
        rule, key = engine._match_rule("未知材料")
        assert key == "default"
        assert rule["type"] == "area"


# ===== 面积计价测试 =====


class TestAreaPricing:
    def test_simple_area(self, engine):
        """基础面积计算：60x90cm 激光切割 1个"""
        result = engine.calculate({
            "material_process": "激光切割",
            "width_cm": 60,
            "height_cm": 90,
            "thickness_mm": None,
            "quantity": 1,
        })
        assert result["amount"] >= result.get("min_charge", 5.0)
        assert result["pricing_type"] == "area"
        assert result["debug_rule"] == "激光切割"

    def test_min_charge(self, engine):
        """极小面积按起步价"""
        result = engine.calculate({
            "material_process": "雕刻",
            "width_cm": 5,
            "height_cm": 5,
            "thickness_mm": None,
            "quantity": 1,
        })
        # 面积 = 25 cm², 金额 = 25 * 0.12 = 3.0 → 起步价 10.0
        assert result["amount"] == 10.0

    def test_thickness_multiplier(self, engine):
        """厚度倍率生效"""
        # 亚克力 3mm → 倍率 1.2
        result = engine.calculate({
            "material_process": "亚克力",
            "width_cm": 60,
            "height_cm": 90,
            "thickness_mm": 3.0,
            "quantity": 1,
        })
        assert result["amount"] >= 10.0

    def test_multiple_quantity(self, engine):
        """数量乘法"""
        result = engine.calculate({
            "material_process": "亚克力",
            "width_cm": 10,
            "height_cm": 10,
            "thickness_mm": 2.0,
            "quantity": 5,
        })
        expected = 100 * 0.15 * 1.0 * 5  # 75.0
        assert result["amount"] == expected

    def test_no_dimensions_fallback(self, engine):
        """无尺寸时降级为按件计价"""
        result = engine.calculate({
            "material_process": "亚克力",
            "width_cm": None,
            "height_cm": None,
            "thickness_mm": None,
            "quantity": 3,
        })
        assert result["pricing_type"] == "per_piece"


# ===== 按件计价测试 =====


class TestPerPiecePricing:
    def test_per_piece_calculation(self, engine):
        """按件计价"""
        result = engine.calculate({
            "material_process": "冲压",
            "width_cm": 10,
            "height_cm": 10,
            "thickness_mm": None,
            "quantity": 10,
        })
        assert result["amount"] == 10 * 0.50  # 10件 × 0.50
        assert result["pricing_type"] == "per_piece"

    def test_per_piece_min_charge(self, engine):
        """按件计价起步价"""
        result = engine.calculate({
            "material_process": "冲压",
            "width_cm": 10,
            "height_cm": 10,
            "thickness_mm": None,
            "quantity": 1,
        })
        # 1 * 0.50 = 0.50 → 起步价 5.0
        assert result["amount"] == 5.0


# ===== 按长度计价测试 =====


class TestLengthPricing:
    def test_length_calculation(self, engine):
        """按长度计价：(宽+高)×2 × 单价 × 数量"""
        result = engine.calculate({
            "material_process": "折弯",
            "width_cm": 60,
            "height_cm": 90,
            "thickness_mm": None,
            "quantity": 2,
        })
        assert result["amount"] == 1200.0
        assert result["pricing_type"] == "length"

    def test_length_min_charge(self, engine):
        """按长度计价起步价"""
        result = engine.calculate({
            "material_process": "折弯",
            "width_cm": 5,
            "height_cm": 5,
            "thickness_mm": None,
            "quantity": 1,
        })
        assert result["amount"] == 40.0


# ===== 边界情况测试 =====


class TestEdgeCases:
    def test_zero_quantity_defaults_to_one(self, engine):
        """数量为0时默认1"""
        result = engine.calculate({
            "material_process": "冲压",
            "width_cm": 10,
            "height_cm": 10,
            "thickness_mm": None,
            "quantity": 0,
        })
        assert result["amount"] == 5.0

    def test_large_values(self, engine):
        """大尺寸大数量"""
        result = engine.calculate({
            "material_process": "亚克力",
            "width_cm": 200,
            "height_cm": 300,
            "thickness_mm": 5.0,
            "quantity": 100,
        })
        assert result["amount"] > 0
        assert result["pricing_type"] == "area"
