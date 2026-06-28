# PAQuant `wedge_reversal.py` 修改记录

## 修改内容

### 1. 删除 `import math`

**位置**：文件顶部

**原因**：之前为了从 tick 动态计算精度引入了 `math.log10`，后废弃，import 不再需要。

---

### 2. 硬编码 `round(..., 2)` → 改为 `round(..., 8)`

**涉及行**：两个 `return WedgeEntrySignal(...)` 块中的全部 `round()` 调用

| 字段 | 修改前 | 修改后 |
|---|---|---|
| `entry_price` | `round(entry_price, 2)` | `round(entry_price, 8)` |
| `stop_price` | `round(stop_price, 2)` | `round(stop_price, 8)` |
| `risk` | `round(risk, 2)` | `round(risk, 8)` |
| `target_price` | `round(target_price, 2)` | `round(target_price, 8)` |
| `signal_low` | `round(sig_low, 2)` | `round(sig_low, 8)` |
| `signal_high` | `round(sig_high, 2)` | `round(sig_high, 8)` |

**共 12 处修改**（6 字段 × 2 方向）。

**原代码**（bullish_wedge / SHORT）：

```python
return WedgeEntrySignal(
    ...
    entry_price=round(entry_price, 2),
    stop_price=round(stop_price, 2),
    ...
)
```

**现代码**：

```python
return WedgeEntrySignal(
    ...
    entry_price=round(entry_price, 8),
    stop_price=round(stop_price, 8),
    ...
)
```

bearish_wedge / LONG 块同理。

---

## 修改原因

### 问题

`round(x, 2)` 只保留 2 位小数，对**小币种**精度丢失严重：

| 币种 | tick | 计算值 | `round(x,2)` | 实际值 | 影响 |
|---|---|---|---|---|---|
| BTC/USDT | 0.1 | 99345.6789 | 99345.68 | 99345.68 | ✅ 正常 |
| ETH/USDT | 0.01 | 3456.78901 | 3456.79 | 3456.79 | ✅ 正常 |
| SOL/USDT | 0.01 | 145.67890 | 145.68 | 145.68 | ✅ 正常 |
| **DOGE/USDT** | **0.00001** | **0.12456** | **0.12** | **0.12456** | **❌ 精度丢失！** |
| **SHIB/USDT** | **0.0000001** | **0.000023456** | **0.00** | **0.000023456** | **❌ 归零！** |

止损价被截断后，`risk = stop - entry` 可能变 0 → 仓位计算崩，止盈位也全错。

### 修复

`round(x, 8)` 对所有币种足够：

- BTC = 99345.67890000 ✅
- DOGE = 0.12456000 ✅
- SHIB = 0.00002346 ✅

tick 值本身只用于**加减偏移量**（`entry = sig_low - tick`），不参与精度控制。保留 8 位小数是安全的。

---

## 为什么不从交易所动态取精度

一开始尝试了 `int(-log10(tick)) + 2` 来动态算精度：

```python
# tick=0.00001 → prec=7
# tick=0.01    → prec=4
```

但 Freqtrade 的 `self.dp.market(pair)["precision"]["price"]` 在不同交易所返回的格式不同（Binance 返回的是 tick size 本身，部分交易所返回的是小数位数），不可靠。直接固定 8 位最稳。
