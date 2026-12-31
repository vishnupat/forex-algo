"""Backtest all 6 strategies over available history (initial screening only —
the 1-month live paper run is the real test)."""
import csv
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import fetch_15m_range, fetch_daily_all, PAIRS, IST  # noqa: E402
from sim import build_context, simulate, stats_from_rows  # noqa: E402
from strategies import STRATS  # noqa: E402

CAPITAL = 50000.0
RISK = 1.0
WARMUP = 10  # sessions of history before trading starts


def fmt_stats(st):
    if st is None:
        return "no trades"
    pf = f"{st['pf']:.2f}" if st["pf"] != float("inf") else "inf"
    return (f"{st['n']:>6}  {st['winrate']:>5.0f}%  {st['total']:>+9,.0f}  "
            f"{pf:>5}  {st['mdd']:>8,.0f}  {st['avg_win']:>+7,.0f}  {st['avg_loss']:>7,.0f}")


def main():
    pairs = ["USDINR", "EURINR"]
    rows = []
    print(f"Backtest ({CAPITAL:,.0f} paper book, {RISK:g}% risk/trade, "
          f"costs ₹{20 * 2}/round + 1p slippage/lot)\n")
    for p in pairs:
        spec = PAIRS[p]
        bars, src = fetch_15m_range(spec)
        daily, dsrc = fetch_daily_all(spec)
        if len(bars) < 500:
            print(f"{p}: insufficient history ({src}) — skipped")
            continue
        sessions = session_dates(bars)
        start, end = sessions[WARMUP], sessions[-1]
        n_days = 0
        for D in sessions[WARMUP:]:
            day_bars = [b for b in bars if b["dt"].date() == D]
            ctx = build_context(bars, daily, D, spec)
            if ctx is None:
                continue
            n_days += 1
            for S in STRATS:
                for t in simulate(S, day_bars, ctx, spec, CAPITAL, RISK):
                    rows.append({"date": str(D), "pair": p, "strategy": S.name, **t})
        print(f"## {p} — {n_days} sessions ({start} → {end}), data {src}/{dsrc}")
        print(f"{'strategy':<10}{'trades':>7}{'win%':>6}{'P&L₹':>10}{'PF':>6}{'maxDD₹':>9}{'avgW':>8}{'avgL':>8}")
        per = {}
        for S in STRATS:
            per[S.name] = stats_from_rows([r for r in rows if r["pair"] == p and r["strategy"] == S.name])
        for S in STRATS:
            print(f"{S.name:<10}{fmt_stats(per[S.name])}")
        print()
    print("## COMBINED (both pairs, daily P&L merged)")
    print(f"{'strategy':<10}{'trades':>7}{'win%':>6}{'P&L₹':>10}{'PF':>6}{'maxDD₹':>9}{'avgW':>8}{'avgL':>8}")
    for S in STRATS:
        st = stats_from_rows([r for r in rows if r["strategy"] == S.name])
        print(f"{S.name:<10}{fmt_stats(st)}")

    here = os.path.dirname(os.path.abspath(__file__))
    data_dir = os.path.join(here, "data")
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, datetime.now(IST).strftime("backtest_%Y%m%d_%H%M.csv"))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date", "pair", "strategy", "side", "entry", "exit", "reason", "lots", "pnl"])
        w.writeheader()
        w.writerows(rows)
    print(f"\n[trades saved: {path}]")


def session_dates(bars):
    from signal_engine import session_candles
    return [s["dt"].date() for s in session_candles(bars)]


if __name__ == "__main__":
    main()
