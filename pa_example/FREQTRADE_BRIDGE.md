# PAQuant ↔ Freqtrade 桥接文档

## 一句话概括

```
你维护 PAQuant（策略逻辑 + 参数配置），freqtrade 只负责执行。
```

PAQuant 的 `paquant/strategies/wedge_reversal.py` 是**策略逻辑的唯一源**。
Freqtrade端的策略文件仅 30 行桥接代码，不需要写任何策略计算。

---

## 目录

1. [架构概览](#1-架构概览)
2. [安装](#2-安装)
3. [快速接入](#3-快速接入)
4. [配置热更新（关键功能）](#4-配置热更新关键功能)
5. [策略逻辑详解](#5-策略逻辑详解)
6. [自定义与调优](#6-自定义与调优)
7. [多时间周期策略](#7-多时间周期策略)
8. [故障排查](#8-故障排查)
9. [附录：信号列说明](#9-附录信号列说明)

---

## 1. 架构概览

```
    vis_config.py                   paquant/strategies/              freqtrade
  (Streamlit 调参)                  (wedge_reversal.py)              (PaquantWedge)
        │                                │                               │
        │  写入                           │                               │
        ▼                                │                               │
  pa_config.json ── reload_config() ──► WedgeSignalDetector              │
        ^                                │  .run(data)                   │
        │                                │     │                         │
        │                                │     ├─ Brooks.find_legs()     │
        │  读取                           │     ├─ WedgeDetector...()    │
        │                                │     └─ _wedge_to_signal()     │
        │                                │                               │
        │                                │  return: WedgeEntrySignal[]   │
        │                                │         +  6 列到 DataFrame   │
        │                                │                               │
        │                                │       ┌───────────────────────┤
        │                                │       │ populate_indicators() │
        │                                │       │   → 读信号列           │
        │                                │       │                       │
        │                                │       │ populate_entry_trend  │
        │                                │       │   → 开仓信号           │
        │                                │       │                       │
        │                                │       │ custom_stoploss()     │
        │                                │       │   → 读取 open_note    │
        │                                │       │                       │
        │                                │       │ custom_exit()         │
        │                                │       │   → 计算 R 倍数 >= 2R │
        │                                │       └───────────────────────┤
```

### 关键决策

| 决策 | 谁负责 | 说明 |
|------|--------|------|
| 楔形检测参数 | `pa_config.json` | wedge 阈值、leg 条件、ATR 周期等 |
| 策略逻辑（入场/止损/止盈计算） | `paquant/strategies/` | `WedgeSignalDetector._wedge_to_signal()` |
| 信号列 → DataFrame | `WedgeSignalDetector.add_columns()` | 自动添加 6 列 |
| 开仓信号 | freqtrade 策略（30 行桥接） | `populate_entry_trend` 读取信号列 |
| 止损/止盈执行 | freqtrade 策略 | `custom_stoploss` / `custom_exit` |
| 参数热更新 | `config_service.reload_config()` | 每次 `populate_indicators` 自动重读 |

---

## 2. 安装

### 2.1 安装 PAQuant

```bash
# 在 PAQuant 项目根目录下执行
pip install -e /Users/你的路径/PAQuant

# 验证安装
python -c "from paquant.strategies import WedgeSignalDetector; print('OK')"
```

如果提示 `pip: command not found`，用完整路径：

```bash
python3 -m pip install -e /Users/你的路径/PAQuant
```

### 2.2 依赖确认

PAQuant 核心依赖（安装时自动安装）：pandas, numpy, plotly, pyyaml。

不需要安装 streamlit 或 duckdb 就能在 freqtrade 中使用策略（除非你也要跑 vis_config 调参）。

---

## 3. 快速接入

### 3.1 复制桥接策略文件

```bash
cp /Users/你的路径/PAQuant/examples/freqtrade_wedge_strategy.py \
   /Users/你的路径/freqtrade/user_data/strategies/
```

### 3.2 启动 freqtrade

```bash
# 先设置共享配置路径（重要 — 见第 4 节）
export PAQUANT_CONFIG_PATH=/Users/你的路径/PAQuant/assets/pa_config.json

# 启动
freqtrade trade --strategy PaquantWedge
```

### 3.3 修改时间周期

在桥接策略文件中改 `timeframe`：

```python
class PaquantWedge(IStrategy):
    timeframe = "15m"   # 改为 15 分钟
    startup_candle_count = 200  # 足够用于 leg/wedge 检测
```

注意：因为需要检测 legs，`startup_candle_count` 建议至少 200 根 K 线。

### 3.4 桥接策略文件全貌

以下是完整的桥接文件（`examples/freqtrade_wedge_strategy.py`）：

```python
from paquant.strategies.wedge_reversal import WedgeSignalDetector
from freqtrade.strategy import IStrategy

class PaquantWedge(IStrategy):
    timeframe = "5m"
    can_short = True
    process_only_new_candles = True
    startup_candle_count = 200
    stoploss = -0.10
    trailing_stop = False
    use_exit_signal = True

    def populate_indicators(self, dataframe, metadata):
        detector = WedgeSignalDetector(tick=0.25, rr_target=2.0)
        return detector.add_columns(dataframe)

    def populate_entry_trend(self, dataframe, metadata):
        # Long: bearish wedge → reversal up
        mask = (dataframe["wedge_signal"] == 1) & (dataframe["wedge_dir"] == "long")
        dataframe.loc[mask, "enter_long"] = 1
        dataframe.loc[mask, "enter_tag"] = "wedge_bearish_long"

        # Short: bullish wedge → reversal down
        mask = (dataframe["wedge_signal"] == 1) & (dataframe["wedge_dir"] == "short")
        dataframe.loc[mask, "enter_short"] = 1
        dataframe.loc[mask, "enter_tag"] = "wedge_bullish_short"
        return dataframe

    def custom_stoploss(self, pair, trade, current_time,
                        current_rate, current_profit, **kwargs):
        try:
            stop_price = float(trade.open_note)
        except (ValueError, TypeError):
            return self.stoploss
        return (stop_price / current_rate) - 1

    def custom_exit(self, pair, trade, current_time,
                    current_rate, current_profit, **kwargs):
        parts = trade.open_note.split("|")
        if len(parts) < 2:
            return None
        try:
            stop_price = float(parts[0])
            target_price = float(parts[1])
        except ValueError:
            return None
        if trade.is_short:
            r = (trade.open_rate - current_rate) / (stop_price - trade.open_rate)
        else:
            r = (current_rate - trade.open_rate) / (trade.open_rate - stop_price)
        return "target_2r" if r >= 2.0 else None

    def confirm_trade_entry(self, pair, order, current_time, *a, **kw):
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if dataframe is not None and not dataframe.empty:
            last = dataframe.iloc[-1]
            if last["wedge_target"] > 0:
                order._trade.open_note = (
                    f'{last["wedge_stop"]:.2f}|{last["wedge_target"]:.2f}'
                )
        if not getattr(order._trade, "open_note", None):
            recent = dataframe[dataframe["wedge_signal"] == 1].tail(5)
            if not recent.empty:
                row = recent.iloc[-1]
                if row["wedge_target"] > 0:
                    order._trade.open_note = (
                        f'{row["wedge_stop"]:.2f}|{row["wedge_target"]:.2f}'
                    )
        return True
```

**你不需要理解每一行的细节。** 只需知道：
- `populate_indicators` → 调用 PAQuant 计算信号
- `populate_entry_trend` → 根据信号列开仓
- `custom_stoploss` / `custom_exit` → 读取 `open_note` 执行风控
- `confirm_trade_entry` → 把止损/止盈价存到 `open_note`

---

## 4. 配置热更新（关键功能）

### 4.1 原理

`WedgeSignalDetector.run()` 每次调用都会执行 `reload_config()`，从磁盘重新读取 `pa_config.json`。
所以 vis_config 里改了参数 → 保存 JSON → 下一根 K 线 freqtrade 的 `populate_indicators` 自动使用新参数。

### 4.2 设置共享路径

```bash
# 在启动 freqtrade 的终端中
export PAQUANT_CONFIG_PATH=/Users/你的路径/PAQuant/assets/pa_config.json

# （可选）写入 shell 配置文件，每次开机自动生效
echo 'export PAQUANT_CONFIG_PATH=/Users/你的路径/PAQuant/assets/pa_config.json' >> ~/.zshrc
```

不设置此环境变量时，PAQuant 使用默认路径（`paquant/../assets/pa_config.json`，即 PAQuant 包内的 assets 目录）。

### 4.3 热更新工作流

```
1. 启动 freqtrade trade --strategy PaquantWedge          ← 正常运行
                                                                   
2. 在另一个终端：                                                           
   streamlit run /Users/你的路径/PAQuant/vis_config.py    
   → 调整 Wedge / Leg / ATR 参数                          
   → 点击 Save                                           
                                                                   
3. 回到 freqtrade 终端：                                  
   下一根 K 线到达时 → populate_indicators 自动生效          
   ⚡ 不需要重启 freqtrade                                  
```

### 4.4 哪些参数热更新、哪些需要重启

| 参数位置 | 热更新？ | 说明 |
|---------|---------|------|
| `pa_config.json` 所有字段（wedge 阈值、leg 条件、ATR 周期等） | ✅ 即时生效 | `reload_config()` 每次重读 |
| `tick`（最小跳动） | ❌ 需重启 | 在 `WedgeSignalDetector(tick=0.25)` 中硬编码 |
| `rr_target`（R 倍数止盈） | ❌ 需重启 | 同上，在构造器中指定 |
| 时间周期 `timeframe` | ❌ 需重启 | freqtrade 策略属性 |
| PAQuant 代码（git pull 后） | ❌ 需重启 | Python 模块热更新不可靠 |

> **建议**: 把楔形检测相关的参数（`min_push_bars`、`max_decline_ratio`、`max_line_break`、`max_push_ratio`、`require_prior_trend`、ATR 周期、leg 结束条件等）都留在 vis_config 中调。`tick` 和 `rr_target` 只在切换合约或风控区间时才需要改。

---

## 5. 策略逻辑详解

### 5.1 检测流程（与 vis_backtest 一致）

```
输入: OHLCV DataFrame
  │
  ├─ 1. Brooks.find_legs()    → 全量扫描 HH/HL 和 LH/LL 腿
  │
  ├─ 2. WedgeDetector.find_all_wedges()  → 检测 3-push 楔形
  │      条件:
  │      • 3 个同向推进（leg） + 2 个反向回调
  │      • 每个推进净移动递减（衰竭确认）
  │      • 第 3 推未突破 l1-l2 趋势线
  │      • [可选] 第 1 推之前有反向趋势（require_prior_trend）
  │
  └─ 3. _wedge_to_signal()    → 每个楔形 → 一个交易信号
```

### 5.2 入场逻辑

以信号 K 线（第 3 支推进结束的 bar）为基准，下一根 bar 挂 stop order：

```
楔形方向        信号 K 极值                   入场（stop order）             止损
────────────────────────────────────────────────────────────────────────────────
上升楔形        低 = 5749.25                  entry = 5749.00 (-0.25)      stop = 5750.50 (+0.25)
(做空)          高 = 5750.25                  卖出跌破 signal.low − tick    高于 signal.high + tick

下降楔形        低 = 5767.00                  entry = 5768.00 (+0.25)      stop = 5766.75 (-0.25)
(做多)          高 = 5768.50                  买入突破 signal.high + tick   低于 signal.low − tick
```

**为什么用 stop order 而非市价单**: vis_backtest 使用 stop order 防止在假突破中成交。如果行情没有突破信号 K 极值，则不进场（过滤噪声）。

### 5.3 止损逻辑

- 多头止损 = 信号 K 最低价 − 1 tick
- 空头止损 = 信号 K 最高价 + 1 tick

止损由 `custom_stoploss()` 动态计算，非固定百分比。在 freqtrade 中表现为 `open_note` 中存储的 stop_price。

### 5.4 止盈逻辑

默认 2R 止盈，其中 1R = |entry_price − stop_price|。

```
target_price = entry_price ± rr_target × risk

（做多: entry + 2 × risk, 做空: entry − 2 × risk）
```

`custom_exit()` 在每根 K 线计算当前 R 倍数，达到 2R 时退出。

---

## 6. 自定义与调优

### 6.1 通过 vis_config 调参

```bash
streamlit run /Users/你的路径/PAQuant/vis_config.py
```

主要影响楔形检测的参数：

| 面板 | 参数 | 默认 | 说明 |
|------|------|------|------|
| 📐 Wedge | min_push_bars | 3 | 每推最少 bar 数，越大楔形越严格 |
| 📐 Wedge | max_push_ratio | 2.0 | 推的幅度比，> 2 倍则视为突破而非楔形 |
| 📐 Wedge | max_decline_ratio | 1.0 | 允许的推幅度衰减容忍度 |
| 📐 Wedge | max_line_break | 0.3 | 第 3 推突破趋势线的容忍度，越大越宽松 |
| 📐 Wedge | require_prior_trend | True | 要求楔形前有反向趋势（Al Brooks 原型） |
| 🦵 Leg | use_midpoint_end | False | 允许腿在中点结束（敏感度 ↑） |
| 🦵 Leg | use_atr_impulse | False | 允许 ATR 脉冲结束腿 |
| 📏 ATR | period | 14 | ATR 周期 |
| 📏 ATR | min_leg_fraction | 0.0 | 最小腿净移动（ATR 倍数），> 0 过滤噪声 |

### 6.2 桥接策略参数

在 `PaquantWedge` 类中：

```python
class PaquantWedge(IStrategy):
    # ── 交易参数（改这里）──
    timeframe = "5m"
    can_short = True
    stoploss = -0.10          # 兜底止损（正常情况下被 custom_stoploss 覆盖）

    # ── WedgeSignalDetector 参数（改这里）──
    def populate_indicators(self, dataframe, metadata):
        detector = WedgeSignalDetector(
            tick=0.25,          # 合约最小跳动（MES/ES=0.25, 大多数币=0.01）
            rr_target=2.0,      # R 倍数止盈（2.0 = 2R）
        )
        return detector.add_columns(dataframe)
```

| 参数 | 典型值 | 说明 |
|------|--------|------|
| `tick` | MES/ES: 0.25, BTC: 0.1, ETH: 0.01, 其他币: 0.0001 | 最小价格变动 |
| `rr_target` | 2.0 | 止盈 R 倍数，调低可提高胜率，调高可提高盈亏比 |
| `timeframe` | 5m, 15m, 1h | 时间周期，越大信号越少但质量可能越高 |

### 6.3 在 freqtrade 中使用 hyperopt

桥接策略中的 `stop_loss`、`rr_target` 等可以挂 hyperopt：

```python
from freqtrade.strategy import DecimalParameter

class PaquantWedge(IStrategy):
    rr_target = DecimalParameter(1.0, 4.0, default=2.0, space="sell", decimals=1)
```

但需要注意：**hyperopt 无法优化 `pa_config.json` 中的参数**。如果想全参数优化，可以使用 freqtrade 的 `analyze.py` 配合 PAQuant 的 `FormationBacktestEngine` 先扫一遍参数空间。

---

## 7. 多时间周期策略

如果要在多个周期确认信号，可以在 `populate_indicators` 中调用不同周期的 PAQuant 检测器。但 **PAQuant 的策略层目前只提供单周期信号**。以下是一个参考思路：

```python
def populate_indicators(self, dataframe, metadata):
    # 当前周期（5m）
    detector_5m = WedgeSignalDetector(tick=0.25)
    detector_5m.add_columns(dataframe)

    # 调用 data provider 获取更高周期的数据
    higher_tf = self.dp.get_pair_dataframe(pair=self.pair, timeframe="1h")
    detector_1h = WedgeSignalDetector(tick=0.25)
    detector_1h.add_columns(higher_tf)
    latest_1h_signal = higher_tf["wedge_signal"].iloc[-1]

    # 两个周期都有信号才开仓
    dataframe["long_confirmed"] = (
        (dataframe["wedge_signal"] == 1)
        & (dataframe["wedge_dir"] == "long")
        & (latest_1h_signal == 1)
    )
    return dataframe
```

---

## 8. 故障排查

### 8.1 没有任何信号

```
最常见的三种原因：
```

**① `require_prior_trend = True`（默认）导致过滤过多**

在 `vis_config.py` 的 Wedge 面板中关闭「Require prior trend」，或直接在 JSON 中改：

```json
{
  "wedge": {
    "require_prior_trend": false,
    "max_decline_ratio": 1.5
  }
}
```

**② 数据量不够**

确保 `startup_candle_count` 足够大（建议 ≥ 200）。leg 检测需要一定的数据量才能累积足够的 HH/HL。

**③ 行情本身没有楔形结构**

5 天 5 分钟数据在默认参数下信号密度为 0~5 个。可以用 PAQuant 的 vis_debug 确认：

```bash
streamlit run /Users/你的路径/PAQuant/vis_debug.py
```

### 8.2 开仓后立即被止损

检查 `tick` 参数。如果 `tick` 太小，entry 和 stop 之间的距离太近。

```
tick=0.25  → 止损距离约 1.00~2.00 点（对 MES 合理）
tick=0.01  → 止损距离约 0.04 点（对大多数币合理）
```

**如果合约价格低波动**: 考虑调大 tick 值或在 `_wedge_to_signal()` 中添加最小止损距离保护。

### 8.3 配置不同步

检查 `PAQUANT_CONFIG_PATH`：

```bash
echo $PAQUANT_CONFIG_PATH
# 应该输出完整路径到 pa_config.json
```

如果没设置，PAQuant 使用默认路径（`paquant/../assets/pa_config.json`）。在 vis_config 中 Save 之后检查该文件的时间戳：

```bash
ls -l /Users/你的路径/PAQuant/assets/pa_config.json
```

### 8.4 PAQuant 包找不到

```bash
pip install -e /Users/你的路径/PAQuant

# 验证
python -c "import paquant; print(paquant.__file__)"
# 应该输出 toml 指定的 paquant 包路径
```

### 8.5 freqtrade 提示 wedge 相关列不存在

检查 `confirm_trade_entry` 是否成功写入 `open_note`。可以在该函数加打印：

```python
def confirm_trade_entry(self, pair, order, current_time, *a, **kw):
    ...
    print(f"DEBUG: open_note = {order._trade.open_note}")  # 看日志
```

---

## 9. 附录：信号列说明

`add_columns()` 在 DataFrame 中新增 6 列：

| 列名 | 类型 | 说明 | 在信号K线行的值示例 |
|------|------|------|-------------------|
| `wedge_signal` | int (0/1) | 1 = 此 K 线是信号 | `1` |
| `wedge_dir` | str | 交易方向 | `"long"` / `"short"` |
| `wedge_entry` | float | stop order 入场价 | `5768.00` |
| `wedge_stop` | float | 止损价 | `5766.75` |
| `wedge_target` | float | 止盈价（2R） | `5771.75` |
| `wedge_risk` | float | 1R 价格点数 | `1.50` |

非信号 K 线的行值为 `0` / `""` / `0.0`。

---

> ⚡ **核心原则回顾**: 你只维护 PAQuant，不维护 freqtrade 策略。
> PAQuant 更新策略逻辑 → `git pull` → 重启 freqtrade → 新策略生效。
> vis_config 更新参数 → 保存 → 下一根 K 线自动生效。
> 不重启、不写两份代码、不掉队。
