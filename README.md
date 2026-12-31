# forex-algo — NSE currency trading dashboard (paper)

Auto-generated pre-market plan + scoreboard + 6-strategy algo lab for
NSE currency derivatives (USDINR, EURINR). Paper trading only — not financial advice.

- Updates automatically twice per trading day: **08:45 IST** (plan card) and **17:30 IST** (paper desk)
- Live site: https://vishnupat.github.io/forex-algo/
- Data: FX spot via Yahoo Finance (Stooq fallback), no API keys
- Algo lab: 6 mechanical strategies, ₹50,000 paper book each, 1% risk per trade,
  ₹20/order + 0.5p slippage modeled. Selection at month-end: ≥15 trades, win% ≥45, PF ≥1.2.
