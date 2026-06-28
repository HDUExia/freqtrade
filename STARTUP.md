# Freqtrade PA_Wedge 使用说明

## 目录

- [环境准备](#环境准备)
- [目录结构](#目录结构)
- [启动 Web 服务](#启动-web-服务)
- [回测](#回测)
- [策略参数调优](#策略参数调优)
- [常见命令](#常见命令)
- [注意事项](#注意事项)

---

## 环境准备

确保已安装 **Docker** 和 **docker compose**。

```bash
docker --version
docker compose version
```

项目根目录为 `freqtrade/`，所有操作在此目录下执行。

---

## 目录结构

```
freqtrade/
├── docker-compose.yml                     # 容器编排（主服务 + 回测服务）
├── user_data/
│   ├── config.json                        # 主配置（交易所 / API / 策略等）
│   ├── config_backtest.json               # 回测专用配置（币对列表）
│   ├── strategies/
│   │   ├── PA_Wedge.py                    # 楔形形态策略
│   │   └── ...                            # 其他策略文件
│   └── logs/
│       ├── freqtrade.log                  # 主服务日志
│       └── backtest.log                   # 回测日志
```

---

## 启动 Web 服务

```bash
# 后台启动 webserver（默认加载 PA_Wedge 策略）
docker compose up -d

# 查看日志
docker compose logs -f

# 停止
docker compose down
```

启动后浏览器访问 **[http://localhost:8080](http://localhost:8080)**，用户名密码在 `config.json` 的 `api_server` 中配置。

---

## 回测

### 快速回测（推荐）

```bash
docker compose run --rm backtest
```

这等价于执行：

```bash
docker compose run --rm freqtrade backtesting \
  --config /freqtrade/user_data/config.json \
  --config /freqtrade/user_data/config_backtest.json \
  --strategy PA_Wedge \
  --timerange 20250101-20260627
```

### 自定义回测

```bash
# 指定时间范围
docker compose run --rm freqtrade backtesting \
  --config /freqtrade/user_data/config.json \
  --config /freqtrade/user_data/config_backtest.json \
  --strategy PA_Wedge \
  --timerange 20240101-20240601

# 指定参与回测的币对（覆盖 config_backtest.json 中的 whitelist）
docker compose run --rm freqtrade backtesting \
  --config /freqtrade/user_data/config.json \
  --pairs BTC/USDT:USDT ETH/USDT:USDT SOL/USDT:USDT \
  --strategy PA_Wedge \
  --timerange 20250101-20260627
```

### 修改回测参数

编辑 `docker-compose.yml` 中 `backtest` 服务的 `command:` 部分：

```yaml
command: >
  backtesting
  --logfile /freqtrade/user_data/logs/backtest.log
  --config /freqtrade/user_data/config.json
  --config /freqtrade/user_data/config_backtest.json
  --strategy PA_Wedge
  --timerange 20250101-20260627    # ← 改这里
```

---

## 策略参数调优

`PA_Wedge` 策略的参数都可以通过 Freqtrade 的 Hyperopt 功能自动优化。

### 可调参数一览

| 参数 | 默认值 | 范围 | 说明 |
|------|--------|------|------|
| `swing_window` | 5 | 3–7 | 摆动点检测窗口（越大越不敏感） |
| `wedge_lookback` | 35 | 25–60 | 回溯找摆动点的范围 |
| `min_wedge_bars` | 10 | 6–20 | 楔形最少持续 K 线数 |
| `convergence_ratio` | 1.5 | 1.1–3.0 | 收敛程度要求（越大越严） |
| `min_wedge_height` | 0.008 | 0.5%–3% | 楔形最小高度（相对价格比例） |
| `breakout_confirm` | 1 | 0–2 | 突破确认需连续 K 线数 |
| `volume_threshold` | 0.8 | 0–2 倍 | 突破时成交量需超过均值的倍数 |
| `atr_mult_stop` | 2.0 | 1.5–3.5 | 止损宽度倍数 |

### 修改参数

**方式一：直接改策略文件**

编辑 `user_data/strategies/PA_Wedge.py` 中的 `default` 值：

```python
swing_window = IntParameter(3, 7, default=5, space="buy")        # ← 改 default=5
breakout_confirm = IntParameter(0, 2, default=1, space="buy")    # ← 改 default=1
```

**方式二：Hyperopt 自动优化**

```bash
docker compose run --rm freqtrade hyperopt \
  --config /freqtrade/user_data/config.json \
  --config /freqtrade/user_data/config_backtest.json \
  --strategy PA_Wedge \
  --hyperopt-loss SharpeHyperOptLoss \
  --timerange 20250101-20260627 \
  --epochs 200
```

---

## 常见命令

### 查看交易历史

```bash
# 列出最近交易
docker compose exec freqtrade freqtrade show-trades \
  --config /freqtrade/user_data/config.json \
  --db-url sqlite:////freqtrade/user_data/tradesv3.sqlite \
  --limit 20

# 查看回测结果摘要
docker compose logs backtest
# 或执行回测时加上 --print-all 参数
```

### 多币对回测

编辑 `user_data/config_backtest.json` 的 `pair_whitelist` 增删币对：

```json
{
    "exchange": {
        "pair_whitelist": [
            "BTC/USDT:USDT",
            "ETH/USDT:USDT",
            "SOL/USDT:USDT",
            "DOGE/USDT:USDT",
            "XRP/USDT:USDT",
            "ADA/USDT:USDT",
            "AVAX/USDT:USDT",
            "BNB/USDT:USDT",
            "LINK/USDT:USDT",
            "DOT/USDT:USDT"
        ]
    }
}
```

### 下载更多数据

```bash
docker compose run --rm freqtrade download-data \
  --config /freqtrade/user_data/config.json \
  --exchange binance \
  --pairs BTC/USDT:USDT ETH/USDT:USDT SOL/USDT:USDT \
  --days 365 \
  --timerange 20250101-20260627
```

---

## 注意事项

1. **回测失败 `VolumePairList` 错误**  
   回测时 config 必须使用 `StaticPairList`（已在 `config_backtest.json` 中处理），
   通过 `--config` 叠加使用：`--config config.json --config config_backtest.json`。

2. **API 密钥安全**  
   `config.json` 中包含了交易所 API Key / Secret，建议：
   - 不要提交到 git 仓库
   - 生产环境使用环境变量替代（`BINANCE_API_KEY` / `BINANCE_SECRET`）
   - `config_backtest.json` 不包含密钥，可以安全提交

3. **策略预热要求**  
   `PA_Wedge` 需要 `startup_candle_count = 100` 根 K 线做摆动点检测。
   回测时会自动跳过预热期的信号，无需手动处理。

4. **时间周期**  
   默认使用 **15m** K 线。楔形形态在 15m–1h 周期信号质量较好。
   如需修改，改 `PA_Wedge.py` 中的 `timeframe = "15m"`。

5. **做空支持**  
   策略已开启 `can_short = True`，需在交易所合约模式下运行。
   `config.json` 中的 `trading_mode` 需为 `"futures"`、`margin_mode` 为 `"isolated"`。
