# 计价公式

> 定价引擎：`src/pricing_engine.py`
> 算法同 kkup.cn 报价网站

## 核心公式

```
总价 = 材料费 + 加工费

边界保护：max(材料费 + 加工费, 起步价)  [当面积 < 最小面积阈值时走起步价]
```

## 排版计算

### 输入

| 参数 | 来源 |
|------|------|
| 产品尺寸 w×h (cm) | 文件名解析 |
| 数量 qty | 文件名解析 |
| 标准板宽×高 (默认 120×240 cm) | `defaults.board_width_cm/height_cm` |

### 排版算法

```python
# 横排：长边沿着板宽
h_long = board_w_cm // long_side
h_short = board_h_cm // short_side
h_count = h_long * h_short

# 竖排：长边沿着板高
v_long = board_h_cm // long_side
v_short = board_w_cm // short_side
v_count = v_long * v_short

pieces_per_board = max(h_count, v_count)
actual_boards = ceil(qty / pieces_per_board)
```

### 面积计算

```python
area_sqm = (w × h) / 10000                     # 单个产品面积(㎡)
total_area = area_sqm × qty                     # 使用总面积
board_area = board_w_cm × board_h_cm / 10000     # 每张板面积
consume_area = actual_boards × board_area        # 实际消耗面积
waste_area = max(0, consume_area - total_area)  # 余料面积
```

## 材料费计算

```python
材料费 = 使用面积均价 + 余料处理费

折合每㎡单价 = 进价(元/张) / 板面积(㎡)
使用面积均价 = total_area × 折合每㎡单价
余料处理费 = waste_area × waste_process_price(默认 5 元/㎡)
材料费 = 使用面积均价 + 余料处理费
```

例：0.5PVC板（¥21/张，2.88㎡）+ 产品 30×20cm × 2个

```
折合每㎡ = 21 / 2.88 ≈ 7.29 元/㎡
使用面积 = 0.3×0.2×2 = 0.12 ㎡
均价 = 0.12 × 7.29 = 0.87 元
```

## 加工费计算

按计价单位分三种方式：

```python
if unit == "sqm":      # 按面积
    fee = unit_price × total_area
elif unit == "piece":  # 按个
    fee = unit_price × qty
elif unit == "meter":  # 按米（周长）
    length_m = (w + h) × 2 / 100
    fee = unit_price × length_m × qty
```

最终加工费 = **max(fee, min_charge)**

## 边界保护

| 条件 | 结果 | 说明 |
|------|------|------|
| 总面积 < 最小面积阈值(0.5㎡) | 直接走起步价 | 小单保护 |
| 总面积 ≥ 0.5㎡ 但 raw_total < 起步价 | 走起步价 | |
| raw_total ≥ 起步价 | 走 raw_total | 正常计价 |

## 无尺寸产品（按个计价）

当 `width_cm ≤ 0` 或 `height_cm ≤ 0` 时（如冲压-10等）：

```python
材料费 = 进价 × 数量
加工费 = 工艺单价 × 数量（按个/按米/按面积）
总价 = max(材料费 + 加工费, 最低收费)
```

## 产品预览

系统内置 `preview_all_products()` 函数，以 **60×90cm 标准样件** 为基础，自动生成所有材料+工艺组合的价格预览表，展示在 Web 面板的「产品预览」页。

## 完整计算示例

**例：亚克力雕刻 60×90cm × 3mm 做 5 个**

```
产品尺寸：60×90cm → 宽60, 高90
面积：0.54 ㎡/个 → 总面积 2.7 ㎡

排版：横排=120//90×240//60=1×4=4个/板
      竖排=240//90×120//60=2×2=4个/板
      pieces_per_board = 4
      actual_boards = ceil(5/4) = 2 张

材料：0.3透明亚克力 ¥130/张
      折合单价 = 130/2.88 = 45.14 元/㎡
      使用面积均价 = 2.7 × 45.14 = 121.88
      余料面积 = 2×2.88-2.7 = 3.06 ㎡
      余料费 = 3.06 × 5 = 15.30
      材料费 = 121.88 + 15.30 = 137.18

工艺：亚克力雕刻 ¥7/㎡
      加工费 = 7 × 2.7 = 18.90

总价 = 137.18 + 18.90 = 156.08
```
