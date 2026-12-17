"""実測の追加の応答を読んだ統括を、当初とは別に締め切り前に記録する。"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from earnings_study import read
from light_windows import root_dir
from swing.forward import JST, digest
from swing.record_store import save_once
import team_controls
import team_deliberation as trial
import team_deliberation_score as score
import team_exchange as ex
import team_forward as forward
from team_inputs import private_folder

DISCUSSION = ("own", "opponent", "control", "response", "after")
PEER = ("opponent", "control", "after")


def timeline(reg, first, discussion, result, revised):
    base = reg["initial"]
    expected = list(trial.ARMS if result["compared"] else trial.ARMS[:2])
    expected = (list(DISCUSSION) if result["compared"] else [])+expected
    if revised:
        if discussion is not None:
            raise ValueError("補足の追加対話は再検査の記録が必要です")
        logs = result["logs"]
    else:
        if (not discussion or result["rounds"] != discussion["rounds"]
                or discussion["state"] != ("complete" if result["compared"] else "not_applicable")):
            raise ValueError("元の追加対話を照合できません")
        logs = discussion["logs"] + result["logs"]
    if [entry["name"] for entry in logs] != expected:
        raise ValueError("追加の検査順または件数が一致しません")
    last = forward.stamp(base["finished"])
    if revised:
        for entry in first["logs"]:
            last = after(entry, last)
    elif digest(first) != base["trial"]:
        raise ValueError("事前登録の単独・統括と異なります")
    for entry in logs:
        actor = "peer" if entry["name"] in PEER else "original"
        if entry["actor"] != actor:
            raise ValueError("追加の検査担当が異なります")
        last = after(entry, last)
    return last.isoformat()


def after(entry, last):
    start, finish = forward.stamp(entry["started"]), forward.stamp(entry["finished"])
    if entry["status"] != "completed" or not last <= start <= finish:
        raise ValueError("応答の完了と時刻の順序を確認してください")
    return finish


def prepare(reg, spec, first, discussion, result, revised):
    day, base = reg["date"], reg["initial"]
    labels = set(base["rows"])
    original = first["comparison"]
    if (result["state"] != "complete" or first["state"] != "complete" or not original["complete"]
            or result["date"] != day or spec["date"] != day or spec["mode"] != "live"
            or result["protocol"] != digest(spec) or spec["report"] != digest(first)
            or spec["source"] != base["source"] and not revised
            or spec["models"] != list(trial.MODELS) or trial.MODELS[0] != base["model"]
            or not labels or set(original["rows"]) != labels or set(result["rows"]) != labels):
        raise ValueError("当初の候補・全論点・回答を照合できません")
    turns = result["turns"]
    required = ["original", *(trial.ARMS if result["compared"] else trial.ARMS[:2])]
    if (set(required) != set(turns) or bool(result["topics"]) != result["compared"]
            or turns["original"]["rows"] != {k: v["統括"] for k, v in original["rows"].items()}
            or turns["original"]["priority"] != original["lead"]):
        raise ValueError("元の統括の回答と対応していません")
    selections = {}
    for key in required:
        turn = turns[key]
        if set(turn["rows"]) != labels or any(r["評価"] not in ex.APPRAISE for r in turn["rows"].values()):
            raise ValueError("一部の候補の判定に不足があります")
        choices = sorted(k for k, r in turn["rows"].items() if r["評価"] == ex.APPRAISE[0])
        priority = turn["priority"]
        if priority != ex.SKIP and (priority not in choices or base["rows"][priority]["gate"] != "passed"):
            raise ValueError("追跡と優先が一致しません")
        selections[key] = choices
    finished = timeline(reg, first, discussion, result, revised)
    rule = dict(version=1, purpose="research_all_topics", horizons=list(forward.HORIZONS), primary=5,
                pairs={k: list(v) for k, v in score.PAIRS.items()}, value=ex.APPRAISE[0],
                weights="equal", compare="both_nonempty_complete_prices", supplement="no_selection_zero",
                changes_priority=False, orders=False)
    return dict(date=day, registration=reg["checksum"], policy=rule, deadline=reg["deadline"],
                finished=finished, revised=revised, source=spec["source"], result=digest(result),
                models=list(trial.MODELS), dialogue=digest(discussion), selected=selections, compared=result["compared"])

def register(ledger, reg, record, clock=None):
    day = reg["date"]
    if (record["revised"] or record["date"] != day or record["registration"] != reg["checksum"]
            or record["source"] != reg["initial"]["source"] or record["deadline"] != reg["deadline"]):
        raise ValueError("元の事前登録と同じ資料だけを追加登録できます")
    folder = ledger.parent / "deliberation"
    path = folder / (day+".json")
    fresh = not path.exists()
    if fresh:
        if clock is None:
            raise ValueError("応答を加えた統括の事前登録がありません")
        save_once(folder, day, team_controls.checked(reg, record, clock().isoformat()), indent=2)
    fixed = read(path)
    if digest(fixed) != digest(team_controls.checked(reg, record, fixed["frozen_at"])):
        raise ValueError("追加の対話または統括の事前記録が異なります")
    return fixed, fresh


def replay(root, ledger, args):
    folder = private_folder(args.folder)
    base = forward.initial(root, folder, args.input)
    day = base["date"]
    reg = forward.load(ledger / (day+".json"))
    if digest(reg["initial"]) != digest(base):
        raise ValueError("初回の登録が固定した資料と異なります")
    snapshot, plan, first, discussion, data = trial.live_records(args, folder)
    if (snapshot["date"] != day or digest(plan) != base["plan"]
            or snapshot["report"]["cutoff"] != base["cutoff"]):
        raise ValueError("初回の実行条件と時点を照合できません")
    spec, packet = trial.sample(day, snapshot, first, data, "live")
    study_root = folder / "reconsider" / day
    results, added = trial.conduct(study_root, {day: (spec, packet)}, plan["settings"])
    if added or set(results) != {day}:
        raise ValueError("統括の検査結果を再生できません")
    result = results[day]
    record = prepare(reg, spec, first, discussion, result, args.revised is not None)
    return reg, record, result, snapshot


def verify(root, ledger, args, clock=None):
    reg, record, result, snapshot = replay(root, ledger, args)
    if args.supplement:
        if clock is not None:
            raise ValueError("補足を事前登録することはできません")
        return reg, record, False, result, snapshot
    saved, fresh = register(ledger, reg, record, clock)
    return reg, saved, fresh, result, snapshot


def options(parser):
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--revised", type=Path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options(parser)
    group = parser.add_mutually_exclusive_group(required=True)
    for key in ("register", "check", "supplement"):
        group.add_argument("--"+key, action="store_true")
    args = parser.parse_args(argv)
    if args.revised and not args.supplement:
        parser.error("初回の入力と版が異なる場合は補足だけを確認できます")
    reg, saved, fresh, *_ = verify(root_dir(), forward.ledger_path(), args,
                                   (lambda: datetime.now(JST)) if args.register else None)
    print(saved["date"], "完了", saved["finished"], "期限", reg["deadline"])
    if args.supplement:
        print("事前登録に含めない補足", "期限以降の完了" if
              forward.stamp(saved["finished"]) >= forward.stamp(reg["deadline"]) else "事前登録を行わない比較")
    else:
        print("新規固定" if fresh else "登録済み・照合一致", saved["frozen_at"])
    print("追跡先の数", {k: len(v) for k, v in saved["selected"].items()})
    print("当初の登録・優先はそのまま。追加のモデル実行や発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
