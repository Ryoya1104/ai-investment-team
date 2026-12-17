"""各日の公表情報を照合し、手数料込みの仮条件を満たす上位を匿名化。"""
import argparse
from collections import defaultdict, Counter
from datetime import date, datetime, time
import hashlib
from pathlib import Path

from earnings_study import read
import paper_book as book
import paper_selection
import session_prices as prices
from swing.forward import digest, JST
import team_exchange as ex
from team_inputs import private_folder
import team_monthly_dates as dates
import team_monthly_filings as filings

CUTOFF = time(20, 15)


def load_reports(work, prices_data):
    bulk = work/"bulk"
    hashes = read(bulk/"hashes.json")
    files = read(bulk/"catalog.json")["files"]
    if hashes.keys() != files.keys():
        raise ValueError("一括取得が未完了です")
    pick = {c for packet in prices_data["packets"].values()
            for c, item in packet["candidates"].items() if item["screen"]["status"]=="passed"}
    schedules, results = defaultdict(list), defaultdict(list)
    found = defaultdict(set)
    received = datetime.fromtimestamp((bulk/"hashes.json").stat().st_mtime, JST).isoformat()
    for key, check in hashes.items():
        f = bulk/key.split("/")[-1]
        if hashlib.sha256(f.read_bytes()).hexdigest()!=check:
            raise ValueError("一括取得資料の変更を確認しました")
        if key.startswith("equities/"):
            if prices_data["warm"].get(f.name) != check:
                raise ValueError("冒頭の日足と対象会社の照合値が異なります")
            continue
        schedule = key.startswith("fins/earnings-date/")
        target = schedules if schedule else results
        prefix = f.name.split("_")[-1].split(".")[0]
        found[schedule].add(prefix)
        for record in prices.csv_rows(f):
            code = record["Code"]
            if code in pick:
                published = record["PubDate" if schedule else "DiscDate"]
                if not published.replace("-", "").startswith(prefix):
                    raise ValueError("開示月と対象ファイルが一致しません")
                target[code].append(record)
    for schedule in (True, False):
        months = {f"{y}{m:02}" for y in range(2024 if schedule else 2023, 2027)
                  for m in range(1,13) if (y,m)<(2026,12)}
        if not months <= found[schedule] or not all(
                d[:7]!="2026-12" or d.replace("-","") in found[schedule] for d in prices_data["packets"]):
            raise ValueError("予定と決算履歴に不足があります")
    return results, schedules, received, digest(hashes)


def record(code, rows, received):
    return dict(code=code, rows=rows, status="observed" if rows else "empty", received=received)


def screen_one(d, code, price, actual, plans):
    gate = price["screen"]
    if gate["status"]!="passed":
        return gate["status"], None
    if book.funding_issue(book.balance(book.RULES["capital"]),gate["limit"],gate["stop"]):
        return "fee", None
    signals, gaps, info = filings.observations(d, code, actual, cutoff_time=CUTOFF)
    schedule = dates.calendar(d, code, info["summary"], plans, cutoff_time=CUTOFF)
    if not schedule["next"]:
        return schedule["status"], None
    when = schedule["next"]
    if (date.fromisoformat(when["SchDate"])-date.fromisoformat(d)).days <= book.RULES["earnings_days"]:
        return "near", None
    signs = {**price["signs"], **signals}
    row = dict(research=dict(signals=signs, screen=gate, missing=gaps))
    details = {"S01":info["notes"]} if info["notes"] else {}
    cases = ex.public_cases({"S01":row}, include_flat=True, defer_rebound=True)
    case = ex.financial_cases(cases,details)["S01"]
    points, _ = paper_selection.score(signs)
    return "passed", dict(code=code, name=price["name"], score=points, screen=gate,
                          loss=round((gate["limit"]-gate["stop"])*book.RULES["shares"],4),
                          scheduled=when["SchDate"], published=when["PubDate"], case=case)


def prepare(work):
    data = prices.checked(work/"prices.json")
    financial, calendar, received, archive = load_reports(work, data)
    sessions, cases, reasons = {}, {}, Counter()
    for d, packet in data["packets"].items():
        eligible = []
        for code, item in packet["candidates"].items():
            status, selected = screen_one(d, code, item, record(code,financial[code],received),
                                          record(code,calendar[code],received))
            reasons[status] += 1
            if selected:
                eligible.append(selected)
        rows = []
        for candidate in paper_selection.rank(eligible):
            if not candidate.get("label"):
                continue
            case = candidate.pop("case")
            key = digest(case)
            cases[key] = case
            rows.append(dict(candidate, evidence=key))
        sessions[d] = rows
    payload = dict(calendar=list(sessions), periods=sessions, cases=cases, archive=archive,
                   prices=digest(data), cutoff=CUTOFF.isoformat(), reasons=dict(reasons))
    prices.lock(work/"pool.json",payload)
    print(len(sessions),len(cases),sum(map(len,sessions.values())),dict(reasons),flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    prepare(private_folder(args.out))
