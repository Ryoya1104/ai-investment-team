"""研究用に固定した日足だけを取り込む。明示指定がない場合はオフライン。"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, time
from pathlib import Path

from forward_intake import chart_rows, intake, load_trial
from swing.forward import JST
from swing.rss import BACKFILL_COLUMNS

HEADERS = ["日付", "始値", "高値", "安値", "終値", "出来高"]


def column(n):
    label = ""
    while n:
        n, i = divmod(n - 1, 26)
        label = chr(65 + i) + label
    return label


def extract(book, symbols, output):
    """専用ブックの保存値を読む。数式を評価しない。"""
    with zipfile.ZipFile(book) as z:
        names = z.namelist()
        sheets = [n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
        if sheets != ["xl/worksheets/sheet1.xml"] or any("vbaproject" in n.lower() for n in names):
            raise ValueError("専用の日足ブックが必要です")
        if sum(i.file_size for i in z.infolist()) > 32_000_000:
            raise ValueError("ブックのサイズが過大です")
        strings = []
        if "xl/sharedStrings.xml" in names:
            strings = ["".join(s.itertext()) for s in ET.fromstring(z.read("xl/sharedStrings.xml"))]
        sheet = ET.fromstring(z.read(sheets[0]))
    cells, formulas = {}, {}
    for cell in sheet.iterfind(".//{*}c"):
        key = cell.attrib["r"]
        if key in cells:
            raise ValueError("セルの重複")
        v = cell.findtext("{*}v")
        if cell.get("t") == "s":
            if not v or not v.isdigit() or int(v) >= len(strings):
                raise ValueError("文字列の番号が不正です")
            v = strings[int(v)]
        cells[key] = v
        if cell.find("{*}f") is not None:
            formulas[key] = cell.findtext("{*}f")
    if len(formulas) != len(symbols):
        raise ValueError("日足の式の数を確認してください")
    found = set()
    with output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(BACKFILL_COLUMNS)
        for i in range(len(symbols)):
            cols = [column(7 * i + k) for k in range(1, 7)]
            expr = formulas.get(cols[0] + "5", "")
            m = re.fullmatch(rf'(?:_xll\.)?RssChart\({cols[0]}6:{cols[-1]}6,"([0-9A-Z]{{4}})\.T","D",500\)', expr, re.I)
            if not m or [cells.get(c + "6") for c in cols] != HEADERS:
                raise ValueError("日足の式または項目が違います")
            code = m[1] + "0"
            if code not in symbols or code in found:
                raise ValueError("銘柄の不一致または重複")
            found.add(code)
            for row in range(7, 507):
                d, *values = [cells.get(c + str(row)) for c in cols]
                if not d or not all(values):
                    raise ValueError("取得途中の日足です")
                writer.writerow([d.replace("/", "-"), code, *values])


def fetch(symbols, day, output):
    if len(symbols) != 31 or not all(re.fullmatch("[0-9A-Z]{4}0", c) for c in symbols):
        raise ValueError("承認した31銘柄の形式を確認してください")
    script = Path(__file__).parent / "rss" / "TrialFeed.ps1"
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(script),
                    "-Codes", ",".join(sorted(symbols)), "-Day", day, "-OutputPath", str(output)],
                   check=True, timeout=150)


def checked(path, expected):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected.lower():
        raise ValueError("試験計画または営業日表の指紋が違います")
    return json.loads(raw.decode("utf-8-sig"))


def feed(root, calendar, plan_sha, calendar_sha, now, *, snapshot=None, live=False):
    paths = list((root / "protocol").glob("*.json"))
    if len(paths) != 1:
        raise ValueError("登録済み計画が必要です")
    plan = checked(paths[0], plan_sha)
    cal = checked(calendar, calendar_sha)
    _, market, days, due = load_trial(root, cal, now)
    if sorted(market) != plan["symbols"] or paths[0].stem != plan["date"]:
        raise ValueError("対象の不一致")
    status = intake(root, cal, now)
    local = now.astimezone(JST)
    today = local.date().isoformat()
    if snapshot is None and (not live or not status["missing"] or today not in days
                             or local.time() < time(16)):
        return status
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        chart = Path(tmp) / "chart.csv"
        if snapshot is not None:
            extract(snapshot, set(market), chart)
        else:
            fetch(set(market), today, chart)
        if not due:
            baseline = chart_rows(chart, plan["date"], [], set(market))[plan["date"]]
            for code, series in market.items():
                b = series[-1]
                if baseline[code] != [b.o, b.h, b.l, b.c, b.volume]:
                    raise ValueError("基準日の値が違います")
            return dict(status, baseline_verified=True)
        return intake(root, cal, now, chart)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--calendar", type=Path, required=True)
    ap.add_argument("--plan-sha", required=True)
    ap.add_argument("--calendar-sha", required=True)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--snapshot", type=Path)
    group.add_argument("--fetch", action="store_true")
    args = ap.parse_args(argv)
    try:
        state = feed(args.root, args.calendar, args.plan_sha, args.calendar_sha, datetime.now(JST),
                     snapshot=args.snapshot, live=args.fetch)
    except (ValueError, OSError, KeyError, TypeError, OverflowError, zipfile.BadZipFile,
            ET.ParseError, subprocess.SubprocessError, csv.Error) as exc:
        ap.error(str(exc))
    print(json.dumps(state))
    return int(bool(state["missing"]))


if __name__ == "__main__":
    raise SystemExit(main())
