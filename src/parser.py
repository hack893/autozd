"""
文件名智能解析模块（不依赖固定位置）
============================================
自动从文件名中"找"出各个字段，不需要记住字段顺序：

  白PVC-60x90-1.2-3.jpg    → W=60, H=90, T=1.2, Q=3
  白PVC-60x90-1.2.jpg      → W=60, H=90, T=1.2, Q=1
  白PVC-60x90.jpg          → W=60, H=90, T=无, Q=1
  冲压-10.jpg              → W=无, H=无, T=无, Q=10
  折弯-100x50-2.jpg        → W=100, H=50, T=无, Q=2
  亚克力 30x40 3mm 5pcs    → W=30, H=40, T=3, Q=5

识别规则:
  - 材料工艺 → 文件名开头的汉字/字母（第一段）
  - 宽×高     → 找 "数字x数字" 模式（支持 x X ×）
  - 厚度       → 小数（如 1.2, 3.0）或 "数字mm"
  - 数量       → 剩余的整数，或 "数字pcs/个"
"""

import re
import logging

logger = logging.getLogger(__name__)

# 材料工艺名：开头连续的中文、字母、数字（支持数字开头如 1.2PVC）
# 注意：不匹配下划线，以免吞掉 _W_H_T_Q 标记
_MATERIAL_RE = re.compile(r"^([0-9.一-鿿A-Za-z][0-9.一-鿿a-zA-Z]*)")

# 宽x高：60x90, 100x50, 30×40（支持 x X × 三种分隔符）
_DIMENSION_RE = re.compile(r"(\d+\.?\d*)\s*[xX×]\s*(\d+\.?\d*)")

# 厚度标记：数字后面带 mm 或 MM
_THICKNESS_MM_RE = re.compile(r"(\d+\.?\d*)\s*mm", re.IGNORECASE)

# 数量标记：数字后面带 pcs/PCS/个/片/只/块
_QUANTITY_RE = re.compile(r"(\d+)\s*(?:pcs|PCS|个|片|只|块)")

# W/H/T/Q 前缀标记（如 W30_H50_T3_Q2、W60xH90、T1.2）
_KV_RE = re.compile(r"[Ww](\d+\.?\d*)\s*[xX×_\-]?\s*[Hh](\d+\.?\d*)")
_KV_THICKNESS_RE = re.compile(r"[Tt]([\d.]+)")
_KV_QUANTITY_RE = re.compile(r"[Qq](\d+)")

# 所有数字（含小数）
_NUMBER_RE = re.compile(r"(\d+\.?\d*)")


def _is_integer_str(s: str) -> bool:
    return "." not in s


class SmartParser:
    """智能文件名解析器"""

    def __init__(self, dimension_unit: str = "cm"):
        self.dimension_unit = dimension_unit

    def parse(self, filename: str) -> dict | None:
        raw = filename.strip()
        # 去掉扩展名（只匹配 .jpg/.pdf 等字母后缀，不误伤 1.2PVC）
        name = re.sub(r"\.[a-zA-Z]{2,4}$", "", raw)
        if not name:
            logger.warning(f"空文件名: {filename}")
            return None

        # 1. 找到第一个宽x高位置，之前全部作为材料工艺名
        dim_match = _DIMENSION_RE.search(name)
        width = height = None
        used_tokens = set()

        if dim_match:
            # 宽x高之前的所有内容 → 材料工艺名（含过程信息如 _uv打印+膜）
            material_process = name[:dim_match.start()].strip()
            remainder = name[dim_match.start():]
            try:
                width = float(dim_match.group(1))
                height = float(dim_match.group(2))
                used_tokens.add(dim_match.group(1).strip())
                used_tokens.add(dim_match.group(2).strip())
            except (ValueError, TypeError):
                pass
        else:
            # 没有宽x高模式：尝试W/H前缀标记
            kv_dim = _KV_RE.search(name)
            if kv_dim:
                material_process = name[:kv_dim.start()].strip()
                remainder = name[kv_dim.start():]
                try:
                    width = float(kv_dim.group(1))
                    height = float(kv_dim.group(2))
                    used_tokens.add(kv_dim.group(1).strip())
                    used_tokens.add(kv_dim.group(2).strip())
                except (ValueError, TypeError):
                    pass
            else:
                # 纯材料名（如 冲压-10）
                mat_match = _MATERIAL_RE.match(name)
                if not mat_match:
                    logger.warning(f"无法识别材料工艺名: {filename}")
                    return None
                material_process = mat_match.group(1).strip()
                remainder = name[len(material_process):]

        if not material_process:
            logger.warning(f"材料工艺名为空: {filename}")
            return None

        # 清理尾部多余分隔符
        material_process = re.sub(r"[_\-\s]+$", "", material_process)

        # 2. 提取显式标记的厚度（如 "3mm"）
        thickness = None
        thick_match = _THICKNESS_MM_RE.search(remainder)
        if thick_match:
            try:
                thickness = float(thick_match.group(1))
                used_tokens.add(thick_match.group(1).strip())
            except (ValueError, TypeError):
                pass

        # 3. 提取显式标记的数量（如 "5pcs"）
        quantity = 1
        qty_match = _QUANTITY_RE.search(remainder)
        if qty_match:
            try:
                quantity = max(1, int(qty_match.group(1)))
                used_tokens.add(qty_match.group(1).strip())
            except (ValueError, TypeError):
                pass

        # 4. 如果还没有厚度/数量，从剩余数字中智能推断
        all_numbers = _NUMBER_RE.findall(remainder)
        unused = [n for n in all_numbers if n.strip() not in used_tokens]

        if thickness is None:
            decimals = [n for n in unused if not _is_integer_str(n)]
            if decimals:
                try:
                    thickness = float(decimals[0])
                    used_tokens.add(decimals[0].strip())
                except (ValueError, TypeError):
                    pass

        if quantity == 1:
            integers = [n for n in _NUMBER_RE.findall(remainder)
                        if n.strip() not in used_tokens and _is_integer_str(n)]
            if integers:
                try:
                    quantity = max(1, int(integers[-1]))
                except (ValueError, TypeError):
                    pass

        # 5. 后备：T/Q 前缀标记（如 _T3、_Q2）
        if thickness is None:
            kv_t = _KV_THICKNESS_RE.search(remainder)
            if kv_t:
                try:
                    thickness = float(kv_t.group(1))
                except (ValueError, TypeError):
                    pass

        if quantity == 1:
            kv_q = _KV_QUANTITY_RE.search(remainder)
            if kv_q:
                try:
                    quantity = max(1, int(kv_q.group(1)))
                except (ValueError, TypeError):
                    pass

        # cm / mm 单位转换
        width_cm = None
        height_cm = None
        if width is not None:
            w = width / 10.0 if self.dimension_unit == "mm" else width
            h = height / 10.0 if self.dimension_unit == "mm" else height
            width_cm, height_cm = w, h

        result = {
            "material_process": material_process,
            "width_cm": width_cm,
            "height_cm": height_cm,
            "thickness_mm": thickness,
            "quantity": quantity,
            "source_file": filename,
        }
        logger.debug(f"解析 [{filename}] → {result}")
        return result
