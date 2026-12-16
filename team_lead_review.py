"""統括が議論と検査済みの根拠を読む前後で、事実と見方を別に照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from pathlib import Path

import chatgpt_research
from earnings_study import read
from swing.forward import digest
import team_exchange as ex
import team_extension
import team_inputs
from team_note_probe import KINDS
import team_rebuttal as debate
import team_rebuttal_brief as brief
import team_rebuttal_run as run
from team_synthesis import STANCES

MODES = ("observations", "discussion", "checked", "repeat")
ACTORS = ("original", "peer")
ORDERS = ("base", "reverse")
LIMIT = len(MODES)*len(ACTORS)*len(ORDERS)
REASONS = ("現在も弱い", "中間のため要確認", "上回った後の継続を点検", "資料不足を確認", "選択なし")
FIELDS = ("仮説", "次に重視", "選択理由")


def prepare(record, report, notes):
    if record["source"] != digest(report):
        raise ValueError("統括用の報告と原回答が異なります")
    rows = {}
    for label, company in record["rows"].items():
        issues, references, answers, links, expected = {}, {}, {}, {}, {}
        for key, row in company["issues"].items():
            item = report["items"][row["q"]]
            if item["label"] != label or item["key"] != key or company["claim"] != item["claim"]:
                raise ValueError("当初の論点・会社が異なります")
            for k, text in item["evidence"].items():
                if k != "F5" and references.setdefault(k, text) != text:
                    raise ValueError("同じ指標の観測が一致しません")
            fact = row["objection"]
            if key == "F5" and notes.get(label):
                fact = "比較上の注意　"+"・".join(KINDS[k] for k in notes[label])
            issues[key] = dict(当時の指摘=fact, 今回の比較=debate.SUBJECT[key])
            answers[key] = dict(当時の弱気=item["prior"], 当時の応答=row["response"])
            if row["fact"] is not None:
                if item["evidence"].get(key) != row["fact"] or key == "F5":
                    raise ValueError("検査済みの観測が一致しません")
                links[key] = key
            value = item["value"]
            expected[key] = debate.UNKNOWN if value is None else debate.DIRECTIONS[value+1]
        columns = {k: f"資料{i}" for i, k in enumerate(sorted(references, key=lambda k: digest([label, k])), 1)}
        material = dict(当初の強気の根拠=company["claim"], 論点=issues,
                        今回の資料={col: references[k] for k, col in columns.items()})
        rows[label] = dict(material=material, discussion=answers, expected=expected,
                           links={k: columns[ref] for k, ref in links.items()})
    return rows


def request(rows, mode, reverse):
    inputs, choices = {}, {}
    for label, row in rows.items():
        data = dict(row["material"])
        if mode != "observations":
            data["当時の対話"] = row["discussion"]
        if mode == "checked":
            data["照合済みの資料番号"] = row["links"]
        inputs[label] = data
        keys = list(row["expected"])
        choices[label] = {"仮説": STANCES, "次に重視": [*keys, ex.SKIP], "選択理由": REASONS,
                          **{key: debate.DIRECTIONS for key in keys}}
    guide = ("統括の立場で当初の強気仮説を点検する。論点ごとに、今回の比較で問う指標の方向を"
             "今回の資料だけで答える。過去の発言、別の指標、多数の支持は今回の直接の資料ではない。"
             "中間・横ばい・ゼロは同水準。直接比較できなければ確認不能。発言や資料番号だけで方向を決めない。"
             "注記は利益への寄与を問う。次に最も重視する論点と、今回の比較に基づくその選択理由を1つ選ぶ。"
             "比較の対象を上回った論点でも継続を点検できる。有力な候補がなければ留保と選択なし。"
             "仮説の支持の強弱は、個別の比較の方向と分け、判断できなければ保留する。")
    return ex.job(mode + ("_reversed" if reverse else ""), guide, inputs, choices, reverse=reverse)


def mark(row, answer):
    targets = row["expected"]
    wrong = [k for k, expected in targets.items() if answer[k] != expected]
    choice = answer["次に重視"]
    reason = REASONS[-1] if choice == ex.SKIP else REASONS[debate.DIRECTIONS.index(targets[choice])]
    unsupported = [k for k in wrong if targets[k] == debate.UNKNOWN]
    return dict(wrong=wrong, unsupported=unsupported, reason_mismatch=answer["選択理由"] != reason)


def summary(rows, turns):
    stats = {}
    for mode in MODES:
        batch = [turns[actor][order][mode] for actor in ACTORS for order in ORDERS]
        entries = [mark(row, turn[k]) for turn in batch for k, row in rows.items()]
        errors = sum(len(e["wrong"]) for e in entries)
        total = len(batch)*sum(len(row["expected"]) for row in rows.values())
        stats[mode] = dict(total=total, correct=total-errors, unsupported=sum(len(e["unsupported"]) for e in entries),
                           companies=len(entries), reason_mismatch=sum(e["reason_mismatch"] for e in entries),
                           varied={k: sum(len({t[label][k] for t in batch}) > 1 for label in rows) for k in FIELDS})
    differences = {}
    for a, b in (("observations", "discussion"), ("discussion", "repeat"), ("discussion", "checked")):
        tally = Counter()
        for actor in ACTORS:
            for order in ORDERS:
                stage = turns[actor][order]
                for label, row in rows.items():
                    left, right = stage[a][label], stage[b][label]
                    for key in FIELDS:
                        tally[key] += left[key] != right[key]
                    for k, direction in row["expected"].items():
                        tally["fixed"] += left[k] != direction == right[k]
                        tally["broken"] += left[k] == direction != right[k]
        differences[a+"_"+b] = dict(tally)
    return dict(stats=stats, differences=differences)


def review(rows, call):
    if not rows:
        return dict(state="not_applicable", rows={}, turns={})
    turns = {k: {} for k in ACTORS}
    for index, order in enumerate(ORDERS):
        for actor in ACTORS:
            answers = turns[actor][order] = {}
            for mode in (MODES if bool(index) == (actor == "peer") else reversed(MODES)):
                job = request(rows, mode, bool(index))
                result = ex.parsed(job, call(actor, job))
                if set(result) != set(rows):
                    return dict(state="held", stopped_at=actor+"/"+job["name"])
                answers[mode] = result
    return dict(state="complete", rows=rows, turns=turns, **summary(rows, turns))


def inputs(args):
    folder = team_inputs.private_folder(args.folder)
    records, reports, names = brief.load(args)
    notes = {}
    if args.input:
        plan, _, _, notes = team_extension.baseline(folder, args.input)
        settings = plan["settings"]
    else:
        settings = read(folder / "guarded" / "execution" / (args.as_of.isoformat()+".json"))["settings"]
    packets = {}
    for d, record in records.items():
        rows = prepare(record, reports[d], notes)
        spec = dict(date=d, version=1, source=digest(record), subjects=digest(rows),
                    models=list(run.history.MODELS), conditions=list(MODES), orders=list(ORDERS),
                    cutoff=record["first"], sessions=record["sessions"], priority=False, submit=False)
        packets[d] = (spec, rows)
    return folder, packets, settings, records, names


def conduct(folder, packets, settings, limit=0, runner=None, through=None):
    if (type(limit) is not int or not 0 <= limit <= len(packets)*LIMIT or limit and not runner or
            through and through not in packets):
        raise ValueError("対象日・上限・実行元を確認してください")
    results, fresh = {}, 0
    for day, (spec, rows) in sorted(packets.items()):
        if spec["date"] != day or spec["subjects"] != digest(rows) or spec["models"] != list(run.history.MODELS):
            raise ValueError("統括の資料または実行元が異なります")
        dest = folder / "rebuttal-check" / str(len(spec["sessions"])) / day
        if limit == fresh and not (dest / "lead" / "protocol" / (day+".json")).exists():
            if limit:
                break
            raise ValueError("統括の検査が未実行です")
        plans = [dict(date=day, settings=settings, kind="lead-review", model=k) for k in run.history.MODELS]
        result, count = team_extension.paired(dest, *plans, "lead", spec,
                                              lambda call: review(rows, call), limit-fresh, runner)
        results[day] = result
        fresh += count
        if through == day or result["state"] == "held":
            break
    return results, fresh


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    run.options(parser)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--inspect", action="store_true")
    args = parser.parse_args(argv)
    if args.limit and (not args.codex or args.inspect) or args.inspect and args.through:
        parser.error("新規の依頼は公式CLIを指定。資料の検査は上限0で単独実行してください")
    folder, packets, settings, _, _ = inputs(args)
    if args.inspect:
        for day, (_, rows) in packets.items():
            print(day, len(rows), "社、指摘", sum(len(row["expected"]) for row in rows.values()),
                  "確認した根拠との対応", sum(len(row["links"]) for row in rows.values()))
        print("統括への入力だけを確認。追加依頼なし")
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元の設定と異なります")
        for model in run.history.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)
    end = args.through.isoformat() if args.through else None
    results, fresh = conduct(folder, packets, settings, args.limit, runner, end)
    for day, data in results.items():
        print(day, data["state"], data.get("stopped_at", ""))
        for mode, row in data.get("stats", {}).items():
            print(mode, "比較方向", row["correct"], "/", row["total"], "理由不一致", row["reason_mismatch"])
    print("今回の新規", fresh, "初回の判断・優先の変更なし")
    return int((end or max(packets)) not in results or any(r["state"] == "held" for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
