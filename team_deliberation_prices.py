"""実測で全論点の質問と応答を読んだ統括を、当初と同じ日足で照合する。"""
from __future__ import annotations

import argparse
from datetime import datetime
import math

from swing.forward import JST, digest
import team_deliberation_forward as guard
import team_deliberation_score as score
import team_forward as forward
import team_prices as prices


def on_day(reg, record, horizon, current):
    first = reg["scheduled"][0]
    last = reg["scheduled"][horizon-1]
    base = dict(first=first, last=last, status=current["status"])
    if current["last"] != last:
        raise ValueError("当初の比較の営業日と異なります")
    if current["status"] in ("not_due", "awaiting_data"):
        if "companies" in current:
            raise ValueError("未到来・未受信の期間に価格があります")
        return base
    if (current["status"] not in ("measured", "partial") or current["registration"] != reg["checksum"]
            or current["date"] != reg["date"] or current["horizon"] != horizon or current["first"] != first
            or set(current["companies"]) != set(reg["initial"]["rows"])):
        raise ValueError("当初の期間または会社と異なります")
    benchmark = current["benchmark_pct"]
    changes = {k: v.get("pct") for k, v in current["companies"].items()}
    if (not math.isfinite(benchmark) or any(v is not None and not math.isfinite(v) for v in changes.values())
            or (current["status"] == "partial") != (None in changes.values())):
        raise ValueError("欠測の表示と価格が一致しません")
    if any(prices.aggregate([k], changes, benchmark) != item for k, item in current["companies"].items()):
        raise ValueError("銘柄と比較ETFを再現できません")
    groups = {}
    for name, members in record["selected"].items():
        if len(set(members)) != len(members) or not set(members) <= set(changes):
            raise ValueError("統括の追跡先と価格が一致しません")
        groups[name] = prices.aggregate(members, changes, benchmark)
    orig = prices.groups(reg["initial"])
    for arm, key in (("single", "single_追跡"), ("registered_lead", "lead_追跡"), ("all", "all")):
        item = prices.aggregate(orig[key], changes, benchmark)
        if current["groups"][key] != item:
            raise ValueError("当初の追跡先と価格を再現できません")
        groups[arm] = item
    if not record["revised"] and set(groups["original"]["members"]) != set(groups["registered_lead"]["members"]):
        raise ValueError("当初の統括の追跡先に差があります")
    row = dict(base, companies=changes, benchmark=benchmark, groups=groups, pairs={})
    if current["status"] == "partial":
        return row
    if not record["compared"]:
        return dict(row, status="no_dialogue")
    for name, (a, b) in score.PAIRS.items():
        diff = score.point(row, a, b)
        row["pairs"][name] = dict(added=diff["added"], removed=diff["removed"],
                                  measured=None if diff["cash"] else diff["difference"],
                                  with_cash=diff["difference"])
    return row

def evaluate(root, ledger, args, clock, *, observe=None):
    reg, record, _, result, snapshot = guard.verify(root, ledger, args)
    now = clock()
    finished = forward.stamp(record["finished"])
    if (not now.tzinfo or now < finished or (not args.supplement and
            ("frozen_at" not in record or record["revised"] or now < forward.stamp(record["frozen_at"])))):
        raise ValueError("検査の完了時刻と事前登録の条件を確認してください")
    frozen, actual = prices.evaluate(root, ledger, reg["date"], lambda: now, observe=observe)
    if (digest(frozen) != digest(reg) or record["registration"] != reg["checksum"]
            or set(actual) != set(forward.HORIZONS) or digest(result) != record["result"]):
        raise ValueError("当初の価格に対応する統括の記録が異なります")
    rows = {str(n): on_day(reg, record, n, actual[n]) for n in forward.HORIZONS}
    summary = dict(date=reg["date"], primary=record["policy"]["primary"], orders=False,
                   registration=digest(record), prices=digest(actual), supplemental=args.supplement,
                   late=finished >= forward.stamp(reg["deadline"]), revised=record["revised"], horizons=rows)
    return dict(summary, checksum=digest(summary)), reg, record, result, snapshot


def arguments(parser):
    guard.options(parser)
    parser.add_argument("--supplement", action="store_true")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    args = parser.parse_args(argv)
    if args.revised and not args.supplement:
        parser.error("入力の版が異なる場合は補足を指定してください")
    report, _, info, *_ = evaluate(guard.root_dir(), forward.ledger_path(), args, lambda: datetime.now(JST))
    print("事前登録に含めない参考照合" if args.supplement else "寄り付き前に登録済み",
          report["date"], "検査完了", info["finished"], "期限", info["deadline"])
    for period, row in report["horizons"].items():
        print(period, "営業日目", row["last"], row["status"])
        if "groups" not in row:
            continue
        for k in ("single", "registered_lead", "original", "questions", "dialogue", "all"):
            if k in row["groups"]:
                group = row["groups"][k]
                print(k, group["members"], group.get("pct", group["status"]))
        print("比較ETF", row["benchmark"])
        for key in ("primary", "again", "reverse"):
            if key in row["pairs"]:
                pair = row["pairs"][key]
                print(key, "平均差", pair["measured"], "現金待機も含む", pair["with_cash"])
    print("追加発注・AI実行なし。初回の統括の優先は変更しません")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
