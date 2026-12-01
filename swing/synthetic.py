"""テストと動作確認用の架空の日足を作る（実在の銘柄・値段ではない）。"""

from __future__ import annotations

import datetime as dt
import random

from .bars import Bar


def business_dates(start: str, n: int) -> list[str]:
    d = dt.date.fromisoformat(start)
    out = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def make_series(code: str, dates: list[str], start_price: float, drift: float, vol: float,
                rng: random.Random, volume: float = 200_000) -> list[Bar]:
    """幾何ブラウン運動に近い架空の値動き。drift は1日あたりの平均の伸び。"""
    out = []
    price = start_price
    for d in dates:
        o = price * (1 + rng.gauss(0, vol / 3))
        c = o * (1 + rng.gauss(drift, vol))
        h = max(o, c) * (1 + abs(rng.gauss(0, vol / 2)))
        l = min(o, c) * (1 - abs(rng.gauss(0, vol / 2)))
        v = volume * (1 + abs(rng.gauss(0, 0.5)))
        out.append(Bar(d, code, o, h, l, c, v, v * c, o, h, l, c, v))
        price = c
    return out


def make_market(n_codes: int = 30, n_days: int = 300, seed: int = 1) -> dict[str, list[Bar]]:
    rng = random.Random(seed)
    dates = business_dates("2024-01-04", n_days)
    market = {}
    for k in range(n_codes):
        code = f"{1000 + k * 7:04d}0"
        drift = rng.choice([-0.001, 0.0, 0.0005, 0.0015])
        market[code] = make_series(code, dates, rng.uniform(300, 2800), drift, 0.02, rng)
    market["13060"] = make_series("13060", dates, 2500, 0.0003, 0.01, rng, volume=1_000_000)
    return market
