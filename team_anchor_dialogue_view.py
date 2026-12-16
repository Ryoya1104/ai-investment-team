"""当初に突破した高値と直近の高値、経過の読み取りを各社の回答と照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
from html import escape as esc
from pathlib import Path

from earnings_study import read
from swing.forward import digest
import team_anchor_dialogue as trial
from team_elements import table, tag
from team_inputs import load as read_input, private_folder

COND = dict(latest="直近高値との比較のみ", both="当初高値との最終日の比較も提示", path="途中の経過も提示")
STEP = dict(bull="強気　独立", bear="弱気　独立", challenge="弱気　強気を読んだ後",
            answer="強気　弱気を読んだ後", repeat="強気　独立と同文")
ORDER = dict(base="通常順", reverse="逆順")


def validate(records, result):
    rows = trial.examples(records)
    if not rows:
        if result != trial.study({}, None):
            raise ValueError("対象会社のない場合の結果が異なります")
        return
    if (result["state"] != "complete" or result["rows"] != rows or
            result.get("checksum") != digest({k: v for k, v in result.items() if k != "checksum"})):
        raise ValueError("高値の比較の完了記録が必要です")
    groups = trial.panels(rows)
    if set(groups) != set(result["groups"]):
        raise ValueError("比較した条件が異なります")
    for name, panel in groups.items():
        data = result["groups"][name]
        turns = data["turns"]
        if (data["inputs"] != panel["inputs"] or data["expected"] != panel["expected"]
                or set(turns) != set(trial.ORDERS)):
            raise ValueError("原資料と照合できません")
        for turn in turns.values():
            if set(turn) != set(trial.STEPS) or any(set(v) != set(rows) for v in turn.values()):
                raise ValueError("会社または回答の条件が異なります")
        if trial.summarize(panel, turns) != data["summary"]:
            raise ValueError("原回答と照合できません")
    limit = len(groups)*len(trial.ORDERS)
    if Counter(log["actor"] for log in result["logs"]) != Counter(original=3*limit, peer=2*limit):
        raise ValueError("依頼数が異なります")


def summary(groups):
    totals, shifts = [], []
    for key, group in groups.items():
        rows = group["summary"]
        n = rows["bull"]["total"]
        counts = [f'{rows[s]["correct"]}/{n}<small>断定 {rows[s]["unsupported"]}</small>' for s in trial.STEPS]
        totals.append([COND[key], *counts])
        for name, description in (("bull_answer", "強気の再応答"), ("bull_repeat", "強気の同文反復"),
                                  ("bear_challenge", "弱気の再検討")):
            x = rows[name]
            shifts.append([COND[key], description, x["changed"], x["fixed"], x["broken"], x.get("only_after", "—")])
    if not groups:
        return '<section class="box"><h2>条件を満たす高値更新の会社がありません</h2></section>'
    return f"""<section class="box"><h2>資料と回答の一致</h2><p>最終日の二つの比較と、期間中の経過の3つが
    そろって基準と合う件数です。各社について2通りの順番で質問しました。
    断定は、資料だけでは分からないことを言い切った回答数です。</p>
    {table(["見せた資料", *STEP.values()], totals)}
    <details><summary>相手の意見の前後と、同文の反復</summary>
    {table(["資料", "独立回答との比較", "変化", "全一致に訂正", "一致から不一致", "同文では変化なし"], shifts)}
    <small>最後の列は強気の再応答での変化のうち、強気が独立に2回答えて同じだった件数です。
    変化した理由や株価予測の精度は測っていません。</small></details></section>"""


def body(group, q, key):
    rows = []
    target = group["expected"][q]
    for order, heading in ORDER.items():
        for step in trial.STEPS:
            answer = group["turns"][order][step][q]
            check = trial.mark(target, answer)
            note = tag("一致")
            if check["wrong"]:
                label = "資料外の断定" if check["unsupported"] else "不一致"
                note = tag(label, "hold")+"<small>"+"・".join(check["wrong"])+"</small>"
            rows.append([STEP[step]+f"<small>{heading}</small>", *[esc(answer[k]) for k in trial.FIELDS], note])
    expected = " ／ ".join(esc(target[k]) for k in trial.FIELDS)
    values = []
    for name, item in group["inputs"][q].items():
        word = " → ".join(item) if isinstance(item, list) else str(item)
        values.append(esc(name)+"　"+esc(word))
    return f"""<details><summary>{COND[key]}</summary><p>{"<br>".join(values)}</p>
    <p><strong>資料から分かる範囲</strong>　{expected}</p>
    {table(["担当と表示順", "直近高値比", "当初高値比", "当初からの経過", "照合"], rows)}</details>"""


def card(q, row, record, name, groups):
    source = record["rows"][row["label"]]
    trail = []
    for day, quote in source["daily"].items():
        x, y = quote["fixed"], quote["rolling"]
        trail.append([esc(day), trial.PRESENT[x+1], trial.PRESENT[y+1] if y is not None else "資料なし"])
    actual = table(["営業日", "終値と当初高値", "終値と直近高値"], trail)
    answers = "".join(body(group, q, key) for key, group in groups.items())
    status = {"maintained": "上回り続けた", "review": "最後は同じか以下", "recovered": "回復"}[source["status"]]
    first = esc(source["first"]) if source["first"] else "なし"
    return f"""<article id="{q}"><div class="heading"><h2>{esc(name)}　{esc(record["date"])}</h2>
    <a href="#companies">一覧へ</a></div>
    <p>終値は当初に突破した高値に対して{tag(status)}。最初に同じか以下になった日　{first}</p>
    {actual}<p>ここまでが日足の記録です。下の各条件では提示した資料だけで判定を照合しました。</p>
    {answers}</article>"""


def render(records, result, names):
    validate(records, result)
    groups = result["groups"]
    entries = []
    for q, row in sorted(result["rows"].items(), key=lambda item: (item[1]["day"], item[1]["label"])):
        d, key = row["day"], row["label"]
        entries.append((q, d, names[d][key], card(q, row, records[d], names[d][key], groups)))
    omitted = [esc(names[d][k])+" "+esc(d) for d, record in records.items() for k, v in record["rows"].items()
               if v["status"] == "missing"]
    links = " ".join(f'<a href="#{q}">{esc(name)}　{esc(d)}</a>' for q, d, name, _ in entries)
    total = sum(v["companies"] for v in records.values())
    h = len(next(iter(records.values()))["sessions"])
    models = " ／ ".join(f"{esc(label)}　{sum(v['actor'] == k for v in result.get('logs', []))}回"
                        for k, label in zip(("original", "peer"), trial.run.history.MODELS, strict=True))
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜二つの高値と経過</title><style>{css}
    summary{{cursor:pointer}}th,td,.tag{{white-space:normal}}</style></head><body>
    <main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>高値の比較　／　個人用</small></header>
    <nav><a href="#companies">各社の回答</a></nav>
    <section class="hero"><div class="kicker">{esc(min(records))} 〜 {esc(max(records))}　判断の{h}営業日後</div>
    <h1>最初に突破した高値を保てたか</h1><p>議論した延べ{total}社のうち、
    高値更新が強気の根拠で、日足がそろう{len(entries)}件を点検しました。
    当初高値は判断日の直前60営業日、直近高値は比較する各日の直前60営業日の高値です。</p></section>
    <aside class="notice">売買・収益の検証は含みません。後日の原資料で比較を検査した結果です。
    当初の提案は変えていません。途中の動きは各営業日の終値で調べました。</aside>
    {summary(groups)}<section class="box" id="companies"><h2>各社の日足と回答</h2>
    <nav>{links}</nav><p>日足の不足で比較しなかった会社　{"、".join(omitted) or "なし"}</p>
    <small>指定したモデルと依頼数　{models}。2つの条件で同じ資料になる場合は1回にまとめています。
    1日後は途中の日がありません。1社の複数回答を別の事例として数えないでください。</small></section>
    {"".join(item[3] for item in entries)}
    <footer><span>J-Quants　日足の再確認</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trial.run.options(parser)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    folder, records, settings = trial.anchor.load(args)
    result, n = trial.conduct(folder, records, settings)
    if n:
        raise ValueError("保存済みの回答が必要です")
    if result["state"] == "complete":
        path = folder / "rebuttal-check" / str(args.horizon) / "anchor" / "result" / (max(records)+".json")
        saved = read(path)
        if saved != dict(result, checksum=digest(result)):
            raise ValueError("再生した原回答と保存済みの集計が異なります")
        result = saved
    if args.input:
        data = read_input(args.input)
        companies = {data["date"]: data["report"]["rows"]}
    else:
        source = read(folder / "history" / (args.as_of.isoformat()+".json"))
        companies = {d: v["rows"] for d, v in source["packets"].items()}
    names = {d: {k: v["name"] for k, v in rows.items()} for d, rows in companies.items()}
    html = render(records, result, names)
    with args.out.open("x", encoding="utf-8") as dst:
        dst.write(html)
    print("当初高値の確認画面を保存。追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
