"""保有した営業日の引け後に出た決算短信を、次の寄り付き前の保存版だけで照合する。"""
from datetime import timedelta

import light_fins
import light_results
from paper_book import moment
from paper_weekly import same
from swing.forward import digest
from team_monthly_filings import published

GROUPS = ("reported", "not_found", "unverified", "no_night")


def summarize(orders):
    closed = [r for r in orders if r["status"] == "closed"]
    return dict(orders=len(orders), closed=len(closed), losses=sum(r["net"] < 0 for r in closed),
                net=round(sum(r["net"] for r in orders), 5),
                multiple=sum(len(r["events"]) > 1 for r in orders),
                gaps=sum("shortfall_yen" in r for r in closed),
                shortfall_yen=round(sum(r.get("shortfall_yen", 0) for r in closed), 5),
                over_budget=sum(r["over_budget"] for r in closed),
                excess_yen=round(sum(r["excess_yen"] for r in closed), 5))


def inspect(root, risk, samples):
    days = [s[0] for s in samples]
    firms = {s[0]: s[3] for s in samples}
    receipts = {}

    def available(i):
        day = days[i]
        if day not in receipts:
            limit = moment(days[i+1], 9) - timedelta(microseconds=1)
            receipts[day] = light_fins.as_of(root, day, limit) if root else None
        return receipts[day]

    def classify(order):
        code = firms[order["signal"]][order["label"]]["code"]
        first = days.index(order["fill"])
        end = days.index(order["sold"] or days[-1])
        events, missing = [], []
        for i in range(first, end):
            day = days[i]
            record = available(i)
            if not record or record["status"] != "observed":
                missing.append(day)
                continue
            for row in sorted(record["rows"], key=light_results.release):
                if row["Code"] != code or published(row) < moment(day, 15, 30):
                    continue
                if not row.get("DocType"):
                    raise ValueError("引け後の開示種別を照合できません")
                if "FinancialStatements" not in row["DocType"]:
                    continue
                light_results.check_period(row)
                events.append(dict(day=day, time=row["DiscTime"], quarter=row["CurPerType"],
                                   period=row["CurPerEn"]))
        if first == end:
            group = "no_night"
        elif missing:
            group = "unverified"
        else:
            group = "reported" if events else "not_found"
        before_gap = None
        if "shortfall_yen" in order and days[end-1] not in missing:
            before_gap = any(e["day"] == days[end-1] for e in events)
        return dict(order, group=group, events=events, missing=missing, before_gap=before_gap)

    def breakdown(account):
        orders = [classify(r) for r in account["orders"] if r["fill"]]
        groups = {k: summarize([r for r in orders if r["group"] == k]) for k in GROUPS}
        for key in ("net", "closed", "losses", "gaps", "shortfall_yen", "over_budget", "excess_yen"):
            same(sum(g[key] for g in groups.values()), account["total"][key])
        return dict(groups=groups, orders=orders)

    accounts = {p: {a: breakdown(wallet) for a, wallet in group.items()}
                for p, group in risk["accounts"].items()}
    return dict(accounts=accounts, receipts_sha=digest(receipts),
                unverified_days=sorted(d for d, r in receipts.items() if not r or r["status"] != "observed"))
