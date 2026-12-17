"""第4版の実測で初回・追加の登録状況と未完了の処理を再生する。通信・新規保存なし。"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from earnings_study import read
import model_calls
from swing.forward import digest, JST
import team_controls
import team_deliberation as debate
import team_deliberation_forward as extra
import team_extension
import team_forward as forward
import team_inputs
import team_research_run as lab
import team_risk_probe as risk

CAPS = dict(**lab.CAPS, visibility=risk.LIMIT, deliberation=len(debate.ARMS))
LABELS = dict(lab.LABELS, visibility="リスクの対照", deliberation="全論点の統括",
              register="初回登録", controls="対照の登録", separate="全論点の別枠登録",
              done="三つの記録を照合済み")
STATES = dict(ready="未完了", closed="登録期限切れ", held="要確認・再送なし", complete="完了")
MODELS = debate.MODELS


def locations(folder, day):
    yield "initial", folder / "calls"
    for name in ("notes", "cross", "peer", "prior"):
        yield name, folder / name / "calls"
    for name in ("dialogue", "evidence", "synthesis", "visibility", "deliberation"):
        root = folder / name if name != "deliberation" else folder / "reconsider" / day / day / name
        for actor in ("original", "peer"):
            yield name, root / actor / "calls"


def attempts(folder, day, plan_day):
    numbers = dict.fromkeys(CAPS, 0)
    uncertain = []
    for section, directory in locations(folder, day):
        for entry in directory.glob("*"):
            stage = "repeat" if section == "initial" and "_trial" in entry.name else section
            date = day if stage == "deliberation" else plan_day
            path = entry / "request" / (date+".json")
            if not path.exists():
                raise ValueError("依頼の記録が不足しています")
            item = read(path)
            key = item["identity"]
            if (key["date"] != date or key["job"] != entry.name or item["date"] != date
                    or item["job"]["name"] != entry.name or digest(item["job"]) != key["prompt"]):
                raise ValueError("保存した依頼の内容が一致しません")
            state, _ = model_calls.response_for(entry, key)
            if state != "completed":
                uncertain.append(stage)
            numbers[stage] += int(state != "pending")
            if numbers[stage] > CAPS[stage]:
                raise ValueError("実測の上限より試行数が多くなっています")
    return numbers, uncertain


def progress(root, ledger, path, folder, now):
    folder = team_inputs.private_folder(folder)
    source = team_inputs.load(path)
    day = source["date"]
    cutoff = source["report"]["cutoff"]
    if source["version"] != 4 or not now.tzinfo or forward.stamp(cutoff) > now:
        raise ValueError("実測の第4版と締め切り後の確認時刻が必要です")
    meta, cases, _, _ = lab.materials(path)
    if meta["source_sha256"] != digest(source) or not cases:
        raise ValueError("当時の候補を確認できません")
    file = day+".json"
    initial = ledger / file
    control = ledger.parent / "controls" / file
    full = ledger.parent / "deliberation" / file
    reg = forward.load(initial) if initial.exists() else None
    if reg and (reg["initial"]["source"] != digest(source) or forward.stamp(reg["frozen_at"]) > now):
        raise ValueError("初回の登録と入力または確認時点が異なります")
    if full.exists() and not control.exists():
        raise ValueError("全論点の登録に対応する対照記録がありません")
    if control.exists() and not reg:
        raise ValueError("初回の登録がありません")
    plan = lab.trial.plan_for(folder, meta, cases, MODELS[0]) if (folder/"plan").exists() else None
    if not plan and (reg or folder.exists() and any(folder.iterdir())):
        raise ValueError("登録や試行に対応する計画がありません")
    used, uncertain = attempts(folder, day, plan["date"]) if plan else (dict.fromkeys(CAPS, 0), [])
    caps, completed, stamps = CAPS.copy(), {}, {}
    deadline = reg["deadline"] if reg else None

    def finish(step, held=False):
        if step == "done":
            state = "complete"
        elif held or uncertain:
            state = "held"
        elif deadline and now >= forward.stamp(deadline):
            state = "closed"
        else:
            state = "ready"
        if uncertain and (step == "done" or any(k != step for k in uncertain)):
            raise ValueError("完了順と未確認の依頼が一致しません")
        left = {k: (0 if k in completed else limit-used[k]) for k, limit in caps.items()}
        if any(v < 0 for v in left.values()) or any(used[k] != n for k, n in completed.items()):
            raise ValueError("保存した依頼回数と確認した結果が一致しません")
        return dict(date=day, cutoff=cutoff, source=digest(source), companies=len(cases), deadline=deadline,
                    models=list(MODELS), state=state, step=step, started=used, uncertain=uncertain,
                    left=left, upper=sum(left.values()), registrations=stamps, orders=False)

    if not plan:
        return finish("initial")
    result = lab.execute(folder, path, *MODELS)
    for name, stage in result["stages"].items():
        if stage["state"] in ("complete", "not_applicable"):
            completed[name] = stage["records"]
    if "initial" not in completed:
        if reg:
            raise ValueError("登録済みなのに初回の検査を再現できません")
        return finish("initial", result["state"] == "held")
    if not reg:
        if result["state"] == "held":
            return finish(result["stopped_at"], True)
        return finish("register")
    check = forward.initial(root, folder, path)
    if digest(check) != digest(reg["initial"]):
        raise ValueError("初回の回答と事前登録が異なります")
    stamps["register"] = reg["frozen_at"]
    if result["state"] != "complete":
        if control.exists():
            raise ValueError("対照が登録済みなのに当初の検査が不足しています")
        return finish(result["stopped_at"], result["state"] == "held")

    plan, cases, first, _ = team_extension.baseline(folder, path)
    risk_protocol = folder / "visibility" / "protocol" / (plan["date"]+".json")
    if not risk_protocol.exists():
        if used["visibility"] or control.exists():
            raise ValueError("リスクの確認計画がありません")
        return finish("visibility")
    checked, _ = risk.conduct(folder, plan, plan, cases, first)
    if checked["state"] != "complete":
        if control.exists():
            raise ValueError("対照登録済みなのに回答が不足しています")
        return finish("visibility", checked.get("stop_reason") != "limit")
    completed["visibility"] = len(checked["logs"])
    if not control.exists():
        return finish("controls")
    fixed, _ = team_controls.run(root, ledger, path, folder, MODELS[1])
    if forward.stamp(fixed["frozen_at"]) > now:
        raise ValueError("対照登録時刻が未来です")
    stamps["controls"] = fixed["frozen_at"]
    args = SimpleNamespace(input=path, folder=folder, revised=None, supplement=False)
    base, packets, settings, _ = debate.inputs(args)
    caps["deliberation"] = debate.needed(packets[day][1])
    if not (base/day/debate.NAME/"protocol"/file).exists():
        if used["deliberation"] or full.exists():
            raise ValueError("全論点の確認計画がありません")
        return finish("deliberation")
    rows, _ = debate.conduct(base, packets, settings)
    item = rows[day]
    if item["state"] != "complete":
        if full.exists():
            raise ValueError("全論点が登録済みなのに回答が不足しています")
        return finish("deliberation", item.get("stop_reason") != "limit")
    completed["deliberation"] = len(item["logs"])
    if not full.exists():
        return finish("separate")
    _, record, _, _, _ = extra.verify(root, ledger, args)
    if forward.stamp(record["frozen_at"]) > now:
        raise ValueError("全論点の登録時刻が未来です")
    stamps["separate"] = record["frozen_at"]
    return finish("done")


def show(status):
    print(status["date"], "資料の締め", status["cutoff"], status["companies"], "社")
    print(STATES[status["state"]], LABELS[status["step"]], "登録期限", status["deadline"] or "初回登録前・未照合")
    for key, at in status["registrations"].items():
        print(LABELS[key], at)
    for key in CAPS:
        print(LABELS[key], "開始", status["started"][key], "残り最大", status["left"][key])
    print("開始済み", sum(status["started"].values()), "残り最大", status["upper"],
          "回。未確定の対象を含む条件上の上限です。注文なし。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    args = parser.parse_args(argv)
    status = progress(forward.root_dir(), forward.ledger_path(), args.input, args.folder, datetime.now(JST))
    show(status)
    return int(status["state"] in ("held", "closed"))


if __name__ == "__main__":
    raise SystemExit(main())
