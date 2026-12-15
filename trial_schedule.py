"""登録した研究試験の端末内配置とWindowsの定期実行。"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from forward_intake import load_trial
from swing.forward import JST
from trial_feed import checked, feed

FILES = ("trial_schedule.py", "trial_feed.py", "forward_intake.py",
         "rss/TrialFeed.ps1", "rss/RegisterTrial.ps1")


def deploy(source, target, calendar, plan_sha, calendar_sha, now):
    if source.resolve() == target.resolve():
        raise ValueError("元の試験と別の配置先が必要です")
    cal = checked(calendar, calendar_sha)
    path, _, days, _ = load_trial(source, cal, now)
    plan = checked(path, plan_sha)
    if len(plan["symbols"]) != 31 or days[-1] < now.astimezone(JST).date().isoformat():
        raise ValueError("31銘柄の対象試験・期間を確認してください")
    code = Path(__file__).resolve().parent
    entries = [(code / f, Path(f)) for f in FILES]
    entries += [(p, Path("swing") / p.name) for p in sorted((code / "swing").glob("*.py"))]
    entries += [(p, p.relative_to(source)) for folder, ext in
                (("backfill", "csv"), ("protocol", "json"), ("sessions", "json"), ("scores", "json"))
                for p in sorted((source / folder).glob("*." + ext))]
    if (source / "splits.csv").exists():
        entries.append((source / "splits.csv", Path("splits.csv")))
    entries.append((calendar, Path("calendar.json")))
    for src, relative in entries:
        dest = target / relative
        if dest.exists() and dest.read_bytes() != src.read_bytes():
            raise ValueError(f"配置先の既存ファイルと違います {relative}")
    for src, relative in entries:
        dest = target / relative
        if not dest.exists():
            dest.parent.mkdir(exist_ok=True, parents=True)
            with dest.open("xb") as out, src.open("rb") as stream:
                shutil.copyfileobj(stream, out)
    args = [sys.executable, "-X", "utf8", "-B", str(target / "trial_schedule.py"),
            "--run", "--plan-sha", plan_sha, "--calendar-sha", calendar_sha]
    check = subprocess.run([*args, "--offline"], check=True, capture_output=True, encoding="utf-8")
    return dict(name="Autovest-" + path.stem, start=days[0], end=days[-1],
                status=json.loads(check.stdout), args=args)


def register(target, config):
    python = Path(sys.executable).with_name("pythonw.exe")
    if not python.is_file():
        python = Path(sys.executable)
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                    str(target / "rss" / "RegisterTrial.ps1"), "-Name", config["name"],
                    "-PythonPath", str(python), "-PlanSha", config["args"][-3],
                    "-CalendarSha", config["args"][-1], "-First", config["start"],
                    "-Last", config["end"]], check=True)


def job(root, plan_sha, calendar_sha, now, offline):
    if offline:
        return feed(root, root / "calendar.json", plan_sha, calendar_sha, now)
    logs = root / "logs"
    logs.mkdir(exist_ok=True)
    local = now.astimezone(JST)
    path = logs / (local.strftime("%Y-%m-%d_%H%M%S_%f") + ".json")
    status = dict(started=local.isoformat(), completed=False)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(status, stream)
    try:
        state = feed(root, root / "calendar.json", plan_sha, calendar_sha, now, live=True)
        status.update(result=state, completed=not state["missing"])
        return state
    except Exception as exc:
        status["error"] = str(exc)
        raise
    finally:
        path.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
        if os.name == "nt" and not status["completed"] and local.hour >= 20:
            import winsound
            try:
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except RuntimeError:
                pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    modes = ap.add_mutually_exclusive_group(required=True)
    for flag in ("--check", "--install", "--run"):
        modes.add_argument(flag, action="store_true")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--root", type=Path)
    ap.add_argument("--calendar", type=Path)
    ap.add_argument("--plan-sha", required=True)
    ap.add_argument("--calendar-sha", required=True)
    args = ap.parse_args(argv)
    now = datetime.now(JST)
    if args.run:
        state = job(Path(__file__).resolve().parent, args.plan_sha, args.calendar_sha, now, args.offline)
        print(json.dumps(state))
        return int(not args.offline and bool(state["missing"]))
    if not args.root or not args.calendar or args.offline:
        ap.error("配置には --root と --calendar が必要です")
    inputs = (args.calendar, args.plan_sha, args.calendar_sha, now)
    if args.check:
        with tempfile.TemporaryDirectory() as td:
            result = deploy(args.root, Path(td), *inputs)
    else:
        if os.name != "nt":
            ap.error("Windowsで実行してください")
        target = Path.home() / "AppData" / "Local" / "Autovest" / args.plan_sha[:16]
        result = deploy(args.root, target, *inputs)
        register(target, result)
        print("Registered", target)
    print(result["name"], result["start"], result["end"], result["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
