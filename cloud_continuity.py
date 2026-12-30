"""架空2社だけを使い、別の起動でも保存資料と3役の審査結果を再読できるか確認する。"""
import argparse
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import secrets

import cloud_preview
from swing.forward import JST, digest
import team_inputs


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(folder):
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("試験用の保存先がありません")
    files = {}
    for item in folder.rglob("*"):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError("試験用の通常ファイルだけを使用してください")
        if item.is_file():
            files[item.relative_to(folder).as_posix()] = fingerprint(item)
    return digest(files)


def result(folder):
    api = cloud_preview.Fixture()
    day = api.now.date().isoformat()
    path = folder / "inputs" / (day + ".json")
    labels = team_inputs.load(path)["labels"]
    if list(labels.values()) != api.subjects:
        raise ValueError("架空2社の選考が異なります")
    replay = cloud_preview.review(path, api.now)
    if not isinstance(replay, str):
        raise ValueError("未完了の審査です")
    return replay


def start(root):
    # 初回だけ新しい領域を作る。中断時も同じ場所を初期化し直さない。
    root.mkdir(mode=0o700)
    folder = root / "fixture"
    folder.mkdir(mode=0o700)
    original = cloud_preview.demo(folder).split("\n", 1)[1]
    if result(folder) != original:
        raise ValueError("初回の選考結果が異なります")
    record = dict(version=1, sample=True, run=secrets.token_hex(16),
                  created=datetime.now(JST).isoformat(), files=inventory(folder),
                  summary=digest(original), companies=2, roles=3, model_calls=0)
    path = root / "receipt.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, sort_keys=True)
    return dict(record, status="created", sha=fingerprint(path))


def check(root, sha):
    path = root / "receipt.json"
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError("初回の記録がありません")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("初回の指紋が異なります")
    record = cloud_preview.parse(raw.decode("utf-8"))
    folder = root / "fixture"
    if (record["version"] != 1 or record["sample"] is not True
            or inventory(folder) != record["files"]):
        raise ValueError("初回の保存資料が異なります")
    if digest(result(folder)) != record["summary"] or inventory(folder) != record["files"]:
        raise ValueError("再読結果または保存資料が異なります")
    return dict(record, status="verified", sha=sha)


def local(value):
    instant = datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("時差を含む時刻が必要です")
    return instant.astimezone(JST)


def history(root, sha):
    receipt = root/"receipt.json"
    folder = root/"attempts"
    if (root.is_symlink() or receipt.is_symlink() or folder.is_symlink()
            or fingerprint(receipt) != sha):
        raise ValueError("初回の記録を確認してください")
    created = local(cloud_preview.parse(receipt.read_text(encoding="utf8"))["created"])
    return folder, created


def probe(root, sha, clock):
    folder, created = history(root, sha)
    started = clock()
    if started < created:
        raise ValueError("時刻が戻りました")
    attempt = folder/secrets.token_hex(16)
    folder.mkdir(mode=0o700, exist_ok=True)
    attempt.mkdir(mode=0o700)
    entry = dict(sha=sha, started=started.isoformat())
    with (attempt/"start.json").open("x", encoding="utf8") as stream:
        json.dump(entry, stream)
    try:
        result = check(root, sha)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError,
            OverflowError, cloud_preview.team_session.Pending):
        result = dict(status="failed")
    finished = clock()
    if finished < started:
        raise ValueError("終了時刻が不正です")
    record = dict(entry, finished=finished.isoformat(), status=result["status"])
    with (attempt/"end.json").open("x", encoding="utf8") as stream:
        json.dump(record, stream)
    return dict(status=result["status"], started=entry["started"], finished=record["finished"])


def attempts(folder, sha, created, now):
    for attempt in folder.iterdir() if folder.exists() else ():
        start, end = attempt/"start.json", attempt/"end.json"
        if attempt.is_symlink() or start.is_symlink() or end.is_symlink():
            raise ValueError("リンクされた履歴です")
        entry = cloud_preview.parse(start.read_text(encoding="utf8"))
        at = local(entry["started"])
        if entry["sha"] != sha or not created <= at <= now:
            raise ValueError("別試験の履歴です")
        yield at, entry, end


def summarize(entries, sha, until, now, *, timeline=None):
    starts, verified, failed, incomplete = [], [], 0, 0
    for at, entry, end in entries:
        starts.append(at)
        if not end.exists():
            incomplete += 1
            if timeline is not None:
                timeline.append(dict(started=at.isoformat(), finished=None, status="unfinished"))
            continue
        row = cloud_preview.parse(end.read_text(encoding="utf8"))
        done = local(row["finished"])
        if (row["sha"] != sha or row["started"] != entry["started"] or not at <= done <= now
                or row["status"] not in ("verified", "failed")):
            raise ValueError("起動と終了の対応が不正です")
        if timeline is not None:
            timeline.append(dict(started=at.isoformat(), finished=done.isoformat(),
                                 status="late" if done >= until else row["status"]))
        if done >= until:
            incomplete += 1
        elif row["status"] == "verified":
            verified.append(done)
        else:
            failed += 1
    return dict(status="verified" if verified else "unconfirmed" if starts else "missing",
                attempts=len(starts), verified=len(verified), failed=failed, incomplete=incomplete,
                first_start=min(starts).isoformat() if starts else None,
                first_verified=min(verified).isoformat() if verified else None)


def audit(root, sha, since, until, now):
    folder, created = history(root, sha)
    if not created <= since < until <= now:
        raise ValueError("初回以後の終了済み時間帯が必要です")
    entries = (row for row in attempts(folder, sha, created, now) if since <= row[0] < until)
    return summarize(entries, sha, until, now)


def daily(root, sha, since, until, now):
    """両端の日本時間から全暦日の時間帯を作る。指定漏れで未起動日を落とさない。"""
    folder, created = history(root, sha)
    since, until = since.astimezone(JST), until.astimezone(JST)
    if (since.time() >= until.time() or not since < until <= now
            or datetime.combine(since.date(), until.time(), JST) <= created):
        raise ValueError("初回以後の同日内で完結する終了済みの時間帯が必要です")
    grouped = {}
    outside = {}
    for row in attempts(folder, sha, created, now):
        at = row[0]
        if since.date() <= at.date() <= until.date():
            if since.time() <= at.time() < until.time():
                grouped.setdefault(at.date(), []).append(row)
            else:
                outside.setdefault(at.date(), []).append(at.isoformat())
    rows, missing, unconfirmed = [], [], []
    for offset in range((until.date() - since.date()).days + 1):
        day = since.date() + timedelta(days=offset)
        start = max(created, datetime.combine(day, since.time(), JST))
        stop = datetime.combine(day, until.time(), JST)
        timeline = []
        result = summarize(grouped.get(day, ()), sha, stop, now, timeline=timeline)
        timeline.sort(key=lambda r: (r["started"], r["finished"] or "", r["status"]))
        rows.append(dict(result, since=start.isoformat(), until=stop.isoformat(),
                         timeline=timeline, outside_starts=sorted(outside.get(day, ()))))
        if result["status"] == "missing":
            missing.append(day.isoformat())
        elif result["status"] == "unconfirmed":
            unconfirmed.append(day.isoformat())
    return dict(status="unconfirmed" if missing or unconfirmed else "verified", windows=rows,
                expected_days=len(rows), verified_days=sum(r["status"] == "verified" for r in rows),
                repeated_days=sum(r["attempts"] > 1 for r in rows),
                outside_attempts=sum(len(r["outside_starts"]) for r in rows),
                mixed_days=[r["since"][:10] for r in rows if r["verified"] and (r["failed"] or r["incomplete"])],
                missing_days=missing, unconfirmed_days=unconfirmed)


def match(root, sha, windows, now):
    """別の時間帯の成功で、未起動や時間切れを埋めない。"""
    _, created = history(root, sha)
    previous = None
    rows = []
    days = set()
    for since, until in windows:
        if previous is not None and since < previous:
            raise ValueError("照合時間帯の重複または逆転があります")
        previous = until
        row = audit(root, sha, max(created, since), until, now)
        if row["first_verified"]:
            days.add(local(row["first_verified"]).date())
        rows.append(dict(row, since=since.isoformat(), until=until.isoformat()))
    if not rows:
        raise ValueError("実行元の時間帯が必要です")
    complete = all(row["status"] == "verified" for row in rows)
    return dict(status="verified" if complete else "unconfirmed", windows=rows, verified_days=len(days))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for name in ("start", "check", "probe", "audit", "match", "daily"):
        mode = modes.add_parser(name)
        mode.add_argument("--root", type=Path, required=True)
        if name != "start":
            mode.add_argument("--sha", required=True)
        if name == "match":
            mode.add_argument("--window", action="append", nargs=2, required=True, metavar=("FROM", "TO"))
        if name in ("audit", "daily"):
            mode.add_argument("--since", required=True)
            mode.add_argument("--until", required=True)
    args = parser.parse_args(argv)
    try:
        if args.mode == "match":
            windows = [(local(a), local(b)) for a, b in args.window]
            report = match(args.root, args.sha, windows, datetime.now(JST))
        elif args.mode == "probe":
            report = probe(args.root, args.sha, lambda: datetime.now(JST))
        elif args.mode in ("audit", "daily"):
            inspect = audit if args.mode == "audit" else daily
            report = inspect(args.root, args.sha, local(args.since), local(args.until), datetime.now(JST))
        else:
            report = start(args.root) if args.mode == "start" else check(args.root, args.sha)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError, OverflowError,
            cloud_preview.team_session.Pending):
        print("架空試験を確認できません。保存先・初回の指紋・資料と回答を確認してください。")
        return 1
    print(json.dumps(report, sort_keys=True))
    return int(report["status"] not in ("created", "verified"))


if __name__ == "__main__":
    raise SystemExit(main())
