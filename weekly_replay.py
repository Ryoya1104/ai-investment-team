"""保存した週次の研究案を、同じ経路の独立した模擬口座で比較する。"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from functools import partial
from pathlib import Path
from statistics import median

import weekly_hypotheses as ideas
from candidate_order import changed_days, decisions
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import market_gate
from weekly_review import account_weeks, execute, prepare, source_parser, week
from weekly_trials import SEED, intraday_path, metrics, paired, previous, strength, summarize

STATE_KEYS = {flags: key for key, flags in ideas.STATES.items()}


def actions(report):
    if report["valid"] != len(ideas.STATES) or report["rows"].keys() != ideas.STATES.keys():
        raise ValueError("架空5例の初回回答がそろっていません")
    result = {}
    for key, row in report["rows"].items():
        if row["status"] != "valid" or row["proposal"]["action"] not in ideas.choices(key):
            raise ValueError("この週に適用できない案です")
        result[key] = row["proposal"]["action"]
    return result


def apply_action(rec, ranked, avoid, action):
    # 順位は各候補自身の当日までの騰落率で決まる。除外しても残りの順位は変わらない。
    source = ranked.get(rec.date, rec) if action in ("rank", "both") else rec
    if action in ("pause", "both"):
        return replace(source, picks=[p for p in source.picks if p.code not in avoid])
    return source


def allocate(records, weeks, ranked, menu):
    selected, mechanical, trace = [], [], []
    current = None
    for rec, prior, last, avoid, promote in previous(records, weeks):
        if current != week(rec.date):
            current = week(rec.date)
            if last and last["last"] >= rec.date:
                raise ValueError("前週の記録に当週以降の情報があります")
            negative = last.get("net", 0) < -1e-6
            if negative and not avoid:
                raise ValueError("週次損失と銘柄別損益が矛盾しています")
            key = STATE_KEYS.get((bool(avoid), negative, promote))
            if key is None:
                action = all_actions = "base"
            else:
                action = menu[key]
                all_actions = "both" if avoid and promote else "pause" if avoid else "rank"
            trace.append(dict(week=current, prior=prior if last else None, as_of=last.get("last"),
                              state=key, selected=action, mechanical=all_actions))
        selected.append(apply_action(rec, ranked, avoid, action))
        mechanical.append(apply_action(rec, ranked, avoid, all_actions))
    return selected, mechanical, trace


def differences(first, second):
    return sum(a.picks != b.picks for a, b in zip(first, second, strict=True))


def changed_executions(before, after):
    return tuple(changed_days(a, b) for a, b in zip(before, after))


def changes_summary(counts):
    return {name: dict(days=median(values), paths=sum(x > 0 for x in values))
            for name, values in zip(("orders", "fills"), zip(*counts))}


def simulate(data, days, records, menu, paths):
    if type(paths) is not int or paths < 1:
        raise ValueError("経路数は正の整数で指定してください")
    available = {c: set(days) for c in data}
    ranked = strength(data, records)
    samples = {k: [] for k in ("base", "mechanical", "selected")}
    relative = []
    vs_base, vs_auto = [], []
    uses = Counter()
    for trial in range(paths):
        order = intraday_path(trial)

        def replay(rows):
            return checked_account(data, rows, order, days, available, None)

        base = replay(records)
        weeks = account_weeks(base, data, days)["weeks"]
        chosen, auto, trace = allocate(records, weeks, ranked, menu)
        if not trial:
            first_path = trace
        uses.update(item["state"] or "none" for item in trace)
        n_auto, n_chosen = differences(auto, records), differences(chosen, records)
        n_diff = differences(chosen, auto)
        mechanical = replay(auto) if n_auto else base
        selected = mechanical
        if n_diff:
            selected = replay(chosen) if n_chosen else base
        executed = decisions(selected)
        vs_base.append(changed_executions(decisions(base), executed))
        vs_auto.append(changed_executions(decisions(mechanical), executed))
        for name, acct, changed in (("base", base, 0), ("mechanical", mechanical, n_auto),
                                    ("selected", selected, n_chosen)):
            samples[name].append(dict(trial=trial, **metrics(acct, changed)))
        # 差を測る相手が変わると、候補が変わった日数も変わる。
        relative.append(dict(samples["selected"][-1], changed=n_diff))
    contrast = paired(samples["mechanical"], relative)
    contrast["days_changed"] = median(r["changed"] for r in relative)
    return dict(accounts=summarize(samples), versus_mechanical=contrast, state_weeks=dict(uses),
                selected_changes=dict(base=changes_summary(vs_base), mechanical=changes_summary(vs_auto)),
                first_path_weeks=first_path, samples_digest=digest(samples))


def experiment(market, start, end, *, folder, paths=PATHS):
    report = ideas.check(folder)
    menu = actions(report)
    data, days, stamp = prepare(market, start, end)
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    return dict(date=end, start=start, data=stamp, stage="retrospective", model_calls=0,
                reused=report["valid"], proposals=digest(report), menu=menu, bps=COSTS.slippage_bps,
                paths=paths, seed=SEED, path_method="sha256-code-day-v1",
                **simulate(data, days, records, menu, paths))


def main(argv=None):
    parser = source_parser(__doc__)
    parser.add_argument("--ideas", type=Path, required=True)
    args = parser.parse_args(argv)
    result = execute(partial(experiment, folder=args.ideas), parser, args)
    print("事後比較", result["start"], result["date"], "保存済みの仮説", result["reused"], "例")
    for key, row in result["accounts"].items():
        label = {"base": "変更なし", "mechanical": "該当案を全て適用", "selected": "モデルの選択"}[key]
        profit = "保留" if row["profit"] is None else f"{row['profit']:+,.0f}円"
        print(label, "損益中央値", profit, "変更日数の中央値", row["days_changed"])
    for label, diff in (("対照", result["accounts"]["selected"]["comparison"]),
                        ("該当案を全て適用", result["versus_mechanical"])):
        gap = "保留" if "delta" not in diff else f"{diff['delta']:+,.0f}円"
        print("モデルの選択と", label, "の差額中央値", gap)


if __name__ == "__main__":
    main()
