"""Evening paper-desk runner: trade today's session with all 6 strategies,
append to results.csv, print a compact digest. Empty stdout = nothing delivered.
Run: python paper_daily.py [capital] [risk_pct]"""
import csv
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import fetch_15m_range, fetch_daily_all, PAIRS, IST  # noqa: E402
from sim import build_context, simulate, stats_from_rows  # noqa: E402
from strategies import STRATS  # noqa: E402

CAPITAL = float(sys.argv[1]) if len(sys.argv) > 1 else 50000.0
RISK = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
RESULTS_CSV = os.path.join(DATA_DIR, "results.csv")
FIELDS = ["date", "pair", "strategy", "side", "entry", "exit", "reason", "lots", "pnl"]


def load_rows():
    if not os.path.exists(RESULTS_CSV):
        return []
    with open(RESULTS_CSV, newline="", encoding="utf-8") as f:
        return [{**r, "pnl": float(r["pnl"]), "lots": int(r["lots"]),
                 "entry": float(r["entry"]), "exit": float(r["exit"])}
                for r in csv.DictReader(f)]


def main():
    today = datetime.now(IST).date()
    any_bars = False
    new_rows = []
    for p in ["USDINR", "EURINR"]:
        spec = PAIRS[p]
        bars, _ = fetch_15m_range(spec, ranges=("10d", "5d", "2d"))
        daily, _ = fetch_daily_all(spec)
        day_bars = [b for b in bars if b["dt"].date() == today]
        if not day_bars:
            continue
        any_bars = True
        ctx = build_context(bars, daily, today, spec)
        if ctx is None:
            continue
        for S in STRATS:
            for t in simulate(S, day_bars, ctx, spec, CAPITAL, RISK):
                new_rows.append({"date": str(today), "pair": p, "strategy": S.name, **t})

    if not any_bars:
        # holiday or no data yet — deliver nothing
        sys.exit(0)

    all_rows = load_rows() + new_rows
    if new_rows:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(RESULTS_CSV, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if os.path.getsize(RESULTS_CSV) == 0:
                w.writeheader()
            w.writerows(new_rows)

    L = [f"🤖 Algo Paper Desk — {today.strftime('%a %d %b')} "
         f"(₹{int(CAPITAL):,} paper book per strategy, {RISK:g}% risk/trade)"]
    if new_rows:
        L.append("\nTrades today:")
        for r in new_rows:
            side = "LONG " if r["side"] == 1 else "SHORT"
            L.append(f"• {r['pair']:<7} {r['strategy']:<9} {side} {r['entry']:.4f} → "
                     f"{r['exit']:.4f} ({r['reason']}) {r['pnl']:+,.0f} ₹ [{r['lots']} lots]")
    else:
        L.append("\nNo entries today (all strategies stayed flat).")

    L.append(f"\nObservation standings (paper-forward, since first run):")
    L.append(f"{'strategy':<10}{'trades':>7}{'win%':>6}{'P&L₹':>10}{'PF':>6}{'maxDD₹':>9}")
    for S in STRATS:
        st = stats_from_rows([r for r in all_rows if r["strategy"] == S.name])
        if st is None:
            L.append(f"{S.name:<10}{'—':>7}")
            continue
        pf = f"{st['pf']:.2f}" if st["pf"] != float("inf") else "inf"
        L.append(f"{S.name:<10}{st['n']:>7}{st['winrate']:>5.0f}%{st['total']:>+10,.0f}{pf:>6}{st['mdd']:>9,.0f}")
    L.append("\n_Selection at month-end: ≥15 trades, win% ≥45, PF ≥1.2, ranked by P&L/maxDD._")
    print("\n".join(L))


if __name__ == "__main__":
    main()
