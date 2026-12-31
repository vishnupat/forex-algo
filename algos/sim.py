"""Day simulator + context builder + stats. No lookahead anywhere."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from signal_engine import ema, ema_series, rsi_series, atr, session_candles, compute_size  # noqa: F401

COST_ORDER = 20.0    # rupees per executed order (discount broker futures)
SLIP_PAISE = 0.5     # assumed slippage per side per lot


def build_context(bars_all, daily_all, D, spec):
    """Everything knowable before session date D opens."""
    prev_bars = [b for b in bars_all if b["dt"].date() < D]
    prev_sessions = session_candles(prev_bars)
    if not prev_sessions or len(prev_bars) < 60:
        return None
    ps = prev_sessions[-1]
    P = (ps["h"] + ps["l"] + ps["c"]) / 3
    R1 = 2 * P - ps["l"]
    S1 = 2 * P - ps["h"]
    R2 = P + (ps["h"] - ps["l"])
    S2 = P - (ps["h"] - ps["l"])
    closes = [b["c"] for b in prev_bars]
    e20s = ema_series(closes, 20)
    e50s = ema_series(closes, 50)
    rsis = rsi_series(closes, 14)
    rsi = (rsis[-1] if rsis and rsis[-1] is not None else 50.0)
    a = atr(prev_bars, 14) or max(ps["h"] - ps["l"], 0.002)
    dcloses = [b["c"] for b in daily_all if b["dt"].date() < D]
    d10 = ema(dcloses, 10)
    d30 = ema(dcloses, 30)
    up15 = e20s[-1] > e50s[-1]
    daily_up = (d10 > d30) if (d10 is not None and d30 is not None) else up15
    bias = 1 if (up15 and daily_up and rsi >= 45) else (-1 if ((not up15) and (not daily_up) and rsi <= 55) else 0)
    tail = 300
    return {"P": P, "R1": R1, "S1": S1, "R2": R2, "S2": S2, "atr": a, "bias": bias,
            "daily_up": daily_up, "daily_down": not daily_up,
            "e20_prev": e20s[-1], "e50_prev": e50s[-1], "rsi_prev": rsi,
            "closes_hist": closes[-tail:],
            "highs_hist": [b["h"] for b in prev_bars[-60:]],
            "lows_hist": [b["l"] for b in prev_bars[-60:]],
            "qf": spec["qfactor"]}


def close_trade(trades, pos, exit_px, reason, qf, pv):
    side, lots = pos["side"], pos["lots"]
    diff = (exit_px - pos["entry"]) * side * qf
    gross = diff * 100.0 * pv * lots
    costs = 2 * COST_ORDER + 2 * SLIP_PAISE * pv * lots
    trades.append({"side": side, "entry": pos["entry"], "exit": exit_px,
                   "reason": reason, "lots": lots, "pnl": gross - costs})


def simulate(strat_cls, day_bars, ctx, spec, capital, risk_pct):
    """Paper-trade one strategy for one session. Conservative: stop checked
    before targets within the same bar; fills at bar close for close-triggers."""
    qf, pv = spec["qfactor"], spec["paise_value"]
    s = strat_cls()
    s.reset(ctx)
    pos, fired, trades = None, False, []
    for i, b in enumerate(day_bars):
        if pos:
            side = pos["side"]
            exited = None
            if side == 1:
                if b["l"] <= pos["stop"]:
                    exited = (pos["stop"], "STOP")
                elif b["h"] >= pos["t2"]:
                    exited = (pos["t2"], "T2")
                elif b["h"] >= pos["t1"]:
                    exited = (pos["t1"], "T1")
            else:
                if b["h"] >= pos["stop"]:
                    exited = (pos["stop"], "STOP")
                elif b["l"] <= pos["t2"]:
                    exited = (pos["t2"], "T2")
                elif b["l"] <= pos["t1"]:
                    exited = (pos["t1"], "T1")
            if exited:
                close_trade(trades, pos, exited[0], exited[1], qf, pv)
                pos = None
        if pos is None and not fired:
            act = s.on_bar(i, day_bars[:i + 1], ctx)
            if act and act.get("enter"):
                side = act["enter"]
                entry = b["c"]
                stop, t1, t2 = act["stop"], act["t1"], act["t2"]
                if side == 1 and not (stop < entry < t1 <= t2):
                    continue
                if side == -1 and not (t2 <= t1 < entry < stop):
                    continue
                lots = compute_size(capital, risk_pct,
                                    abs(entry - stop) * 100 * qf, pv, entry * qf)["lots"]
                pos = {"side": side, "entry": entry, "stop": stop,
                       "t1": t1, "t2": t2, "lots": lots}
                fired = True
    if pos:
        close_trade(trades, pos, day_bars[-1]["c"], "EOD", qf, pv)
    return trades


def stats_from_rows(rows):
    if not rows:
        return None
    n = len(rows)
    wins = [r for r in rows if r["pnl"] > 0]
    losses = [r for r in rows if r["pnl"] <= 0]
    total = sum(r["pnl"] for r in rows)
    gw = sum(r["pnl"] for r in wins)
    gl = abs(sum(r["pnl"] for r in losses))
    pf = gw / gl if gl > 0 else float("inf")
    byday = {}
    for r in rows:
        byday[r["date"]] = byday.get(r["date"], 0.0) + r["pnl"]
    eq, peak, mdd = 0.0, 0.0, 0.0
    for d in sorted(byday):
        eq += byday[d]
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
    return {"n": n, "winrate": 100.0 * len(wins) / n, "total": total, "pf": pf,
            "mdd": mdd, "avg_win": gw / len(wins) if wins else 0.0,
            "avg_loss": gl / len(losses) if losses else 0.0}
