"""架空の週末5例で、次週に試す研究案と反証条件を初回回答で固定する。"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import local_analyst
import model_calls
from earnings_study import read
from swing.dividends import unique
from swing.forward import digest
from swing.record_store import save_once

AS_OF = "2026-03-06T16:30:00+09:00"
DAY = AS_OF[:10]

# 銘柄別の損失、週全体の損失、枠・余力で見送りETFを上回った例の有無。
STATES = {
    "loss": (True, True, False),
    "offset": (True, False, False),
    "miss": (False, False, True),
    "loss_miss": (True, True, True),
    "offset_miss": (True, False, True),
}
ACTIONS = {
    "base": "変更なし。根拠が弱ければこの案を選べる",
    "pause": "前週に損失があった銘柄だけ、新規注文を翌週見送る",
    "rank": "同日候補が複数なら当日までの20営業日騰落率が高い順にする",
    "both": "pause を適用し、残りの候補に rank を適用する",
}


def choices(key):
    loss, _, missed = STATES[key]
    return [k for k, usable in (("base", True), ("pause", loss), ("rank", missed),
                                ("both", loss and missed)) if usable]


def problem(key):
    loss, negative, missed = STATES[key]
    options = "\n".join(f"- {k}　{ACTIONS[k]}" for k in choices(key))
    prompt = f"""日本株の模擬口座を調べる研究担当として、次週だけ試す仮説を1つ考える。
架空の金曜日の引け後に判明した事実
・保有分を含む週次損益が負の銘柄　{'あり' if loss else 'なし'}
・口座全体の費用控除後の週次損益　{'赤字' if negative else 'ゼロ以上'}
・枠や余力で見送った銘柄のうち、今週5日後の成績が確定し同期間のETFを上回った例　{'あり' if missed else 'なし'}
比較の対照は銘柄コード順。日々の新規は最大1件。費用も余力も出口も固定する。
実際の取引はしない。次週以後の情報を仮定せず、事実と予想を区別する。
選べる試験
{options}
action に試す案を1つ選び、hypothesis に理由と予想を、falsifier にその予想が外れたと判断する具体的な結果を書く。
損益差と最大下落率を同じ経路で比較する。日本語で各1文。JSON以外の出力は不要。"""
    fields = dict(action=dict(enum=choices(key)), hypothesis=dict(type="string"), falsifier=dict(type="string"))
    schema = dict(type="object", properties=fields, required=list(fields), additionalProperties=False)
    return dict(task=dict(prompt=prompt), prompt_hash=digest(prompt), schema=schema, state=list(STATES[key]))


def protocol(model, settings):
    if not all(isinstance(s, str) and s.strip() for s in (model, settings)):
        raise ValueError("モデルと実行設定の版が必要です")
    sources = [Path(__file__), Path(model_calls.__file__)]
    return dict(date=DAY, as_of=AS_OF, stage="synthetic_weeks", model=model, settings=settings, repeat=1,
                tasks={k: problem(k) for k in STATES},
                version={p.name: digest(p.read_text(encoding="utf-8")) for p in sources})


def parse(key, text):
    obj = json.loads(text.strip().removesuffix("[end of text]").rstrip(), object_pairs_hook=unique)
    if not isinstance(obj, dict) or set(obj) != {"action", "hypothesis", "falsifier"}:
        raise ValueError("仮説の形式が違います")
    if obj["action"] not in choices(key):
        raise ValueError("この状況では選べない仮説です")
    if (not all(isinstance(s, str) and s.strip() for s in obj.values())
            or obj["hypothesis"].strip() == obj["falsifier"].strip()):
        raise ValueError("仮説と反証条件を別々に記述してください")
    return obj


def check(out):
    plan = read(out / "plan" / (DAY + ".json"))
    if plan != protocol(plan["model"], plan["settings"]):
        raise ValueError("固定後に試験コードまたは指示文が変わりました")
    rows = {}
    tokens = elapsed = 0
    for key, folder, identity in model_calls.jobs(out, plan):
        status, result = model_calls.response_for(folder, identity)
        row = rows[key] = dict(status=status)
        if result is None:
            continue
        if result["model"] != plan["model"]:
            raise ValueError("事前設定と異なるモデルです")
        tokens += result["tokens"]
        elapsed += result["ms"]
        try:
            proposal = parse(key, result["text"])
        except ValueError:
            row.update(status="invalid")
        else:
            row.update(status="valid", proposal=proposal)
    return dict(date=DAY, as_of=AS_OF, stage=plan["stage"], model=plan["model"], plan=digest(plan),
                started=sum(x["status"] != "pending" for x in rows.values()),
                valid=sum(x["status"] == "valid" for x in rows.values()), tokens=tokens, ms=elapsed, rows=rows)


def run(out, model, settings, runner, *, limit=1):
    if type(limit) is not int or limit < 1:
        raise ValueError("呼び出し上限は正の整数にしてください")
    plan = protocol(model, settings)
    save_once(out / "plan", DAY, plan, indent=2)
    check(out)
    model_calls.collect(out, plan, runner, limit)
    return check(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    propose = sub.add_parser("propose")
    for flag in ("engine", "weights", "out"):
        propose.add_argument("--" + flag, type=Path, required=True)
    propose.add_argument("--limit", type=int, default=1)
    sub.add_parser("check").add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "propose":
            tasks = [problem(k) for k in STATES]
            shapes = {x["task"]["prompt"]: x["schema"] for x in tasks}
            result = run(args.out, *local_analyst.setup(args.engine, args.weights, shapes), limit=args.limit)
        else:
            result = check(args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(args.command == "check" and result["valid"] != len(STATES))
    except subprocess.SubprocessError as exc:
        parser.error(f"端末内の実行に失敗しました（{type(exc).__name__}）")
    except (KeyError, TypeError, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
