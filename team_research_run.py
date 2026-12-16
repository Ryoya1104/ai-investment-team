"""明示した1回分の依頼上限で研究用の比較を実行または再生する。発注・登録・定期実行なし。"""
from __future__ import annotations

import argparse
from pathlib import Path

import chatgpt_research
from earnings_study import read
from light_windows import root_dir
from swing.forward import digest
import team_cross
import team_dialogue
import team_evidence
import team_inputs
import team_note_probe
import team_notes
import team_peer
import team_prior
import team_repeat
import team_session as trial
import team_synthesis

CAPS = dict(initial=14, repeat=8, notes=4, cross=5, peer=6, dialogue=5, evidence=8, synthesis=8, prior=8)
LABELS = dict(initial="初回と順序検査", repeat="反証の反復", notes="決算の注記", cross="論点別の再応答",
              peer="別モデルでの比較", dialogue="対話", evidence="事実確認", synthesis="統括の比較",
              prior="弱気の初回判定の比較")


def validate(model, peer, limit, through):
    if not model or not peer or model == peer:
        raise ValueError("異なる2つのモデルが必要です")
    for name in (model, peer):
        chatgpt_research.arguments("codex", "schema", name)
    if type(limit) is not int or not 0 <= limit <= sum(CAPS.values()) or through not in CAPS:
        raise ValueError("試験の範囲と新規上限を確認してください")


def materials(path):
    meta, cases = trial.source(path)
    if path is None:
        return meta, cases, {}, team_note_probe.examples()
    data = team_inputs.load(path)
    if digest(data) != meta["source_sha256"]:
        raise ValueError("資料の版が変わりました")
    restored = team_notes.restore(root_dir(), data["report"])
    notes = {k: row["notes"] for k, row in restored.items()}
    return meta, cases, notes, team_note_probe.extract(cases, notes)


def execute(out, path, model, peer, limit=0, *, settings=None, runner=None, through="prior"):
    validate(model, peer, limit, through)
    if limit and (not settings or runner is None):
        raise ValueError("新規実行にはCLIの設定が必要です")
    out = team_inputs.private_folder(out)
    meta, cases, flags, note_data = materials(path)
    plan = trial.plan_for(out, meta, cases, model, settings if limit else None)
    # 後半の別モデルを初回から指定して固定する。旧試験を読むだけならファイルを増やさない。
    config = dict(date=plan["date"], baseline=digest(plan), peer=peer, version=1, caps=CAPS)
    existing = out / "peer" / "protocol" / (plan["date"] + ".json")
    if existing.exists() and read(existing)["requested"] != peer:
        raise ValueError("既存の比較モデルと異なります")
    protocol = out / "research"
    if limit or protocol.exists():
        trial.fixed(protocol, plan["date"], config, bool(limit))
    stages, fresh = {}, 0
    first = None

    def step(name, available):
        # 後続試験は元の初回記録の照合と同じ関数を使う。照合し直した件数は追加依頼に数えない。
        if name == "initial":
            return trial.evaluate(out, plan, cases, available, runner, probe=True)
        if name == "repeat":
            return team_repeat.sample(out, plan, cases, available, runner)
        if name == "notes":
            return team_note_probe.evaluate(out, plan, first, note_data, available, runner)
        if name == "cross":
            return team_cross.evaluate(out, plan, cases, first, flags, available, runner)
        module = dict(peer=team_peer, dialogue=team_dialogue, evidence=team_evidence,
                      synthesis=team_synthesis, prior=team_prior)[name]
        return module.evaluate(out, plan, cases, first, flags, peer, available, runner)

    for name, cap in CAPS.items():
        unstarted = (not limit and name != "initial" and not (out / name).exists()
                     and (name != "repeat" or not list((out / "calls").glob("*_trial*"))))
        if (limit and fresh == limit) or unstarted:
            return dict(state="limit", stopped_at=name, fresh=fresh, stages=stages)
        room = min(limit-fresh, cap)
        record, n = step(name, room)
        if not 0 <= n <= room:
            raise ValueError("新規依頼の回数が上限と一致しません")
        fresh += n
        status = record["state"]
        stage = stages[name] = dict(state=status, fresh=n)
        if status not in ("complete", "not_applicable"):
            reason = record.get("stop_reason", "invalid_answer")
            stage.update(state="limit" if reason == "limit" else "held", reason=reason)
            return dict(state=stage["state"], stopped_at=name, fresh=fresh, stages=stages)
        stage["records"] = len(record["logs"])
        if name == "initial":
            first = record
            stage.update(single=first["comparison"]["single"], lead=first["comparison"]["lead"])
        if name == through:
            break
    return dict(state="complete", fresh=fresh, stages=stages)


def run(out, path, model, peer, limit=0, *, exe=None, through="prior"):
    validate(model, peer, limit, through)
    settings = runner = None
    if limit:
        if not exe:
            raise ValueError("公式CLIを指定してください")
        exe = exe.resolve(strict=True)
        settings = chatgpt_research.settings(exe)

        def runner(requested, job):
            return chatgpt_research.infer(exe, requested, job)

    return execute(out, path, model, peer, limit, settings=settings, runner=runner, through=through)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--input", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--peer-model", required=True)
    parser.add_argument("--limit", type=int, required=True, help="全段階を通じた新規上限。0は再生のみ")
    parser.add_argument("--through", choices=list(CAPS), default="prior")
    parser.add_argument("--codex", type=Path)
    args = parser.parse_args(argv)
    result = run(args.out, args.input, args.model, args.peer_model, args.limit, exe=args.codex,
                 through=args.through)
    print(result["state"], "新規", result["fresh"], "上限", args.limit)
    for k, item in result["stages"].items():
        print(LABELS[k], item["state"], "新規", item["fresh"], "完了記録", item.get("records", "未確定"))
        if k == "initial" and "lead" in item:
            print("研究用の優先　単独", item["single"], "統括", item["lead"])
    if result.get("stopped_at"):
        where = result["stopped_at"]
        reason = result["stages"].get(where, {}).get("reason", "limit")
        explanation = {"limit": "上限に達しました。未実施の依頼が残っています。",
                       "unavailable": "試行が開始されましたが回答を確認できません。再送しません。",
                       "invalid_answer": "回答の不足または不備があります。再送しません。"}
        print("停止段階", LABELS[where], explanation[reason])
    print("価格比較用の登録・注文はしていません。")
    return int(result["state"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
