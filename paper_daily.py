"""本人のWindows上で1日1回だけ判定する研究用の模擬帳簿。実口座とは接続しない。"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import date, datetime
import os
from pathlib import Path
import subprocess
import json

import chatgpt_research as cli
from earnings_study import read
import light_review
import light_study
from light_windows import load_client, root_dir
from paper_book import RULES, commit, history, moment, balance, settle
import paper_calendar_trial as calendar_trial
import paper_dashboard as dashboard
import paper_quota
from paper_view import render
from swing.forward import digest, JST
from swing.record_store import save_once
import team_exchange as ex
import team_forward as forward
import paper_selection as selection
import paper_trio as trio
import team_inputs
from team_review import Budget
import team_session as session


def clock():
    return datetime.now(JST)


def installed_cli():
    # Windows Storeの更新で場所が変わるため、現ユーザーの登録と署名で特定。
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    command = """$ErrorActionPreference='Stop'
$p=Join-Path (Get-AppxPackage -Name OpenAI.Codex).InstallLocation 'app/resources/codex.exe'
$s=Get-AuthenticodeSignature -LiteralPath $p
if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Subject -notmatch 'OpenAI OpCo') {exit 1}
[Console]::OutputEncoding=[System.Text.Encoding]::UTF8
Write-Output $p"""
    answer = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", command],
                            env=cli.environment(), capture_output=True, timeout=40, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return Path(answer.stdout.decode("utf-8-sig").strip()).resolve(strict=True)


def start_count(folder):
    return len(list((folder/"calls").glob("*/started")))


def analyze(path, folder, deadline, now, connect):
    meta, cases = session.source(path)
    try:
        settings, execute = connect()
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError):
        return None
    plan = session.plan_for(folder, meta, cases, RULES["model"], settings)
    allowance = RULES["calls"] - start_count(folder)
    runner = session.TimedRunner(execute, now, deadline)
    result, used = trio.evaluate(folder, plan, cases, allowance, runner)
    if used > allowance or result["state"] != "complete":
        return None
    if (start_count(folder) != len(result["logs"]) or
            any(not forward.stamp(meta["cutoff"]) <= forward.stamp(j["started"])
                <= forward.stamp(j["finished"]) < deadline for j in result["logs"])):
        raise ValueError("分析時点または依頼数が不正です")
    return result


def connect():
    exe = installed_cli()
    return cli.settings(exe), lambda model, job: cli.infer(exe, model, job)


def describe(snapshot, labels):
    firms = {}
    rows = snapshot["report"]["rows"]
    if labels.keys() != rows.keys() or len(set(labels.values())) != len(labels):
        raise ValueError("日足と候補の対応が不一致です")
    for key, row in rows.items():
        firms[key] = dict(code=labels[key], name=row["name"], screen=row["research"]["screen"],
                          schedule=row["schedule"])
    return firms


def next_session(home, day, client):
    path = home/"calendar"/(day+".json")
    if not path.exists():
        rows = forward.calendar(day, client)
        forward.sessions(day, rows)
        data = dict(date=day, sessions=rows)
        save_once(path.parent, day, dict(data, checksum=digest(data)), indent=2)
    data = read(path)
    if data.pop("checksum") != digest(data) or data["date"] != day:
        raise ValueError("営業日表に相違があります")
    return forward.sessions(day, data["sessions"])[0]


def decide(root, home, day, tomorrow, prior, balances, market, study, run, now, login):
    account = balances["lead"]
    directory = home/"sessions"/day
    file = directory/"inputs"/(day+".json")
    trial = directory/"team"
    deadline = moment(tomorrow, 9)
    if now() >= deadline:
        return commit(home, prior, day, tomorrow, account, now(), "登録期限超過・新規なし",
                      calls=start_count(trial), alternatives={
                          a: dict(account=balances[a], order=None, reason="登録期限超過・新規なし")
                          for a in ("rule", "single")})
    budget = Budget(RULES["capital"], RULES["risk_pct"], RULES["slots"], RULES["earnings_days"])
    snapshot = selection.freeze(root, file, run, day, study, market, balance(RULES["capital"]), budget)
    report = snapshot["report"]
    cutoff = forward.stamp(report["cutoff"])
    if (snapshot["version"] != 4 or snapshot["date"] != day or Budget(**snapshot["budget"]) != budget
            or not moment(day, 20, 15) <= cutoff <= now()):
        raise ValueError("当日の夜間の固定資料を確認してください")
    firms = describe(snapshot, snapshot["labels"])
    cases = ex.public_cases(report["rows"], include_flat=True, defer_rebound=True)
    cases = ex.financial_cases(cases, report.get("filing_notes", {}))
    ordered = [(r["label"], r["code"]) for r in snapshot["selection"]["items"] if r.get("label")]
    if (len(firms) > selection.CAP or any(f["screen"]["status"] != "passed" for f in firms.values())
            or [(k, firms[k]["code"]) for k in cases] != ordered):
        raise ValueError("順位と審査対象が異なります")
    for label, firm in firms.items():
        firm["observations"] = ex.observations(cases[label])
    proof = None
    needs_ai = firms and any(not balances[a]["active"] for a in ("single", "lead"))
    if needs_ai and start_count(trial):
        # 異常終了後は保存済みの完了結果だけを使用。途中から依頼を送り直さない。
        meta, cases = session.source(file)
        plan = session.plan_for(trial, meta, cases)
        replay, _ = trio.evaluate(trial, plan, cases)
        proof = replay if replay["state"] == "complete" else None
        if proof and (plan["model"] != RULES["model"] or start_count(trial) != len(proof["logs"])
                      or any(not cutoff <= forward.stamp(j["started"]) <= forward.stamp(j["finished"]) < deadline
                             for j in proof["logs"])):
            raise ValueError("再生した依頼が当初の計画と一致しません")
    elif needs_ai:
        proof = analyze(file, trial, deadline, now, login)
    rows = None
    if proof:
        comparison = proof["comparison"]
        rows = comparison["rows"]
        if not comparison["complete"] or firms.keys() != rows.keys():
            raise ValueError("AIの対象会社が異なります")
        for label, firm in firms.items():
            analysis, objection, lead = (rows[label][k] for k in ("分析", "反証", "統括"))
            firm.update(assessment=lead["評価"], basis=lead["根拠"], claim=analysis["根拠"],
                        objection=objection["根拠"], challenge=objection["評価"], analysis=analysis["評価"])
    states = {arm: trio.allocate(arm, balances[arm], day, firms, rows, market) for arm in trio.ARMS}
    at = now()
    if at >= deadline:
        for state in states.values():
            state.update(order=None, reason="登録期限超過・新規なし")
    primary = states.pop("lead")
    return commit(home, prior, day, tomorrow, account, at, primary["reason"], calls=start_count(trial),
                  source=digest(snapshot), firms=firms, order=primary["order"], stopped=report["stopped"],
                  trial=digest(proof) if proof else None, alternatives=states)


def process(root, home, first, now=clock, login=connect, client=load_client):
    ledger = history(home, first)
    latest_run, dates = light_review.history(root)
    if not dates or not latest_run:
        raise ValueError("取得記録を確認してください")
    latest = dates[0]["day"]
    if moment(latest, 15, 30) > now():
        raise ValueError("未到来の日足です")
    prior = ledger[-1] if ledger else None
    day = prior["next"] if prior else first
    if prior and forward.stamp(prior["recorded"]) > now():
        raise ValueError("時刻が戻っています")
    while day <= latest:
        audit, coverage, sha = light_study.inputs(root, day)
        market, _ = light_study.market(root, day, audit, coverage)
        position = (prior["order"] or prior["account"]["active"]) if prior else None
        series = market.get(position["code"], []) if position else []
        account = settle(prior, day, series)
        if day == latest and now() < moment(day, 20, 15):
            return ledger, "当日の日足で仮計算済み。夜間資料待ち", (day, account)
        tomorrow = next_session(home, day, client)
        if day < latest and now() < moment(tomorrow, 9):
            raise ValueError("候補日と取引日が一致しません")
        study = None
        if day == latest and now() < moment(tomorrow, 9):
            events = {e["kind"]: e for e in latest_run["events"] if e["date"] == day}
            if ("links" not in events or forward.stamp(events["links"]["reviewed"]) < moment(day, 20, 15)
                    or events["links"]["status"] != "checked"):
                return ledger, "夜間資料の照合待ち", (day, account)
            study = light_study.read_saved(root, day, sha)
        balances = {"lead": account}
        for arm in ("rule", "single"):
            if prior and "alternatives" in prior:
                old = dict(prior["alternatives"][arm], next=prior["next"])
                balances[arm] = trio.advance(old, day, market)
            else:
                balances[arm] = account
        prior = decide(root, home, day, tomorrow, prior, balances, market, study, latest_run, now, login)
        ledger.append(prior)
        day = tomorrow
    if now() >= moment(day, 17):
        return ledger, day+" の日足が未着。新規判定を保留", None
    return ledger, "次の日足を待っています", None


@contextmanager
def exclusive(home):
    """タスクと手動の同時起動を防ぎ、終了時にOSが解放する。"""
    home.mkdir(parents=True, exist_ok=True)
    with (home/"paper.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def publish(home, ledger, status, pending, at):
    dashboard.replace(home/"latest.html", render(ledger, status, pending, at))
    state = dict(last=ledger[-1]["checksum"] if ledger else None, status=status,
                 pending=pending, checked=at.isoformat())
    dashboard.replace(home/"dashboard-state.json", json.dumps(state))
    refresh(home, ledger, at)


def refresh(home, ledger, at, *, offline=False):
    state = {}
    try:
        saved = read(home/"dashboard-state.json")
        if saved["last"] == (ledger[-1]["checksum"] if ledger else None):
            state = saved
    except (OSError, ValueError, KeyError, TypeError):
        pass
    status = state.get("status", "確定記録のみ")
    if state.get("checked"):
        status += "（帳簿確認 "+state["checked"][:16].replace("T", " ")+"）"
    dashboard.publish(home, ledger, status, state.get("pending"), at,
                      None if offline else lambda: paper_quota.request(installed_cli()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dashboard", action="store_true", help="保存済み回答と利用枠だけで画面更新")
    mode.add_argument("--run", action="store_true", help="模擬口座の更新。取引機能なし")
    args = parser.parse_args(argv)
    first = args.start.isoformat()
    root = root_dir()
    home = team_inputs.private_folder(root.parent/"paper-light")
    if args.dashboard:
        with exclusive(home):
            refresh(home, history(home, first), clock())
        return 0
    if not args.run:
        records = history(home, first)
        info = records[-1] if records else None
        print(first, "模擬記録", len(records), "件", "直近", info["date"] if info else "未開始")
        if info:
            print(info["reason"], "AI", info["calls"], "仮評価額", info["account"]["equity"])
        return 0
    with exclusive(home):
        try:
            records, status, pending = process(root, home, first)
        except Exception as error:
            try:
                records = history(home, first)
            except Exception:
                records = []
            publish(home, records, "要確認・新規保留　"+type(error).__name__, None, clock())
            raise
        try:
            calendar_trial.update(root, home, records, pending, clock)
        except Exception as error:
            # 既存帳簿の表示を継続し、比較実験の不調だけを明示する。
            status += "　決算比較の更新保留（"+type(error).__name__+"）"
        publish(home, records, status, pending, clock())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
