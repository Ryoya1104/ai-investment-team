"""反論の参考にした出来高と短期線の変化を、候補日までの調整済み日足で確かめる。"""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal

from swing.bars import readjust
from swing.forward import digest
from swing.materials import MaterialParams, pct, price, ratio
import team_exchange as ex
import team_session
from team_signals import direction
import team_support_check as source


def flow(up, down):
    a = sum(up)/len(up) if up else None
    b = sum(down)/len(down) if down else None
    return dict(up=len(up), other=len(down), mean_up=a, mean_other=b,
                ratio=ratio(a/b) if a is not None and b else None)


def measures(bars, code, day, case):
    p = MaterialParams()
    if (p.short_n, p.long_n, p.slope_n, p.window_n, p.volume_n) != (25, 75, 5, 20, 20):
        raise ValueError("当時と計算期間が異なります")
    source.verify_bars(bars, code, day, case)
    series = readjust(bars)
    previous, current = series[-2:]
    up, down = [], []
    flat = 0
    for a, b in zip(series[-21:-1], series[-20:], strict=True):
        (up if b.ac > a.ac else down).append(b.av)
        flat += b.ac == a.ac
    full = flow(up, down)
    position = (current.ac > previous.ac)-(current.ac < previous.ac)
    without = flow(up[:-1], down) if position > 0 else flow(up, down[:-1])
    prior = sum(b.av for b in series[-21:-1])/20
    volume = ratio(current.av/prior) if prior else None
    short = sum(b.ac for b in series[-25:])/25
    long = sum(b.ac for b in series[-75:])/75
    old = sum(b.ac for b in series[-30:-5])/25
    slope = pct(short/old-1)
    # 同じ25日間を使用する。前日の移動平均への差し替えではない。
    substitute = (sum(b.ac for b in series[-25:-1])+previous.ac)/25
    revised = pct(substitute/old-1)
    signs = case["signs"]
    if ("T2" in signs and direction(price(short), Decimal(price(long))) != signs["T2"]
            or "T3" in signs and direction(slope) != signs["T3"]
            or "B2" in signs and (volume is None or direction(volume, 1) != signs["B2"])
            or "T5" in signs and (full["ratio"] is None or direction(full["ratio"], 1) != signs["T5"])):
        raise ValueError("当時の傾き・出来高の向きが一致しません")
    return dict(code=code, day=day, previous=previous.ac, close=current.ac, move=position,
                today=current.av, prior_mean=prior, relative=volume, window=full, flat=flat, other19=without,
                short=short, long=long, old=old, slope=slope, substitute=substitute, revised=revised,
                would_lose=direction(slope) > 0 and direction(revised) <= 0)


def inspect_day(day, material, proof, bars):
    if not material:
        if proof["companies"] or proof["items"]:
            raise ValueError("会社のない日の反論が残っています")
        return {}
    cases = material["cases"]
    if cases.keys() != proof["companies"].keys() or material["team"].keys() != cases.keys():
        raise ValueError("会社と資料が一致しません")
    result = {}
    for label, company in proof["companies"].items():
        case, code = cases[label], company["code"]
        if code not in bars:
            raise ValueError("銘柄の日足がありません")
        values = measures(bars[code], code, day, case)
        signs = case["signs"]
        claim = material["team"][label]["強気"]
        opportunities = {}
        if claim != ex.SKIP:
            for key in ex.objections(case):
                choices = [k for k in ex.ANSWERS[key] if k != claim and signs.get(k) == 1]
                if key == "T5" and "B2" in choices:
                    opportunities[key] = "B2"
                if "T3" in choices:
                    opportunities[key] = "T3"
        result[label] = dict(values, allowed=opportunities, selected=[])
    for item in proof["items"]:
        key, right = item["left"], item["right"]
        if right != "T3" and (key, right) != ("T5", "B2"):
            continue
        row = result[item["label"]]
        match = dict(stage=item["stage"], key=key, support=right)
        if row["allowed"].get(key) != right or match in row["selected"]:
            raise ValueError("当初の反論と選択できた根拠が一致しません")
        row["selected"].append(match)
    return result


def counts(days):
    result = {s: Counter() for s in ("eligible", "initial", "dialogue")}
    for subjects in days.values():
        for row in subjects.values():
            pairs = [("eligible", k) for k in row["allowed"].values()]
            pairs.extend((item["stage"], item["support"]) for item in row["selected"])
            for stage, key in pairs:
                count = result[stage]
                if key == "B2":
                    count["volume"] += 1
                    count[{-1: "fall", 0: "flat", 1: "rise"}[row["move"]]] += 1
                else:
                    count["slope"] += 1
                    count["would_lose"] += row["would_lose"]
    return {k: dict(v) for k, v in result.items()}


def examine(args):
    daily = {}

    def collect(day, material, proof, bars):
        daily[day] = inspect_day(day, material, proof, bars)

    root, _, _, _, original = source.inspect(args, observe_day=collect)
    team_session.fixed(root/"support-check", original["date"], original, False)
    if daily.keys() != original["daily"].keys():
        raise ValueError("当初と観測対象の日付が異なります")
    report = dict(date=original["date"], mode=original["mode"], source=digest(original),
                  counts=counts(daily), daily=daily, calls=0, changes_priority=False, orders=False)
    return root, dict(report, checksum=digest(report))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source.options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    source.check(parser, args)
    root, report = examine(args)
    team_session.fixed(root/"reply-context", report["date"], report, args.save)
    print(report["date"], report["mode"], "反論の照合", report["counts"])
    print("当日を含む20日と当日を外した19日を区別。終値を据え置いた短期線は仮定です。")
    print("元の判断・当時の指標は変更なし。モデルへの依頼・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
