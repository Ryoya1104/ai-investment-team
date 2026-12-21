"""20営業日の採点後に、費用増による余力・後続注文の違いを独立した口座で再生する。"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
import json
from math import isclose
from multiprocessing import get_context
from pathlib import Path

import light_study
import paper_book as book
from paper_policy_attribution import verified
from paper_policy_cost import adjust
import paper_policy_replay as replay
from session_accounts import assumptions
from session_weekly_effects import contrast
from swing.forward import JST, digest
from team_session import Pending


def material(args, now):
    values = args.root, args.home, args.out, args.start, args.sha
    if args.demo:
        if any(values):
            raise ValueError("架空例と採点資料は併用できません")
        samples = list(replay.demo())
        return replay.compare(samples), samples
    if not all(values):
        raise ValueError("採点時と同じ資料・指紋が必要です")
    report, rows = verified(args, now)
    samples, codes = [], set()
    # 全市場を20日分保持せず、当日までに審査対象になった会社だけを残す。
    for day, tomorrow, market, firms, answers, expired in replay.inputs(args.root, args.home, rows):
        codes.update(f["code"] for f in firms.values())
        quotes = {k: market[k][-len(rows):] for k in codes if k in market}
        quotes[replay.BENCH] = market[replay.BENCH][-25:]
        samples.append((day, tomorrow, quotes, firms, answers, expired))
    if [light_study.inputs(args.root, r["date"])[2] for r in rows] != report["audits"]:
        raise ValueError("再生中に照合資料が変わりました")
    return report, samples


def _rerun(samples, fee_bps, path):
    # 過去検証用の仮条件は専用の子プロセスでだけ使う。
    with assumptions(fee_bps=fee_bps, path=path):
        return replay.compare(samples)


def changed(before, after, field):
    def index(account):
        return {o[field]: o["code"] for o in account["orders"] if field in o}
    old, new = index(before), index(after)
    return sorted(d for d in old.keys() | new.keys() if old.get(d) != new.get(d))


def path_account(low, high):
    def exits(account):
        return {(o["signal"], o["code"]): (o.get("sold"), o.get("sell"))
                for o in account["orders"] if "fill" in o}

    a, b = exits(low), exits(high)
    # 共通の買いだけで決済差を数える。後続の買い自体の変化は別掲。
    signals = sorted(key[0] for key in a.keys() & b.keys() if a[key] != b[key])
    return dict(low_net=low["net"], high_net=high["net"],
                low_drawdown_pct=low["drawdown"], high_drawdown_pct=high["drawdown"],
                reversed=low["net"] * high["net"] < 0, exit_changes=signals,
                order_changes=changed(low, high, "signal"), fill_changes=changed(low, high, "fill"))


def path_report(low, high):
    if any(low[k] != high[k] for k in ("days", "expired", "missing_answers")):
        raise ValueError("日中の順序以外の審査条件が一致しません")
    limited = bool(low["expired"] or low["missing_answers"])

    def pair(p, q, arm):
        a, b = (contrast(r["accounts"][p]["lead"], r["accounts"][q][arm]) for r in (low, high))
        comparable = not limited and a["status"] == b["status"] == "compared"
        return dict(low_delta=a["delta"], high_delta=b["delta"],
                    low_status=a["status"], high_status=b["status"],
                    reversed=a["delta"] * b["delta"] < 0 if comparable else None)

    results = {p: {a: path_account(wallet, high["accounts"][p][a]) for a, wallet in group.items()}
               for p, group in low["accounts"].items()}
    return dict(accounts=results, primary=pair("switch", "value", "lead"),
                secondary={p: {a: pair(p, p, a) for a in ("single", "rule")} for p in results})


def account_diff(before, after, extra):
    fixed = adjust(before, extra, 0)["net_yen"]
    orders, fills = changed(before, after, "signal"), changed(before, after, "fill")
    # 日々の残高は小数5桁に丸める。約定不変なら通算の現金検算と同じ許容差を使う。
    if not fills and not isclose(fixed, after["net"], abs_tol=.001, rel_tol=0):
        raise ValueError("同じ約定の費用再計算が一致しません")
    return dict(original_net=before["net"], fixed_net=fixed, rerun_net=after["net"],
                path_delta=round(after["net"]-fixed, 5) if fills else 0, order_changes=orders, fill_changes=fills,
                fees=after["fees"], drawdown_pct=after["drawdown"], pending=after["pending"],
                active=after["active"], unfilled=after["unfilled"], trades=after["trades"])


def analyze(report, samples, fee_bps, *, paths=False):
    base = book.RULES["fee_bps"]
    if type(fee_bps) is not int or not base <= fee_bps <= 10000:
        raise ValueError("片道の総費用は元の費用以上、10000bp以下の整数で指定してください")
    check = replay.compare(samples)
    if any(digest(check[k]) != digest(report[k]) for k in ("accounts", "days", "expired", "missing_answers")):
        raise ValueError("元の6口座を再現できません")
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
        scenario = pool.submit(_rerun, samples, fee_bps, book.RULES["path"]).result()
        if paths:
            if book.RULES["path"] != "low_first":
                raise ValueError("元の安値先行条件を確認してください")
            comparisons = {}
            # 同じ総費用の指定では高値先行も1回だけ再生する。
            for rate, low in {base: check, fee_bps: scenario}.items():
                high = pool.submit(_rerun, samples, rate, "high_first").result()
                comparisons[str(rate)] = path_report(low, high)
    if scenario["days"] != check["days"]:
        raise ValueError("比較条件の対象が変わりました")
    accounts = scenario["accounts"]
    changes = {p: {a: account_diff(report["accounts"][p][a], wallet, fee_bps-base)
                   for a, wallet in group.items()} for p, group in accounts.items()}
    result = dict(stage="post_score" if "lock_sha" in report else "synthetic",
                source=digest(report), model_calls=0, base_bps=base, fee_bps=fee_bps,
                incomplete_coverage=bool(report["expired"] or report["missing_answers"]),
                accounts=changes, primary=contrast(accounts["switch"]["lead"], accounts["value"]["lead"]),
                secondary={p: {a: contrast(g["lead"], g[a]) for a in ("single", "rule")}
                           for p, g in accounts.items()})
    if paths:
        result["paths"] = comparisons
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path)
    parser.add_argument("--start")
    parser.add_argument("--sha")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--fee-bps", type=int, required=True, help="片道の総費用（bp）")
    parser.add_argument("--paths", action="store_true", help="元の費用と仮費用で高値先行も再生")
    args = parser.parse_args(argv)
    try:
        report, samples = material(args, datetime.now(JST))
        print(json.dumps(analyze(report, samples, args.fee_bps, paths=args.paths), allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, Pending, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
