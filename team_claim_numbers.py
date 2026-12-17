"""実測の主張の数値、見直す条件、翌営業日始値からの比較を登録どおりに照合する。"""
from __future__ import annotations

import argparse
from datetime import datetime
from decimal import Decimal
import math
from pathlib import Path

import light_study
from light_windows import root_dir
from swing.bars import readjust
from swing.forward import digest, JST
from swing.indicators import prior_high
from swing.materials import MaterialParams, price, trend_materials
import team_exchange as ex
import team_forward as forward
import team_hypotheses as checks
import team_prices as prices

TITLES = {
    "B1": ("終値", "当初の直前60日高値"),
    "T1": ("終値", "25日線"),
    "T2": ("25日線", "75日線"),
    "T3": ("25日線の5日前比", "増減なし"),
    "T4": ("75日線の20日前比", "増減なし"),
}


def observation(series, code, key, origin, i):
    if key not in TITLES or not 0 <= origin <= i < len(series):
        raise ValueError("終値で確認する根拠または日付が不正です")
    # 比較値はそれぞれの終値確定時点で調整する。将来の分割は含めない。
    bars = readjust(series[:i+1])
    if any(b.code != code for b in bars) or [b.date for b in bars] != sorted({b.date for b in bars}):
        raise ValueError("主張の会社または日足の順序が不正です")
    if key == "B1":
        high = prior_high(bars, origin, MaterialParams().high_n)
        if high is None:
            raise ValueError("初回の高値が不足しています")
        left, right = price(bars[-1].ac), price(high)
    else:
        facts = trend_materials(bars, i)
        if not facts:
            raise ValueError("主張に必要な移動平均を確認できません")
        values = {v.field: v.value for v in facts}
        left, right = {
            "T1": (values["close"], values["sma_short"]),
            "T2": (values["sma_short"], values["sma_long"]),
            "T3": (values["sma_short_slope_pct"], "0.00"),
            "T4": (values["sma_long_slope_pct"], "0.00"),
        }[key]
    sign = (Decimal(left) > Decimal(right)) - (Decimal(left) < Decimal(right))
    if (sign != checks.sign_at(series, key, origin, i) or (i == origin and sign != 1)
            or any(not Decimal(s).is_finite() for s in (left, right))):
        raise ValueError("元の主張と比較の方向が一致しません")
    return dict(day=bars[i].date, left=left, right=right, sign=sign, unit="%" if key in ("T3", "T4") else "円")


def origin_value(series, code, key, day):
    if key == ex.SKIP:
        return dict(status="no_claim")
    if key not in ex.CHECKS:
        raise ValueError("記録された強気の根拠が不正です")
    if key.startswith("F"):
        return dict(status="needs_filing")
    if not series or series[-1].date != day:
        raise ValueError("初回の根拠の銘柄または基準日が違います")
    pos = len(series)-1
    return dict(status="observed", **observation(series, code, key, pos, pos))


def daily_values(series, code, key, day, sessions, initial):
    summary = checks.trace(series, code, key, day, sessions)
    if summary["status"] in ("missing", "needs_filing", "no_claim"):
        return dict(summary=summary, rows=[])
    origin = len(series)-len(sessions)-1
    if origin_value(series[:origin+1], code, key, day) != initial:
        raise ValueError("初回の比較値が再現できません")
    daily = [observation(series, code, key, origin, i) for i in range(origin+1, len(series))]
    first = next((v["day"] for v in daily if v["sign"] <= 0), None)
    status = "maintained" if not first else "recovered" if daily[-1]["sign"] > 0 else "review"
    if summary != dict(status=status, first=first, last=sessions[-1]):
        raise ValueError("登録した見直し条件の判定と日別比較が一致しません")
    return dict(summary=summary, rows=daily)


def movement(series, code, day, dates, value):
    computed = prices.change(series, code, day, dates)
    if computed is None:
        if value is not None:
            raise ValueError("価格のない会社に変化率があります")
        return None
    bars = series[-len(dates):]
    # 取引開始日の係数は、その日の始値には掛けない。
    adjusted = Decimal(str(bars[0].o))
    for bar in bars[1:]:
        adjusted *= Decimal(str(bar.factor))
    net = (Decimal(str(bars[-1].c))/adjusted-1)*100
    if computed != value or not math.isclose(float(net), value, abs_tol=1e-9, rel_tol=1e-10):
        raise ValueError("始値・終値・分割の調整と変化率が一致しません")
    return dict(open=bars[0].o, adjusted=format(adjusted, "f"), close=bars[-1].c, pct=value)


def point(reg, entry, n, market, previous):
    day = reg["date"]
    sessions = reg["scheduled"][:n]
    base = dict(status=entry["status"], first=sessions[0], last=sessions[-1])
    if entry["last"] != sessions[-1]:
        raise ValueError("初回に登録した比較期間が異なります")
    if entry["status"] in ("not_due", "awaiting_data"):
        if market is not None or "companies" in entry:
            raise ValueError("価格を確認できない期間に日足があります")
        return base
    if market is None or prices.measure(reg, n, market) != {
            k: v for k, v in entry.items() if k not in ("audit", "checksum")}:
        raise ValueError("登録した会社と変化率を再現できません")
    etf = prices.BENCHMARK_CODE
    benchmark = movement(market[etf], etf, day, sessions, entry["benchmark_pct"])
    rows = {}
    for label, spec in reg["initial"]["rows"].items():
        code = spec["code"]
        series = market.get(code)
        result = entry["companies"][label]
        path = daily_values(series, code, spec["claim"], day, sessions, previous[label]["origin"])
        move = movement(series, code, day, sessions, result.get("pct"))
        rows[label] = dict(code=code, move=move, difference=result.get("difference_pp"), **path)
    return dict(base, benchmark=benchmark, companies=rows)


def audit(reg, original, timeline, markets):
    day = reg["date"]
    firms = reg["initial"]["rows"]
    initial = {}
    for label, row in firms.items():
        key, code = row["claim"], row["code"]
        initial[label] = dict(code=code, claim=key, origin=origin_value(original.get(code), code, key, day))
    if set(timeline) != set(forward.HORIZONS) or not markets.keys() <= timeline.keys():
        raise ValueError("照合済みの全期間が必要です")
    horizons = {}
    for n in forward.HORIZONS:
        item = point(reg, timeline[n], n, markets.get(n), initial)
        for prior in horizons.values():
            if "companies" not in item or "companies" not in prior:
                continue
            for label, row in item["companies"].items():
                old = prior["companies"][label]
                if row["rows"] and old["rows"] and old["rows"] != row["rows"][:len(old["rows"])]:
                    raise ValueError("前の比較時点までの判定が変わりました")
        horizons[str(n)] = item
    return dict(date=day, registration=reg["checksum"], initial=initial, horizons=horizons)


def original_market(root, reg):
    day = reg["date"]
    audit_day, coverage, _ = light_study.inputs(root, day)
    bars, _ = light_study.market(root, day, audit_day, coverage)
    return {row["code"]: bars[row["code"]] for row in reg["initial"]["rows"].values()}


def evaluate(root, ledger, path, folder, clock):
    initial = forward.initial(root, folder, path)
    markets = {}

    def collect(reg, n, market):
        codes = {r["code"] for r in initial["rows"].values()} | {prices.BENCHMARK_CODE}
        if n in markets or digest(reg["initial"]) != digest(initial):
            raise ValueError("初回の登録と実測の回答が異なります")
        markets[n] = {c: market.get(c) for c in codes}

    reg, timeline = prices.evaluate(root, ledger, initial["date"], clock, observe=collect)
    if digest(reg["initial"]) != digest(initial):
        raise ValueError("登録された試験が異なります")
    return audit(reg, original_market(root, reg), timeline, markets)


def sentence(key, values):
    label, pivot = TITLES[key]
    unit = values["unit"]
    return f'{label} {values["left"]}{unit}　{pivot} {values["right"]}{unit}'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    args = parser.parse_args(argv)
    report = evaluate(root_dir(), forward.ledger_path(), args.input, args.folder, lambda: datetime.now(JST))
    print(report["date"], "登録時の強気の根拠　終値か次の開示で確認")
    for label, row in report["initial"].items():
        origin = row["origin"]
        text = {"no_claim": "主張なし", "needs_filing": "決算で照合"}.get(origin["status"])
        print(label, row["claim"], text or sentence(row["claim"], origin))
    for n, item in report["horizons"].items():
        print(n, "営業日目", item["last"], item["status"])
        if "companies" not in item:
            continue
        print("比較ETF", format(item["benchmark"]["pct"], "+.2f")+"%")
        for k, row in item["companies"].items():
            word = "日足不足" if not row["move"] else format(row["move"]["pct"], "+.2f")+"%"
            print(k, word, row["summary"]["status"], row["summary"].get("first") or "")
    print("条件と価格の点検のみ。新規依頼・登録・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
