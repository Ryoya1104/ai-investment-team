"""初回の登録を変えずに翌営業日分の研究候補と照合する。読み取りだけ。"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import re

import light_study
from light_windows import root_dir
from swing.forward import JST, digest
import team_controls
import team_forward
import team_inputs
import team_prices
import team_research_run


def index(labels):
    if any(not re.fullmatch("S[0-9]{2}", label) or not re.fullmatch("[0-9A-Z]{5}", code)
           or code == team_forward.BENCHMARK_CODE for label, code in labels.items()):
        raise ValueError("研究候補の会社記号・銘柄コードが不正です")
    found = {code: label for label, code in labels.items()}
    if len(found) != len(labels):
        raise ValueError("同じ日の研究候補に重複があります")
    return found


def compare(reg, stage, study):
    day = reg["scheduled"][0]
    before = {k: row["code"] for k, row in reg["initial"]["rows"].items()}
    left = index(before)
    if stage["last"] != day or not left:
        raise ValueError("翌営業日と初回の候補が異なります")
    if stage["status"] in ("not_due", "awaiting_data"):
        if study is not None:
            raise ValueError("日足を確認する前に翌営業日の資料を参照できません")
        return dict(state=stage["status"])
    if (stage["status"] not in ("measured", "partial") or stage["date"] != reg["date"]
            or stage["first"] != day or stage["registration"] != reg["checksum"]
            or stage["horizon"] != 1 or set(stage["companies"]) != set(before)):
        raise ValueError("同じ初回登録の1営業日目を照合してください")
    if study is None:
        return dict(state="awaiting_study")
    after = study["labels"]
    right = index(after)
    selected = [r["code"] for r in study["candidates"] if r["selected"]]
    if (study["date"] != day or study["audit_sha256"] != stage["audit"] or study["model_calls"]
            or len(selected) != len(after) or set(selected) != set(right)):
        raise ValueError("翌営業日分の日付・日足・候補が一致しません")
    return dict(state="ready" if after else "no_candidates",
                same={k: right[c] for k, c in before.items() if c in right},
                retired=[k for k, c in before.items() if c not in right],
                new=[k for k, c in after.items() if c not in left],
                reassigned=[k for k in before.keys() if k in after and before[k] != after[k]])


def inspect(root, ledger, path, folder, peer, clock):
    data = team_inputs.load(path)
    day = data["date"]
    current = clock()
    initial = team_forward.initial(root, folder, path)
    reg, _ = team_forward.register(ledger, initial, None)
    if current < team_forward.stamp(reg["frozen_at"]):
        raise ValueError("初回の記録時刻を確認してください")
    outcome = team_research_run.run(folder, path, initial["model"], peer)
    if outcome["state"] != "complete" or outcome["fresh"]:
        raise ValueError("元の試験を追加依頼なしで確認できません")
    controls, _ = team_controls.run(root, ledger, path, folder, peer)
    if (controls["registration"] != reg["checksum"] or current < team_forward.stamp(controls["frozen_at"])):
        raise ValueError("追加の対照を登録時点で確認できません")
    registered, stages = team_prices.evaluate(root, ledger, day, lambda: current)
    if digest(registered) != digest(reg):
        raise ValueError("検査中に登録が変わりました")
    stage = stages[1]
    target = reg["scheduled"][0]
    study = None
    if "companies" in stage and (root / "study" / (target + ".json")).exists():
        study = light_study.read_saved(root, target, stage["audit"])
    return dict(date=day, next_date=target, price=stage["status"], candidates=compare(reg, stage, study),
                initial=reg["checksum"], controls=controls["checksum"], frozen=reg["frozen_at"],
                records=sum(r["records"] for r in outcome["stages"].values()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--peer-model", required=True)
    args = parser.parse_args(argv)
    item = inspect(root_dir(), team_forward.ledger_path(), args.input, args.folder, args.peer_model,
                   lambda: datetime.now(JST))
    review = item["candidates"]
    print(item["date"], "元の初回と追加登録が一致。9段階の記録", item["records"], "件。新規依頼・発注なし")
    print("翌営業日", item["next_date"], "価格", item["price"], "研究候補", review["state"])
    if "same" in review:
        print("同じ会社の記号（前日から当日）", review["same"] or "なし")
        print("前日のみ", review["retired"], "当日のみ", review["new"])
        print("同じ記号で違う会社", review["reassigned"])
    return int(item["price"] in ("awaiting_data", "partial") or review["state"] == "awaiting_study")


if __name__ == "__main__":
    raise SystemExit(main())
