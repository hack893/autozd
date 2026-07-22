"""
LLM 智能解析模块 - 将自然语言报价请求/文件名解析为结构化数据
=============================================================

支持多个 LLM 提供商：
  - DeepSeek（默认，性价比最高）
  - 通义千问（DashScope）
  - OpenAI 兼容接口

用法:
  parser = LLMParser(config)
  result = parser.parse("亚克力60x90x3mm做5个多少钱")
  # -> {"material": "亚克力", "width_cm": 60, "height_cm": 90,
  #     "thickness_mm": 3, "quantity": 5}

  # 文件名智能解析
  fn_parser = LLMFilenameParser(config)
  result = fn_parser.parse("白PVC-60x90-1.2-3.jpg")
  # -> {"material_process": "白PVC", "width_cm": 60, "height_cm": 90,
  #     "thickness_mm": 1.2, "quantity": 3}
"""

import json
import logging
import re

logger = logging.getLogger(__name__)

# 报价解析系统提示词
SYSTEM_PROMPT = """你是一个广告制品行业的报价解析助手。请将用户的自然语言报价请求解析为结构化JSON。

可识别的工艺/材料：激光切割、雕刻、UV打印、折弯、冲压、丝印、PVC、亚克力
尺寸格式支持：60x90、60*90、60x90、60乘90、60厘米x90厘米
厚度格式支持：3mm、3毫米、3厘、3.0
数量格式支持：5个、5块、5片、5张、5pcs

返回格式必须是JSON（不要加markdown标记）：
{
  "material": "识别的材料工艺名",
  "width_cm": 宽度数值（数字，无单位）,
  "height_cm": 高度数值（数字，无单位）,
  "thickness_mm": 厚度数值（数字，无单位，可 null）,
  "quantity": 数量（数字，默认为1）,
  "customer": "客户名（如果提到了，可 null）",
  "notes": "额外说明（如果有特殊要求，否则空字符串）
}

注意：
- 宽度和高度如果只有一个数字，假设是正方形 width=height
- 如果没有厚度信息，thickness_mm 设为 null
- 如果没有客户名，customer 设为 null
- 如果输入不像是报价请求，返回 {"error": "无法识别的报价请求"}
- 只返回JSON，不返回其他文字"""


class LLMParseError(Exception):
    """LLM解析失败异常"""
    pass


class LLMParser:
    """LLM驱动的自然语言解析器"""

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

    def parse(self, text: str) -> dict:
        if not self.api_key:
            logger.warning("LLM API Key未配置，使用正则后备解析")
            return self._fallback_parse(text)
        try:
            result = self._call_llm(text)
            if "error" in result:
                raise LLMParseError(f"LLM无法解析: {result['error']}")
            return self._normalize(result)
        except LLMParseError:
            raise
        except Exception as e:
            logger.error(f"LLM解析异常: {e}, 降级使用正则后备")
            return self._fallback_parse(text)

    def _call_llm(self, text: str) -> dict:
        if self.provider == "deepseek":
            return self._call_deepseek(text)
        elif self.provider == "dashscope":
            return self._call_dashscope(text)
        elif self.provider == "openai":
            return self._call_openai(text)
        else:
            return self._call_openai(text)

    def _call_deepseek(self, text: str) -> dict:
        import requests
        base = self.api_base or "https://api.deepseek.com/v1"
        payload = {
            "model": self.model or "deepseek-chat",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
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
        return self._safe_json(content)

    def _call_dashscope(self, text: str) -> dict:
        import requests
        base = self.api_base or "https://dashscope.aliyuncs.com/api/v1"
        payload = {
            "model": self.model or "qwen-turbo",
            "input": {
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ]
            },
            "parameters": {
                "result_format": "message",
                "max_tokens": self.max_tokens,
                "temperature": self.temperature,
            },
        }
        headers = {**self._headers, "Authorization": f"Bearer {self.api_key}"}
        resp = requests.post(
            f"{base}/services/aigc/text-generation/generation",
            json=payload, headers=headers, timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["output"]["choices"][0]["message"]["content"].strip()
        return self._safe_json(content)

    def _call_openai(self, text: str) -> dict:
        import requests
        base = self.api_base or "https://api.openai.com/v1"
        payload = {
            "model": self.model or "gpt-4o-mini",
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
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
        return self._safe_json(content)

    @staticmethod
    def _safe_json(text: str) -> dict:
        text = text.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        text = text.replace("```", "")
        text = text.strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMParseError(f"JSON解析失败: {e}") from e

    @staticmethod
    def _normalize(result: dict) -> dict:
        def to_float(v, default=None):
            if v is None:
                return default
            try:
                return float(v)
            except (ValueError, TypeError):
                return default

        def to_int(v):
            try:
                return max(1, int(float(v)))
            except (ValueError, TypeError):
                return 1

        return {
            "material": str(result.get("material", "")).strip(),
            "width_cm": to_float(result.get("width_cm")),
            "height_cm": to_float(result.get("height_cm")),
            "thickness_mm": to_float(result.get("thickness_mm")),
            "quantity": to_int(result.get("quantity", 1)),
            "customer": result.get("customer") or None,
            "notes": str(result.get("notes", "")).strip(),
        }

    def _fallback_parse(self, text: str) -> dict:
        mat_match = re.match(r"^\s*([一-龥A-Za-z]+)", text)
        material = mat_match.group(1) if mat_match else ""

        dim_match = re.search(r"(\d+\.?\d*)\s*[xX*×乘]\s*(\d+\.?\d*)", text)
        width = height = None
        if dim_match:
            try:
                width = float(dim_match.group(1))
                height = float(dim_match.group(2))
            except (ValueError, TypeError):
                pass

        thick_match = re.search(r"(\d+\.?\d*)\s*(?:mm|毫米|厘)", text, re.IGNORECASE)
        thickness = None
        if thick_match:
            try:
                thickness = float(thick_match.group(1))
            except (ValueError, TypeError):
                pass

        qty_match = re.search(
            r"(?:x|X|做|×|[*]|数量[：:]?)?\s*(\d+)\s*(?:个|块|片|张|只|pcs|PCS)?\s*(?:多少钱)?\s*$", text
        )
        quantity = 1
        if qty_match:
            try:
                quantity = max(1, int(qty_match.group(1)))
            except (ValueError, TypeError):
                pass
        if quantity == 1:
            standalone = re.findall(r"(?<!\d)(\d+)(?!\s*[xX*×乘]\s*\d)", text)
            used = set()
            if dim_match:
                used.add(dim_match.group(1))
                used.add(dim_match.group(2))
            if thick_match:
                used.add(thick_match.group(1))
            candidates = [n for n in standalone if n not in used]
            if candidates:
                try:
                    quantity = max(1, int(candidates[-1]))
                except (ValueError, TypeError):
                    pass

        if not material:
            raise LLMParseError(f"无法识别材料工艺: {text}")

        return {
            "material": material,
            "width_cm": width,
            "height_cm": height,
            "thickness_mm": thickness,
            "quantity": quantity,
            "customer": None,
            "notes": text,
        }


# ====================================================================
# LLM 文件名智能解析 - 理解各种不规范的文件命名格式
# ====================================================================

FILENAME_SYSTEM_PROMPT = """你是一个广告制品行业的文件名解析助手。请将文件名解析为结构化JSON。

文件名可能包含：材料工艺、宽度、高度、厚度、数量等信息。
文件名格式很不规范，可能是中文、英文、数字、符号的任意组合。

示例文件名:
  白PVC-60x90-1.2-3.jpg     -> PVC白色, 宽60, 高90, 厚1.2, 数量3
  亚克力30x40x3mm-5pcs.jpg  -> 亚克力, 宽30, 高40, 厚3, 数量5
  laser-cut-100x50-2.jpg    -> 激光切割, 宽100, 高50, 厚2, 数量1
  丝印_200x300_5块.jpg      -> 丝印, 宽200, 高300, 数量5
  UV_30x40cm_3mm_10张.jpg   -> UV打印, 宽30, 高40, 厚3, 数量10
  折弯-50x80-2.jpg          -> 折弯, 宽50, 高80, 数量2
  雕刻_100x200_1块.jpg      -> 雕刻, 宽100, 高200, 数量1
  冲压-10.jpg               -> 冲压, 数量10

返回格式必须是JSON（不要加markdown标记）：
{
  "material_process": "识别的材料工艺名（如亚克力、PVC、激光切割等）",
  "width_cm": 宽度数值（无单位，默认cm；如果有mm标注则转cm）,
  "height_cm": 高度数值（无单位）,
  "thickness_mm": 厚度数值（单位mm，可 null）,
  "quantity": 数量（数字，默认为1）
}

注意：
- 文件名可能包含客户名前缀（如下划线分隔），注意区分客户名和材料工艺
- 客户名通常是公司/人名，材料工艺是加工类型
- 如果客户名和材料在一起，只取材料工艺部分
- 宽度和高度如果只有一个数字，假设是正方形 width=height
- 没有厚度信息时 thickness_mm 设为 null
- 只返回JSON，不返回其他文字"""


class LLMFilenameParser:
    """LLM驱动的文件名智能解析器

    可用作 SmartParser 的替代，理解各种不规范的文件命名格式。
    如果 LLM 不可用，会自动降级到原始的 SmartParser。
    """

    def __init__(self, config: dict | None, dimension_unit: str = "cm"):
        """
        Args:
            config: settings.yml 中的 llm 段（None表示不使用LLM）
            dimension_unit: 文件名中尺寸的单位（cm 或 mm）
        """
        self.llm_config = config
        self.dimension_unit = dimension_unit
        self._llm_client = None
        self._smart_parser = None

    def _get_llm_client(self):
        if self._llm_client is None and self.llm_config and self.llm_config.get("api_key"):
            self._llm_client = _FilenameLLMClient(self.llm_config)
        return self._llm_client

    def _get_smart_parser(self):
        if self._smart_parser is None:
            from src.parser import SmartParser
            self._smart_parser = SmartParser(self.dimension_unit)
        return self._smart_parser

    def parse(self, filename: str) -> dict | None:
        """
        解析文件名：先 SmartParser 本地正则匹配，失败再用 LLM 理解

        Args:
            filename: 文件名，如 "白PVC-60x90-1.2-3.jpg"

        Returns:
            {"material_process": ..., "width_cm": ..., "height_cm": ...,
             "thickness_mm": ..., "quantity": ..., "source_file": ...}
            或 None（解析失败）
        """
        # 1. 优先本地正则匹配（准确提取原文件名中的材料工艺）
        parser = self._get_smart_parser()
        result = parser.parse(filename)
        if result and result.get("material_process"):
            result["source_file"] = filename
            logger.debug(f"SmartParser文件名解析 [{filename}] -> {result}")
            return result

        # 2. 本地匹配失败，用 LLM 理解文件名
        llm = self._get_llm_client()
        if llm:
            try:
                result = llm.parse(filename)
                if result and result.get("material_process"):
                    result["source_file"] = filename
                    logger.debug(f"LLM文件名解析 [{filename}] -> {result}")
                    return result
            except Exception as e:
                logger.warning(f"LLM文件名解析失败: {e}")

        return None


class _FilenameLLMClient:
    """LLM文件名解析的内部客户端"""

    _SYSTEM_PROMPT = FILENAME_SYSTEM_PROMPT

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

    def parse(self, filename: str) -> dict | None:
        name = re.sub(r"\.[^.]+$", "", filename.strip())
        if not name:
            return None
        content = self._call_llm(name)
        if not content or "error" in content:
            return None
        return self._normalize(content)

    def _call_llm(self, text: str) -> dict:
        import requests
        base = self.api_base or "https://api.deepseek.com/v1"
        payload = {
            "model": self.model or "deepseek-chat",
            "messages": [
                {"role": "system", "content": self._SYSTEM_PROMPT},
                {"role": "user", "content": text},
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
        return self._safe_json(content)

    @staticmethod
    def _safe_json(text: str) -> dict:
        text = text.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        text = text.replace("```", "")
        text = text.strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"error": "JSON解析失败"}

    @staticmethod
    def _normalize(result: dict) -> dict:
        def to_float(v, default=None):
            if v is None:
                return default
            try:
                return float(v)
            except (ValueError, TypeError):
                return default

        def to_int(v):
            try:
                return max(1, int(float(v)))
            except (ValueError, TypeError):
                return 1

        return {
            "material_process": str(result.get("material_process", "")).strip(),
            "width_cm": to_float(result.get("width_cm")),
            "height_cm": to_float(result.get("height_cm")),
            "thickness_mm": to_float(result.get("thickness_mm")),
            "quantity": to_int(result.get("quantity", 1)),
        }


# ===== 混合识别：关键词 + LLM 后备 =====

MATERIAL_PROCESS_MATCH_PROMPT = """你是一个广告制品行业的材料工艺识别专家。

请将用户输入的材料工艺名，匹配到已知的材料和工艺列表中。
如果输入包含已知材料名或工艺名的关键词，直接返回对应的标准名称。
如果找不到直接匹配，根据语义找最接近的。

已知材料列表：
{material_list}

已知工艺列表：
{process_list}

只返回JSON格式（不要markdown标记）：
{{"material": "匹配的标准材料名，找不到返回空字符串", "process": "匹配的标准工艺名，找不到返回空字符串"}}
"""


def resolve_with_llm(mp_text: str, material_cfg: dict, process_cfg: dict,
                      llm_config: dict) -> dict | None:
    """关键词匹配失败后，用 LLM 尝试识别材料和工艺

    Returns:
        {"material": "材料名" or "", "process": "工艺名" or ""} 或 None
    """
    if not llm_config or not llm_config.get("api_key"):
        return None

    materials = list(material_cfg.get("materials", {}).keys())
    processes = list(process_cfg.get("processes", {}).keys())

    prompt = MATERIAL_PROCESS_MATCH_PROMPT.format(
        material_list="、".join(materials),
        process_list="、".join(processes),
    )

    try:
        import requests
        provider = llm_config.get("provider", "deepseek")
        api_key = llm_config.get("api_key", "")
        model = llm_config.get("model", "deepseek-chat")
        api_base = llm_config.get("api_base", "")
        max_tokens = llm_config.get("max_tokens", 512)
        temperature = llm_config.get("temperature", 0.1)

        base = api_base or {
            "deepseek": "https://api.deepseek.com/v1",
            "dashscope": "https://dashscope.aliyuncs.com/api/v1",
            "openai": "https://api.openai.com/v1",
        }.get(provider, "https://api.deepseek.com/v1")

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": mp_text},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }

        resp = requests.post(f"{base}/chat/completions",
                             json=payload, headers=headers, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"].strip()

        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
        content = content.replace("```", "").strip()
        result = json.loads(content)

        material = result.get("material", "")
        process = result.get("process", "")
        if material not in materials:
            material = ""
        if process not in processes:
            process = ""

        if material or process:
            logger.info(f"LLM识别 [{mp_text}] → 材料={material or '无'} 工艺={process or '无'}")
            return {"material": material, "process": process}

    except Exception as e:
        logger.warning(f"LLM识别失败 [{mp_text}]: {e}")

    return None
