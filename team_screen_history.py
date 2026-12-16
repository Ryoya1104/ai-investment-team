"""AIに渡す前の候補を各営業日で復元する。抽出には後日の価格もモデルの回答も使わない。"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from datetime import datetime
from pathlib import Path

from earnings_study import read
import light_day
from swing.bars import readjust
from swing.daily import plan_day
from swing.forward import JST, digest
from swing.record_store import save_once
from swing.screen import ScreenParams, common_exclusion, screen_day
import team_history as history
from team_inputs import private_folder
import team_monthly as monthly
from team_monthly_trial import add_options

STAGES = ("continuous", "eligible", "active", "new", "shown")


def series_for_day(rolling, stocks, window):
    if len(window) != history.WINDOW:
        raise ValueError("日足の対象期間が不正です")
    market = {}
    for code in sorted(stocks):
        series = rolling.get(code, ())
        if len(series) != history.WINDOW or series[0].date != window[0]:
            continue
        if [b.date for b in series] != window or any(b.code != code for b in series):
            raise ValueError("日足の並びか銘柄が異なります")
        # checked_barは当時の価格と出来高を返す。調整を要する窓だけ同じ基準にそろえる。
        if any(b.factor != 1 for b in series):
            market[code] = readjust(series)
        else:
            market[code] = list(series)
    return market


def stages(market, day):
    params = ScreenParams()
    i = history.WINDOW - 1
    eligible, active = [], {}
    for code, series in market.items():
        if code == light_day.BENCHMARK_CODE or len(series) != history.WINDOW or series[-1].date != day:
            raise ValueError("対象外の銘柄または日付です")
        if common_exclusion(series, i, params) is None:
            eligible.append(code)
            views = screen_day(series, i, params)
            if views:
                active[code] = views
    plan = plan_day(market, day, cap=history.CAP)
    new = [c.code for c in plan.record.candidates]
    shown = list(plan.labels.values())
    if (len(new) != len(set(new)) or not set(new) <= set(active)
            or len(shown) != min(history.CAP, len(new)) or not set(shown) <= set(new)
            or len(set(shown)) != len(shown)):
        raise ValueError("抽出した候補と観点が一致しません")
    return dict(continuous=sorted(market), eligible=sorted(eligible), active=active, new=new, shown=shown)


def reconstruct(spec, source, read_day, progress=None):
    calendar, days = spec["calendar"], spec["dates"]
    if (source["calendar"] != calendar or list(source["packets"]) != days or
            not days or len(calendar) < history.WINDOW or calendar[history.WINDOW-1] != days[0] or calendar != sorted(set(calendar))):
        raise ValueError("月初の候補日とカレンダーが異なります")
    rolling = defaultdict(lambda: deque(maxlen=history.WINDOW))
    output = {}
    for i, day in enumerate(calendar):
        listing, stocks, prices = read_day(day)
        for code in stocks:
            bar = light_day.checked_bar(prices[code])
            if bar is not None:
                if bar.code != code or bar.date != day:
                    raise ValueError("日足の対象が異なります")
                rolling[code].append(bar)
        if i < history.WINDOW-1:
            continue
        window = calendar[i+1-history.WINDOW:i+1]
        market = series_for_day(rolling, stocks, window)
        row = stages(market, day)
        if day in source["packets"]:
            prior = source["packets"][day]
            if (history.candidate_rows(market, listing, day, window[0]) != prior
                    or prior["continuous"] != len(row["continuous"]) or prior["candidates"] != len(row["new"])
                    or [r["code"] for r in prior["rows"].values()] != row["shown"]):
                raise ValueError("月初の対象・件数・資料を再現できません")
        output[day] = row
        if progress:
            progress(day, len(output))
    return output


def inputs(args):
    folder = private_folder(args.folder)
    if args.as_of >= datetime.now(JST).date():
        raise ValueError("前営業日までの検査済みの記録を使用してください")
    spec = monthly.plan(folder, args.from_month, args.as_of, args.prior)
    sha, hashes = monthly.verified(folder, spec)
    source = read(folder / "history" / (spec["date"]+".json"))
    if (source["checksum"] != digest({k: v for k, v in source.items() if k != "checksum"})
            or source["plan"] != digest(spec) or source["date"] != spec["date"] or source["audit_sha"] != sha
            or source["calendar"] != spec["calendar"] or source["settings"] != spec["settings"]):
        raise ValueError("候補を確定したときの条件・資料が異なります")
    return folder, spec, source, hashes


def evaluate(folder, spec, source, hashes, *, save=False, progress=None):
    def read_day(d):
        return history.one_day(folder / "cache", d, hashes[d])

    rows = reconstruct(spec, source, read_day, progress)
    result = dict(version=1, date=spec["date"], first=spec["first"], source=digest(source), rows=rows,
                  stage_names=list(STAGES), horizon=history.PRIMARY, models=0, orders=False)
    return fixed(folder, result, save)


def fixed(folder, result, save):
    dest = folder / "screen-history"
    data = dict(result, checksum=digest(result))
    if save:
        save_once(dest, data["date"], data, indent=2)
    if read(dest / (data["date"]+".json")) != data:
        raise ValueError("保存した段階別の候補と異なります")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)

    def progress(day, index):
        if index == 1 or index % 50 == 0:
            print(day, index, "日確認", flush=True)
    folder, spec, source, hashes = inputs(args)
    result = evaluate(folder, spec, source, hashes, save=args.save, progress=progress)
    print("営業日", len(result["rows"]), "月初と一致", len(spec["dates"]))
    for key in STAGES:
        print(key, sum(len(row[key]) for row in result["rows"].values()))
    print("保存済みの資料のみ。追加のモデル依頼、発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
