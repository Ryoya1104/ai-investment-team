"""初回の単独・チームの評価を翌営業日の寄り付き前に固定する。価格比較だけの研究。"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta
from pathlib import Path

from earnings_study import read
import light_study
from light_windows import load_client, root_dir
from swing.backtest import BENCHMARK_CODE
from swing.forward import JST, digest
from swing.jquants import business_days
from swing.record_store import save_once
import team_exchange
import team_extension
import team_inputs

HORIZONS = (1, 5, 20)
SPAN = 45


def sessions(day, rows):
    start = date.fromisoformat(day)
    expected = {(start + timedelta(days=i)).isoformat() for i in range(SPAN + 1)}
    if (len(rows) != len(expected) or {row["Date"] for row in rows} != expected
            or any(str(row["HolDiv"]) not in ("0", "1", "2", "3") for row in rows)):
        raise ValueError("カレンダーの重複・欠落または不明な区分があります")
    days = business_days(rows)
    if len(days) <= max(HORIZONS) or days[0] != day:
        raise ValueError("対象日または先の営業日が不足しています")
    return days[1:max(HORIZONS)+1]


def stamp(value):
    at = datetime.fromisoformat(value)
    if not at.tzinfo:
        raise ValueError("時刻にはタイムゾーンが必要です")
    return at.astimezone(JST)


def initial(root, folder, path):
    snapshot = team_inputs.load(path)
    plan, cases, first, _ = team_extension.baseline(folder, path)
    if digest(snapshot) != plan["source_sha256"] or plan["kind"] != "light_research":
        raise ValueError("固定資料が異なります")
    day = snapshot["date"]
    _, _, sha = light_study.inputs(root, day)
    study = light_study.read_saved(root, day, sha)
    labels = study["labels"]
    if set(labels) != set(cases) or len(set(labels.values())) != len(labels):
        raise ValueError("対象の対応が不正です")
    report = snapshot["report"]
    comparison = first["comparison"]
    if set(comparison["rows"]) != set(labels) or not comparison["complete"] or not labels:
        raise ValueError("全対象の確認が必要です")
    rows = {}
    for label, result in comparison["rows"].items():
        rows[label] = dict(code=labels[label], single=result["単独"], lead=result["統括"],
                           gate=cases[label]["gate"], claim=result["強気"], risk=result["リスク"])
    return dict(date=day, cutoff=report["cutoff"], stopped=report["stopped"], budget=snapshot["budget"],
                study=digest(study), source=digest(snapshot), trial=digest(first), plan=digest(plan),
                model=plan["model"], rows=rows, single=comparison["single"], lead=comparison["lead"],
                started=min(stamp(job["started"]) for job in first["logs"]).isoformat(),
                finished=max(stamp(job["finished"]) for job in first["logs"]).isoformat())


def registration(base, rows, frozen_at):
    day = base["date"]
    days = sessions(day, rows)
    deadline = datetime.combine(date.fromisoformat(days[0]), time(9), JST)
    first = datetime.combine(date.fromisoformat(day), time(15, 30), JST)
    if not (first <= stamp(base["cutoff"]) <= stamp(base["started"]) <= stamp(base["finished"])
            <= stamp(frozen_at) < deadline):
        raise ValueError("初回評価の時刻または寄り付き前の登録期限を確認してください")
    for key in ("single", "lead"):
        label = base[key]
        if label == team_exchange.SKIP:
            continue
        if (label not in base["rows"] or base["rows"][label][key]["評価"] != "追跡"
                or base["rows"][label]["gate"] != "passed"):
            raise ValueError("優先候補が不正です")
    if BENCHMARK_CODE in {v["code"] for v in base["rows"].values()}:
        raise ValueError("比較対象が評価候補に混入しました")
    policy = dict(version=1, purpose="research_price_only", horizons=list(HORIZONS),
                  benchmark=BENCHMARK_CODE, entry="next_open", exit="session_close",
                  distributions=False, costs=False, skipped="no_selection")
    data = dict(date=day, policy=policy, scheduled=days, deadline=deadline.isoformat(), frozen_at=frozen_at,
                initial=base, calendar=sorted([dict(Date=r["Date"], HolDiv=str(r["HolDiv"])) for r in rows],
                                              key=lambda r: r["Date"]))
    return dict(data, checksum=digest(data))


def load(path):
    item = read(path)
    check = registration(item["initial"], item["calendar"], item["frozen_at"])
    if path.stem != item["date"] or digest(item) != digest(check):
        raise ValueError("事前登録の記録が一致しません")
    return item


def calendar(day, client):
    end = (date.fromisoformat(day) + timedelta(days=SPAN)).isoformat()
    return client()._get("/markets/calendar", {"from": day, "to": end})


def register(ledger, base, clock, client=None, *, calendar_rows=None):
    day = base["date"]
    path = ledger / (day + ".json")
    if path.exists():
        original = load(path)
        if digest(original["initial"]) != digest(base):
            raise ValueError("別の候補・回答・条件が既に登録されています")
        return original, False
    if calendar_rows is None and client is None:
        raise ValueError("照合する事前登録がありません")
    rows = calendar(day, client) if calendar_rows is None else calendar_rows
    info = registration(base, rows, clock().isoformat())
    save_once(ledger, day, info, indent=2)
    return load(path), True

def ledger_path():
    return team_inputs.private_folder(root_dir().parent / "team-forward" / "registered")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--register", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    data = initial(root_dir(), args.folder, args.input)
    result, fresh = register(ledger_path(), data, lambda: datetime.now(JST), load_client if args.register else None)
    print("新規固定" if fresh else "登録済み・照合一致", result["date"], "記録時刻", result["frozen_at"],
          "研究候補", len(data["rows"]), "通常停止", data["stopped"])
    for n in HORIZONS:
        print(n, "営業日目", result["scheduled"][n - 1])
    print("価格比較専用。AI・発注なし")


if __name__ == "__main__":
    main()
