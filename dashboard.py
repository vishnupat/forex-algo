#!/usr/bin/env python3
"""Regenerate the forex dashboard (self-contained HTML, no JS).
Data: fresh plan/scoreboard from the engine + standings from results.csv +
backtest snapshot. Runs automatically after the morning card and evening
paper-desk crons."""
import csv
import glob
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from signal_engine import (PAIRS, IST, SESSION_OPEN, SESSION_CLOSE, next_session,  # noqa: E402
                           decide, fetch_15m, fetch_daily, grade_yesterday)
from algos.sim import stats_from_rows  # noqa: E402
from algos.strategies import STRATS  # noqa: E402

CAPITAL = 50000.0
RISK = 1.0
HERE = os.path.dirname(os.path.abspath(__file__))
DASH_DIR = os.path.join(HERE, "dashboard")
DATA_DIR = os.path.join(HERE, "algos", "data")
RESULTS_CSV = os.path.join(DATA_DIR, "results.csv")

CSS = """
:root{color-scheme:dark}
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0d1017;color:#e5e7eb;font:15px/1.5 'Segoe UI',system-ui,sans-serif;padding:24px;max-width:960px;margin:0 auto}
h1{font-size:20px;margin-bottom:4px}
h2{font-size:15px;margin:26px 0 10px;color:#9ca3af;text-transform:uppercase;letter-spacing:.08em}
.sub{color:#6b7280;font-size:13px;margin-bottom:8px}
.muted{color:#9ca3af;font-size:13px}
.card{background:#151a23;border:1px solid #232a37;border-radius:10px;padding:14px 16px;margin-bottom:12px}
.pairhead{display:flex;align-items:center;gap:10px;margin-bottom:8px}
.pairhead .name{font-weight:600;font-size:16px}
.pairhead .px{font-family:Consolas,monospace;color:#9ca3af}
.badge{padding:2px 9px;border-radius:20px;font-size:12px;font-weight:700}
.badge.green{background:#16a34a22;color:#4ade80;border:1px solid #16a34a55}
.badge.red{background:#dc262622;color:#f87171;border:1px solid #dc262655}
.badge.gray{background:#6b728022;color:#9ca3af;border:1px solid #6b728055}
.levels{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin:10px 0}
.lv{background:#0d1017;border:1px solid #232a37;border-radius:8px;padding:6px 8px;text-align:center}
.lv .l{font-size:11px;color:#6b7280}
.lv .v{font-family:Consolas,monospace;font-size:14px}
.plan{background:#0d1017;border-left:3px solid #6366f1;border-radius:6px;padding:8px 12px;font-size:14px;margin-top:8px}
table{width:100%;border-collapse:collapse;font-size:13.5px}
th{color:#6b7280;text-align:right;font-weight:600;padding:6px 10px;border-bottom:1px solid #232a37}
td{padding:6px 10px;text-align:right;border-bottom:1px solid #1c222d;font-family:Consolas,monospace}
td:first-child,th:first-child{text-align:left;font-family:'Segoe UI',system-ui,sans-serif}
.pos{color:#4ade80}.neg{color:#f87171}
.score{font-size:14px;margin-bottom:6px}
.foot{color:#6b7280;font-size:12px;margin-top:28px;border-top:1px solid #232a37;padding-top:12px}
svg{width:100%;height:auto;display:block}
"""


def market_status(now):
    if now.weekday() < 5 and SESSION_OPEN <= now.time() <= SESSION_CLOSE:
        return "🔴 OPEN — session ends 17:00 IST"
    ns = next_session(now)
    return f"⚪ CLOSED — next session {ns.strftime('%a %d %b')} 09:00–17:00 IST"


def load_results():
    if not os.path.exists(RESULTS_CSV):
        return []
    with open(RESULTS_CSV, newline="", encoding="utf-8") as f:
        return [{**r, "pnl": float(r["pnl"]), "lots": int(r["lots"]),
                 "entry": float(r["entry"]), "exit": float(r["exit"])}
                for r in csv.DictReader(f)]


def load_backtest():
    files = sorted(glob.glob(os.path.join(DATA_DIR, "backtest_*.csv")))
    if not files:
        return []
    with open(files[-1], newline="", encoding="utf-8") as f:
        return [{**r, "pnl": float(r["pnl"]), "lots": int(r["lots"]),
                 "entry": float(r["entry"]), "exit": float(r["exit"])}
                for r in csv.DictReader(f)]


def badge(bias):
    return {"BULLISH": ("green", "▲ BULLISH"), "BEARISH": ("red", "▼ BEARISH"),
            "NEUTRAL": ("gray", "— NEUTRAL")}[bias]


def plan_card(p, r):
    if "error" in r:
        return f'<div class="card"><div class="pairhead"><span class="name">{p}</span></div>'
        + f'<span class="muted">{r["error"]}</span></div>'
    bcls, btxt = badge(r["bias"])
    qf = PAIRS[p]["qfactor"]
    lv = lambda label, v: f'<div class="lv"><div class="l">{label}</div><div class="v">{v:.4f}</div>'  # noqa: E731
    sizing = ""
    if r["sizing"]:
        s = r["sizing"]
        sizing = (f'<div class="muted">Size @ ₹{int(CAPITAL):,} / 1% risk: {r["atr_p"]:.1f}p × '
                  f'₹{PAIRS[p]["paise_value"]:g} = ₹{s["risk_per_lot"]:g}/lot → <b>{s["lots"]} lot(s)</b> · '
                  f'notional ≈ ₹{s["notional"]:,.0f}</div>')
    rr = f' · R:R to T1 ≈ 1:{r["rr"]}' if r["rr"] else ""
    return (
        f'<div class="card">'
        f'<div class="pairhead"><span class="name">{p}</span>'
        f'<span class="px">{r["last"]:.4f}</span><span class="badge {bcls}">{btxt}</span></div>'
        f'<div class="muted">Pivot basis: session {r["prev_date"]} · 15m EMA20 {r["e20"]:.4f} vs EMA50 {r["e50"]:.4f} · '
        f'RSI {r["rsi"]:.1f} · ATR {r["atr_p"]:.1f}p · daily trend {"up" if r["up_d"] else "down"}</div>'
        f'<div class="levels">{lv("P", r["P"])}{lv("R1", r["R1"])}{lv("R2", r["R2"])}{lv("S1", r["S1"])}{lv("S2", r["S2"])}</div>'
        f'<div class="plan"><b>Plan:</b> {r["plan"]["trigger"]} · stop {r["plan"]["stop"]} · targets {r["plan"]["targets"]}{rr}</div>'
        f'{sizing}</div>'
    )


def grade_line(g):
    if g is None:
        return '<div class="score muted">No grade yet — scoreboard appears after the first graded session.</div>'
    d = g["date"].strftime("%a %d %b")
    if g["result"].startswith("NO TRADE"):
        return f'<div class="score"><b>{g["pair"]}</b> ({d}): {g["bias"]} · {g["result"]}</div>'
    cls = "pos" if g["pts"] >= 0 else "neg"
    sign = "+" if g["pts"] >= 0 else ""
    return (f'<div class="score"><b>{g["pair"]}</b> ({d}, {g["bias"]}): entry {g["entry"]:.4f} → '
            f'{g["result"]} @ {g["exit"]:.4f} · <span class="{cls}">{sign}{g["pts"]:.1f}p · '
            f'{sign}₹{g["rup"]:,.0f}</span> on {g["lots"]} lot(s)</div>')


def stats_table(rows, caption_empty):
    if not rows:
        return f'<p class="muted">{caption_empty}</p>'
    out = ["<table><tr><th>strategy</th><th>trades</th><th>win%</th><th>P&L ₹</th><th>PF</th><th>maxDD ₹</th></tr>"]
    for S in STRATS:
        st = stats_from_rows([r for r in rows if r["strategy"] == S.name])
        if st is None:
            out.append(f'<tr><td>{S.name}</td><td colspan="5">—</td></tr>')
            continue
        pf = f'{st["pf"]:.2f}' if st["pf"] != float("inf") else "inf"
        cls = "pos" if st["total"] > 0 else ("neg" if st["total"] < 0 else "")
        out.append(f'<tr><td>{S.name}</td><td>{st["n"]}</td><td>{st["winrate"]:.0f}%</td>'
                   f'<td class="{cls}">{st["total"]:+,.0f}</td><td>{pf}</td><td>{st["mdd"]:,.0f}</td></tr>')
    out.append("</table>")
    return "".join(out)


def bars_chart(rows):
    """Horizontal P&L bar chart per strategy."""
    if not rows:
        return ""
    totals = {}
    for S in STRATS:
        st = stats_from_rows([r for r in rows if r["strategy"] == S.name])
        totals[S.name] = st["total"] if st else 0.0
    mx = max([abs(v) for v in totals.values()] + [1.0])
    w, h, row_h, mid = 860, 24 + 30 * len(STRATS), 30, 430
    parts = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="P&L per strategy">',
             f'<line x1="{mid}" y1="4" x2="{mid}" y2="{h-20}" stroke="#3a4252" stroke-width="1"/>']
    y = 8
    for S in STRATS:
        v = totals[S.name]
        bw = abs(v) / mx * 390
        x = mid if v >= 0 else mid - bw
        col = "#4ade80" if v > 0 else "#f87171"
        parts.append(f'<text x="0" y="{y+9}" fill="#9ca3af" font-size="12">{S.name}</text>')
        parts.append(f'<rect x="{x:.0f}" y="{y}" width="{bw:.0f}" height="12" rx="3" fill="{col}" opacity="0.9"/>')
        parts.append(f'<text x="{mid+8 if v>=0 else mid-8}" y="{y+10}" fill="#e5e7eb" font-size="11" '
                     f'text-anchor="{"start" if v>=0 else "end"}">{v:+,.0f}</text>')
        y += row_h
    parts.append("</svg>")
    return "".join(parts)


def main():
    now = datetime.now(IST)
    plans, grades = {}, {}
    for p in ["USDINR", "EURINR"]:
        spec = PAIRS[p]
        try:
            bars15, _ = fetch_15m(spec)
            daily, _ = fetch_daily(spec)
            plans[p] = decide(p, bars15, daily, CAPITAL, RISK)
            g = grade_yesterday(bars15, spec, CAPITAL, RISK)
            if g is not None:
                g["pair"] = p
            grades[p] = g
        except Exception as e:
            plans[p] = {"pair": p, "error": f"data fetch failed ({e})"}
            grades[p] = None

    res_rows = load_results()
    bt_rows = load_backtest()

    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Forex Trading Dashboard</title>
<style>{CSS}</style></head><body>
<h1>📈 Forex Trading Dashboard</h1>
<div class="sub">Updated {now.strftime('%a %d %b %Y, %H:%M IST')} · NSE currency derivatives · paper only, not financial advice</div>
<div class="sub">{market_status(now)}</div>
<div class="sub">🌐 Live: <a href="https://vishnupat.github.io/forex-algo/" style="color:#818cf8">vishnupat.github.io/forex-algo</a></div>

<h2>Next Session — Plan</h2>
{plan_card("USDINR", plans["USDINR"])}
{plan_card("EURINR", plans["EURINR"])}

<h2>Scoreboard — yesterday's plan, graded</h2>
<div class="card">
{grade_line(grades["USDINR"])}
{grade_line(grades["EURINR"])}
<div class="muted">Grading is conservative: within a bar, stop-out counts before target hits.</div>
</div>

<h2>Algo Lab — 6 strategies, ₹{int(CAPITAL):,} paper book each</h2>
<div class="card">
{stats_table(res_rows, "Observation standings appear after the first paper session (starts 01 Jan).")}
</div>
<div class="card">
<div class="muted" style="margin-bottom:8px">Paper P&amp;L per strategy (observation window, ₹)</div>
{bars_chart(res_rows)}
</div>

<h2>Backtest snapshot — last 50 sessions (screening only)</h2>
<div class="card">
{stats_table(bt_rows, "No backtest yet — run backtest.py once.")}
</div>
<div class="card">
<div class="muted" style="margin-bottom:8px">Backtest P&amp;L per strategy (₹)</div>
{bars_chart(bt_rows)}
</div>

<div class="foot">Data: FX spot via Yahoo/Stooq · NSE futures quote a few paise away · Costs modeled: ₹20/order + 0.5p slippage/lot ·
Selection bar at month-end: ≥15 trades, win% ≥45, PF ≥1.2 · Live: https://vishnupat.github.io/forex-algo/ · auto-updates twice per trading day (08:45 & 17:30 IST) via GitHub Actions —
this file is the local copy; say "run my application" to refresh it.</div>
</body></html>"""
    os.makedirs(DASH_DIR, exist_ok=True)
    path = os.path.join(DASH_DIR, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"dashboard written: {path}")


if __name__ == "__main__":
    main()
