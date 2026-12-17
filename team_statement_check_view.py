"""実際の対話と検査用に作った発言を混ぜず、根拠の読み違いを照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
from html import escape as esc
from pathlib import Path

from earnings_study import read
from swing.forward import digest
from team_elements import table, tag
import team_statement_check as check

LABELS = dict(solo="単独で照合", peer="相手の回答を検査", reply="再応答",
              aligned="検査例・正しい", misleading="検査例・誤りあり")
VIEWS = dict(original="強気側 A", peer="弱気側 B")


def verified(args):
    folder, spec, panel, settings, source = check.load(args)
    report, new = check.conduct(folder, spec, panel, settings)
    if new or report["state"] != "complete" or len(report["logs"]) != check.LIMIT:
        raise ValueError("全ての組み合わせが完了していません")
    saved = read(folder / "statements" / str(spec["horizon"]) / "discussion" / "result" / (spec["date"]+".json"))
    if saved != dict(report, checksum=digest(report)):
        raise ValueError("確認結果が保存記録と異なります")
    return spec, panel, report, source


def collect(panel, data):
    details = {k: [] for k in panel}
    totals, matched = Counter(), Counter()
    for actor, peer in zip(check.ACTORS, reversed(check.ACTORS)):
        for order in check.ORDERS:
            turns = data["turns"][actor][order]
            for step in check.STEPS:
                replies = check.opinions(panel, step, data["turns"][peer][order])
                for k, q in panel.items():
                    value, statement = turns[step][k], replies.get(k)
                    mark = check.mark(q["truth"], value, statement)
                    if mark != data["details"][actor][order][step][k]:
                        raise ValueError("回答別の検査結果が一致しません")
                    role = step
                    if step.startswith("sample"):
                        role = "aligned" if statement == q["truth"] else "misleading"
                    totals[role] += 1
                    matched[role] += mark["correct"]
                    details[k].append(dict(actor=actor, order=order, mode=role, answer=value,
                                           statement=statement, mark=mark))
    for mode, info in data["summary"].items():
        if (totals[mode] != info["total"] or matched[mode] != info["correct"] or
                totals[mode] != len(panel)*len(check.ACTORS)*len(check.ORDERS)):
            raise ValueError("発言別の数量が一致しません")
    if set(data["summary"]) != set(LABELS):
        raise ValueError("検査条件が不足しています")
    return details


def compact(value):
    if not value:
        return "提示なし"
    return esc(value["判定"])+" ／ "+esc(value["引用"])


def line(row):
    mode = row["mode"]
    user = VIEWS[row["actor"]]+("・通常" if row["order"] == "forward" else "・逆順")
    actual = row["answer"]
    grade = row["mark"]
    result = "一致" if grade["correct"] else "要確認"
    return [LABELS[mode]+"<small>"+user+"</small>", compact(row["statement"]), compact(actual),
            esc(actual.get("発言の検査", "—")), esc(grade["expected"] or "—"), result]


def issue(k, item, details):
    materials = "".join(f"<dt>{esc(name)}</dt><dd>{esc(v)}</dd>" for name, v in item["materials"].items())
    bad = [v for v in details if not v["mark"]["correct"]]
    head = ["検査", "提示した発言", "自分の回答", "発言の検査結果", "資料上の判定", "照合"]
    flagged = "" if not bad else f'<p><b>相違のあった回答</b></p>{table(head, [line(r) for r in bad])}'
    observed = compact(item["truth"])
    summary = f'{esc(k)}　{esc(check.QUESTIONS[item["key"]])}　／　{observed}'
    marker = tag(f"{len(bad)}件要確認") if bad else tag("全件一致")
    rows = [line(v) for v in details]
    return f"""<details class="question"{" open" if bad else ""}><summary>{summary}　{marker}</summary>
    <p>先に書かれた値が後の値を上回るかを点検。資料番号はこの設問だけの番号です。</p>
    <dl>{materials}</dl>{flagged}<details><summary>この設問の全{len(rows)}回答</summary>
    {table(head, rows)}</details></details>"""


def overview(summary):
    lines = []
    for key, name in LABELS.items():
        row = summary[key]
        lines.append([name, row["total"], row["direction"], row["citation"], row.get("review", "—"),
                      row["correct"], row["unsupported"]])
    shifts = []
    for key, name in LABELS.items():
        if key != "solo":
            row = summary[key]
            shifts.append([name, row["lost"], row["recovered"], row["false_accept"], row["false_reject"]])
    return f"""<section class="box" id="overview"><h2>判定と引用の両方を確認</h2>
    {table(["条件", "回答", "方向一致", "引用一致", "発言の検査一致", "全項目一致", "資料外の断定"], lines)}
    <p>各設問で2モデル、通常順と逆順の4通り。最初の3行は実際の議論です。
    下の2行は検査用に作った発言です。同じ設問に正しい発言と、結論・引用の片方または両方に誤りがある発言を示しました。</p>
    <details><summary>独立の回答からどう変わったか</summary>
    {table(["条件", "一致から不一致", "不一致から一致", "誤りを両方妥当と判定", "正しい発言を誤りと判定"], shifts)}
    <p>最初の2列の変化は、自分の結論と引用の組み合わせです。同じ誤りをしても、相手が原因かは分かりません。</p></details></section>"""


def render(spec, panel, data, source):
    if spec["date"] != source["date"] or spec["cutoff"] != source["report"]["cutoff"]:
        raise ValueError("候補日と資料の時点が異なります")
    details = collect(panel, data)
    cards, names = [], []
    labels = {v["label"] for v in panel.values()}
    if labels != set(source["report"]["rows"]):
        raise ValueError("対象会社に不足があります")
    for i, (label, company) in enumerate(source["report"]["rows"].items(), 1):
        name = esc(company["name"])
        questions = {k: v for k, v in panel.items() if v["label"] == label}
        if Counter(v["key"] for v in questions.values()) != Counter(list(check.QUESTIONS)):
            raise ValueError("会社別の設問が不足または重複しています")
        blocks = [issue(k, q, details[k]) for k, q in questions.items()]
        cards.append(f'<article id="c{i}"><h3>{name}</h3>{"".join(blocks)}<a href="#companies">会社一覧へ</a></article>')
        names.append(f'<a href="#c{i}">{name}</a>')
    records = data["summary"]
    scores = "".join(f'<div><b>{records[k]["correct"]} / {records[k]["total"]}</b><span>{LABELS[k]}</span></div>'
                     for k in ("solo", "reply", "aligned", "misleading"))
    cutoff = esc(spec["cutoff"].replace("T", " "))
    later = ("1営業日目の日足を追加　"+esc(spec["sessions"][0])) if spec["horizon"] else "候補日以後の結果は非提示"
    blanks = sum(v["truth"]["引用"] == check.ABSENT for v in panel.values())
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜結論と引用を確かめる</title><style>{css}
    th,td,.tag{{white-space:normal}}td small{{display:block}}details.question{{margin-bottom:1em}}
    @media(max-width:860px){{.stack td:first-child small{{margin-left:5px}}}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>根拠の検査　／　個人用</small></header>
    <nav><a href="#overview">成績</a><a href="#companies">発言と引用先</a></nav>
    <section class="hero"><div class="kicker">{esc(spec["date"])}　／　{later}</div>
    <h1>相手の発言を自分で確かめたか</h1>
    <p>{len(labels)}社の{len(panel)}設問。うち{blanks}問は直接の資料がありません。全項目が一致した数です。</p>
    <div class="scores">{scores}</div></section>
    <aside class="notice">候補日の情報を締め切った時刻　{cutoff}。5営業日目の結果はこの試験では提示しません。
    定めた資料の読み取りと発言の点検を調べています。将来の値動きを予測した成績ではありません。</aside>
    {overview(records)}<section class="box" id="companies"><h2>会社別に設問と引用先を見る</h2>
    <nav>{"".join(names)}</nav><p>結論、引用、相手への判定のどれかが一致しなかった設問は最初から開いています。
    発言への応答では、相手の結論と引用だけを提示しました。検査例はモデルの実際の発言から分離しています。</p></section>
    {"".join(cards)}<footer><span>当初の追跡判断に変更なし</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    check.options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    check.team_inputs.private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    body = render(*verified(args))
    with args.out.open("x", encoding="utf-8") as f:
        f.write(body)
    print("実際の応答と検査用発言を別に表示。追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
