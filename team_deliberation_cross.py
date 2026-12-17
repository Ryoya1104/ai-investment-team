"""統括が読む全論点を同じにし、追加の注意書きがない場合と比較する。"""
from __future__ import annotations

import argparse
from datetime import date
import json
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_deliberation as trial
import team_exchange as ex
import team_focus_trial as common

ARMS = trial.ARMS[2:]
NAME = "crossed"
GUIDE = dict(baseline=trial.GUIDE, arms=list(ARMS), guidance="", keep_inputs=True, orders=False)


def materials(data, earlier, key):
    return trial.materials(data["team"], data["topics"], earlier["rounds"], key)


def verify_question(data, prior, key):
    targets = [v for v in prior["logs"] if v["name"] == key]
    if (len(targets) != 1 or targets[0]["actor"] != "original" or targets[0]["status"] != "completed"):
        raise ValueError("比較元の統括の記録を確認できません")
    request = {}
    previous = prior["turns"][key]

    def confirm(job):
        request.update(job, name=key)
        if targets[0]["request"] != digest(request) or request["prompt"].count(trial.TIMING) != 1:
            raise ValueError("同じ説明と根拠の選択肢を復元できません")
        return json.dumps(dict(previous["rows"], 優先=previous["priority"]))

    checked = ex.appraisal(data["cases"], confirm, materials(data, prior, key),
                           reverse=key.endswith("_reverse"), guidance=trial.TIMING)
    if checked != previous or checked["priority"] is None:
        raise ValueError("比較元の評価または優先が不正です")
    request["prompt"] = request["prompt"].replace(trial.TIMING, "")
    return digest(request)


def setup(packets, previous):
    if set(packets) != set(previous):
        raise ValueError("全論点の検査を完了してください")
    samples = {}
    for day, (old, data) in packets.items():
        record = previous[day]
        subject = {}
        if record["state"] == "complete":
            if (not data or record["protocol"] != digest(old) or old["subjects"] != digest(data)
                    or record["date"] != day or old["date"] != day or record["topics"] != data["topics"]
                    or record["compared"] != bool(data["topics"]) or data["initial"] != record["turns"]["original"]
                    or (data["rounds"] is not None and record["rounds"] != data["rounds"])):
                raise ValueError("全論点の対話が一致しません")
            trial.validate(record["topics"], record["rounds"])
            if record["compared"]:
                expected = {k: verify_question(data, record, k) for k in ARMS}
                subject = dict(inputs=data, rounds=record["rounds"], expected=expected)
        elif record["state"] != "not_applicable" or data:
            raise ValueError("比較元の全論点を確認できません")
        plan = dict(date=day, version=1, baseline=digest(record), mode=old["mode"], source=old["source"],
                    initial=record["state"], models=list(trial.MODELS), instructions=digest(GUIDE),
                    subjects=digest(subject), orders=False, changes_priority=False)
        samples[day] = plan, subject
    return samples


def prepare(root, packets, settings):
    previous, added = trial.conduct(root, packets, settings)
    if added:
        raise ValueError("比較元を確認するだけの処理です")
    return setup(packets, previous), previous


def examine(data, call):
    inputs, turns = data["inputs"], {}
    for arm in ARMS:
        def ask(job):
            item = dict(job, name=arm)
            if data["expected"][arm] != digest(item):
                raise ValueError("統括の説明以外の箇所が変わりました")
            return call("original", item)

        answer = ex.appraisal(inputs["cases"], ask, materials(inputs, data, arm), reverse=arm.endswith("_reverse"))
        if answer["priority"] is None or set(answer["rows"]) != set(inputs["cases"]):
            return dict(state="held", stopped_at=arm)
        turns[arm] = answer
    return dict(state="complete", turns=turns)


def maximum(samples):
    return len(ARMS)*sum(bool(subject) for _, subject in samples.values())


def conduct(root, samples, settings, limit=0, runner=None, through=None, progress=None):
    if limit > maximum(samples):
        raise ValueError("対話のある検査の上限を超えています")
    return common.run(root, samples, settings, limit, runner, through, progress, name=NAME,
                      instructions=GUIDE, per_day=len(ARMS), experiment=examine)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trial.options(parser)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--codex", type=Path)
    args = parser.parse_args(argv)
    common.check(args, parser)
    if args.inspect and (args.limit or args.through) or args.limit and not args.codex:
        parser.error("確認時は上限0、追加の試行には公式CLIを指定してください")
    root, packets, settings, _ = trial.inputs(args)
    samples, _ = prepare(root, packets, settings)
    if args.inspect:
        print("当初の質問と照合", len(samples), "日、初回の上限", maximum(samples))
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLIの設定と一致しません")
        chatgpt_research.arguments(exe, "schema", trial.MODELS[0])

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def show(day, result, n):
        print(day, result["state"], result.get("stopped_at", ""), "新規", n, flush=True)

    end = args.through.isoformat() if args.through else None
    results, n = conduct(root, samples, settings, args.limit, runner, end, show)
    print("今回の新規", n, "初回の登録・優先への反映なし")
    return int((end or max(samples)) not in results or any(v["state"] == "held" for v in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
