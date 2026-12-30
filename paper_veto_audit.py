"""架空の重大 T4 がAIなしの仮注文・約定に対応するか、評価期だけで調べる。"""
from concurrent.futures import ProcessPoolExecutor
from copy import copy
from datetime import date
from multiprocessing import get_context

from paper_policy_attribution import outcomes
import paper_policy_calendar as calendar
import paper_policy_cost as cost
import paper_policy_protocol as protocol
import paper_policy_replay as replay
from paper_policy_stress import material
from session_accounts import assumptions
from swing.forward import digest


def classify(label, code, day, selected, removed, rule, lead, state):
    key = day, code
    if key in lead:
        raise ValueError("重大な反証の対象を統括が注文しています")
    if label in removed or label not in selected:
        if key in rule or label in removed and label in selected:
            raise ValueError("見送り条件と仮注文が一致しません")
        return "earnings" if label in removed else "policy"
    if key in rule:
        return rule[key]["status"]
    if state["held"] is not None:
        return "holding"
    if state["next"] is not None:
        return "other_order"
    return "no_order"


def at_rate(samples, retained, policy, expected, costs, rate):
    # 片道費用の変更は独立した子プロセスに閉じる。元の方式選択は変えない。
    with assumptions(fee_bps=rate):
        trial = replay.compare(retained)
        check = cost.analyze(trial, 0, costs["single_yen"], costs["lead_yen"])
        saved = expected["rates"][str(rate)]["filtered"]
        if any(check[k] != saved[k] for k in ("accounts", "primary", "secondary")):
            raise ValueError("反証の検査前に採点を再現できません")
        group = trial["accounts"][policy]
        rule, lead = outcomes(group["rule"]), outcomes(group["lead"])
        events = {}
        for sample, trace, state in zip(samples, trial["days"], group["rule"]["days"], strict=True):
            day, _, _, firms, answers, _ = sample
            if day != trace["day"] or day != state["day"] or (firms and not answers):
                raise ValueError("反証と選考の日付または回答が一致しません")
            for label, firm in firms.items():
                if answers[label]["反証"]["評価"] != "重大":
                    continue
                code = firm["code"]
                reason = classify(label, code, day, trace[policy], expected["excluded"].get(day, []),
                                  rule, lead, state)
                net = rule[day, code]["net"] if (day, code) in rule else None
                events[day, label] = dict(reason=reason, rule_net=net)
        return events


def audit(args, now, result):
    events = []
    tests = result["precommitted"]["tests"]
    for study, test, count in zip(args.study[1:], tests, result["t4_vetoes"][1:], strict=True):
        if not count:
            continue
        item = copy(args)
        item.out, item.sha, item.receipt = study
        item.demo = False
        saved = protocol.read(item.out/"scenario-score"/(test["last"]+".json"))
        report, samples = material(item, now)
        expected = saved["report"]
        if digest(saved) != test["source"] or digest(report) != expected["source"]:
            raise ValueError("反証の検査対象が異なります")
        days = calendar.schedule_days(item, report, samples)
        retained, excluded, _ = calendar.selection(report, samples, days)
        if excluded != expected["excluded"] or expected["incomplete_coverage"]:
            raise ValueError("決算見送りまたは回答の網羅性が一致しません")
        with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
            rates = {str(rate): pool.submit(at_rate, samples, retained, test["policy"], expected,
                                            result["costs"], rate).result() for rate in test["fees"]}
        keys = sorted(next(iter(rates.values())))
        if len(keys) != count or any(sorted(rows) != keys for rows in rates.values()):
            raise ValueError("反証の対象と件数が異なります")
        for day, label in keys:
            year, week, _ = date.fromisoformat(day).isocalendar()
            events.append(dict(day=day, week=f"{year}-W{week:02d}", label=label, policy=test["policy"],
                               rates={k: rows[day, label] for k, rows in rates.items()}))
    return events
