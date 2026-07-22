# 自动账单系统 — 使用说明书

> 广告加工行业专用：智能报价 + 自动做账 + 风控管理

---

## 目录

1. [系统概述](#1-系统概述)
2. [快速开始](#2-快速开始)
3. [文件命名规则](#3-文件命名规则)
4. [日常操作流程](#4-日常操作流程)
5. [Web 管理面板](#5-web-管理面板)
6. [CLI 命令行](#6-cli-命令行)
7. [智能报价](#7-智能报价)
8. [飞书集成](#8-飞书集成)
9. [价格管理](#9-价格管理)
10. [风控系统](#10-风控系统)
11. [报表与对账单](#11-报表与对账单)
12. [配置说明](#12-配置说明)
13. [常见问题](#13-常见问题)

---

## 1. 系统概述

### 1.1 它能做什么

- **自动扫描**：从共享文件夹读取客户下单图片，自动识别文件名中的尺寸、材料、工艺、数量
- **自动算价**：根据材料费 + 加工费分离模型，自动计算每单价格
- **Web 管理面板**：仪表盘、账单管理、客户管理、价格管理、收款、报表、风控
- **智能报价**：用自然语言快速报价（如"亚克力60x90x3mm做5个"）
- **飞书集成**：通过飞书群聊接收日报、异常提醒，支持群内智能报价
- **月度对账单**：自动生成 PDF 对账单发给客户
- **风控管理**：分析客户信用、健康分、付款类型，识别欠款风险

### 1.2 技术架构

```
┌─────────────────────────────────────────────────────┐
│                  主程序 main.py                       │
│  CLI 命令 + Web UI 启动入口                          │
├─────────────────────────────────────────────────────┤
│  src/                                                │
│  ├── web_ui.py         Flask Web 面板                │
│  ├── database.py       SQLite 数据库                  │
│  ├── scanner.py        文件扫描                       │
│  ├── parser.py         文件名解析                     │
│  ├── llm_parser.py     LLM 智能文件名解析              │
│  ├── billing.py        计价引擎                       │
│  ├── pricing_engine.py 材料/工艺分离计价               │
│  ├── quoting.py        智能报价引擎                   │
│  ├── credit_analyzer.py 风控分析                     │
│  ├── feishu_bot.py     飞书消息推送                  │
│  ├── feishu_poller.py  飞书消息轮询                  │
│  ├── report_excel.py   Excel 报表                   │
│  ├── report_pdf.py     月度对账单 PDF                │
│  ├── report_quote.py   报价单 PDF                   │
│  └── anomaly_detector.py 异常检测                    │
├─────────────────────────────────────────────────────┤
│  config/                                             │
│  ├── settings.yml      系统配置                       │
│  ├── pricing.yml       材料/工艺价格表（旧版）        │
│  ├── processes.yml     加工费率表                     │
│  └── materials.yml     材料价格表                     │
├─────────────────────────────────────────────────────┤
│  templates/            HTML 模板（Jinja2）            │
│  output/               输出文件（草稿、已确认、对账单）│
│  logs/                 日志文件                       │
└─────────────────────────────────────────────────────┘
```

---

## 2. 快速开始

### 2.1 安装

```bash
pip install flask pyyaml openpyxl reportlab requests schedule pillow
```

### 2.2 启动 Web 面板

```bash
python main.py ui
```

浏览器打开 **http://localhost:8080**

### 2.3 一键移植

双击运行 `一键移植.bat` 或 `一键移植.sh`，会自动检测 Python 环境、安装依赖、检查网络路径。

---

## 3. 文件命名规则

### 3.1 目录组织

扫描文件放在共享文件夹中，按 `日期/客户/文件名.jpg` 组织：

```
\\server\打印文件\
├── 2026-06-18\
│   ├── 华为\
│   │   ├── 激光切割_30x20cm_3mmx2.jpg
│   │   └── UV打印_120x80cm_x1.jpg
│   └── 小米\
│       └── 亚克力雕刻_60x90x3mm_做5个.jpg
```

### 3.2 文件名解析

| 文件名部分 | 含义 | 示例 |
|-----------|------|------|
| `工艺_尺寸` | 工艺名称 + 下划线 + 尺寸 | `激光切割_30x20cm` |
| `xN` 或 `_xN` | 数量（写在末尾） | `x2`、`做5个`、`_x1` |
| `Nmm` | 厚度 | `3mm`、`5mm` |
| `_done` | 已处理标记（自动添加） | `文件名_done.jpg` |

> **注意**：文件需是 `.jpg` 格式。处理成功后自动重命名为 `xxx_done.jpg` 避免重复处理。

### 3.3 LLM 智能解析

文件名的材料/工艺如果系统找不到匹配，LLM 会自动推理，并在 Web 面板生成蓝色"提示信息"建议添加匹配规则，点击即可一键写入配置。

---

## 4. 日常操作流程

### 4.1 标准工作流

```
① 客户发文件 → ② 扫描 → ③ 审核确认 → ④ 收款登记 → ⑤ 月底对账
```

**每日操作：**
1. 打开 Web 面板：http://localhost:8080
2. 点击「扫描」或运行 `python main.py daily`
3. 查看仪表盘的提示/警告/报错，处理异常项
4. 核对账单 → 确认
5. 收款后到"收款"页登记

### 4.2 账单状态说明

| 状态 | 含义 | 操作 |
|------|------|------|
| 🟡 待确认 | 已扫描但未审核 | 核对金额，确认或编辑 |
| 🟢 已确认 | 已审核通过 | 去登记收款 |
| 🔴 异常 | 扫描有警告/错误 | 查看提示并处理 |

### 4.3 审核编辑功能

点击账单旁边的「编辑」按钮可修改材料工艺、尺寸（宽/高/厚）、数量，点击「按尺寸算价」自动重新计算价格。编辑弹窗点击背景不会关闭，避免误操作。

---

## 5. Web 管理面板

### 5.1 仪表盘

页面包含：关键指标（今日订单/收入/利润、本月应收/未收）、账单明细表、风控概览、近7日趋势图、一键操作区。

**提示/警告/报错分类：**

| 类型 | 颜色 | 含义 | 操作 |
|------|------|------|------|
| 💡 提示 | 蓝色 | LLM 识别到新材料/工艺 | 点击「+ 添加规则」 |
| ⚠️ 警告 | 黄色 | 金额异常、尺寸不一致 | 检查对应账单 |
| 🚨 报错 | 红色 | 单价为0等严重问题 | 必须立刻处理 |

**一键操作区：** 扫描（可指定日期补扫）、执行日结、确认今日、启动/停止飞书报价。

### 5.2 账单列表

支持按日期范围、客户名、状态筛选，分页显示。

### 5.3 客户管理

查看、添加、修改、删除客户，支持关键词搜索。

### 5.4 价格管理 📌

计价模型：**总价 = 材料费 + 加工费**

| 标签页 | 内容 | 操作 |
|--------|------|------|
| 材料价格 | 材料列表（单价、损耗、备注） | 增删改 + 批量调价 |
| 加工费率 | 工艺列表（单价、最低收费） | 增删改 + 批量调价 |
| 产品预览 | 所有材料工艺组合的自动计价 | 只读查看 |

### 5.5 收款管理

登记收款（客户、金额、日期、方式、备注），各付款方式汇总，客户应收概况。

### 5.6 利润分析

需先在设置页配置成本参数（租金/电费/墨水/人工/其他）。展示总收入、总成本、利润、利润率、成本构成明细、客户利润排行、近12个月趋势。

### 5.7 设置页

| 配置项 | 说明 |
|--------|------|
| 定时扫描时间 | 每天几点自动扫描 |
| 账单源目录 | 共享文件夹路径（UNC 或映射盘符） |
| 飞书 Webhook/App | 飞书集成配置 |
| LLM 配置 | API Key、模型、提供商 |
| 报价有效期 | 报价单有效天数 |
| 公司信息 | 对账单上显示的信息 |
| 成本参数 | 租金/电费/墨水/人工/其他 |

---

## 6. CLI 命令行

### 6.1 日常账单

```bash
python main.py daily                     # 处理今天
python main.py daily 2026-06-18          # 指定日期
python main.py daily 2026-06-18 --dry-run          # 预览不入库
python main.py daily 2026-06-18 --force            # 强制覆盖
python main.py confirm 2026-06-18                  # 确认
python main.py monthly 2026-06                     # 月度对账单
python main.py status                   # 查看状态
python main.py list-drafts              # 待确认列表
python main.py init-db                  # 初始化数据库
```

### 6.2 智能报价

```bash
python main.py quote "亚克力60x90x3mm做5个"
python main.py quote "UV打印120x80cm" -c 华为
python main.py quote "亚克力60x90x3mm做5个" --pdf
python main.py quote-list
python main.py quote-pdf 1
python main.py quote-accept 1
```

### 6.3 收款管理

```bash
python main.py payment add 华为 5000
python main.py payment list
python main.py payment list -c 华为
python main.py payment list -m 2026-06
```

### 6.4 报表与风控

```bash
python main.py report receivables -m 2026-06
python main.py report monthly 2026-06
python main.py credit-assess
python main.py credit-report 2026-06
python main.py credit-detail 华为
python main.py credit-redline
python main.py credit-correct 华为 monthly -r "客户要求月结"
```

### 6.5 飞书与系统

```bash
python main.py feishu-check
python main.py feishu-quote
python main.py ui
python main.py schedule-setup
python main.py check-source
```

---

## 7. 智能报价

自然语言输入，自动解析材料、尺寸、厚度、工艺、数量，即时出价并检查客户欠款。

### 支持格式

```
# 最简格式
亚克力60x90x3mm做5个

# 完整的描述
亚克力30x40cm UV打印 做2个

# 指定客户
亚克力60x90x3mm做5个 -c 华为
```

### 报价输出示例

```
===== 报价单 #0001 =====
客户: 华为
材料工艺: 亚克力60x90cm x3mm UV打印
数量: 5
总价: ¥200.00
材料费: ¥95.00 (亚克力(透明) @ ¥85/㎡)
加工费: ¥105.00 (UV打印 @ ¥30/㎡)
有效期至: 2026-06-25
```

---

## 8. 飞书集成

### 8.1 两种方式

| 方式 | 配置项 | 功能 |
|------|--------|------|
| Webhook | `feishu.webhook_url` | 日报推送、异常告警（单向） |
| Bot API | `feishu.app` | 群内问答报价、查欠款（双向） |

### 8.2 群内交互

```
你: 报价 亚克力60x90x3mm做5个
机器人: 回复报价单

你: 华为欠多少钱
机器人: 华为当前欠款 ¥2,300

你: 对账
机器人: 本月汇总...

你: 今日
机器人: 今日订单数/收入/利润
```

### 8.3 诊断

```bash
python main.py feishu-check
```

或在 Web 设置页点击"测试飞书连接"。

---

## 9. 价格管理

### 计价模型

```
总价 = 材料费 + 加工费
材料费 = 材料单价(元/㎡) × 面积(㎡) × 损耗系数
加工费 = 工艺单价(元/㎡) × 面积(㎡)，不低于最低收费
```

### 材料配置（materials.yml）

```yaml
materials:
  亚克力(透明): { cost: 85, waste: 1.05, note: "透明亚克力板材" }
```

### 工艺配置（processes.yml）

```yaml
processes:
  UV打印: { unit_price: 30, min_charge: 8, unit: sqm, note: "" }
```

### 匹配规则

文件名 → 材料/工艺的自动匹配：

```yaml
material_match_rules:
  - keywords: ["亚克力", "透明亚克力"]
    material: "亚克力(透明)"
process_match_rules:
  - keywords: ["UV打印", "UV打印(两边)"]
    process: "UV打印"
```

---

## 10. 风控系统

### 风险等级

| 等级 | 图标 | 含义 | 措施 |
|------|------|------|------|
| 正常 | 🟢 | 付款准时 | 正常接单 |
| 关注 | 🟡 | 偶有延迟 | 留意回款 |
| 红线 | 🔴 | 严重欠款 | ⚠️ 建议暂停接单 |

### 健康分

综合评分（0-100）：准时率（50 分）+ 交易频次（30 分）+ 合作时长（20 分）

### 账期类型

系统自动识别，支持手动修正：💵 现结 / 📅 月结 / 📆 年结

### 风控面板功能

客户信用一览表、风险分布图、健康分排行、客户信用详情（雷达图）、红线客户清单、一键重新评估。

---

## 11. 报表与对账单

### 月度对账单 PDF

每月 25 号以后自动生成：

```bash
python main.py monthly 2026-06
```

PDF 包含：公司信息、客户名、账单明细表、收款记录、本月结余、缩略图。
路径：`output/monthly/YYYY-MM/客户名_YYYY-MM_对账单.pdf`

### 日报 Excel

| 阶段 | 文件 |
|------|------|
| 扫描后（草稿） | `output/drafts/YYYY-MM-DD_草稿.xlsx` |
| 确认后 | `output/confirmed/YYYY-MM-DD_已确认.xlsx` |

---

## 12. 配置说明

### 配置文件总览

| 文件 | 用途 |
|------|------|
| `config/settings.yml` | 全局配置（路径、飞书、LLM、成本、报价） |
| `config/materials.yml` | 材料价格表 + 匹配规则 |
| `config/processes.yml` | 加工费率表 + 匹配规则 |
| `config/pricing.yml` | 旧版价格表（自动迁移用） |

### 关键配置项

```yaml
company: { name: "KKUV平板打印", phone: "13383944411" }
paths: { bills_dir: "\\\\192.168.11.50\\打印文件", output_dir: "./output" }
llm: { provider: "deepseek", api_key: "sk-xxx", model: "deepseek-chat" }
costs: { annual_rent: 15000, monthly_electricity: 230, ink_per_sqm: 2, monthly_labor: 0, monthly_other: 867 }
schedule: { daily_time: "20:00" }
```

---

## 13. 常见问题

### 扫描不到文件？

1. 文件是 `.jpg` 吗？
2. 在 `日期/客户/` 目录下吗？
3. 文件名没有 `_done` 标记？
4. 运行 `python main.py check-source` 检测目录

### 价格算错了？

1. 价格管理页查看材料和工艺单价
2. 检查文件名尺寸格式
3. 在仪表盘点击「编辑」→「按尺寸算价」预览

### 飞书收不到消息？

```bash
python main.py feishu-check
```

Webhook 填错、机器人不在群中、群 Chat ID 为占位符是常见原因。

### 如何迁移/备份？

运行 `一键移植.bat` 自动完成迁移。备份关键文件：`autozd.db`（数据库）、`config/`（全部配置）、`output/monthly/`（对账单 PDF）。
