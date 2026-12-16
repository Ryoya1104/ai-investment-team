"""日足150営業日と各日の上場一覧を突き合わせる。日足も選別基準も変更しない。"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta

import light_day as daily
import light_fins
from light_windows import root_dir
from swing.dividends import unique
from swing.record_store import save_once
from swing.universe import stock_codes


def read_snapshot(path, day):
    raw = path.read_bytes()
    item = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    if item["date"] != day:
        raise ValueError("保存日が一致しません")
    return item, hashlib.sha256(raw).digest()


def roster(client, root, day, clock, min_stocks):
    path = root / "master" / f"{day}.json"
    if not path.exists():
        path = root / "roster" / path.name
    cached = path.exists()
    if cached:
        item, sha = read_snapshot(path, day)
        rows = item["rows"]
    else:
        rows = client._get("/equities/master", {"date": day})
    index = daily.index_rows(rows, day)
    stocks = stock_codes(rows)
    if (len(stocks) < min_stocks or daily.BENCHMARK_CODE in stocks
            or any(not row.get("MktNm") for row in rows)):
        raise ValueError("当時の市場区分を確認してください")
    if not cached:
        save_once(path.parent, day, dict(date=day, received=clock().isoformat(),
                                         rows=sorted(rows, key=lambda r: r["Code"])), indent=None)
        sha = hashlib.sha256(path.read_bytes()).digest()
    return set(index), stocks, sha


def audit(client, root, day, calendar, clock, min_stocks=1000):
    target = date.fromisoformat(day)
    first = (target - timedelta(days=daily.LOOKBACK - 1)).isoformat()
    days = daily.sessions([r for r in calendar if first <= r["Date"] <= day], target)
    if not days:
        raise ValueError("照合日が営業日ではありません")
    summary, summary_sha = read_snapshot(root / "coverage" / f"{day}.json", day)
    price_hash = hashlib.sha256()
    roster_hash = hashlib.sha256()
    gaps = {}
    missing = set()
    no_trade = set()
    outside = set()
    unresolved = {}
    row_count = 0
    for d in reversed(days):
        listed, stocks, master_sha = roster(client, root, d, clock, min_stocks)
        roster_hash.update(master_sha)
        if d == day:
            if summary["master_sha256"] != master_sha.hex():
                raise ValueError("対象一覧が変更されています")
            universe = stocks | {daily.BENCHMARK_CODE}
        item, sha = read_snapshot(root / "bars" / f"{d}.json", d)
        price_hash.update(sha)
        index = daily.index_rows(item["rows"], d)
        row_count += len(index)
        absent = universe - index.keys()
        empty = {c for c in universe & index.keys() if all(index[c][k] is None for k in daily.FIELDS)}
        if empty or absent:
            gaps[d] = dict(no_trade=sorted(empty), absent=sorted(absent))
        no_trade.update(empty)
        outside.update(absent - listed)
        missing.update(absent & listed)
        # その日の上場対象についても、現在の対象外を含めて検査する。
        unmatched = (stocks | (universe & listed)) - index.keys()
        if unmatched:
            unresolved[d] = sorted(unmatched)
    excluded = no_trade | outside | missing
    if (summary["prices_sha256"] != price_hash.hexdigest() or summary["gaps"] != gaps
            or len(universe) != summary["expected"] or len(universe - excluded) != summary["usable"]):
        raise ValueError("日足または件数が履歴検査と一致しません")
    result = dict(date=day, start=days[0], sessions=len(days), rows=row_count,
                  coverage_sha256=summary_sha.hex(), roster_sha256=roster_hash.hexdigest(),
                  expected=len(universe), usable=len(universe - excluded),
                  excluded=len(excluded), no_trade=sorted(no_trade),
                  outside_roster=sorted(outside), missing_listed=sorted(missing),
                  overlap=len(no_trade) + len(outside) + len(missing) - len(excluded),
                  unresolved=unresolved, status="review" if unresolved else "checked")
    save_once(root / "audit", day, result, indent=2)
    return result


def ensure(client, root, day, calendar, clock, min_stocks):
    path = root / "audit" / f"{day}.json"
    if not path.exists():
        return audit(client, root, day, calendar, clock, min_stocks)["status"]
    saved, _ = read_snapshot(path, day)
    _, sha = read_snapshot(root / "coverage" / path.name, day)
    if saved["coverage_sha256"] != sha.hex() or saved["status"] not in ("review", "checked"):
        raise ValueError("保存した照合結果を確認してください")
    return saved["status"]


def report(root, clock):
    """直近の実行とその日の診断を端末内でのみ表示する。"""
    runs = sorted((root / "runs").glob("*/start/*.json"))
    if not runs:
        return "まだ定期取得の実行記録がありません。"
    path = runs[-1].parent.parent / runs[-1].name
    if not path.exists():
        return "前回の処理は実行中または中断中です。完了記録がありません。"
    run, _ = read_snapshot(path, path.stem)
    out = [f"最終確認 {run['finished']}　API {run['calls']}回　{run['seconds']}秒"]
    events = run.get("events", [])
    if not events:
        return out[0] + ("　対象日なし" if run["status"] == "not_due" else "　取得エラー")
    day = events[0]["date"]
    out.append(f"最新の検査対象日 {day}")
    if any(e["status"] == "error" for e in events):
        out.append("取得または照合でエラー。未確認の資料は使用できません。")
    status = {e["kind"]: e["status"] for e in events if e["date"] == day}
    if status.get("roster") in ("review", "checked"):
        record, _ = read_snapshot(root / "audit" / f"{day}.json", day)
        out += [f"期間 {record['start']} 〜 {day}（{record['sessions']}営業日）",
                f"全日分がそろった銘柄 {record['usable']:,} / {record['expected']:,}（比較ETF含む）",
                f"除外 {record['excluded']:,}銘柄。以下の理由は重複あり。",
                f"  約定なしの日がある {len(record['no_trade']):,}",
                f"  当時の上場一覧にない日がある {len(record['outside_roster']):,}",
                f"  対象銘柄で一覧にあるのに行がない {len(record['missing_listed']):,}",
                f"各日の上場銘柄で要確認の行 {sum(map(len, record['unresolved'].values())):,}件"]
    if status.get("prices") == "history_shortfall":
        out.append("全日分がそろう銘柄が9割未満のため、通常の候補資料は停止中です。")
    for event in events:
        if event["date"] == day and event["kind"] == "roster" and "study" in event:
            study = event["study"]
            out.append(f"別枠の比較研究　一次候補 {study['candidates']}社、資料対象 {study['selected']}社、"
                       f"日足の担当別資料 {study['tasks']}件。AI送信なし。")
        if event["date"] == day and event["kind"] == "links":
            if "reviewed" in event:
                out.append(f"決算照合　直近実績 {event['linked']}社、前年同期が一致 {event['matched']}社。"
                           f"確認 {event['reviewed']}")
            if event["status"] != "checked":
                out.append("決算の照合が未完了の候補があります。日次レポートで理由を確認してください。")
            if "packet" in event:
                data = event["packet"]
                out.append(f"業績資料 {data['counts']['fundamental']}件 / 対象 {data['targets']}社　"
                           "3方式の入力を照合。AI未実行。")
            if "dates" in event:
                plan = event["dates"]
                out.append(f"直近発表と予定が一致 {plan['matched']}社、今後の発表予定 {plan['scheduled']}社、"
                           f"未定の公表 {plan['unset']}社、取得未確認 {plan['pending']}社。")
            elif "dates_error" in event:
                out.append("決算発表予定日を確認できませんでした。")
    if status.get("roster") == "review":
        out.append("上場一覧との不一致があります。資料の利用を保留してください。")
    filings = light_fins.as_of(root, day, clock())
    if filings:
        slot = "夕方" if filings["slot"] == "evening" else "夜間以降"
        out.append(f"決算 {len(filings['rows'])}件　{slot}に取得　{filings['received']}")
        if filings["status"] != "observed":
            out.append("最新の決算は未確認です。上記は以前の版です。")
    else:
        out.append("利用できる決算の記録はありません。")
    out.append("研究用。自動発注は行いません。")
    return "\n".join(out)


if __name__ == "__main__":
    print(report(root_dir(), lambda: datetime.now(daily.JST)))
