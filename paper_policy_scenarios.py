"""決算見送りの前後で売買費用を変えて再生し、期間AI費も含めて比較する。"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
import json
from math import isfinite
from multiprocessing import get_context
from pathlib import Path

import paper_book as book
import paper_policy_calendar as calendar
import paper_policy_cost as cost
import paper_policy_replay as replay
from paper_policy_stress import material
from paper_weekly import same
from session_accounts import assumptions
from swing.forward import JST, digest
from team_session import Pending


def validate(fee_bps, single_yen, lead_yen):
    if type(fee_bps) is not int or not book.RULES["fee_bps"] <= fee_bps <= 10000:
        raise ValueError("片道総費用は元の費用以上、10000bp以下の整数で指定してください")
    if any(type(v) not in (int, float) or not isfinite(v) or v < 0 for v in (single_yen, lead_yen)):
        raise ValueError("期間AI費は0以上の有限値で指定してください")


def _at_rate(samples, retained, excluded, labels, rate, single_yen, lead_yen):
    # 売買費用は再生時に決済・買付余力に反映済み。期間AI費だけを期末に引く。
    with assumptions(fee_bps=rate):
        before, after = replay.compare(samples), replay.compare(retained)
        # 見送りで候補がなくなっても、当初の回答不足を消さない。
        after["missing_answers"] = before["missing_answers"]
        original, filtered = (cost.analyze(r, 0, single_yen, lead_yen) for r in (before, after))
        effect = {}
        for policy, group in before["accounts"].items():
            effect[policy] = {}
            for arm, account in group.items():
                row = calendar.compare(account, after["accounts"][policy][arm], excluded, labels)
                old, new = (r["accounts"][policy][arm] for r in (original, filtered))
                same(new["net_yen"] - old["net_yen"], row["delta"])
                row.update(old_net=old["net_yen"], new_net=new["net_yen"],
                           old_drawdown_pct=old["drawdown_pct"], new_drawdown_pct=new["drawdown_pct"],
                           comparable=not original["incomplete_coverage"] and row["status"] == "compared")
                effect[policy][arm] = row
        # 個別の再生は採点原本でも架空デモでもない。出所は親の指紋に集約。
        for result in (original, filtered):
            result.pop("stage")
            result.pop("source")
        return dict(original=original, filtered=filtered, effect=effect)


def analyze(report, samples, days, fee_bps, single_yen, lead_yen):
    validate(fee_bps, single_yen, lead_yen)
    retained, excluded, labels = calendar.selection(report, samples, days)
    base = book.RULES["fee_bps"]
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
        rates = {str(rate): pool.submit(_at_rate, samples, retained, excluded, labels, rate,
                                        single_yen, lead_yen).result() for rate in sorted({base, fee_bps})}
    if rates[str(base)]["original"]["accounts"] != cost.analyze(report, 0, single_yen, lead_yen)["accounts"]:
        raise ValueError("元の6口座と費用が一致しません")
    return dict(stage="post_score" if "lock_sha" in report else "synthetic",
                source=digest(report), model_calls=0, excluded=excluded, base_bps=base,
                incomplete_coverage=bool(report["expired"] or report["missing_answers"]), rates=rates)


def arguments(parser):
    parser.add_argument("--fee-bps", type=int, required=True)
    parser.add_argument("--single-yen", type=float, required=True)
    parser.add_argument("--lead-yen", type=float, required=True)


def run(args, now):
    report, samples = material(args, now)
    days = calendar.schedule_days(args, report, samples)
    return analyze(report, samples, days, args.fee_bps, args.single_yen, args.lead_yen)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path)
    parser.add_argument("--start")
    parser.add_argument("--sha")
    parser.add_argument("--demo", action="store_true")
    arguments(parser)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(args, datetime.now(JST)), allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, Pending, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
