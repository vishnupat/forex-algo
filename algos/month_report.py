"""Month-end selection report: rank the 6 strategies from results.csv and
recommend which one to set up for live trading."""
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sim import stats_from_rows  # noqa: E402
from strategies import STRATS  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
RESULTS_CSV = os.path.join(DATA_DIR, "results.csv")

MIN_TRADES = 15
MIN_WINRATE = 45.0
MIN_PF = 1.2


def main():
    if not os.path.exists(RESULTS_CSV):
        print("No paper-trading results yet.")
        sys.exit(1)
    with open(RESULTS_CSV, newline="", encoding="utf-8") as f:
        rows = [{**r, "pnl": float(r["pnl"]), "lots": int(r["lots"]),
                 "entry": float(r["entry"]), "exit": float(r["exit"])}
                for r in csv.DictReader(f)]
    print("# 📋 One-Month Algo Selection Report\n")
    print(f"{'strategy':<10}{'trades':>7}{'win%':>6}{'P&L₹':>10}{'PF':>6}{'maxDD₹':>9}{'P&L/DD':>8}  verdict")
    ranked = []
    for S in STRATS:
        st = stats_from_rows([r for r in rows if r["strategy"] == S.name])
        if st is None:
            print(f"{S.name:<10}{'no trades':>33}")
            continue
        pf = st["pf"] if st["pf"] != float("inf") else 99.0
        pldd = st["total"] / st["mdd"] if st["mdd"] > 0 else (st["total"] if st["total"] > 0 else 0.0)
        ok = st["n"] >= MIN_TRADES and st["winrate"] >= MIN_WINRATE and pf >= MIN_PF
        verdict = "SELECT ✓" if ok else "discard"
        ranked.append((pldd, S.name, st, ok))
        pf_s = f"{st['pf']:.2f}" if st["pf"] != float("inf") else "inf"
        print(f"{S.name:<10}{st['n']:>7}{st['winrate']:>5.0f}%{st['total']:>+10,.0f}{pf_s:>6}{st['mdd']:>9,.0f}{pldd:>8.2f}  {verdict}")
    ranked.sort(reverse=True, key=lambda x: x[0])
    print("\n---")
    sel = [r for r in ranked if r[3]]
    if not sel:
        print("No strategy passed the bar (≥15 trades, ≥45% win, PF ≥1.2).")
        if ranked:
            name, st = ranked[0][1], ranked[0][2]
            print(f"Closest: {name} — {st['n']} trades, {st['winrate']:.0f}% win, P&L {st['total']:+,.0f} ₹")
        print("Recommendation: keep observing another 2-4 weeks before going live.")
        sys.exit(0)
    name = sel[0][1]
    st = sel[0][2]
    print(f"SELECTED: **{name}** — {st['n']} trades, {st['winrate']:.0f}% win, "
          f"PF {st['pf']:.2f}, P&L {st['total']:+,.0f} ₹, maxDD {st['mdd']:,.0f} ₹")
    print("\nNext steps to set it up live:")
    print("1. Morning card auto-includes this strategy's plan (I wire it into the 08:45 cron).")
    print("2. Start manual/semi-auto: execute the plan on your broker app with 1% risk.")
    print("3. Full auto later: broker API (Kite Connect on Zerodha) or alert-based execution.")


if __name__ == "__main__":
    main()
