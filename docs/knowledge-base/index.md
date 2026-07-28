# 自动账单系统 — 项目知识库

> 价格体系、算法逻辑、业务流程、运维知识总览

## 目录

| 模块 | 说明 |
|------|------|
| [价格知识](pricing/) | 材料价格、工艺费率、匹配规则、计价公式 |
| [算法知识](algorithms/) | 计价引擎、LLM解析、信用评分、异常检测 |
| [业务知识](business/) | 工作流程、文件命名、行业术语 |
| [运维知识](operations/) | 部署方案、备份策略、问题排查 |

## 价格知识

| 文件 | 内容 |
|------|------|
| [材料价格表](pricing/materials.md) | 所有材料及单价、损耗系数、备注 |
| [加工费率表](pricing/processes.md) | 所有工艺及单价、最低收费、计价单位 |
| [匹配规则](pricing/matching-rules.md) | 文件名 → 材料/工艺 关键词匹配规则 |
| [计价公式](pricing/formulas.md) | 总价 = 材料费 + 加工费 完整公式 |

## 算法知识

| 文件 | 内容 |
|------|------|
| [计价引擎](algorithms/billing-engine.md) | 排版算法、KKUP.CN 兼容模型 |
| [信用评分](algorithms/credit-scoring.md) | 健康分、风险等级、账期识别 |
| [异常检测](algorithms/anomaly-detection.md) | 规则阈值、LLM 语义分析 |

## 业务知识

| 文件 | 内容 |
|------|------|
| [工作流程](business/workflows.md) | 客户下单到对账全流程 |
| [文件命名](business/file-naming.md) | 文件名解析规则 |
| [行业术语](business/industry-terms.md) | 广告加工行业术语对照 |

## 更新记录

- 2026-07-26 — 创建知识库
