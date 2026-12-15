"""事後研究用。週次赤字の原因と、判明した見送りの成績を別々に集計する。"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from statistics import mean

from weekly_review import command, review

EPS = 1e-6


def missed_stats(rows):
    by_day = defaultdict(list)
    for row in rows:
        by_day[row["signal"]].append(row["excess"])
    return dict(count=len(rows), days=len(by_day),
                beat_etf=sum(r["excess"] > 0 for r in rows),
                positive_and_beat=sum(r["stock"] > 0 and r["excess"] > 0 for r in rows),
                day_mean_excess=mean(mean(v) for v in by_day.values()))


def ledger(account):
    pending = Counter()
    weeks = {}
    for key, row in account["weeks"].items():
        net = row["net"]
        losses = {c: v for c, v in row["by_code"].items() if v < 0}
        gains = sum(v for v in row["by_code"].values() if v > 0)
        if not math.isclose(sum(losses.values()) + gains, net, abs_tol=EPS):
            raise ValueError("銘柄別の損益と週次損益が異なります")
        cause = None
        if net < -EPS:
            cause = "price" if row["gross"] < -EPS else "fees"

        # 未成立は翌営業日に判明。5営業日後の評価は必ず判明週に置く。
        new = Counter(row["skipped"])
        if row["unfilled"]:
            new["指値未成立"] += row["unfilled"]
        pending.update(new)
        matured = defaultdict(list)
        for item in row["opportunities"]:
            reason = item["reason"]
            if pending[reason] <= 0:
                raise ValueError("評価済み件数が見送り件数を超えています")
            pending[reason] -= 1
            matured[reason].append(item)
        weeks[key] = dict(first=row["first"], last=row["last"], fills=row["fills"], exits=row["exits"],
                          net=net, gross=row["gross"], fees=row["fees"], loss_cause=cause,
                          losses=losses, gains=gains, new=dict(new), pending=dict(+pending),
                          matured={k: missed_stats(v) for k, v in matured.items()})
    if not math.isclose(sum(r["net"] for r in weeks.values()), account["pnl"], abs_tol=EPS):
        raise ValueError("週次損益と期間損益が異なります")
    causes = Counter(r["loss_cause"] for r in weeks.values())
    return dict(pnl=account["pnl"], price_loss_weeks=causes["price"],
                fee_loss_weeks=causes["fees"], weeks=weeks)


def diagnose(market, start, end):
    source = review(market, start, end)
    return dict(source, paths={order: {name: ledger(a) for name, a in accounts.items()}
                               for order, accounts in source["paths"].items()})


def main(argv=None):
    result = command(diagnose, __doc__, argv)
    for order, accounts in result["paths"].items():
        for name, row in accounts.items():
            weeks = list(row["weeks"].values())
            done = sum(v["count"] for w in weeks for v in w["matured"].values())
            print(order, name, "費用前から赤字", row["price_loss_weeks"], "週、費用で赤字",
                  row["fee_loss_weeks"], "週、見送り・未成立の評価済", done,
                  "件、期末未評価", sum(weeks[-1]["pending"].values()), "件")


if __name__ == "__main__":
    main()
