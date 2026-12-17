"""クラウド移行試験。日次の選考と匿名3役の受け渡しのみ。注文・帳簿・モデルAPIなし。"""
import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import light_rehearsal
import light_schedule
import light_study
from light_windows import client_for
from paper_book import RULES, balance, moment
from paper_daily import exclusive
import paper_selection
import paper_trio
from swing.forward import JST, digest
from swing.record_store import save_once
import team_exchange
import team_inputs
from team_review import Budget
import team_session


class Fixture(light_rehearsal.Market):
    def __init__(self):
        super().__init__()
        self.now = self.now.replace(hour=20, minute=45)
        self.subjects = ["10910", "10980"]  # light_rehearsal の固定乱数で抽出される2社

    def _get(self, path, params):
        if path == "/fins/earnings-date":
            return [dict(Code=params["code"], PubDate=self.day, FQName="3Q", FYE="1231",
                         SchDate=(self.now.date() + timedelta(days=90)).isoformat())]
        return super()._get(path, params)


def prepare(root, factory, clock, *, min_stocks=1000):
    now = clock().astimezone(JST)
    day = now.date().isoformat()
    if now < moment(day, 20, 15):
        raise ValueError("夜間資料の更新前です")
    path = root / "inputs" / (day + ".json")
    if path.exists():
        return path
    run = light_schedule.job(root, factory=factory, clock=clock, first=now.date(), min_stocks=min_stocks)
    if run["date"] != day or clock().astimezone(JST).date() != now.date():
        raise ValueError("取得中に日付が変わりました")
    if run["status"] == "not_due":
        return None
    if run["status"] not in ("ok", "history_shortfall") or run["target_days"] != [day]:
        raise ValueError("当日分の照合未完了")
    audit, coverage, sha = light_study.inputs(root, day)
    study = light_study.read_saved(root, day, sha)
    market, _ = light_study.market(root, day, audit, coverage)
    budget = Budget(RULES["capital"], RULES["risk_pct"], RULES["slots"], RULES["earnings_days"])
    paper_selection.freeze(root, path, run, day, study, market, balance(budget.capital), budget)
    return path


class Waiting(Exception):
    """次に必要な匿名依頼を呼び出し元へ返す。"""


def parse(text):
    return json.loads(text, object_pairs_hook=team_exchange.unique)


def review(path, now, reply=None):
    now = now.astimezone(JST)
    snapshot = team_inputs.load(path)
    day = snapshot["date"]
    report = snapshot["report"]
    cutoff = datetime.fromisoformat(report["cutoff"])
    labels = snapshot["labels"]
    if (day != now.date().isoformat() or snapshot["version"] != 4
            or not moment(day, 20, 15) <= cutoff <= now or cutoff.astimezone(JST).date() != now.date()
            or report["model_calls"] or list(report["rows"]) != list(labels)
            or len(labels) > paper_selection.CAP):
        raise ValueError("当日審査資料が不正です")
    if not labels:
        if reply is not None:
            raise ValueError("回答不要です")
        return f"{day} 模擬研究・審査対象なし。発注なし"
    meta, cases = team_session.source(path)
    pending = []
    folder = path.parent.parent / "responses"
    saved_roles = [role for role in paper_trio.ROLES if (folder / role / path.name).exists()]
    if tuple(saved_roles) != paper_trio.ROLES[:len(saved_roles)]:
        raise ValueError("保存された役の順番が不正です")

    def answer(job):
        role = job["name"]
        token = digest([meta, job])
        saved = folder / role / path.name
        if saved.exists():
            data = parse(saved.read_text(encoding="utf8"))
            if data.pop("checksum") != digest(data) or data.pop("date") != day:
                raise ValueError("保存した回答が変わりました")
        elif reply is None or pending:
            raise Waiting(dict(id=token, role=role, prompt=job["prompt"]))
        else:
            data = reply
            pending.append((role, dict(data, date=day)))
        if not isinstance(data, dict) or set(data) != {"id", "answers"} or data["id"] != token:
            raise ValueError("回答と依頼が一致しません")
        return json.dumps(data["answers"], ensure_ascii=False)

    try:
        rows = paper_trio.classify(cases, answer)
    except Waiting as exc:
        result = exc.args[0]
    else:
        output = [f"{day} 模擬研究・{len(rows)}社・発注なし（実口座の照合対象外）"]
        for key, opinions in rows.items():
            evidence = team_exchange.observations(cases[key])
            output.append(key)
            for title, opinion in opinions.items():
                reason = evidence.get(opinion["根拠"], "根拠指定なし")
                output.append(f'{title}　{opinion["評価"]}　{reason}')
        result = "\n".join(output)
    # classify が選択肢・対象社・重大な反証を検査した後だけ保存する。
    if reply is not None:
        if not pending:
            raise ValueError("全役の回答が確定済みです")
        role, record = pending[0]
        save_once(folder / role, day, dict(record, checksum=digest(record)), indent=2)
    return result


def demo(root):
    api = Fixture()
    path = prepare(root, lambda: api, lambda: api.now, min_stocks=30)
    task = review(path, api.now)
    for role in paper_trio.ROLES:
        if not isinstance(task, dict) or task["role"] != role:
            raise ValueError("試験の引き渡し順が異なります")
        cases = parse(task["prompt"].split("\n", 1)[1])
        answers = {key: case["選択肢"][0] for key, case in cases.items()}
        task = review(path, api.now, dict(id=task["id"], answers=answers))
    if not isinstance(task, str) or review(path, api.now) != task:
        raise ValueError("結果を再現できません")
    return "架空データ・定型応答、通信・モデル呼び出し0回\n" + task


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true", help="通信なしで一時領域だけを使用")
    mode.add_argument("--collect", action="store_true", help="当日分のJ-Quants Light取得")
    mode.add_argument("--review", action="store_true", help="次の依頼または確認結果を表示")
    mode.add_argument("--answer", action="store_true", help="標準入力から1役分のJSONを受け取る")
    parser.add_argument("--sample", action="store_true", help="架空2社で回答の受け渡しを練習")
    args = parser.parse_args(argv)
    if args.sample and (args.demo or args.collect):
        parser.error("--sample は --review または --answer と併用してください")
    if args.demo:
        with TemporaryDirectory() as tmp:
            print(demo(Path(tmp)))
        return 0
    root = Path.home() / (".autovest-cloud-sample" if args.sample else ".autovest-cloud-preview")
    try:
        root.mkdir(mode=0o700, exist_ok=True)
        with exclusive(root):
            clock = light_schedule.now
            day = clock().date().isoformat()
            path = root / "inputs" / (day + ".json")
            if args.sample:
                api = Fixture()
                clock = lambda: api.now
                path = prepare(root, lambda: api, clock, min_stocks=30)
            elif args.collect:
                if not path.exists() and not os.environ.get("JQUANTS_API_KEY"):
                    print("J-Quantsの鍵が未設定。通信なし・審査保留")
                    return 1
                path = prepare(root, lambda: client_for(os.environ["JQUANTS_API_KEY"]), light_schedule.now)
                if path is None:
                    print(day, "休場・審査なし")
                    return 0
            reply = parse(sys.stdin.read()) if args.answer else None
            if args.answer and not isinstance(reply, dict):
                raise ValueError("回答形式が不正です")
            result = review(path, clock(), reply)
            if args.sample:
                result = "架空試験・" + result if isinstance(result, str) else dict(result, sample=True)
            print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, OverflowError, team_session.Pending):
        print("審査保留。時刻・当日資料・取得状態・回答を確認してください。発注なし")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
