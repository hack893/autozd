# 计价引擎

> 源码：`src/pricing_engine.py`、`src/billing.py`

## 架构

```
main.py daily → scanner.py → parser.py → pricing_engine.py → database.py
                    ↓              ↓             ↓
                扫描文件       LLM解析     排版算法计价
```

## 计价流程

```
① 扫描共享文件夹 → ② 解析文件名
     ↓                    ↓
   scanner.py       parser.py + llm_parser.py
     ↓                    ↓
③ 匹配材料/工艺 → ④ 排版算价 → ⑤ 入库
     ↓                ↓
  _best_match()   calculate()
```

### 详细步骤

1. **扫描**：`scanner.py` 遍历 `日期/客户/` 目录下的 `.jpg` 文件
2. **解析**：`parser.py` 用正则解析文件名 → `{material_process, width_cm, height_cm, thickness_mm, quantity}`
3. **匹配**：`pricing_engine.match_material()` + `match_process()` 找材料/工艺
4. **LLM后备**：匹配失败时调用 DeepSeek 做语义识别
5. **计价**：`pricing_engine.calculate()` 执行排版算法
6. **入库**：`billing.py` 写入 SQLite

## 文件命名字段解析

### 正则解析（parser.py）

```python
# 匹配 工艺_宽x高cm
# 匹配 x数量 或 xN 或 做N个
# 匹配 Nmm 厚度
# 自动提取 material_process 原始字符串
```

### 解析输出

```python
{
  "material_process": "亚克力雕刻_60x90x3mm",
  "width_cm": 60,
  "height_cm": 90,
  "thickness_mm": 3,
  "quantity": 1,
  "source_file": "2026-07-26/华为/亚克力雕刻_60x90x3mm_x1.jpg"
}
```

## LLM 智能解析（llm_parser.py）

当文件名无法匹配材料或工艺时，调用 DeepSeek：

```python
resolve_with_llm(mp, material_cfg, process_cfg, llm_config)
```

- 给出建议的材料和工艺
- Web 面板显示蓝色「提示」
- 可一键添加为正式匹配规则

## 防重与并发

- **防重**：`daily` 检查当天是否有数据，有则跳过（`--force` 覆盖）
- **并发锁**：文件锁防止定时任务和手动运行同时写库

## CLI 用法

```bash
python main.py daily                     # 今天扫描+计价
python main.py daily 2026-06-18          # 指定日期
python main.py daily 2026-06-18 --dry-run    # 预览不入库
python main.py daily 2026-06-18 --force      # 强制重新处理
```
