"""初回の評価と別に、議論の表示範囲を変えた比較を寄り付き前に登録する。"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from earnings_study import read
from light_windows import root_dir
from swing.forward import JST, digest
from swing.record_store import save_once
import team_exchange as ex
import team_extension
import team_forward as forward
import team_history_score as scoring
import team_inputs
import team_prices
import team_risk_probe
import team_synthesis

VISIBILITY = {"risk": ("blind", "shown"), "risk_reverse": ("blind_reversed", "shown_reversed")}
PAIRS = {**scoring.PAIRS, **VISIBILITY}


def groups(first, synthesis, visibility):
    labels = first["rows"]
    if (not first["complete"] or not labels or visibility["state"] != "complete"
            or set(visibility["rows"]) != set(labels)):
        raise ValueError("統括とリスクの比較対象が異なります")
    target, missing = scoring.selections(dict(state="complete", initial=first, test=synthesis), labels)
    for i, name in enumerate(("blind", "blind_reversed", "shown", "shown_reversed")):
        target[name] = []
        for k, row in visibility["rows"].items():
            values = row["評価"]["values"]
            if (len(values) != 4 or not set(values) <= set(ex.APPRAISE)
                    or values[2] != labels[k]["統括"]["評価"]):
                raise ValueError("初回の統括評価とリスクの対照が異なります")
            if values[i] == "追跡":
                target[name].append(k)
    names = {"all"} | {g for pair in PAIRS.values() for g in pair}
    if set(target) & set(missing) or set(target) | set(missing) != names:
        raise ValueError("事前に指定した比較の組み合わせが異なります")
    return target, missing


def prepare(reg, first, synthesis, visibility, peer):
    base = reg["initial"]
    if (base["trial"] != digest(first) or first["state"] != "complete"
            or set(first["comparison"]["rows"]) != set(base["rows"]) or not peer or peer == base["model"]):
        raise ValueError("初回の試行・候補・指定モデルを確認できません")
    target, missing = groups(first["comparison"], synthesis, visibility)
    n = len(team_synthesis.MODELS)*len(team_synthesis.TESTS) if synthesis["state"] == "complete" else 0
    if len(synthesis["logs"]) != n or len(visibility["logs"]) != team_risk_probe.LIMIT:
        raise ValueError("追加検査の応答が不足しています")
    logs = [*synthesis["logs"], *visibility["logs"]]
    start = forward.stamp(base["finished"])
    if not all(start <= forward.stamp(log["started"]) <= forward.stamp(log["finished"]) for log in logs):
        raise ValueError("初回と追加検査の時刻が前後しています")
    policy = dict(version=1, purpose="research_controls", primary=5, horizons=list(forward.HORIZONS),
                  pairs={k: list(v) for k, v in PAIRS.items()}, initial_and_risk="追跡", debate="支持を維持",
                  compare="same_day_both_nonempty_and_complete", weights="equal", changes_priority=False)
    return dict(date=reg["date"], registration=reg["checksum"], policy=policy, deadline=reg["deadline"],
                models=[base["model"], peer], synthesis=digest(synthesis), visibility=digest(visibility),
                finished=max(forward.stamp(log["finished"]) for log in logs).isoformat(),
                selected=target, missing=missing)


def checked(reg, record, frozen_at):
    if not (max(forward.stamp(reg["frozen_at"]), forward.stamp(record["finished"]))
            <= forward.stamp(frozen_at) < forward.stamp(reg["deadline"])):
        raise ValueError("追加検査の完了後、翌営業日9時前だけ登録できます")
    data = dict(record, frozen_at=frozen_at)
    return dict(data, checksum=digest(data))


def register(ledger, reg, record, clock=None):
    day = reg["date"]
    folder = ledger.parent / "controls"
    path = folder / (day + ".json")
    if record["date"] != day or record["registration"] != reg["checksum"]:
        raise ValueError("初回の登録と対象が異なります")
    fresh = not path.exists()
    if fresh:
        if clock is None:
            raise ValueError("追加検査の事前登録がありません")
        save_once(folder, day, checked(reg, record, clock().isoformat()), indent=2)
    saved = read(path)
    if digest(saved) != digest(checked(reg, record, saved["frozen_at"])):
        raise ValueError("対話またはリスクの対照が登録時と異なります")
    return saved, fresh


def verify(ledger, reg, plan, cases, first, flags, folder, peer, clock=None):
    synthesis, _ = team_synthesis.evaluate(folder, plan, cases, first, flags, peer)
    risk, _ = team_risk_probe.conduct(folder, plan, plan, cases, first)
    return register(ledger, reg, prepare(reg, first, synthesis, risk, peer), clock)


def run(root, ledger, path, folder, peer, clock=None):
    data = team_inputs.load(path)
    reg = forward.load(ledger / (data["date"] + ".json"))
    plan, cases, first, flags = team_extension.baseline(folder, path)
    team_prices.verify_original(root, reg)
    base = reg["initial"]
    if data["date"] != reg["date"] or digest(data) != base["source"] or digest(plan) != base["plan"]:
        raise ValueError("初回の提出資料またはモデルが異なります")
    return verify(ledger, reg, plan, cases, first, flags, folder, peer, clock)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--peer-model", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--register", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    record, fresh = run(root_dir(), forward.ledger_path(), args.input, args.folder, args.peer_model,
                        (lambda: datetime.now(JST)) if args.register else None)
    print("新規固定" if fresh else "照合一致", record["date"], record["frozen_at"])
    for k, (a, b) in PAIRS.items():
        selected = record["selected"]
        if a in selected and b in selected:
            print(k, len(selected[a]), "→", len(selected[b]), "構成の変化", set(selected[a]) != set(selected[b]))
        else:
            print(k, "対象となる対話なし")
    print("価格比較用の追加登録。モデル依頼・発注なし。初回の優先を維持")


if __name__ == "__main__":
    main()
