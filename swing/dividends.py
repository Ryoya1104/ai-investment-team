"""確定済みの配当・分配金を模擬口座の事後評価にのみ反映する。"""
from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path

from .backtest import BENCHMARK_CODE


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("配当資料のキーが重複しています")
        result[key] = value
    return result


def load_payments(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("配当資料にはJSONオブジェクトが必要です")
    return data


def validate(data, days):
    if not isinstance(data, dict) or data.get("start") != days[0] or data.get("end") != days[-1]:
        raise ValueError("配当資料の対象期間が一致しません")
    if not isinstance(data.get("source"), str) or not data["source"].strip():
        raise ValueError("配当資料の出所が必要です")
    rows = data.get("payments")
    if not isinstance(rows, dict) or BENCHMARK_CODE not in rows:
        raise ValueError("1306の分配金の確認が必要です")
    sessions = set(days)
    result = {}
    for code, entries in rows.items():
        if not isinstance(code, str) or len(code) != 5 or not isinstance(entries, list):
            raise ValueError("配当は5桁コードごとの配列で指定してください")
        result[code] = {}
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("配当明細が不正です")
            day, amount = entry.get("ex_date"), entry.get("yen")
            if not isinstance(day, str) or day not in sessions or day in result[code]:
                raise ValueError("権利落ち日が対象外または重複しています")
            if type(amount) not in (int, float) or not math.isfinite(amount) or amount <= 0:
                raise ValueError("配当金額は正の有限値で指定してください")
            result[code][day] = amount
    return result


def benchmark_return(bench, payments):
    if any(b.factor != 1 for b in bench[1:]):
        raise ValueError("ETFの分割を含む配当比較は未対応です")
    income = sum(payments[BENCHMARK_CODE].get(b.date, 0) for b in bench[1:])
    return (bench[-1].c + income) / bench[0].c - 1


def credit(account, payments):
    daily = {}
    for trade in account.trades:
        r = trade.result
        if not r.filled:
            continue
        if r.reason == "split":
            raise ValueError("分割による評価打ち切りがあり配当比較を停止しました")
        if trade.code not in payments:
            raise ValueError(f"{trade.code} の配当の確認が必要です")
        for day, amount in payments[trade.code].items():
            if r.fill_date < day and (r.reason == "open" or day <= r.exit_date):
                daily[day] = daily.get(day, 0) + amount * trade.shares
    cumulative = 0
    equity = []
    for day, value in account.equity:
        cumulative += daily.get(day, 0)
        equity.append((day, value + cumulative))
    return replace(account, equity=equity)
