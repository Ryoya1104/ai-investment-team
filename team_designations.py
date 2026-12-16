"""保存された東証の指定履歴を、当初資料と分離して事後照合する。通信や発注は行わない。"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import re

from earnings_study import read
from swing.forward import JST, digest
from swing.record_store import save_once
import team_forward
import team_inputs

PREFIX = "/listing/market-alerts/supervision/"
HOME = "https://www.jpx.co.jp"+PREFIX
FILES = ["01.html", *[f"01-archives-{i:02}.html" for i in range(1, 5)]]
HEADER = ["指定年月日", "銘柄名", "コード", "市場区分（注）", "解除年月日", "内容", "備考"]
DESCRIPTIONS = {"監理銘柄（確認中）指定": "checking", "監理銘柄（審査中）指定": "review",
                "上場廃止の決定・整理銘柄指定": "delisting"}
LABELS = {"checking": "監理（確認中）", "review": "監理（審査中）", "delisting": "整理指定の記録",
          "same_day": "同日のため時刻不明", "released": "以前の監理は解除済み", "none": "対象履歴に該当なし"}
ALERTS = ("checking", "review", "delisting")


class HistoryPage(HTMLParser):
    """対象の年と表構造を検査。備考欄の文章やリンクを入力にしない。"""

    def __init__(self):
        super().__init__()
        self.selected, self.headers, self.lines = [], [], []
        self.tables = 0
        self.table = False
        self.row = self.cell = self.option = None
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == "option" and "selected" in dict(attrs):
            self.option = dict(attrs).get("value")
            self.text = []
        elif tag == "table":
            self.tables += 1
            self.table = True
        elif self.table and tag == "tr":
            if self.row is not None:
                raise ValueError("指定履歴の行が重なっています")
            self.row = []
        elif self.table and tag in ("td", "th"):
            if self.cell is not None or self.row is None:
                raise ValueError("指定履歴の表が異なります")
            self.cell, self.text = tag, []

    def handle_data(self, data):
        if self.option is not None or self.cell:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "option" and self.option is not None:
            self.selected.append((self.option, "".join(self.text).strip()))
            self.option = None
        elif self.table and tag in ("td", "th"):
            if self.cell != tag or self.row is None:
                raise ValueError("指定履歴の列が異なります")
            self.row.append((self.cell, "".join(self.text).strip()))
            self.cell = None
        elif self.table and tag == "tr":
            if self.cell is not None or not self.row or len({t for t, _ in self.row}) != 1:
                raise ValueError("不完全な指定履歴です")
            target = self.headers if self.row[0][0] == "th" else self.lines
            target.append([v for _, v in self.row])
            self.row = None
        elif tag == "table":
            self.table = False

    def check(self, name, year):
        if (self.selected != [(PREFIX+name, f"{year}年")] or self.tables != 1 or self.table or
                self.row is not None or self.headers != [HEADER] or not self.lines or
                any(len(v) != len(HEADER) for v in self.lines)):
            raise ValueError("対象年・出典・指定履歴の列を照合できません")


def event_day(value):
    if not re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}", value):
        raise ValueError("指定履歴の日付が不正です")
    return date.fromisoformat(value.replace("/", "-"))


def load_pages(folder, now=None):
    now = datetime.now(JST) if now is None else now
    events, pages, seen = defaultdict(list), [], set()
    snapshot = None
    for i, name in enumerate(FILES):
        path = folder / name
        raw = path.read_bytes()
        meta = read(folder / (name+".json"))
        stamp = datetime.fromisoformat(meta["time"])
        if (meta["url"] != HOME+name or sha256(raw).hexdigest() != meta["sha256"]
                or stamp.utcoffset() != timedelta(hours=9) or stamp > now):
            raise ValueError("指定履歴の取得先・時刻・指紋が異なります")
        snapshot = snapshot or stamp.date()
        if snapshot != stamp.date():
            raise ValueError("同じ日に取得した履歴で照合してください")
        year = snapshot.year-i
        parser = HistoryPage()
        parser.feed(raw.decode("utf-8-sig"))
        parser.close()
        parser.check(name, year)
        pages.append(dict(year=year, url=meta["url"], time=meta["time"], sha256=meta["sha256"],
                          entries=len(parser.lines)))
        for a, company, code, market, b, kind, _ in parser.lines:
            start = event_day(a)
            end = None if b == "-" else event_day(b)
            if (start.year != year or start > snapshot or not company or not market
                    or not re.fullmatch("[0-9A-Z]{4}", code) or kind not in DESCRIPTIONS
                    or end and end < start or (start, code, kind) in seen):
                raise ValueError("未対応または重複した指定履歴です")
            seen.add((start, code, kind))
            events[code+"0"].append((start, DESCRIPTIONS[kind], end))
    span = dict(first=f"{year}-01-01", through=(snapshot-timedelta(days=1)).isoformat(), pages=pages)
    return span, events


def as_of(events, d):
    """解除日のない整理指定は履歴として扱う。現在の上場・取引の可否は推定しない。"""
    history = []
    kinds = set()
    for start, kind, end in sorted(events):
        if start > d:
            continue
        detail = dict(day=start.isoformat(), kind=kind)
        if end is not None and end <= d:
            detail["release"] = end.isoformat()
        history.append(detail)
        if start == d or end == d:
            kinds.add("same_day")
        elif end is None or end > d:
            kinds.add(kind)
    status = next((k for k in ("same_day", "delisting", "review", "checking") if k in kinds),
                  "released" if history else "none")
    return dict(status=status, history=history)


def past(path):
    source = read(path)
    if (source["checksum"] != digest({k: v for k, v in source.items() if k != "checksum"}) or
            source["date"] != path.stem or not source["packets"]):
        raise ValueError("当初の候補の記録が異なります")
    groups = {}
    for day, packet in source["packets"].items():
        if packet["date"] != day or day not in source["calendar"]:
            raise ValueError("当初の候補日が異なります")
        groups[day] = packet["rows"]
    mode = "monthly" if "overlap" in source else "history"
    return source["date"], mode, digest(source), groups


def live(path, registry):
    snapshot = team_inputs.load(path)
    day = snapshot["date"]
    study = team_forward.load(registry)
    initial = study["initial"]
    rows = snapshot["report"]["rows"]
    if (day != study["date"] or initial["source"] != digest(snapshot)
            or set(rows) != set(initial["rows"])):
        raise ValueError("事前登録した銘柄と入力を照合できません")
    group = {k: dict(code=initial["rows"][k]["code"], name=row["name"]) for k, row in rows.items()}
    return day, "live", digest(study), {day: group}


def compare(inputs, archive):
    anchor, mode, ref, groups = inputs
    scope, events = archive
    if (date.fromisoformat(anchor).isoformat() != anchor or not groups or
            not scope["first"] <= anchor <= scope["through"]):
        raise ValueError("集計日が指定履歴の対象外です")
    tally, output = Counter(), {}
    for day, group in sorted(groups.items()):
        d = date.fromisoformat(day)
        if d.isoformat() != day or not scope["first"] <= day <= anchor:
            raise ValueError("候補日が指定履歴の対象外です")
        seen, rows = set(), {}
        for label, row in group.items():
            code = row["code"]
            if (not re.fullmatch(r"S[0-9]{2}", label) or not re.fullmatch("[0-9A-Z]{4}0", code)
                    or code in seen or not row["name"]):
                raise ValueError("銘柄の対応が不正です")
            seen.add(code)
            issue = as_of(events.get(code, []), d)
            tally[issue["status"]] += 1
            rows[label] = dict(code=code, name=row["name"], **issue)
        output[day] = rows
    data = dict(version=1, date=anchor, mode=mode, source=ref, archive=scope, days=output,
                counts=dict(tally), retrospective=True, changes_priority=False, orders=False)
    return dict(data, checksum=digest(data))


def options(parser):
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--history", type=Path)
    src.add_argument("--input", type=Path)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)


def evaluate(args, *, save=False):
    root = team_inputs.private_folder(args.folder)
    pages = load_pages(team_inputs.private_folder(args.archive))
    src = past(args.history) if args.history else live(args.input, team_forward.ledger_path() / args.input.name)
    record = compare(src, pages)
    location = root / "designations" / record["mode"]
    day = record["date"]
    if save:
        save_once(location, day, record, indent=2)
    if record != read(location / (day+".json")):
        raise ValueError("当初の照合結果が異なります")
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    record = evaluate(args, save=args.save)
    print(record["date"], record["mode"], "照合した日", len(record["days"]), "延べ", sum(record["counts"].values()), "件")
    for k, v in record["counts"].items():
        print(LABELS[k], v)
    print("後から取得した履歴の確認です。取引の可否は判断していません。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
