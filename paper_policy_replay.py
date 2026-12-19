"""日次確定資料だけを使い、売買代金と相場切替を各3口座で比較する。取得・発注なし。"""
import argparse
import json
from pathlib import Path

import light_study
import paper_book as book
import paper_dashboard
import paper_trio
import session_accounts as accounts
from session_features import BENCH, ratios
from session_market import regime
from session_switch import POLICY
from session_weekly_effects import weekly
from swing.bars import Bar
from swing.forward import digest
from swing.synthetic import business_dates
from team_forward import stamp
import team_inputs
import team_session

POLICIES = ("value", "switch")
MIN_VALUE = 100_000_000
MAX_WIDTH_PCT = 3


def select(firms, market, state):
    selected = {k: {} for k in POLICIES}
    for label, firm in firms.items():
        gate = firm["screen"]
        price = gate["limit"]
        if gate["status"] != "passed" or not 0 < gate["stop"] < price:
            raise ValueError("候補の初期幅が不正です")
        flags = {"value": market[firm["code"]][-1].value >= MIN_VALUE,
                 "risk": (price-gate["stop"])*100 <= price*MAX_WIDTH_PCT}
        for name, key in (("value", "value"), ("switch", POLICY[state])):
            if key and flags[key]:
                selected[name][label] = firm
    return selected


def inputs(root, home, ledger):
    for row in ledger:
        day = row["date"]
        audit, coverage, _ = light_study.inputs(root, day)
        market, _ = light_study.market(root, day, audit, coverage)
        recorded = stamp(row["recorded"])
        deadline = book.moment(row["next"], 9)
        expired = recorded >= deadline
        firms = row["firms"]
        answers = None
        if not expired:
            snapshot = team_inputs.load(home/"sessions"/day/"inputs"/(day+".json"))
            report = snapshot["report"]
            cutoff = stamp(report["cutoff"])
            if (snapshot["version"] != 4 or snapshot["date"] != day or digest(snapshot) != row["source"]
                    or not book.moment(day, 20, 15) <= cutoff <= recorded
                    or list(snapshot["labels"].items()) != [(k, f["code"]) for k,f in firms.items()]
                    or any(f["screen"] != report["rows"][k]["research"]["screen"] for k,f in firms.items())):
                raise ValueError("日次確定記録と当初の選考が異なります")
            proof = paper_dashboard.discussion(home, row)
            if proof:
                if any(not cutoff <= stamp(j["started"]) <= stamp(j["finished"]) <= recorded
                       for j in proof["logs"]):
                    raise ValueError("当日の審査時刻が一致しません")
                answers = proof["rows"]
        yield day, row["next"], market, firms, answers, expired


def compare(samples):
    paths = {name: {a: [] for a in paper_trio.ARMS} for name in POLICIES}
    trace, missing, late = [], [], []
    previous = None
    for day, tomorrow, market, firms, answers, expired in samples:
        if (previous and previous != day) or tomorrow <= day:
            raise ValueError("営業日の欠落または逆転があります")
        previous = tomorrow
        bench = market[BENCH][-25:]
        dates = [b.date for b in bench]
        if dates != sorted(set(dates)) or not dates or dates[-1] != day:
            raise ValueError("判定日までの比較ETFが必要です")
        state = regime(ratios(bench, dates)["five"])
        if expired:
            late.append(day)
        elif firms and answers is None:
            missing.append(day)
        filtered = select({} if expired else firms, market, state)
        trace.append(dict(day=day, regime=state, **{k: list(v) for k,v in filtered.items()}))
        for name, arms in paths.items():
            for arm, history in arms.items():
                account = paper_trio.advance(history[-1] if history else None, day, market)
                item = paper_trio.allocate(arm, account, day, filtered[name], answers, market)
                history.append(dict(item, date=day, next=tomorrow))
    if not trace:
        raise ValueError("日次の確定記録がありません")
    results = {}
    for name, arms in paths.items():
        results[name] = {}
        for arm, history in arms.items():
            accounts.audit_cash(history)
            # 集計対象外の翌日は未成立と数えない。
            report = accounts.report([*history[:-1], dict(history[-1], next=None)])
            report["weeks"] = weekly(history, report)
            report["pending"] = bool(history[-1]["order"])
            if report["submitted"] != report["trades"] + report["active"] + report["unfilled"] + report["pending"]:
                raise ValueError("仮注文と決済・未成立・保有の内訳が一致しません")
            results[name][arm] = report
    return dict(stage="retrospective", model_calls=0, days=trace, accounts=results,
                expired=late, missing_answers=missing)


def demo():
    dates = business_dates("2026-02-02", 29)
    def bar(day, code, o, h, low, c):
        return Bar(day, code, o, h, low, c, 2_000_000, c*2_000_000, o, h, low, c, 2_000_000)
    etf = [bar(d, BENCH, x, x+1, x-1, x) for d,x in zip(dates, [100]*24+[102,98,100,102])]
    stock = []
    for i, prices in enumerate([(99,103,97,100), (100,104,98,103), (88,99,85,98), (110,115,101,109)], 24):
        stock.append(bar(dates[i], "33330", *prices))
        # 3日目も売買代金だけの口座には候補が残る。
        gate = dict(status="passed", limit=prices[-1], stop=prices[-1]-10, width=10, shares=100)
        firms = {"S01": dict(code="33330", name="架空", screen=gate)}
        answers = {"S01": {"分析": {"評価": "保留"}, "統括": {"評価": "候補"}}}
        yield dates[i], dates[i+1], {BENCH: etf[:i+1], "33330": stock.copy()}, firms, answers, False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--home", type=Path)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--start")
    args = parser.parse_args(argv)
    try:
        if args.demo:
            if args.home or args.root or args.start:
                parser.error("架空例と実測は併用できません")
            result = dict(compare(demo()), stage="synthetic")
        else:
            if not (args.home and args.root and args.start):
                parser.error("--home --root --start が必要です")
            rows = [r for r in book.history(args.home, args.start) if "alternatives" in r]
            result = dict(compare(inputs(args.root, args.home, rows)), journal=digest(rows))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, KeyError, TypeError, IndexError, OSError, OverflowError, team_session.Pending) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
