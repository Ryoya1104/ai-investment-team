"""採点済みの約定を固定し、売買費用の上乗せと仮の期間AI費への感度を比較する。"""
import argparse
from collections import defaultdict
from datetime import datetime
import json
import math
from pathlib import Path

import paper_book as book
from paper_policy_attribution import verified
import paper_policy_replay as replay
from paper_weekly import same
from session_weekly_effects import contrast
from swing.forward import JST, digest
from team_session import Pending


def adjust(account, extra_bps, ai_yen):
    # 日ごとの実際の模擬約定だけを対象にする。保有中の売却費は仮定しない。
    volume = defaultdict(float)
    for order in account["orders"]:
        for day, price in (("fill", "buy"), ("sold", "sell")):
            if day in order:
                volume[order[day]] += book.cost(order[price])[0]
    total = 0
    peak = book.RULES["capital"]
    worst = 0
    for row in account["days"]:
        total += volume.pop(row["day"], 0)
        extra = total * extra_bps / 10000
        # 日ごとの課金時刻は仮定せず、AI費は期末に一度だけ差し引く。
        equity = row["equity"] - extra
        if row is account["days"][-1]:
            equity -= ai_yen
        peak = max(peak, equity)
        worst = max(worst, 1-equity/peak)
    if volume:
        raise ValueError("期間外の約定があります")
    same(total * book.RULES["fee_bps"] / 10000, account["fees"])
    same(account["days"][-1]["equity"]-book.RULES["capital"], account["net"])
    if not math.isfinite(equity):
        raise ValueError("費用を確認してください")
    return dict(turnover_yen=round(total, 5), original_fee_yen=account["fees"],
                extra_yen=round(extra, 5), ai_yen=ai_yen,
                net_yen=round(equity-book.RULES["capital"], 5),
                drawdown_pct=round(worst*100, 3))


def analyze(report, extra_bps, single_yen, lead_yen):
    prices = dict(rule=0, single=single_yen, lead=lead_yen)
    if any(not math.isfinite(n) or n < 0 for n in (extra_bps, single_yen, lead_yen)):
        raise ValueError("仮費用には0以上の有限値が必要です")
    limited = bool(report["expired"] or report["missing_answers"])
    source = report["accounts"]
    accounts = {p: {a: adjust(group[a], extra_bps, fee) for a, fee in prices.items()}
                for p, group in source.items()}

    def compare(policy, control, arm):
        a, b = accounts[policy]["lead"], accounts[control][arm]
        diff = contrast(source[policy]["lead"], source[control][arm])
        trading = round(diff["delta"] - a["extra_yen"] + b["extra_yen"], 5)
        ai = a["ai_yen"] - b["ai_yen"]
        net = round(a["net_yen"] - b["net_yen"], 5)
        same(trading-ai, net)
        result = dict(status=diff["status"], original_gap_yen=diff["delta"],
                      trading_gap_yen=trading, ai_gap_yen=ai, net_gap_yen=net,
                      drawdown_gap_pp=round(a["drawdown_pct"]-b["drawdown_pct"], 3))
        if arm != "lead":
            comparable = not limited and diff["status"] == "compared"
            result["break_even_extra_ai_yen"] = trading if comparable and trading > 0 else None
        return result

    return dict(stage="post_score" if "lock_sha" in report else "synthetic",
                source=digest(report), model_calls=0, incomplete_coverage=limited,
                extra_bps=extra_bps, accounts=accounts, primary=compare("switch", "value", "lead"),
                secondary={p: {a: compare(p, p, a) for a in ("single", "rule")} for p in source})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path)
    parser.add_argument("--start")
    parser.add_argument("--sha")
    parser.add_argument("--demo", action="store_true")
    for key in ("extra-bps", "single-yen", "lead-yen"):
        parser.add_argument("--"+key, type=float, required=True)
    args = parser.parse_args(argv)
    values = args.root, args.home, args.out, args.start, args.sha
    try:
        if args.demo:
            if any(values):
                parser.error("架空例は単独指定です")
            report = replay.compare(replay.demo())
        else:
            if not all(values):
                parser.error("採点時と同じ資料・指紋が必要です")
            report, _ = verified(args, datetime.now(JST))
        result = analyze(report, args.extra_bps, args.single_yen, args.lead_yen)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, Pending) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
