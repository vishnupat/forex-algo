"""Six mechanical intraday strategies, one entry per day, all session-closed EOD.

Each strategy is a class: reset(ctx) prepares per-day state, on_bar(i, bars, ctx)
sees ONLY bars up to the current index (no lookahead) and returns an action:
{"enter": +1/-1, "stop": px, "t1": px, "t2": px} or None.
"""
from signal_engine import ema_series, rsi_series


class PivotBreak:
    """S1: trend-filtered pivot breakout (the morning-card strategy)."""
    name = "pivot"

    def reset(self, ctx):
        self.fired = False

    def on_bar(self, i, bars, ctx):
        if self.fired:
            return None
        c = bars[-1]["c"]
        if ctx["bias"] == 1 and c > ctx["P"]:
            self.fired = True
            return {"enter": 1, "stop": ctx["P"] - ctx["atr"],
                    "t1": ctx["R1"], "t2": ctx["R2"]}
        if ctx["bias"] == -1 and c < ctx["P"]:
            self.fired = True
            return {"enter": -1, "stop": ctx["P"] + ctx["atr"],
                    "t1": ctx["S1"], "t2": ctx["S2"]}
        return None


class EmaCross:
    """S2: 15m EMA20/50 cross, RSI band filter, ATR stops/targets."""
    name = "ema_cross"

    def reset(self, ctx):
        self.fired = False
        self.e20 = ctx["e20_prev"]
        self.e50 = ctx["e50_prev"]
        self.prev_rel = self.e20 > self.e50

    def on_bar(self, i, bars, ctx):
        if self.fired:
            return None
        c = bars[-1]["c"]
        e20 = c * (2 / 21) + self.e20 * (19 / 21)
        e50 = c * (2 / 51) + self.e50 * (49 / 51)
        rel = e20 > e50
        up = (not self.prev_rel) and rel
        dn = self.prev_rel and (not rel)
        self.prev_rel = rel
        self.e20, self.e50 = e20, e50
        if up or dn:
            closes = ctx["closes_hist"] + [b["c"] for b in bars]
            rsis = rsi_series(closes, 14)
            rsi = (rsis[-1] if rsis and rsis[-1] is not None else 50.0)
            a = ctx["atr"]
            if up and rsi < 75:
                self.fired = True
                return {"enter": 1, "stop": c - 1.5 * a, "t1": c + 1.5 * a, "t2": c + 3 * a}
            if dn and rsi > 25:
                self.fired = True
                return {"enter": -1, "stop": c + 1.5 * a, "t1": c - 1.5 * a, "t2": c - 3 * a}
        return None


class Orb:
    """S3: opening-range breakout (first 4 x 15m bars = 09:00-10:00)."""
    name = "orb"

    def reset(self, ctx):
        self.fired = False
        self.oh = self.ol = None
        self.ready = False
        self.width = 0.0

    def on_bar(self, i, bars, ctx):
        if self.fired:
            return None
        b = bars[-1]
        if i < 4:
            self.oh = b["h"] if self.oh is None else max(self.oh, b["h"])
            self.ol = b["l"] if self.ol is None else min(self.ol, b["l"])
            if i == 3:
                self.width = self.oh - self.ol
                self.ready = self.width * 100 * ctx["qf"] >= 3  # >= 3 paise range
            return None
        if not self.ready:
            return None
        c = b["c"]
        if c > self.oh:
            self.fired = True
            return {"enter": 1, "stop": self.ol, "t1": c + self.width, "t2": c + 2 * self.width}
        if c < self.ol:
            self.fired = True
            return {"enter": -1, "stop": self.oh, "t1": c - self.width, "t2": c - 2 * self.width}
        return None


class RsiRev:
    """S4: RSI(14) mean reversion at 30/70, with daily-trend + pivot filter."""
    name = "rsi_rev"

    def reset(self, ctx):
        self.fired = False

    def on_bar(self, i, bars, ctx):
        if self.fired:
            return None
        closes = ctx["closes_hist"] + [b["c"] for b in bars]
        rsis = rsi_series(closes, 14)
        if not rsis or rsis[-1] is None:
            return None
        rsi = rsis[-1]
        prev = rsi_series(closes[:-1], 14)
        p = (prev[-1] if prev and prev[-1] is not None else 50.0)
        c = bars[-1]["c"]
        a = ctx["atr"]
        if p < 30 and rsi >= 30 and ctx["daily_up"] and c > ctx["S1"]:
            self.fired = True
            return {"enter": 1, "stop": c - 1.5 * a, "t1": c + a, "t2": c + 2 * a}
        if p > 70 and rsi <= 70 and ctx["daily_down"] and c < ctx["R1"]:
            self.fired = True
            return {"enter": -1, "stop": c + 1.5 * a, "t1": c - a, "t2": c - 2 * a}
        return None


class Donchian:
    """S5: 20-bar (15m) Donchian channel breakout, 2x/3x ATR exits."""
    name = "donchian"

    def reset(self, ctx):
        self.fired = False

    def on_bar(self, i, bars, ctx):
        if self.fired:
            return None
        highs = ctx["highs_hist"] + [b["h"] for b in bars[:-1]]
        lows = ctx["lows_hist"] + [b["l"] for b in bars[:-1]]
        if len(highs) < 20:
            return None
        hh = max(highs[-20:])
        ll = min(lows[-20:])
        c = bars[-1]["c"]
        a = ctx["atr"]
        if c > hh:
            self.fired = True
            return {"enter": 1, "stop": c - 2 * a, "t1": c + 2 * a, "t2": c + 3 * a}
        if c < ll:
            self.fired = True
            return {"enter": -1, "stop": c + 2 * a, "t1": c - 2 * a, "t2": c - 3 * a}
        return None


class Pullback:
    """S6: pullback to 15m EMA20 in the daily-trend direction."""
    name = "pullback"

    def reset(self, ctx):
        self.fired = False
        self.pb = False
        self.e20 = ctx["e20_prev"]

    def on_bar(self, i, bars, ctx):
        if self.fired:
            return None
        c = bars[-1]["c"]
        e20 = c * (2 / 21) + self.e20 * (19 / 21)
        a = ctx["atr"]
        act = None
        if ctx["daily_up"]:
            if not self.pb and c < e20:
                self.pb = True
            elif self.pb and c > e20:
                self.fired = True
                act = {"enter": 1, "stop": c - 1.2 * a, "t1": c + 2 * a, "t2": c + 3 * a}
        else:
            if not self.pb and c > e20:
                self.pb = True
            elif self.pb and c < e20:
                self.fired = True
                act = {"enter": -1, "stop": c + 1.2 * a, "t1": c - 2 * a, "t2": c - 3 * a}
        self.e20 = e20
        return act


STRATS = [PivotBreak, EmaCross, Orb, RsiRev, Donchian, Pullback]
