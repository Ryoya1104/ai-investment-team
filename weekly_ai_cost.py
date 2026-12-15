"""保存済み週次比較の経路別差額に仮の期間AI費を一度だけ反映する。読み取り専用。"""
from __future__ import annotations

import argparse
import json
import math
import re
from datetime import date
from pathlib import Path

from earnings_study import read
from swing.forward import COSTS, digest
from weekly_hypotheses import STATES


def count(value, total):
    if type(value) is not int or not 0 <= value <= total:
        raise ValueError("経路数が不正です")
    return value


def finite(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("有限の数値が必要です")
    return value


def contrast(report, control, paths, cost):
    accounts = report["accounts"]
    selected = accounts["selected"]
    diff = selected["comparison"] if control == "base" else report["versus_mechanical"]
    changed = count(report["selected_changes"][control]["fills"]["paths"], paths)
    missing = selected["profit"] is None or accounts[control]["profit"] is None
    if missing:
        if diff["status"] != "no_fills" or not count(diff["missing"], paths):
            raise ValueError("無約定経路の記録が一致しません")
        return dict(status="no_fills", changed_paths=changed, before_yen=None, after_yen=None)
    finite(selected["profit"])
    finite(accounts[control]["profit"])
    if (diff["status"] not in ("hold", "retest", "no_change")
            or sum(count(diff[k], paths) for k in ("better", "worse", "tied")) != paths):
        raise ValueError("差額比較の経路数が一致しません")
    delta = finite(diff["delta"])
    if diff["better"] + diff["worse"] > changed:
        raise ValueError("約定差のある経路より損益差のある経路が多くなっています")
    if not changed and (abs(delta) > 1e-6 or diff["tied"] != paths):
        raise ValueError("約定差がないのに損益が異なります")
    return dict(status="compared" if changed else "identical_fills", changed_paths=changed,
                before_yen=delta, after_yen=finite(delta - cost))


def analyze(doc, ai_yen, lock_sha=None):
    if finite(ai_yen) < 0:
        raise ValueError("AI費は0円以上で指定してください")
    paths = doc["paths"]
    if (type(paths) is not int or paths < 1 or doc["model_calls"] != 0
            or date.fromisoformat(doc["start"]) > date.fromisoformat(doc["date"])):
        raise ValueError("週次比較の経路数、呼び出し数、期間を確認してください")
    if doc["stage"] == "completed_research":
        if (not lock_sha or not re.fullmatch("[0-9a-fA-F]{64}", lock_sha)
                or doc["lock_sha"] != lock_sha.lower()):
            raise ValueError("事前固定時の SHA-256 と結果の照合が必要です")
        report = doc["weekly"]
        if report["accounts"]["base"] != doc["peers"]["accounts"]["base"]:
            raise ValueError("研究間で対照が一致しません")
    elif doc["stage"] == "retrospective" and lock_sha is None:
        if doc["reused"] != len(STATES) or doc["bps"] != COSTS.slippage_bps:
            raise ValueError("再利用した回答数または売買費用が異なります")
        report = doc
    else:
        raise ValueError("週次の事後比較か採点完了後の研究結果が必要です")

    mechanical = contrast(report, "mechanical", paths, ai_yen)
    base = contrast(report, "base", paths, ai_yen)
    if doc["stage"] == "completed_research" and doc["primary"] != mechanical["status"]:
        raise ValueError("主比較の判定が一致しません")
    # 全経路に同じ定額を引く場合だけ、中央値から直接控除できる。
    limit = None
    if mechanical["status"] == base["status"] == "compared":
        gap = min(mechanical["before_yen"], base["before_yen"])
        if gap > 0:
            limit = gap
    return dict(stage="cost_sensitivity", source_stage=doc["stage"], source=digest(doc),
                start=doc["start"], date=doc["date"], paths=paths, model_calls=0, ai_yen=ai_yen,
                mechanical=mechanical, base=base, joint_break_even_yen=limit)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    parser.add_argument("--ai-yen", type=float, required=True, help="期間全体に対する仮の追加費用（円）")
    parser.add_argument("--lock-sha", help="採点済み週次研究の事前固定時の SHA-256")
    args = parser.parse_args(argv)
    try:
        result = analyze(read(args.result), args.ai_yen, args.lock_sha)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (KeyError, TypeError, OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
