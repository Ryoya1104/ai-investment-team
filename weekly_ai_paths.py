"""週次案の期間AI費控除後の下落・勝敗と、各週の寄与を点検する事後研究。"""
from __future__ import annotations

import math
from dataclasses import replace
from functools import partial
from pathlib import Path
from statistics import median

from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import market_gate
from weekly_ai_cost import analyze, finite
import weekly_replay
from weekly_review import account_weeks, execute, prepare, source_parser, week
from weekly_trials import intraday_path, metrics, strength

EPS = 1e-6


def pair(selected, control, ai_yen):
    """期間定額は初日から控除し、週別の寄与は売買費用だけ引いて計算する。"""
    if selected.start_yen != control.start_yen or not selected.equity:
        raise ValueError("開始資金または口座の記録を確認してください")
    paid = replace(COSTS, ai_yen=ai_yen).net_account(selected, ai=True)
    other = COSTS.net_account(control)
    weeks = {}
    previous = -ai_yen
    for (day, value), (ref, baseline) in zip(paid.equity, other.equity, strict=True):
        if day != ref:
            raise ValueError("比較する口座の日付が違います")
        gap = value - baseline
        key = week(day)
        weeks[key] = weeks.get(key, 0) + (gap - previous)
        previous = gap
    net = finite(paid.last - other.last)
    if not math.isclose(sum(weeks.values()) - ai_yen, net, abs_tol=EPS):
        raise ValueError("週別の寄与と期間差額が一致しません")
    return dict(net=net, drawdown_delta=paid.max_drawdown - other.max_drawdown, weeks=weeks)


def summarize(rows, expected):
    if expected["status"] == "no_fills":
        return dict(expected, weeks=None)
    gaps = [r["net"] for r in rows]
    if not math.isclose(median(gaps), expected["after_yen"], abs_tol=EPS):
        raise ValueError("経路別の差額が元の比較と一致しません")
    better = sum(g > EPS for g in gaps)
    worse = sum(g < -EPS for g in gaps)
    weeks = {}
    for key in rows[0]["weeks"]:
        # 保有も後続の約定も変えない。各経路から同じ週だけを引いた後で中央値を取る。
        without = [r["net"] - r["weeks"][key] for r in rows]
        weeks[key] = dict(contribution_yen=median(r["weeks"][key] for r in rows),
                          without_yen=median(without) if len(rows[0]["weeks"]) > 1 else None)
    return dict(expected, better=better, worse=worse, tied=len(rows)-better-worse,
                drawdown_delta=median(r["drawdown_delta"] for r in rows),
                worse_drawdown=sum(r["drawdown_delta"] > 1e-12 for r in rows), weeks=weeks)


def study(data, days, records, menu, source, ai_yen, lock_sha=None):
    expected = analyze(source, ai_yen, lock_sha)
    reference = source["weekly"] if lock_sha else source
    samples = {name: [] for name in ("base", "mechanical", "selected")}
    pairs = {"base": [], "mechanical": []}
    ranked = strength(data, records)
    available = {code: set(days) for code in data}
    for trial in range(source["paths"]):
        order = intraday_path(trial)

        def replay(rows):
            return checked_account(data, rows, order, days, available, None)

        base = replay(records)
        weeks = account_weeks(base, data, days)["weeks"]
        chosen, auto, _ = weekly_replay.allocate(records, weeks, ranked, menu)
        accounts = {"base": base}
        samples["base"].append(dict(trial=trial, **metrics(base, 0)))
        for name, rows in (("mechanical", auto), ("selected", chosen)):
            changed = weekly_replay.differences(rows, records)
            account = replay(rows) if changed else base
            accounts[name] = account
            samples[name].append(dict(trial=trial, **metrics(account, changed)))
        for name in pairs:
            pairs[name].append(pair(accounts["selected"], accounts[name], ai_yen))
    if digest(samples) != reference["samples_digest"]:
        raise ValueError("元の試算と経路別の損益・下落率・約定数・変更日数が一致しません")
    return dict(expected, stage="weekly_cost_diagnostics", samples_digest=digest(samples),
                **{name: summarize(rows, expected[name]) for name, rows in pairs.items()})


def experiment(market, start, end, *, folder, ai_yen, paths=PATHS):
    if finite(ai_yen) < 0:
        raise ValueError("仮の期間AI費は0円以上で指定してください")
    source = weekly_replay.experiment(market, start, end, folder=folder, paths=paths)
    data, days, stamp = prepare(market, start, end)
    if stamp != source["data"]:
        raise ValueError("日足が一致しません")
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    return study(data, days, records, source["menu"], source, ai_yen)


def main(argv=None):
    parser = source_parser(__doc__)
    parser.add_argument("--ideas", type=Path, required=True)
    parser.add_argument("--ai-yen", type=float, required=True)
    args = parser.parse_args(argv)
    fn = partial(experiment, folder=args.ideas, ai_yen=args.ai_yen)
    result = execute(fn, parser, args)
    for key in ("mechanical", "base"):
        row = result[key]
        if row["after_yen"] is None:
            print(key, "無約定のため保留")
            continue
        print(key, row["status"], f"差額中央値 {row['after_yen']:+,.0f}円",
              "改善", row["better"], "悪化", row["worse"], "同額", row["tied"],
              "最大下落率悪化", row["worse_drawdown"], "経路")


if __name__ == "__main__":
    main()
