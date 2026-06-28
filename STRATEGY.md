# PAQuant 策略编写指南

## 一、策略的组成

在回测系统中，一个"策略" = 三个部分的组合：

```
  EntrySpec     — 何时入场
  ExitSpec      — 何时离场（止损/止盈/超时）
 +setup_fn      — 入场价和止损价的计算逻辑（可选）
```

系统自带默认的 `setup_fn`，对 Wedge 完成形态做**反方向交易**：

```
bullish_wedge → 做空（push3 高点入场，楔形最高点 × 1.002 止损）
bearish_wedge → 做多（push3 低点入场，楔形最低点 × 0.998 止损）
```

---

## 二、第一层：UI 参数调优（零代码）

`vis_backtest.py` 中可调的参数已经覆盖了大多数常见变体：

### 入场时机

| Entry mode | 含义 | 适用场景 |
|-----------|------|---------|
| `signal_bar` | 形态确认 K 线的收盘价入场 | 想吃全波段，接受信号 K 线的滑点 |
| `next_bar` | 形态确认 K 线的下一根开盘价入场 | 想等确认，降低假信号风险 |

### R 倍数组

```
"0.5, 1.0, 2.0, 3.0"  →  测试 0.5R / 1R / 2R / 3R 分别的达标概率
```

### 超时

`Max bars = 120` → 120 根 bar 内没触及目标和止损就平仓。

---

## 三、第二层：自定义 setup_fn（少量代码）

如果默认的入场/止损逻辑不适合你的想法，传一个 `setup_fn`：

```python
from paquant.pa.formation_bt import FormationBacktestEngine, EntrySpec, ExitSpec

def my_setup(attempt: FormationAttempt, candles: pd.DataFrame):
    \"\"\"自定义入场/止损逻辑。
    
    参数
    ----
    attempt : FormationAttempt
        形态尝试（包含 completed / failure_reason / formation 等）
    candles : pd.DataFrame
        全量 OHLCV 数据
    
    返回
    ----
    (entry_price, stop_price) 或 None（跳过该形态）
    \"\"\"
    if not attempt.completed:
        return None  # 只交易完成的形态
    
    if attempt.attempt_type == "wedge":
        w = attempt.formation
        
        # ── 例：在 push2 回调入场，而不是 push3 ──
        l2 = w.legs[1]
        if w.direction == "bullish_wedge":
            entry = float(candles.Low.iloc[l2.end])  # push2 低点做空
            stop  = float(candles.High.iloc[l2.end]) * 1.003
        
        # ── 例：只用 ATR 止损 ──
        from paquant.pa.context import MarketStructure
        atr_val = MarketStructure.atr(candles.iloc[:attempt.signal_index + 1])
        stop = entry + atr_val * 1.5  # 1.5 ATR 止损
        
        return (entry, stop)
    
    return None

# 使用
engine = FormationBacktestEngine()
result = engine.run(candles, attempts, setup_fn=my_setup)
```

### 常见策略模式

| 策略 | setup_fn 做法 |
|------|-------------|
| 只做完成的形态 | `if not attempt.completed: return None` |
| 只做失败的形态 | `if attempt.completed: return None` |
| 只做某种失败类型 | `if attempt.failure_reason != "breakaway": return None` |
| 修改止损宽度 | 返回不同的 `stop_price` |
| 固定 R 止损 | stop = entry + (趋势方向) × 固定金额 |
| 形态内反手 | `<0` 时跳过做多改为做空 |

---

## 四、第三层：添加新形态的 attempt 扫描器（完整扩展）

如果要测试全新形态（如双顶、头肩顶），需要实现**三步**：

### 第 1 步：实现 attempt 扫描器

```python
from paquant.pa.formation_bt import FormationAttempt
from paquant.pa.leg import Brooks

def scan_double_tops(candles):
    \"\"\"扫描双顶形态，返回 (completed, failed) 两个 list[FormationAttempt]。\"\"\"
    legs = Brooks().find_legs(candles)
    highs = candles.High.values
    
    completed, failed = [], []
    i = 0
    while i < len(highs) - 20:
        # 检测两个相近的 swing high
        # ... 你的检测逻辑 ...
        
        if 双顶形成:
            completed.append(FormationAttempt(
                attempt_type="double_top",
                direction="bearish",       # 双顶 → 做空
                start=top1_bar,
                signal_index=确认_bar,
                bar_count=确认_bar - top1_bar + 1,
                completed=True,
                failure_reason=None,
                target_direction="short",
                risk_estimate=atr_value,
                formation=None,            # 可以传自定义对象
            ))
        elif 两个高点后未确认双顶但失败:
            failed.append(...)
        
        i += 1
    
    return completed, failed
```

### 第 2 步：实现 setup_fn

```python
def double_top_setup(attempt, candles):
    \"\"\"双顶入场策略：第二个顶部跌破颈线时入场。\"\"\"
    # 你的入场/止损逻辑
    return (entry_price, stop_price)
```

### 第 3 步：在 vis_backtest.py 中接入

```python
if formation_type == "Double Top":
    completed, failed = scan_double_tops(data)
    attempts = completed + failed
    
    result = engine.run(data, attempts, setup_fn=double_top_setup, ...)
```

之后这个新形态的统计结果会自动出现在回测报告中。

---

## 五、重要：分母包含失败

默认的 `BacktestResult.win_rates` 分母是 **total_attempts**（含失败）：

```
Win rate (all):      命中目标数 / 所有尝试（含失败）        ← 真实概率
Win rate (completed): 命中目标数 / 仅完成的形态             ← 乐观概率
```

如果你的策略只交易完成的形态（`setup_fn` 里跳过失败），两个数字会一致。

---

## 六、正在开发

以下特性 `ExitSpec` 中已预留但引擎尚未实现，如果你需要我可以优先做：

```python
@dataclass
class ExitSpec:
    stop_type: str = "formation"
    # "formation" — 用 setup_fn 返回的 stop
    # "fixed_risk" — stop = entry ± stop_atr_multiple × ATR
    # "trailing"   — 移动止损（未规划）
    
    stop_atr_multiple: float = 1.0  # 用于 "fixed_risk"
    trailing_activation: float = 1.0  # 移动止损激活 R（未规划）
```
