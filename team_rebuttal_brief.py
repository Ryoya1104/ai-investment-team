"""反証の検査を照合して、統括が読める事実と未確認事項を区別する。"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict

from earnings_study import read
from swing.forward import digest
import team_dialogue as dialogue
import team_extension
import team_history_trial
import team_inputs
import team_objections
import team_rebuttal as debate
import team_rebuttal_run as run
import team_rebuttal_view as view
from team_session import fixed
import team_synthesis

STATUS = dict(initial="当時と同じ資料で確認", below="検査日時点も比較対象を下回る",
              middle="検査日時点は同水準・中間", above="検査日時点は比較対象を上回る",
              pending="確認を保留")
REASONS = dict(missing="直接の根拠がない", note="注記の寄与を確認する資料がない",
               finding="比較方向の不一致", evidence="引用の不一致", next="照合先の不一致",
               unsupported="資料がない場合の断定", unstable="同じ資料で回答に揺れ")
RECORDS = {"判定": "finding", "直接の根拠": "evidence", "次の照合先": "next"}


def verify_checks(report):
    items = report["items"]
    flags = defaultdict(set)
    if not items and report["state"] == "not_applicable":
        return {}, {}
    if report["state"] != "complete" or set(report["results"]) != set(debate.VISIBILITY):
        raise ValueError("各条件の回答がそろっていません")
    panels = {mode: debate.panel(items, mode) for mode in debate.VISIBILITY}
    for mode, rows in panels.items():
        groups = report["results"][mode]
        if groups["expected"] != {q: row["expected"] for q, row in rows.items()}:
            raise ValueError("照合基準と資料が異なります")
        rounds = groups["rounds"]
        if set(rounds) != {"base", "reverse"}:
            raise ValueError("順番を入れ替えた結果が必要です")
        for turn in rounds.values():
            if set(turn) != {"strong", *debate.CONDITIONS}:
                raise ValueError("再検査の条件が不足しています")
            for role, data in turn.items():
                answers = data["answers"]
                if set(answers) != set(items):
                    raise ValueError("回答した論点が一致しません")
                marks = debate.score(rows, answers, strong=role == "strong")
                if marks != data["marks"]:
                    raise ValueError("保存した採点と原回答が異なります")
                for q, result in marks.items():
                    flags[q].update(RECORDS[k] for k in result["wrong"])
                    if result["unsupported"]:
                        flags[q].add("unsupported")
        for q in rows:
            for role in rounds["base"]:
                if rounds["base"][role]["answers"][q] != rounds["reverse"][role]["answers"][q]:
                    flags[q].add("unstable")
            for turn in rounds.values():
                if turn["independent"]["answers"][q] != turn["repeat"]["answers"][q]:
                    flags[q].add("unstable")
    return panels["normal"], flags


def statement(item, check, flags, original, horizon):
    record = check["expected"]
    key = item["key"]
    if (original["entry"] not in ("主な反証", "ほかの指摘", "未選択")
            or type(original["before"]) is not bool or type(original["after"]) is not bool):
        raise ValueError("初回の評価を確認できません")
    cited = item["other"]
    if cited:
        expected = dialogue.REPLY + cited
    else:
        expected = item["old_reply"]
    if original["response"] != expected:
        raise ValueError("反証への応答が当初の記録と異なります")
    reasons = set(flags)
    if record["直接の根拠"] == debate.ABSENT:
        reasons.add("note" if key == "F5" else "missing")
    if reasons:
        status, fact = "pending", None
    else:
        status = {debate.DOWN: "below", debate.SAME: "middle", debate.UP: "above"}[record["判定"]]
        if not horizon:
            if status != "below":
                raise ValueError("当初の比較方向が違います")
            status = "initial"
        fact = check["question"]["今回の資料"][record["直接の根拠"]]
    return dict(key=key, status=status, fact=fact, reasons=sorted(reasons), check=debate.CHECK[key],
                entry=original["entry"], before=original["before"], after=original["after"],
                faded=original["before"] and not original["after"], objection=item["objection"],
                response=item["old_reply"], context=cited)


def build_day(spec, report, choices):
    panels, flags = verify_checks(report)
    rows = {}
    for q, item in report["items"].items():
        label, key = item["label"], item["key"]
        company = rows.setdefault(label, dict(claim=item["claim"], key=item["original_key"], issues={}))
        if (company["claim"] != item["claim"] or company["key"] != item["original_key"]
                or key in company["issues"] or key not in choices.get(label, {})):
            raise ValueError("当初の主張・懸念と照合できません")
        issue = statement(item, panels[q], flags[q], choices[label][key], spec["horizon"])
        company["issues"][key] = dict(issue, q=q)
    if {k: set(v["issues"]) for k, v in rows.items()} != {k: set(v) for k, v in choices.items()}:
        raise ValueError("優先から外れたものも含めて全ての懸念が必要です")
    return rows


def handoff(rows):
    result = {}
    for label, row in rows.items():
        issues = {}
        for key, item in row["issues"].items():
            cited = "別指標での補足" if item["context"] else "当時の強気の応答"
            opinion = {cited: item["response"]}
            facts = dict(当時の指摘=item["objection"], **opinion,
                         初回の弱気=item["entry"], 対話前に重視=item["before"], 対話後に重視=item["after"],
                         照合先=item["check"], 確認状況=STATUS[item["status"]])
            if item["fact"] is not None:
                facts["根拠"] = item["fact"]
            if item["reasons"]:
                facts["保留理由"] = [REASONS[k] for k in item["reasons"]]
            issues[key] = facts
        result[label] = dict(当初の強気の根拠=row["claim"], 指摘=issues)
    return result


def attention(folder, args):
    if args.input:
        snapshot = team_inputs.load(args.input)
        plan, cases, first, notes = team_extension.baseline(folder, args.input)
        other = run.history.MODELS[1]
        dialog, _ = dialogue.evaluate(folder, plan, cases, first, notes, other)
        voted, _ = team_synthesis.evaluate(folder, plan, cases, first, notes, other)
        return {snapshot["date"]: team_objections.extract(first["comparison"], voted, dialog)}
    source = read(folder / "history" / (args.as_of.isoformat()+".json"))
    trials = team_history_trial.verified_results(folder, source, guarded=True)
    return {day: team_objections.extract(r["initial"], r["test"], r["dialogue"]) for day, r in trials.items()}


def assemble(packets, reports, companies, decisions):
    view.verify(packets, reports, companies)
    if decisions.keys() != packets.keys():
        raise ValueError("対象期間が異なります")
    output = {}
    for day, (spec, _) in sorted(packets.items()):
        rows = build_day(spec, reports[day], decisions[day])
        body = dict(date=day, first=spec["cutoff"], sessions=spec["sessions"], source=digest(reports[day]),
                    priority=digest(decisions[day]), rows=rows, brief=handoff(rows), changes_priority=False,
                    orders_enabled=False, version=1)
        output[day] = dict(body, checksum=digest(body))
    return output


def load(args, *, save=False):
    folder = team_inputs.private_folder(args.folder)
    packets, reports, names = view.load(args)
    result = assemble(packets, reports, names, attention(folder, args))
    for day, record in result.items():
        fixed(folder / "rebuttal-check" / str(args.horizon) / "briefs", day, record, save)
    return result, reports, names


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    run.options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    result, _, _ = load(args, save=args.save)
    for day, record in result.items():
        items = [r for row in record["rows"].values() for r in row["issues"].values()]
        print(day, dict(Counter(v["status"] for v in items)), "当初の別指標の引用", sum(bool(v["context"]) for v in items),
              "優先から外れた", sum(v["faded"] for v in items),
              "保留理由", dict(Counter(k for v in items for k in v["reasons"])))
    print("統括の確認用に照合しました。追加の推論・優先の変更なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
