# 信用评分算法

> 源码：`src/credit_analyzer.py`

## 架构

```
CreditAnalyzer.assess_all()
  → 遍历所有有交易的客户
  → PaymentClassifier.classify()   # 识别账期类型
  → HealthScorer.score()           # 计算健康分
  → RiskAssessor.assess()          # 评估风险等级
  → db.save_credit_assessment()    # 持久化
```

## 账期类型识别（PaymentClassifier）

| 类型 | 识别依据 |
|------|---------|
| 💵 现结 | 每次交易后很快付款 |
| 📅 月结 | 每月固定时间集中付款 |
| 📆 年结 | 每年结一次 |

算法分析客户的 **付款历史模式**，根据时间间隔和付款金额判断，返回：

```python
{
  "payment_type": "monthly",
  "confidence": 0.85
}
```

## 健康分（HealthScorer）

综合评分，满分 **100 分**：

| 维度 | 分值 | 计算方式 |
|------|------|---------|
| 准时率 | 50 | 按时付款次数 / 总次数 × 50 |
| 交易频次 | 30 | 根据月均交易笔数折算 |
| 合作时长 | 20 | 根据合作天数折算 |

## 风险等级（RiskAssessor）

| 等级 | 图标 | 得分范围 | 含义 | 措施 |
|------|------|---------|------|------|
| 正常 | 🟢 | ≥ 70 分 | 付款准时 | 正常接单 |
| 关注 | 🟡 | 40 ~ 69 分 | 偶有延迟 | 留意回款 |
| 红线 | 🔴 | < 40 分 | 严重欠款 | ⚠️ 建议暂停接单 |

## 风控面板

Web 面板提供：

| 功能 | 说明 |
|------|------|
| 信用一览表 | 所有客户的风险等级、健康分、欠款 |
| 风险分布图 | 各等级客户数量统计 |
| 客户详情 | 含雷达图、交易历史、风险轨迹 |
| 红线名单 | 高风险客户清单 |
| 一键重评 | 重新运行 all_assess() |
| 手动修正 | 支持管理员修改账期类型 |

## CLI 用法

```bash
python main.py credit-assess                      # 全量评估
python main.py credit-report 2026-06              # 信用报告
python main.py credit-detail 华为                 # 客户详情
python main.py credit-redline                     # 红线名单
python main.py credit-correct 华为 monthly -r "..."  # 手动修正账期
```
