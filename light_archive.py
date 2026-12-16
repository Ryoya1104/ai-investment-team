"""日次レポートの確認時点を、内容のハッシュ付きのローカルHTMLで保存する。"""
from __future__ import annotations

import hashlib
import os
import re
import uuid
from datetime import date, datetime, time
from html import escape

import light_packet
from light_fins import local, phase, stamp_id

SLOTS = {"prices": "日足取得後", "evening": "夕方", "overnight": "夜間以降"}
PATTERN = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})-(prices|evening|overnight)-"
                     r"([0-9]{8}T[0-9]{12})-([0-9a-f]{64})\.html")


def reference(root, run, day):
    events = {e["kind"]: e for e in run["events"] if e["date"] == day}
    info = events.get("links", {})
    check = events.get("roster", {})
    if (info.get("status") not in ("checked", "partial") or "packet" not in info
            or check.get("status") != "checked" or "study" not in check
            or events.get("prices", {}).get("status") not in ("history_shortfall", "saved", "received")):
        return None
    at = local(datetime.fromisoformat(info["reviewed"]))
    start = local(datetime.fromisoformat(run["started"]))
    finish = local(datetime.fromisoformat(run["finished"]))
    if not start <= at <= finish:
        raise ValueError("確認時刻が実行範囲外です")
    packet = light_packet.read(root, day, info["reviewed"], info["sha256"], info["packet"]["sha256"])
    if (light_packet.counts(packet) != info["packet"]["counts"]
            or len(packet["inputs"]["candidates"]) != info["packet"]["targets"]):
        raise ValueError("担当別資料が不一致です")
    start_evening = datetime.combine(date.fromisoformat(day), time(18), at.tzinfo)
    return at, ("prices" if at < start_evening else phase(day, at))


def archive(root, day, at, slot, html):
    if date.fromisoformat(day).isoformat() != day or slot not in SLOTS:
        raise ValueError("対象日と時間帯を確認してください")
    directory = root / "reports"
    directory.mkdir(exist_ok=True)
    prefix = f"{day}-{slot}-{stamp_id(at)}-"
    raw = html.encode("utf8")
    path = directory / f"{prefix}{hashlib.sha256(raw).hexdigest()}.html"
    existing = list(directory.glob(prefix + "*.html"))
    if existing:
        # 同じ確認時点で表示コードが更新されても、最初に保存した表示を残す。
        if len(existing) != 1 or not verified(existing[0]):
            raise ValueError("この時点の保存版を確認できません")
        return existing[0]
    tmp = directory / f"{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_bytes(raw)
        try:
            if os.name == "nt":
                tmp.rename(path)
            else:
                os.link(tmp, path)
        except FileExistsError:
            if not verified(path):
                raise ValueError("保存版の内容が競合しました")
    finally:
        tmp.unlink(missing_ok=True)
    return path


def verified(path):
    match = PATTERN.fullmatch(path.name)
    return (match is not None and not path.is_symlink() and path.is_file()
            and hashlib.sha256(path.read_bytes()).hexdigest() == match[4])


def index(root, days):
    """各営業日・時間帯で最後の保存版を案内。破損時は過去の結果で代替しない。"""
    latest = {}
    entries = []
    for path in (root / "reports").glob("*.html"):
        match = PATTERN.fullmatch(path.name)
        if not match or match[1] not in days:
            continue
        key = (match[1], match[2])
        if key not in latest or latest[key].name < path.name:
            latest[key] = path
    for day in days:
        cells = []
        for slot in SLOTS:
            path = latest.get((day, slot))
            if not path:
                cells.append("—")
            elif not verified(path):
                cells.append("照合不可")
            else:
                stamp = datetime.strptime(PATTERN.fullmatch(path.name)[3], "%Y%m%dT%H%M%S%f")
                time = stamp.strftime("%H:%M" if stamp.date().isoformat() == day else "%m/%d %H:%M")
                cells.append(f'<a href="reports/{escape(path.name)}">{time}</a>')
        if any(cell != "—" for cell in cells):
            entries.append([escape(day), *cells])
    return entries
