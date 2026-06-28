"""
PAQuant Wedge Reversal Strategy for Freqtrade
=============================================
ALL trading logic lives in ``paquant.strategies.wedge_reversal``.
This file is just a ~30-line bridge — you don't have to write/maintain
the strategy itself.

Setup
-----
  1. pip install -e /path/to/PAQuant

  2. Copy this file to ``user_data/strategies/``

  3. (Share config with vis_config)
     export PAQUANT_CONFIG_PATH=/path/to/PAQuant/assets/pa_config.json

  4. freqtrade trade --strategy PaquantWedge

Config hot-reload
-----------------
  Run ``streamlit run vis_config.py``, change wedge parameters and save.
  The new config is picked up on the next candle — **no restart needed**.

Entry (matches vis_backtest)
----------------------------
  • Wedge detected → signal bar = l3's end bar
  • Next bar → stop-order entry:
      - Bullish wedge (3 rising pushes, momentum fading) → **SHORT**
        Entry: below signal bar low | Stop: above signal bar high
      - Bearish wedge (3 falling pushes, momentum fading) → **LONG**
        Entry: above signal bar high | Stop: below signal bar low

Exit
----
  • Take-profit at **2 R** (1 R = entry - stop for longs, stop - entry for shorts)
"""

from paquant.strategies.wedge_reversal import WedgeSignalDetector

from freqtrade.strategy import IStrategy


class PaquantWedge(IStrategy):
    """
    Al Brooks 3-push wedge reversal — fade the 3rd push.
    All detection and risk logic is delegated to PAQuant.
    """

    # ── Freqtrade metadata ──────────────────────────────────────────
    timeframe = "5m"
    can_short = True
    process_only_new_candles = True
    startup_candle_count = 200  # enough for leg/wedge detection

    # Fallback stop (wedge-specific stop overrides this)
    stoploss = -0.10
    trailing_stop = False
    use_exit_signal = True

    # ── populate_indicators ─────────────────────────────────────────
    # Delegates EVERYTHING to the PAQuant WedgeSignalDetector.
    # Config is hot-reloaded from pa_config.json on every call.
    # ─────────────────────────────────────────────────────────────────

    def populate_indicators(self, dataframe, metadata):
        detector = WedgeSignalDetector(tick=0.25, rr_target=2.0)
        return detector.add_columns(dataframe)
        # After this call, the dataframe has columns:
        #   wedge_signal, wedge_dir, wedge_entry,
        #   wedge_stop, wedge_target, wedge_risk

    # ── populate_entry_trend ────────────────────────────────────────

    def populate_entry_trend(self, dataframe, metadata):
        # Long: bearish wedge → reversal up
        long_mask = (dataframe["wedge_signal"] == 1) & (dataframe["wedge_dir"] == "long")
        dataframe.loc[long_mask, "enter_long"] = 1
        dataframe.loc[long_mask, "enter_tag"] = "wedge_bearish_long"

        # Short: bullish wedge → reversal down
        short_mask = (dataframe["wedge_signal"] == 1) & (dataframe["wedge_dir"] == "short")
        dataframe.loc[short_mask, "enter_short"] = 1
        dataframe.loc[short_mask, "enter_tag"] = "wedge_bullish_short"

        return dataframe

    # ── Dynamic stop-loss ───────────────────────────────────────────

    def custom_stoploss(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        try:
            stop_price = float(trade.open_note)
        except (ValueError, TypeError):
            return self.stoploss  # fallback

        if trade.is_short:
            return (stop_price / current_rate) - 1  # positive
        else:
            return (stop_price / current_rate) - 1  # negative

    # ── Dynamic take-profit (2 R) ─────────────────────────────────────

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if not trade.open_note:
            return None

        # We stored "stop|target" in confirm_trade_entry
        parts = trade.open_note.split("|")
        if len(parts) < 2:
            return None
        try:
            stop_price = float(parts[0])
        except ValueError:
            return None

        if trade.is_short:
            r_multiple = (trade.open_rate - current_rate) / (stop_price - trade.open_rate)
            if r_multiple >= 2.0:
                return "target_2r"
        else:
            r_multiple = (current_rate - trade.open_rate) / (trade.open_rate - stop_price)
            if r_multiple >= 2.0:
                return "target_2r"

        return None

    # ── Store stop/target from the signal bar ───────────────────────

    def confirm_trade_entry(self, pair, order, current_time, *a, **kw):
        dataframe, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if dataframe is not None and not dataframe.empty:
            last = dataframe.iloc[-1]
            if last["wedge_target"] > 0:
                order._trade.open_note = f"{last['wedge_stop']:.2f}|{last['wedge_target']:.2f}"

        # If the wedge entry didn't fire yet, the stop/target are 0.
        # Try previous wedge signals within the last 5 bars.
        if not getattr(order._trade, "open_note", None):
            recent = dataframe[dataframe["wedge_signal"] == 1].tail(5)
            if not recent.empty:
                row = recent.iloc[-1]
                if row["wedge_target"] > 0:
                    order._trade.open_note = f"{row['wedge_stop']:.2f}|{row['wedge_target']:.2f}"

        return True
