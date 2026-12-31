"""Shared data-fetch helpers for the algo lab (extends signal_engine, no fork)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from signal_engine import (  # noqa: E402,F401
    fetch_yahoo, fetch_stooq_5m, fetch_stooq_daily,
    ema, ema_series, rsi_series, atr, session_candles,
    compute_size, PAIRS, IST,
)


def fetch_15m_range(spec, ranges=("60d", "30d", "10d")):
    """15m bars with generous history (for backtests); stooq fallback is thin."""
    for rng in ranges:
        try:
            return fetch_yahoo(spec["yahoo"], "15m", rng), f"yahoo-{rng}"
        except Exception:
            continue
    try:
        return fetch_stooq_5m(spec["stooq"]), "stooq-5m"
    except Exception:
        return [], "none"


def fetch_daily_all(spec):
    try:
        return fetch_yahoo(spec["yahoo"], "1d", "6mo"), "yahoo"
    except Exception:
        try:
            return fetch_stooq_daily(spec["stooq"]), "stooq"
        except Exception:
            return [], "none"
