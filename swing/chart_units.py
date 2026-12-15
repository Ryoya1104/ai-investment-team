"""RSSの調整済み価格と当時の出来高から、研究用の売買単位を復元する。"""
from __future__ import annotations

import csv
import math
from dataclasses import replace
from datetime import date
from pathlib import Path

from .bars import readjust
from .rss import to5


def restore(market, path):
    actions = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ["code", "ex_date", "ratio"]:
            raise ValueError("分割資料の列は code,ex_date,ratio を指定してください")
        for row in reader:
            if None in row or not all(row.values()):
                raise ValueError("分割資料の列数・空欄を確認してください")
            code, day, ratio = to5(row["code"]), row["ex_date"], float(row["ratio"])
            if not math.isfinite(ratio) or ratio <= 0 or ratio == 1:
                raise ValueError("分割比率が不正です")
            if code not in market or date.fromisoformat(day).isoformat() != day:
                raise ValueError("分割の対象コードまたは日付が不正です")
            events = actions.setdefault(code, {})
            if day in events:
                raise ValueError("分割が重複しています")
            events[day] = ratio
    if not actions:
        raise ValueError("分割資料が空です")
    restored = {}
    for code, series in market.items():
        events = actions.get(code, {})
        dates = [b.date for b in series]
        if dates != sorted(set(dates)) or not set(events).issubset(dates):
            raise ValueError("権利落ち日に対応する日足を確認してください")
        rows = []
        multiplier = 1.0
        for b in reversed(series):
            if b.factor != 1 or b.ac != b.c or not math.isclose(b.value, b.c * b.volume):
                raise ValueError("調整済みチャートと当時の出来高のみを使用してください")
            ratio = events.get(b.date, 1)
            rows.append(replace(b, o=b.o * multiplier, h=b.h * multiplier,
                                l=b.l * multiplier, c=b.c * multiplier,
                                value=b.value * multiplier, factor=1 / ratio))
            multiplier *= ratio
        result = readjust(list(reversed(rows)))
        if any(not math.isclose(a.ac, b.c) or not math.isfinite(a.c)
               for a, b in zip(result, series)):
            raise ValueError("分割復元後の価格が一致しません")
        restored[code] = result
    return restored
