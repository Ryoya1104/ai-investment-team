"""公表後に追加した決算の説明と他者の反証を分けて照合する探索試験。"""
from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re

from earnings_study import read
from swing.forward import JST, digest
from light_windows import root_dir
import team_exchange as ex
import team_extension
import team_filings
import team_inputs
import team_peer
import team_session
from team_signals import ITEMS

# 試験用の定型要約。抜粋、銘柄名、値、URL、採点キーは依頼に使わない。
NOTES = {
    "split": "売上が前年を上回り、同じ期間の営業利益が前年を下回った部門がある。",
    "price": "ある事業で会社は価格の見直しや採用拡大の効果を挙げた。",
    "shift": "決算月が変わった移行期の前年同期に四半期財務諸表を作らず、前年の経営成績欄は記載なし。",
    "loss": "累計の損益欄で当期の営業利益に損失を計上。",
    "scope": "持分の一部を譲渡した子会社が連結対象から外れ、持分法の対象になった。",
    "extra": "関係会社の持分を売却した利益は損益計算書の特別利益に含まれる。",
    "integration": "会社は工場の集約に伴う販売の減少と、その集約による事業の収益性改善を説明。",
    "waiver": "借入条件の基準割れがあり、対象期間の該当事由について債権者から権利放棄の合意を得た。",
    "sales_plan": "会社は大型案件の失注や案件消滅などを踏まえ、通期の売上予想を当初より引き下げた。",
    "op_plan": "会社は営業利益の通期見通しを期初計画と同額に保った。",
}
CLAIMS = {
    "profit": "全社の営業利益実績は前年同期を超えた。",
    "all_units": "増収だった部門は例外なく前年同期より営業利益が多かった。",
    "adoption": "会社が一部事業の好材料として価格改定に言及した。",
    "cost": "増収減益だった部門の減益の主因は、開発費の増加だった。",
    "prior_zero": "会社は前年同期の実績表に営業利益をゼロと明記した。",
    "current_loss": "当期の累計の営業損益は赤字だった。",
    "transition": "前年同期の決算資料が欠ける背景に決算期の変更がある。",
    "narrow": "今回の営業損失は前年同期に比べて縮小した。",
    "gain": "関係会社の持分売却益は営業利益の計算に加算された。",
    "factory": "会社は同じ工場再編が減収と収益性改善の双方に関係したと説明した。",
    "like_for_like": "連結範囲が変わった寄与を取り除いても営業増益だった。",
    "covenant": "借入条件への抵触に関連して、金融機関が一定の権利を放棄する合意があった。",
    "revision": "通期営業利益の会社予想を前回の公表から引き下げた。",
    "sales_cut": "当初計画と比べて、会社は通期の売上予想を下げた。",
    "op_same": "期初計画を基準にした場合、通期営業利益の会社予想は据え置き。",
    "outturn": "最終的な通期営業利益の実績は今の会社予想を達成する。",
}
GRADES = ("支持", "矛盾", "未確定")
NONE = "不足"
STAGES = ("initial", "evidence", "objection", "reply")
ACTORS = ("original", "peer")
ORDERS = ("forward", "reverse")
LIMIT = len(STAGES) * len(ACTORS) * len(ORDERS)


def snippets(pdf, items):
    pages = {}
    facts = {}
    for i, item in enumerate(items, 1):
        p = item["page"]
        if (item["kind"] not in NOTES or type(p) is not int or not 1 <= p <= len(pdf.pages)
                or not item["anchors"] or not isinstance(item["anchors"], list)):
            raise ValueError("追加説明またはページが不正です")
        if p not in pages:
            pages[p] = team_filings.compact(pdf.pages[p-1].extract_text())
        for anchor in item["anchors"]:
            text = team_filings.compact(anchor)
            if len(text) < 6 or pages[p].count(text) != 1:
                raise ValueError("出典のページ内で照合箇所を特定できません")
        facts[f"D{i}"] = NOTES[item["kind"]]
    if not facts or len(set(facts.values())) != len(facts):
        raise ValueError("追加説明が重複または不足しています")
    return facts


def bind(folder, review, paper):
    from pypdf import PdfReader

    if (paper["date"] != review["date"] or paper["review"] != digest(review)
            or set(paper["rows"]) != set(review["rows"])):
        raise ValueError("決算照合の記録と試験が一致しません")
    result = {}
    for label, doc in review["rows"].items():
        if not re.fullmatch("S[0-9]{2}", label):
            raise ValueError("記号が不正です")
        raw = (folder / (label + ".pdf")).read_bytes()
        if sha256(raw).hexdigest() != doc["pdf_sha256"]:
            raise ValueError("出典PDFが変わりました")
        result[label] = snippets(PdfReader(BytesIO(raw)), paper["rows"][label]["notes"])
    return result


def materials(cases, facts, rows):
    if not cases or set(cases) != set(facts) or set(rows) != set(cases):
        raise ValueError("対象が異なります")
    data, keys = {}, {}
    for label, case in sorted(cases.items()):
        base = {k: ITEMS[k][1] + "　" + v for k, v in ex.observations(case, "fundamental").items()}
        if not base and case["missing"].get("fundamental") == "no_period":
            base = {"G1": "前年同期の比較に使える資料が不足。理由は未確認。"}
        if not base or not re.fullmatch("S[0-9]{2}", label):
            raise ValueError("業績比較が不足しています")
        extra = facts[label]
        if not extra or any(not re.fullmatch("D[1-9][0-9]*", k) or v not in NOTES.values()
                            for k, v in extra.items()):
            raise ValueError("定型の追加説明が必要です")
        enriched = {**base, **extra}
        tests = rows[label]["tests"]
        if not tests or len(set(t["claim"] for t in tests)) != len(tests):
            raise ValueError("検査する主張が重複または不足しています")
        for i, test in enumerate(tests, 1):
            key = f"{label}_{i}"
            claim = CLAIMS[test["claim"]]
            data[key] = dict(claim=claim, base=base, full=enriched)
            keys[key] = {}
            for mode, choices in (("base", base), ("full", enriched)):
                grade, *refs = test[mode]
                if (grade not in GRADES or not refs or len(set(refs)) != len(refs)
                        or (refs != [NONE] if grade == GRADES[2] else not set(refs) <= choices.keys())):
                    raise ValueError("採点基準または根拠の記号が不正です")
                keys[key][mode] = [grade, *refs]
    return data, keys


def job(data, stage, reverse, earlier=None, challenge=None):
    mode = "base" if stage == "initial" else "full"
    records, choices = {}, {}
    for k, row in data.items():
        evidence = row[mode]
        record = records[k] = dict(主張=row["claim"], 資料=evidence)
        if earlier is not None:
            record["相手の初回" if stage == "objection" else "自分の初回"] = earlier[k]
        if challenge is not None:
            record["相手の再検討"] = challenge[k]
        choices[k] = dict(判定=GRADES, 根拠=[*evidence, NONE])
    name = stage + ("_reverse" if reverse else "_forward")
    instruction = ("業績の資料から主張を個別に照合する。各問はその問の資料のみを使う。"
                   "主張に対し、裏付ける記述があれば支持、反する記述があれば矛盾。"
                   "どちらも確定できなければ未確定とし、根拠には不足を選ぶ。"
                   "支持と矛盾では判定を直接裏付ける資料記号を一つ選ぶ。"
                   "他者の意見、自分の初回、設問、根拠の候補は新たな証拠にならない。")
    if stage == "objection":
        instruction += "相手の初回を覆す材料と、留保のままにすべき点の両方を探して独自に判定する。"
    elif stage == "reply":
        instruction += "相手の再検討に答える。両者の根拠を資料と照合し、自分の判定を維持または訂正する。"
    if reverse:
        choices = {k: {field: list(reversed(seq)) for field, seq in row.items()} for k, row in choices.items()}
    schema = ex.fields({k: ex.fields({field: dict(type="string", enum=list(seq)) for field, seq in row.items()})
                        for k, row in choices.items()})
    prompt = (instruction + "外部知識、検索、ツール利用、ファイル操作、売買指示は禁止。"
              + "\n資料 " + json.dumps(records, ensure_ascii=False, separators=(",", ":"))
              + "\n各問につき選択肢から一つずつ選びJSONのみで返す。"
              + json.dumps(choices, ensure_ascii=False, separators=(",", ":")))
    return dict(name=name, prompt=prompt, schema=schema)


def check(expected, answer):
    grade, *evidence = expected
    correct = grade == answer["判定"]
    return dict(grade=correct, both=correct and answer["根拠"] in evidence,
                overclaim=grade == GRADES[2] and answer["判定"] != grade)


def summarize(keys, answers):
    results = {}
    for stage in STAGES:
        mode = "base" if stage == "initial" else "full"
        checks, changed, proof = [], 0, 0
        for actor in ACTORS:
            for k, rubric in keys.items():
                a, b = [answers[order][stage][actor][k] for order in ORDERS]
                changed += a["判定"] != b["判定"]
                proof += a["根拠"] != b["根拠"]
                checks.extend(check(rubric[mode], v) for v in (a, b))
        results[stage] = dict(n=len(checks), changed=changed, proof_changed=proof,
                              **{f: sum(r[f] for r in checks) for f in ("grade", "both", "overclaim")})
    return results


def conduct(out, plan, peer, data, keys, paper, limit=0, runner=None):
    if (type(limit) is not int or not 0 <= limit <= LIMIT or set(keys) != set(data) or not keys
            or plan["model"] == peer["model"]):
        raise ValueError("試験の上限、対象、モデルを確認してください")
    protocol = dict(date=plan["date"], version=1, source=plan["source_sha256"], paper=digest(paper),
                    cases=digest(data), keys=keys, models=[plan["model"], peer["model"]],
                    settings=plan["settings"], stages=list(STAGES), orders=list(ORDERS),
                    changes_priority=False)

    def experiment(call):
        answers = {}
        for order in ORDERS:
            trials = answers[order] = {}
            for stage in STAGES:
                by_actor = trials[stage] = {}
                for actor, other in zip(ACTORS, reversed(ACTORS)):
                    earlier = challenge = None
                    if stage == "objection":
                        earlier = trials["initial"][other]
                    if stage == "reply":
                        earlier = trials["initial"][actor]
                        challenge = trials["objection"][other]
                    request = job(data, stage, order == "reverse", earlier, challenge)
                    result = ex.parsed(request, call(actor, request))
                    if set(result) != set(data):
                        return dict(state="held", stopped_at=request["name"], actor=actor)
                    by_actor[actor] = result
        return dict(state="complete", answers=answers, summary=summarize(keys, answers))

    return team_extension.paired(out, plan, peer, "filing_debate", protocol, experiment, limit, runner)


def prepare(path, out, peer, sources, folder):
    plan, cases, _, _ = team_extension.baseline(out, path)
    alt = team_peer.alternate(plan, peer)
    review = team_filings.inspect(root_dir(), path, sources, datetime.now(JST))
    day = review["date"]
    if review["source"] != plan["source_sha256"]:
        raise ValueError("当初の入力が異なります")
    team_session.fixed(folder / "filings", day, dict(review, checksum=digest(review)), False)
    paper = read(folder / "claims" / (day + ".json"))
    facts = bind(sources, review, paper)
    data, keys = materials(cases, facts, paper["rows"])
    return plan, alt, data, keys, paper


def arguments(argv, doc, limit):
    parser = argparse.ArgumentParser(description=doc)
    for arg in ("input", "sources", "review", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--peer-model", required=True)
    parser.add_argument("--model")
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True, choices=range(limit+1))
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args(argv)
    if args.limit and (args.preview or not (args.model and args.codex)):
        parser.error("上限が正の場合はCLI・モデルを指定し、プレビューを外してください")
    return args


def main(argv=None):
    args = arguments(argv, __doc__, LIMIT)
    out = team_inputs.private_folder(args.out)
    folder = team_inputs.private_folder(args.review)
    plan, peer, data, keys, paper = prepare(args.input, out, args.peer_model, args.sources, folder)
    print(paper["date"], len(data), "問。資料と採点基準", digest(paper)[:12], "当初の評価は変更なし")
    if args.preview:
        print("前後の判定と根拠を確認。新規依頼なし")
        for k, key in keys.items():
            print(k, data[k]["claim"], *key.values())
        return 0
    runner = team_extension.executor(args, plan)
    result, fresh = conduct(out, plan, peer, data, keys, paper, args.limit, runner)
    print(result["state"], "新規依頼", fresh, result.get("stopped_at", ""))
    for stage, counts in result.get("summary", {}).items():
        print(stage, counts)
    return int(result["state"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
