#!/usr/bin/env python3
"""
NSE forex (INR pairs) pre-market signal engine.
Mechanical technical analysis on spot data (Yahoo Finance; Stooq fallback).
Not financial advice. Trade only through SEBI-registered brokers.

Usage:
  python signal_engine.py [capital_rupees] [risk_pct] [--all]
Defaults: capital=50000, risk=1.0, pairs=USDINR, EURINR
"""
import math
import os
import sys
from datetime import datetime, timezone, timedelta

IST = timezone(timedelta(hours=5, minutes=30))
SESSION_OPEN = datetime.strptime("09:00", "%H:%M").time()
SESSION_CLOSE = datetime.strptime("17:00", "%H:%M").time()
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"}

try:
    import requests
except ImportError:
    requests = None

PAIRS = {
    "USDINR": {"yahoo": "USDINR=X", "stooq": "usdinr", "paise_value": 10.0, "qfactor": 1},
    "EURINR": {"yahoo": "EURINR=X", "stooq": "eurinr", "paise_value": 10.0, "qfactor": 1},
    "GBPINR": {"yahoo": "GBPINR=X", "stooq": "gbpinr", "paise_value": 10.0, "qfactor": 1},
    "JPYINR": {"yahoo": "JPYINR=X", "stooq": "jpyinr", "paise_value": 1000.0, "qfactor": 100},
}


def http_get(url, params=None):
    if requests is None:
        raise RuntimeError("requests not installed")
    r = requests.get(url, params=params, headers=UA, timeout=20)
    r.raise_for_status()
    return r


def fetch_yahoo(symbol, interval, rng):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    r = http_get(url, {"interval": interval, "range": rng})
    res = r.json()["chart"]["result"]
    if not res:
        raise RuntimeError(f"Yahoo returned no data for {symbol}")
    res = res[0]
    ts = res.get("timestamp") or []
    q = res["indicators"]["quote"][0]
    bars = []
    for i, t in enumerate(ts):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        dt = datetime.fromtimestamp(t, tz=IST)
        bars.append({"dt": dt, "o": float(o), "h": float(h), "l": float(l), "c": float(c)})
    return bars


def fetch_stooq_daily(symbol):
    r = http_get("https://stooq.com/q/d/l/", {"s": symbol, "i": "d"})
    bars = []
    for ln in r.text.strip().splitlines()[1:]:
        p = ln.split(",")
        if len(p) < 5:
            continue
        try:
            dt = datetime.strptime(p[0], "%Y-%m-%d").replace(tzinfo=IST)
            bars.append({"dt": dt, "o": float(p[1]), "h": float(p[2]), "l": float(p[3]), "c": float(p[4])})
        except Exception:
            continue
    return bars


def fetch_stooq_5m(symbol):
    r = http_get("https://stooq.com/q/l/", {"s": symbol, "f": "sd2t2ohlcv", "h": "", "e": "csv"})
    raw = []
    for ln in r.text.strip().splitlines()[1:]:
        p = ln.split(",")
        if len(p) < 6:
            continue
        try:
            dt = datetime.strptime(p[0] + " " + p[1], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(IST)
            raw.append({"dt": dt, "o": float(p[2]), "h": float(p[3]), "l": float(p[4]), "c": float(p[5])})
        except Exception:
            continue
    # resample 5m -> 15m
    bars = []
    bucket = None
    for b in raw:
        key = b["dt"].replace(minute=(b["dt"].minute // 15) * 15, second=0, microsecond=0)
        if bucket is None:
            bucket = {"dt": key, "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]}
        elif key == bucket["dt"]:
            bucket["h"] = max(bucket["h"], b["h"])
            bucket["l"] = min(bucket["l"], b["l"])
            bucket["c"] = b["c"]
        else:
            bars.append(bucket)
            bucket = {"dt": key, "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]}
    if bucket:
        bars.append(bucket)
    return bars


def fetch_15m(spec):
    try:
        return fetch_yahoo(spec["yahoo"], "15m", "10d"), "yahoo"
    except Exception:
        try:
            return fetch_stooq_5m(spec["stooq"]), "stooq"
        except Exception:
            return [], "none"


def fetch_daily(spec):
    try:
        return fetch_yahoo(spec["yahoo"], "1d", "6mo"), "yahoo"
    except Exception:
        try:
            return fetch_stooq_daily(spec["stooq"]), "stooq"
        except Exception:
            return [], "none"


# ---------------- indicators ----------------
def ema(vals, n):
    if not vals:
        return None
    k = 2 / (n + 1)
    e = vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def ema_series(vals, n):
    k = 2 / (n + 1)
    out = []
    e = None
    for v in vals:
        e = v if e is None else v * k + e * (1 - k)
        out.append(e)
    return out


def rsi_series(closes, n=14):
    if len(closes) < n + 1:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[:n]) / n
    al = sum(losses[:n]) / n
    out = [None] * n
    for i in range(n, len(gains)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
        rs = ag / al if al > 0 else 100.0
        out.append(100 - 100 / (1 + rs))
    return out


def atr(bars, n=14):
    if len(bars) < n + 1:
        return None
    trs = []
    for i in range(1, len(bars)):
        tr = max(bars[i]["h"] - bars[i]["l"],
                 abs(bars[i]["h"] - bars[i - 1]["c"]),
                 abs(bars[i]["l"] - bars[i - 1]["c"]))
        trs.append(tr)
    a = sum(trs[:n]) / n
    for t in trs[n:]:
        a = (a * (n - 1) + t) / n
    return a


def session_candles(bars):
    """Group 15m bars into 09:00-17:00 IST session candles."""
    s = {}
    for b in bars:
        t = b["dt"].time()
        if t < SESSION_OPEN or t > SESSION_CLOSE:
            continue
        d = b["dt"].date()
        if d not in s:
            s[d] = {"dt": b["dt"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]}
        else:
            s[d]["h"] = max(s[d]["h"], b["h"])
            s[d]["l"] = min(s[d]["l"], b["l"])
            s[d]["c"] = b["c"]
    return [s[d] for d in sorted(s)]


def compute_size(capital, risk_pct, stop_paise, paise_value, price_nse):
    risk_budget = capital * risk_pct / 100.0
    if stop_paise <= 0:
        return None
    risk_per_lot = stop_paise * paise_value
    lots = int(risk_budget // risk_per_lot)
    lots = min(max(lots, 1), 20)
    notional = lots * 1000.0 * price_nse
    return {"lots": lots, "risk_per_lot": round(risk_per_lot, 1),
            "notional": round(notional, 0), "risk_budget": round(risk_budget, 0)}


def grade_yesterday(bars15, spec, capital, risk_pct):
    """Regrade the plan that would have been issued for the previous session,
    using only data available before that session. Conservative: stop checked
    before targets within the same bar."""
    qf = spec["qfactor"]
    sessions = session_candles(bars15)
    if len(sessions) < 2:
        return None
    base = sessions[-2]
    trade_s = sessions[-1]
    base_date = base["dt"].date()
    trade_date = trade_s["dt"].date()
    idx = [i for i, b in enumerate(bars15) if b["dt"].date() == base_date]
    if not idx:
        return None
    cut = idx[-1] + 1
    closes = [b["c"] for b in bars15[:cut]]
    e20s = ema_series(closes, 20)
    e50s = ema_series(closes, 50)
    rsis = rsi_series(closes, 14)
    rsi = (rsis[-1] if rsis and rsis[-1] is not None else 50.0)
    a = atr(bars15[:cut], 14) or 0.0
    P = (base["h"] + base["l"] + base["c"]) / 3
    R1 = 2 * P - base["l"]
    S1 = 2 * P - base["h"]
    R2 = P + (base["h"] - base["l"])
    S2 = P - (base["h"] - base["l"])
    sess_closes = [s["c"] for s in sessions[:-1]]
    d10 = ema(sess_closes, 10)
    d30 = ema(sess_closes, 30)
    up15 = e20s[-1] > e50s[-1]
    up_d = (d10 > d30) if (d10 is not None and d30 is not None) else up15
    if up15 and up_d and rsi >= 45:
        side, trig, stop, t1, t2 = 1, P, P - 1.0 * a, R1, R2
        bias = "BULLISH"
    elif (not up15) and (not up_d) and rsi <= 55:
        side, trig, stop, t1, t2 = -1, P, P + 1.0 * a, S1, S2
        bias = "BEARISH"
    else:
        return {"date": trade_date, "bias": "NEUTRAL", "result": "NO TRADE (neutral)"}
    tbars = [b for b in bars15 if b["dt"].date() == trade_date]
    entry, result, epx = None, None, None
    for b in tbars:
        if entry is None:
            if (b["c"] > trig) if side > 0 else (b["c"] < trig):
                entry = b["c"]
                continue
        else:
            if side > 0:
                if b["l"] <= stop:
                    result, epx = "STOP OUT", stop
                elif b["h"] >= t2:
                    result, epx = "T2 hit", t2
                elif b["h"] >= t1:
                    result, epx = "T1 hit", t1
            else:
                if b["h"] >= stop:
                    result, epx = "STOP OUT", stop
                elif b["l"] <= t2:
                    result, epx = "T2 hit", t2
                elif b["l"] <= t1:
                    result, epx = "T1 hit", t1
            if result:
                break
    if entry is None:
        return {"date": trade_date, "bias": bias, "result": "NO TRADE (trigger never fired)"}
    if result is None:
        result, epx = "EXIT AT CLOSE", tbars[-1]["c"]
    diff = (epx - entry) * side * qf
    pts = diff * 100.0  # paise
    rup_lot = diff * 100.0 * spec["paise_value"]
    sizing = compute_size(capital, risk_pct, a * 100 * qf, spec["paise_value"], entry * qf)
    lots = sizing["lots"] if sizing else 1
    return {"date": trade_date, "bias": bias, "entry": entry * qf,
            "result": result, "exit": epx * qf, "pts": pts,
            "rup": rup_lot * lots, "lots": lots,
            "trig": trig * qf, "stop": stop * qf, "t1": t1 * qf, "t2": t2 * qf}


def decide(pair, bars15, daily, capital, risk_pct):
    spec = PAIRS[pair]
    qf = spec["qfactor"]
    out = {"pair": pair}
    if len(bars15) < 60:
        out["error"] = "insufficient intraday data"
        return out
    closes = [b["c"] for b in bars15]
    last = closes[-1]
    e20 = ema_series(closes, 20)
    e50 = ema_series(closes, 50)
    rsis = rsi_series(closes, 14)
    rsi = (rsis[-1] if rsis and rsis[-1] is not None else 50.0)
    a = atr(bars15, 14) or 0.0
    sessions = session_candles(bars15)
    prev = sessions[-1]
    prev_date = prev["dt"].strftime("%a %d %b")
    P = (prev["h"] + prev["l"] + prev["c"]) / 3
    R1 = 2 * P - prev["l"]
    S1 = 2 * P - prev["h"]
    R2 = P + (prev["h"] - prev["l"])
    S2 = P - (prev["h"] - prev["l"])

    dc = [s["c"] for s in sessions]
    d10 = ema(dc, 10)
    d30 = ema(dc, 30)
    ddc = [b["c"] for b in daily]
    dd10 = ema(ddc, 10)
    dd30 = ema(ddc, 30)

    up15 = e20[-1] > e50[-1]
    if dd10 is not None and dd30 is not None:
        up_d = dd10 > dd30
    elif d10 is not None and d30 is not None:
        up_d = d10 > d30
    else:
        up_d = up15

    if up15 and up_d and rsi >= 45:
        bias = "BULLISH"
    elif (not up15) and (not up_d) and rsi <= 55:
        bias = "BEARISH"
    else:
        bias = "NEUTRAL"

    a_p = a * 100 * qf  # ATR in NSE paise
    plan, sizing, rr = None, None, None
    if bias == "BULLISH":
        stop = P - 1.0 * a
        plan = {"trigger": f"long when a 15m bar closes above {P*qf:.4f}",
                "stop": f"{stop*qf:.4f}",
                "targets": f"{R1*qf:.4f} then {R2*qf:.4f}"}
        rr = round((R1 - P) / a, 1) if a > 0 else None
        sizing = compute_size(capital, risk_pct, a_p, spec["paise_value"], last * qf)
    elif bias == "BEARISH":
        stop = P + 1.0 * a
        plan = {"trigger": f"short when a 15m bar closes below {P*qf:.4f}",
                "stop": f"{stop*qf:.4f}",
                "targets": f"{S1*qf:.4f} then {S2*qf:.4f}"}
        rr = round((P - S1) / a, 1) if a > 0 else None
        sizing = compute_size(capital, risk_pct, a_p, spec["paise_value"], last * qf)
    else:
        plan = {"trigger": f"stand aside; trade only a 15m close outside {S1*qf:.4f}–{R1*qf:.4f}",
                "stop": f"{P*qf:.4f} (pivot)",
                "targets": "opposite side level"}

    out.update({
        "last": last * qf, "bias": bias, "P": P * qf, "R1": R1 * qf, "R2": R2 * qf,
        "S1": S1 * qf, "S2": S2 * qf, "e20": e20[-1] * qf, "e50": e50[-1] * qf,
        "rsi": rsi, "atr_p": a_p, "prev_date": prev_date, "plan": plan,
        "rr": rr, "sizing": sizing, "up15": up15, "up_d": up_d,
    })
    return out


def next_session(now):
    d = now
    for _ in range(8):
        d += timedelta(days=1)
        if d.weekday() < 5:
            return d
    return None


def render_card(results, graded, now, capital, risk_pct, sources):
    L = []
    L.append(f"# 📊 NSE Forex Card — {now.strftime('%a %d %b %Y, %H:%M IST')}")
    L.append("")
    if now.weekday() < 5 and SESSION_OPEN <= now.time() <= SESSION_CLOSE:
        L.append("**Market: OPEN** (session ends 17:00 IST)")
    else:
        ns = next_session(now)
        L.append(f"**Market: CLOSED** — next session {ns.strftime('%a %d %b')} 09:00–17:00 IST (verify it's not a holiday)")
    L.append("")
    if graded:
        L.append("## 📝 Scoreboard — how yesterday's plan actually played")
        for g in graded:
            if g is None:
                continue
            d = g["date"].strftime("%a %d %b")
            if g["result"].startswith("NO TRADE"):
                L.append(f"- **{g['pair']}**: {g['bias']} · {g['result']}")
            else:
                sign = "+" if g["pts"] >= 0 else ""
                L.append(f"- **{g['pair']}** ({d}, {g['bias']}): entry {g['entry']:.4f} → {g['result']} @ {g['exit']:.4f} · {sign}{g['pts']:.1f}p · {sign}₹{g['rup']:,.0f} on {g['lots']} lot(s)")
        L.append("")
    for r in results:
        if "error" in r:
            L.append(f"## {r['pair']} — {r['error']}")
            L.append("")
            continue
        qf = PAIRS[r["pair"]]["qfactor"]
        L.append(f"## {r['pair']} · last {r['last']:.4f} · **{r['bias']}**")
        L.append(f"Pivot basis: session {r['prev_date']} — P {r['P']:.4f} · R1 {r['R1']:.4f} · R2 {r['R2']:.4f} · S1 {r['S1']:.4f} · S2 {r['S2']:.4f}")
        L.append(f"15m: EMA20 {r['e20']:.4f} vs EMA50 {r['e50']:.4f} · RSI {r['rsi']:.1f} · ATR {r['atr_p']:.1f}p · daily trend {'up' if r['up_d'] else 'down'}")
        L.append(f"Plan: {r['plan']['trigger']} · stop {r['plan']['stop']} · targets {r['plan']['targets']}")
        if r["rr"]:
            L.append(f"R:R to T1 ≈ 1:{r['rr']}")
        if r["sizing"]:
            s = r["sizing"]
            L.append(f"Size @ ₹{int(capital):,} / {risk_pct:g}% risk: {r['atr_p']:.1f}p × ₹{PAIRS[r['pair']]['paise_value']:g} = ₹{s['risk_per_lot']:g}/lot → **{s['lots']} lot(s)** · notional ≈ ₹{s['notional']:,.0f} · margin ≈ 2–4% of notional (check broker)")
        L.append("")
    L.append("---")
    L.append("Levels are from FX spot (Yahoo/Stooq) — NSE futures quote a few paise away. Mechanical TA only, not financial advice. Trade only via SEBI-registered brokers; verify the trigger on your broker's chart before entering.")
    L.append("Scoreboard grading is conservative: within a bar, stop-out is checked before target hits.")
    return "\n".join(L)


def main():
    args = sys.argv[1:]
    capital = float(args[0]) if len(args) > 0 else 50000.0
    risk_pct = float(args[1]) if len(args) > 1 else 1.0
    show_all = "--all" in args
    pairs = list(PAIRS) if show_all else ["USDINR", "EURINR"]
    now = datetime.now(IST)
    results, graded, sources = [], [], {}
    for p in pairs:
        spec = PAIRS[p]
        bars15, s15 = fetch_15m(spec)
        daily, sd = fetch_daily(spec)
        sources[p] = f"{s15}/{sd}"
        if not bars15:
            results.append({"pair": p, "error": "data fetch failed"})
            continue
        results.append(decide(p, bars15, daily, capital, risk_pct))
        g = grade_yesterday(bars15, spec, capital, risk_pct)
        if g is not None:
            g["pair"] = p
            graded.append(g)
    card = render_card(results, graded, now, capital, risk_pct, sources)
    here = os.path.dirname(os.path.abspath(__file__))
    cards_dir = os.path.join(here, "cards")
    os.makedirs(cards_dir, exist_ok=True)
    path = os.path.join(cards_dir, now.strftime("%Y-%m-%d") + ".md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(card + "\n")
    print(card)
    print(f"\n[saved: {path}]")


if __name__ == "__main__":
    main()
