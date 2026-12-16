"""決算サマリーの受信版から、候補の直近の企業開示を抽出する。通信・AI呼び出しなし。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta

import light_changes
import light_finance
import light_links
from light_fins import local, stamp_id
from light_results import document, release
from light_roster import read_snapshot
from light_windows import root_dir
from swing.forward import JST, digest

WINDOW = 7
TITLES = {"statement": "決算短信", "guidance": "業績予想修正",
          "dividend": "配当予想修正", "other": "その他・種類未確認"}


def category(row):
    name = row.get("DocType")
    if isinstance(name, str) and "FinancialStatements" in name:
        return "statement"
    if name == "EarnForecastRevision":
        return "guidance"
    if name == "DividendForecastRevision":
        return "dividend"
    return "other"


def describe(row, entry, forecast):
    kind = category(row)
    fact = TITLES[kind] + "の公表を確認"
    risk = "決算サマリーのみ。発表の背景・一時的要因は本文未確認。"
    current = entry.get("current")
    if kind == "statement" and current and document(current) == document(row):
        if entry["status"] == "linked" and current["OP"] is not None:
            fact = f'{current["CurPerSt"]}〜{current["CurPerEn"]}の営業利益は{current["OP"]:,}円'
    if kind == "guidance":
        risk = "業績予想の修正理由・継続性と実現可能性は未確認。"
        if forecast.get("status") == "reported" and forecast["source"] == document(row):
            fact = f'{forecast["end"]}期の通期営業利益予想は{forecast["op"]:,}円'
            if "delta" in forecast:
                fact += f'。前回予想との差は{forecast["delta"]:+,}円'
    if kind == "dividend":
        risk = "配当額の増減・特別配当の有無は本文未確認。"
    return dict(kind=kind, headline=TITLES[kind], fact=fact, risk=risk)


def build(root, record):
    day = record["date"]
    first = (date.fromisoformat(day) - timedelta(days=WINDOW - 1)).isoformat()
    at = local(datetime.fromisoformat(record["reviewed"]))
    daily = light_changes.daily_rows(root, record)
    market = None if daily is None else dict(Counter(map(category, daily)))
    entries = {}
    for entry in record["entries"]:
        code = entry["code"]
        rows = light_changes.received_rows(root, day, record, entry) if daily is not None else None
        if rows is None:
            reason = "day_unconfirmed" if daily is None else entry["status"]
            entries[code] = dict(status="held", reason=reason, events=[])
            continue
        received = local(datetime.fromisoformat(entry["received"]))
        forecast = (light_finance.facts(rows, entry)["outlook"] if entry["status"] == "linked" else {})
        events = []
        for row in sorted(rows, key=lambda r: (*release(r), r["DiscNo"]), reverse=True):
            if not first <= row["DiscDate"] <= day:
                continue
            published = datetime.fromisoformat("T".join(release(row))).replace(tzinfo=JST)
            if not published <= received <= at:
                raise ValueError("開示時刻・受信時刻・照合時刻の順序が不正です")
            events.append(dict(number=row["DiscNo"], published=published.isoformat(), received=received.isoformat(),
                               source_sha256=digest(row), **describe(row, entry, forecast)))
        entries[code] = dict(status="observed" if events else "no_recent", events=events)
    return dict(date=day, since=first, reviewed=record["reviewed"], links_sha256=digest(record),
                source="J-Quants /fins/summary", schema=1, market=market, entries=entries, model_calls=0)


def summary(data):
    rows = list(data["entries"].values())
    return dict(sha256=digest(data), hits=sum(r["status"] == "observed" for r in rows),
                held=sum(r["status"] == "held" for r in rows), events=sum(len(r["events"]) for r in rows))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    args = parser.parse_args(argv)
    root, day = root_dir(), args.date.isoformat()
    path = max((root / "links" / day).glob(f"*/{day}.json"), default=None)
    if not path:
        parser.error("対象日の候補照合がありません")
    record, _ = read_snapshot(path, day)
    at = record["reviewed"]
    if stamp_id(datetime.fromisoformat(at)) != path.parent.name:
        parser.error("照合時刻が一致しません")
    data = build(root, light_links.read(root, day, at, record["checksum"]))
    info = summary(data)
    print(data["since"], "〜", day, f'候補の決算関連開示 {info["hits"]}社 {info["events"]}件　'
          f'未確認 {info["held"]}社　一般ニュース対象外　AI送信・発注なし')


if __name__ == "__main__":
    main()
