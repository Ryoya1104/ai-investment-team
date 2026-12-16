"""強気が挙げた当初の高値と、各日で取り直す直前60日高値の両方を照合する。"""
from __future__ import annotations

import argparse
from collections import Counter

from swing.forward import digest
import team_hypotheses as bull
import team_rebuttal as debate
import team_rebuttal_run as run
from team_session import fixed


def movement(series, code, day, sessions):
    if (not sessions or [day, *sessions] != sorted({day, *sessions}) or
            len(sessions) >= bull.MaterialParams().high_n):
        raise ValueError("指定期間が当初の高値との照合に対応していません")
    if series is None:
        return dict(status="missing", daily={})
    count = run.history.WINDOW+len(sessions)
    bars = series[-count:]
    if len(bars) != count:
        raise ValueError("起点の銘柄の当初の日足が不足しています")
    original = bull.trace(bars, code, "B1", day, sessions)
    start = run.history.WINDOW-1
    if run.paths.signals(bars, start, {"breakout"}).get("B1") != 1:
        raise ValueError("強気の高値更新を再現できません")
    daily = {}
    first = None
    for i, d in enumerate(sessions, start+1):
        level = bull.sign_at(bars, "B1", start, i)
        latest = run.paths.signals(bars, i, {"breakout"}).get("B1")
        if latest is not None and latest > level:
            # 直前60日は当初の更新日を含む。高値の丸めがあっても順序は逆にならない。
            raise ValueError("当初の突破水準と直近の高値の関係が異なります")
        if first is None and level <= 0:
            first = d
        daily[d] = dict(fixed=level, rolling=latest)
    status = "maintained" if first is None else ("recovered" if level > 0 else "review")
    if original != dict(first=first, status=status, last=sessions[-1]):
        raise ValueError("当初の見直し条件と一致しません")
    return dict(status=status, first=first, daily=daily)


def observe(spec, items, codes, market):
    sessions = spec["sessions"]
    if not sessions or spec["horizon"] != len(sessions) or market is None or spec["items"] != digest(items):
        raise ValueError("当初の検査と後日の資料が一致しません")
    if len(codes) != len(set(codes.values())):
        raise ValueError("同じ会社が複数登録されています")
    selected, rows = {}, {}
    for item in items.values():
        label, key = item["label"], item["original_key"]
        if (label not in codes or key not in debate.ex.PRIMARY or item["claim"] != debate.observation(key, 1)
                or selected.setdefault(label, key) != key):
            raise ValueError("当初の主張と会社が異なります")
        if key != "B1":
            continue
        if label not in rows:
            code = codes[label]
            rows[label] = movement(market.get(code), code, spec["date"], sessions)
        results = rows[label]["daily"]
        sign = results.get(sessions[-1], {}).get("rolling")
        text = debate.observation(key, sign) if sign is not None else None
        if item["evidence"].get(key) != text:
            raise ValueError("後日に統括へ渡した高値の比較と異なります")
    return dict(date=spec["date"], version=1, sessions=sessions, packet=digest(spec), companies=len(selected),
                rows=rows, priority=False, orders=False)


def summaries(values):
    stats = Counter()
    for record in values:
        stats["companies"] += record["companies"]
        for row in record["rows"].values():
            stats["breakouts"] += 1
            stats[row["status"]] += 1
            if row["status"] == "missing":
                continue
            last = row["daily"][record["sessions"][-1]]
            if last["rolling"] is None:
                stats["no_current"] += 1
            elif last["rolling"] > 0:
                stats["new_high"] += 1
            elif last["fixed"] > 0:
                stats["above_without_new_high"] += 1
            else:
                stats["at_or_below"] += 1
    return dict(stats)


def load(args, *, save=False):
    if args.horizon <= 0:
        raise ValueError("後日の営業日数を指定してください")
    records = {}

    def capture(spec, items, codes, market):
        day = spec["date"]
        if day in records:
            raise ValueError("同じ日の資料を複数回受け取りました")
        records[day] = observe(spec, items, codes, market)

    folder, packets, settings = run.inputs(args, observe=capture)
    checks, count = run.conduct(folder, packets, settings)
    if count or records.keys() != packets.keys() or checks.keys() != packets.keys():
        raise ValueError("検査を確定した全ての日付が必要です")
    verified = {}
    for day, record in records.items():
        spec, items = packets[day]
        report = checks[day]
        if (report["state"] != ("complete" if items else "not_applicable")
                or record["packet"] != digest(spec) or report["items"] != items
                or record["sessions"] != spec["sessions"] or len(record["sessions"]) != args.horizon
                or report["protocol"] != digest(spec)):
            raise ValueError("後日の比較と元の検査を照合できません")
        data = dict(record, review=digest(report))
        verified[day] = dict(data, checksum=digest(data))
    for day, data in verified.items():
        fixed(folder / "rebuttal-check" / str(args.horizon) / "levels", day, data, save)
    return folder, verified, settings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    run.options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    _, records, _ = load(args, save=args.save)
    c = Counter(summaries(records.values()))
    print("議論した延べ", c["companies"], "社中、当初の根拠が高値更新", c["breakouts"], "件")
    print("最終日も新高値", c["new_high"], "新高値なし・当初の高値超", c["above_without_new_high"],
          "当初の高値以下", c["at_or_below"], "比較資料不足", c["missing"]+c["no_current"])
    print("当初の高値を保った", c["maintained"], "回復", c["recovered"], "見直し継続", c["review"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
