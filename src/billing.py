"""
计费引擎 - 材料费+加工费分离计价
====================================
旧版 BillingEngine 保留接口兼容，内部改用新计价引擎。

流程:
  文件名解析 → 匹配材料+工艺 → 材料费+加工费 → 总价
"""

import logging

from src.pricing_engine import calculate as new_calculate, load_materials, load_processes

logger = logging.getLogger(__name__)


class BillingEngine:
    """计费引擎（兼容旧接口，内部使用新引擎）

    用法:
        eng = BillingEngine(pricing_config)  # pricing_config 不再使用，保留参数兼容
        result = eng.calculate(parsed_data)
    """

    def __init__(self, pricing_config: dict = None, llm_config: dict = None):
        self.pricing_config = pricing_config or {}
        self._llm_config = llm_config
        self._material_cfg = load_materials()
        self._process_cfg = load_processes()
        logger.info("BillingEngine 初始化完成（材料费+加工费分离模型）")

    def calculate(self, parsed: dict) -> dict:
        """计算单条账单金额（支持 LLM 后备识别）

        Args:
            parsed: 解析后的数据，含 material_process, width_cm, height_cm, quantity

        Returns:
            包含 amount 等价格字段的 dict
        """
        return new_calculate(parsed, self._material_cfg, self._process_cfg, llm_config=self._llm_config)
