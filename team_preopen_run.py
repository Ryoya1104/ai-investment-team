"""同じ実測資料の検査を未完了箇所から一度だけ進める。定期実行・注文なし。"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time
from pathlib import Path
from types import SimpleNamespace

import chatgpt_research
from swing.forward import JST, digest
import team_controls
import team_deliberation as debate
import team_deliberation_forward as separate
import team_extension
import team_forward as forward
import team_inputs
import team_preopen_status as audit
import team_research_run as lab
import team_risk_probe as risk
import team_session

MODELS = audit.MODELS
LIMIT = sum(audit.CAPS.values())
REGISTERS = ("register", "controls", "separate")


def session(exe):
    if not exe:
        raise ValueError("新規の検査には公式CLIを指定してください")
    exe = exe.resolve(strict=True)
    options = chatgpt_research.settings(exe)
    for name in MODELS:
        chatgpt_research.arguments(exe, "schema", name)
    return options, lambda name, job: chatgpt_research.infer(exe, name, job)


def run(root, ledger, path, folder, limit, clock, *, register=False, client=None, connect=None, notice=None):
    if type(limit) is not int or not 0 <= limit <= LIMIT or (limit and not register):
        raise ValueError("一回分の新規上限と登録の指定を確認してください")
    folder = team_inputs.private_folder(folder)

    def check():
        return audit.progress(root, ledger, path, folder, clock())

    status = check()
    if not limit or status["state"] != "ready":
        return status, 0
    day = status["date"]
    if forward.stamp(status["cutoff"]) < datetime.combine(date.fromisoformat(day), time(15, 30), JST):
        raise ValueError("候補日の日足が確定する前の資料です")
    start, fresh = sum(status["started"].values()), 0
    rows = None
    if status["deadline"]:
        deadline = forward.stamp(status["deadline"])
    else:
        if client is None:
            raise ValueError("初回の締め切りには営業日の照合が必要です")
        rows = forward.calendar(day, client)
        next_day = forward.sessions(day, rows)[0]
        deadline = datetime.combine(date.fromisoformat(next_day), time(9), JST)
    source = status["source"]
    settings = runner = None
    args = SimpleNamespace(input=path, folder=folder, revised=None, supplement=False)
    while status["state"] == "ready":
        step = status["step"]
        if clock() >= deadline:
            return dict(status, state="closed", deadline=deadline.isoformat()), fresh
        remaining = limit-fresh
        if not remaining and step not in REGISTERS:
            break
        if digest(team_inputs.load(path)) != source:
            raise ValueError("途中で資料が変わりました")
        if step not in REGISTERS and runner is None:
            if connect is None:
                raise ValueError("公式CLIが必要です")
            settings, execute = connect()
            runner = team_session.TimedRunner(execute, clock, deadline)
            if (folder/"plan").exists():
                info, cases = team_session.source(path)
                team_session.plan_for(folder, info, cases, MODELS[0], settings)
        if notice:
            notice(step, fresh, remaining)
        used = 0
        if step == "register":
            first = forward.initial(root, folder, path)
            if first["source"] != source:
                raise ValueError("初回の資料が変わりました")
            forward.register(ledger, first, clock, calendar_rows=rows)
        elif step == "controls":
            team_controls.run(root, ledger, path, folder, MODELS[1], clock)
        elif step == "separate":
            separate.verify(root, ledger, args, clock)
        elif step in lab.CAPS:
            initial = step == "initial"
            n = min(remaining, lab.CAPS["initial"] if initial else sum(lab.CAPS.values()))
            trial = lab.execute(folder, path, *MODELS, n, settings=settings, runner=runner,
                                through="initial" if initial else "prior")
            used = trial["fresh"]
        elif step == "visibility":
            plan, cases, first, _ = team_extension.baseline(folder, path)
            _, used = risk.conduct(folder, plan, plan, cases, first, min(remaining, risk.LIMIT), runner)
        elif step == "deliberation":
            base, packets, saved, _ = debate.inputs(args)
            if saved != settings:
                raise ValueError("元の検査の設定と異なります")
            n = min(remaining, debate.needed(packets[day][1]))
            _, used = debate.conduct(base, packets, settings, n, runner)
        else:
            raise ValueError("未対応の段階です")
        if not 0 <= used <= remaining:
            raise ValueError("一回の上限と使用回数が一致しません")
        fresh += used
        status = check()
        if (status["source"] != source or sum(status["started"].values()) != start+fresh
                or status["deadline"] and forward.stamp(status["deadline"]) != deadline):
            raise ValueError("保存した資料・依頼数または期限に差があります")
        if not used and status["step"] == step and status["state"] == "ready" and clock() < deadline:
            raise ValueError("未完了の処理を進められません")
    if not status["deadline"]:
        status = dict(status, deadline=deadline.isoformat())
    return status, fresh


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--codex", type=Path)
    args = parser.parse_args(argv)
    if args.limit and (not args.register or not args.codex):
        parser.error("新規実行には --register と --codex が必要です")

    def notice(step, used, remaining):
        print("次の処理", audit.LABELS[step], "今回の新規", used, "残りの枠", remaining, flush=True)

    status, fresh = run(forward.root_dir(), forward.ledger_path(), args.input, args.folder, args.limit,
                        lambda: datetime.now(JST), register=args.register, client=forward.load_client,
                        connect=lambda: session(args.codex), notice=notice)
    audit.show(status)
    print("今回の新規依頼", fresh, "上限", args.limit, "研究上の登録のみ。注文なし。")
    return int(status["state"] in ("held", "closed") or args.limit and status["state"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
