"""
统一配置加载器
=============
职责：所有 YAML 配置文件的加载入口，支持：
- 按需加载/缓存
- 环境变量覆盖（Docker 部署用）
- 配置校验

用法:
    from src.config.loader import get_settings, get_pricing, get_materials, get_processes
    settings = get_settings()
    materials = get_materials()
"""

import os, logging
from pathlib import Path
from functools import lru_cache

import yaml

logger = logging.getLogger(__name__)

ROOT = Path(__file__).parent.parent.parent
CFG = ROOT / "config"


# ===== 加载函数 =====

@lru_cache(maxsize=4)
def get_settings() -> dict:
    """加载 settings.yml，支持环境变量覆盖"""
    path = CFG / "settings.yml"
    if not path.exists():
        logger.warning("settings.yml not found, try example")
        path = CFG / "settings.example.yml"
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}

    # 环境变量覆盖（Docker/CI 场景）
    # 支持多别名：DEEPSEEK_API_KEY 和 AUTOZD_LLM_API_KEY 都生效
    env_overrides = {
        ("llm", "api_key"): ("AUTOZD_LLM_API_KEY", "DEEPSEEK_API_KEY", "LLM_API_KEY"),
        ("llm", "provider"): ("AUTOZD_LLM_PROVIDER",),
        ("llm", "model"): ("AUTOZD_LLM_MODEL",),
        ("paths", "bills_dir"): ("AUTOZD_BILLS_DIR", "BILLS_DIR"),
        ("paths", "output_dir"): ("AUTOZD_OUTPUT_DIR", "OUTPUT_DIR"),
        ("paths", "data_dir"): ("AUTOZD_DATA_DIR", "DATA_DIR"),
        ("feishu", "webhook_url"): ("AUTOZD_FEISHU_WEBHOOK", "FEISHU_WEBHOOK_URL"),
        ("feishu", "app", "app_id"): ("AUTOZD_FEISHU_APP_ID", "FEISHU_APP_ID"),
        ("feishu", "app", "app_secret"): ("AUTOZD_FEISHU_APP_SECRET", "FEISHU_APP_SECRET"),
    }
    for keys, env_names in env_overrides.items():
        for env_name in env_names:
            val = os.environ.get(env_name)
            if val is not None:
                d = cfg
                for k in keys[:-1]:
                    d = d.setdefault(k, {})
                d[keys[-1]] = val
                break
    return cfg


@lru_cache(maxsize=4)
def get_pricing() -> dict:
    """加载 pricing.yml"""
    path = CFG / "pricing.yml"
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=4)
def get_materials() -> dict:
    """加载 materials.yml"""
    path = CFG / "materials.yml"
    if not path.exists():
        logger.warning("materials.yml not found, use empty")
        return {"standard_sheet": {"width": 1.2, "height": 2.4}, "materials": {}, "material_match_rules": []}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=4)
def get_processes() -> dict:
    """加载 processes.yml"""
    path = CFG / "processes.yml"
    if not path.exists():
        logger.warning("processes.yml not found, use empty")
        return {"processes": {}, "process_match_rules": []}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


# ===== 快捷保存 =====

def save_materials(data: dict):
    path = CFG / "materials.yml"
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, allow_unicode=True, default_flow_style=False)
    get_materials.cache_clear()


def save_processes(data: dict):
    path = CFG / "processes.yml"
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, allow_unicode=True, default_flow_style=False)
    get_processes.cache_clear()


# ===== 向后兼容（给旧代码调用，无侵入） =====

def load_settings():
    """兼容旧版 src.web.services.load_settings"""
    return get_settings()


def load_pricing():
    """兼容旧版加载函数"""
    return get_pricing()


def load_materials():
    """兼容旧版 src.pricing_engine.load_materials"""
    return get_materials()


def load_processes():
    """兼容旧版 src.pricing_engine.load_processes"""
    return get_processes()


def save_materials_old(data: dict):
    """兼容旧版 src.pricing_engine.save_materials"""
    save_materials(data)


def save_processes_old(data: dict):
    """兼容旧版 src.pricing_engine.save_processes"""
    save_processes(data)


# ===== 配置校验 =====

def validate_settings(s: dict) -> list[str]:
    errors = []
    if not s.get("company", {}).get("name"):
        errors.append("company.name 未设置")
    if not s.get("paths", {}).get("bills_dir"):
        errors.append("paths.bills_dir 未设置")
    llm = s.get("llm", {})
    if llm.get("provider") != "deepseek" and not llm.get("api_key"):
        errors.append("LLM api_key 未设置，智能报价和LLM解析将不可用")
    return errors


def get_config_path() -> Path:
    return CFG
