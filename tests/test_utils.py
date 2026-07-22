"""
工具函数单元测试
"""
import pytest

from src.utils import validate_pricing, validate_settings


class TestValidatePricing:
    def test_valid_pricing(self):
        """完整定价配置通过校验"""
        pricing = {
            "default": {"type": "area", "unit_price": 0.10, "min_charge": 5.0},
            "rules": {
                "激光切割": {"type": "area", "unit_price": 0.08, "min_charge": 5.0},
                "冲压": {"type": "per_piece", "unit_price": 0.50, "min_charge": 5.0},
            },
        }
        assert validate_pricing(pricing) == []

    def test_missing_default_type(self):
        pricing = {"default": {"unit_price": 0.10}, "rules": {}}
        errors = validate_pricing(pricing)
        assert any("type" in e for e in errors)

    def test_missing_default_unit_price(self):
        pricing = {"default": {"type": "area"}, "rules": {}}
        errors = validate_pricing(pricing)
        assert any("unit_price" in e for e in errors)

    def test_invalid_type(self):
        pricing = {
            "default": {"type": "area", "unit_price": 0.10},
            "rules": {"测试": {"type": "invalid", "unit_price": 1.0}},
        }
        errors = validate_pricing(pricing)
        assert any("type 无效" in e for e in errors)

    def test_negative_unit_price(self):
        pricing = {
            "default": {"type": "area", "unit_price": 0.10},
            "rules": {"测试": {"type": "area", "unit_price": -1}},
        }
        errors = validate_pricing(pricing)
        assert any("unit_price 无效" in e for e in errors)


class TestValidateSettings:
    def test_valid_settings(self):
        settings = {
            "paths": {"bills_dir": "./bills", "output_dir": "./output"},
            "feishu": {"webhook_url": ""},
            "llm": {},
            "quoting": {"valid_days": 7},
            "schedule": {"daily_time": "20:00"},
        }
        assert validate_settings(settings) == []

    def test_missing_bills_dir(self):
        settings = {"paths": {}, "feishu": {}, "llm": {}, "quoting": {}, "schedule": {}}
        errors = validate_settings(settings)
        assert any("bills_dir" in e for e in errors)

    def test_invalid_webhook(self):
        settings = {
            "paths": {"bills_dir": "./bills", "output_dir": "./output"},
            "feishu": {"webhook_url": "http://insecure.com"},
            "llm": {},
            "quoting": {"valid_days": 7},
            "schedule": {"daily_time": "20:00"},
        }
        errors = validate_settings(settings)
        assert any("webhook_url" in e and "https" in e for e in errors)

    def test_invalid_valid_days(self):
        settings = {
            "paths": {"bills_dir": "./bills", "output_dir": "./output"},
            "feishu": {},
            "llm": {},
            "quoting": {"valid_days": 999},
            "schedule": {"daily_time": "20:00"},
        }
        errors = validate_settings(settings)
        assert any("valid_days" in e for e in errors)

    def test_invalid_daily_time(self):
        settings = {
            "paths": {"bills_dir": "./bills", "output_dir": "./output"},
            "feishu": {},
            "llm": {},
            "quoting": {"valid_days": 7},
            "schedule": {"daily_time": "25:00"},
        }
        errors = validate_settings(settings)
        assert any("daily_time" in e for e in errors)
