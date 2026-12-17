"""照合できた応答の材料と、追跡の変更後にも残る疑問を会社別に表示する。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

from earnings_study import read
from swing.forward import digest
import team_deliberation as debate
import team_deliberation_matrix as matrix
import team_deliberation_matrix_view as display
from team_elements import table, tag
from team_inputs import private_folder
import team_monthly_claim_view as views
import team_reply_pairs as pairs
from team_signals import describe

HORIZONS = [str(v) for v in pairs.history.PERIODS]
LABELS = [v+"日目" for v in HORIZONS]
FIRST = ("added", "removed")
ONLY = ("first_only", "second_only", "opposite")


def note(key, sign):
    return esc(describe(key, sign, include_flat=True, forecast=True))


def both(entry):
    key, other, result = (entry[k] for k in ("left", "right", "outcome"))
    state = result["status"]
    if state == "filing":
        return (views.financial(key, result["weak"]) + "<hr>別の材料　"
                + views.financial(other, result["support"]))
    if state != "observed":
        return {"missing": "日足不足", "not_due": "未到来", "incomplete": "比較できない日あり"}[state]
    left, right = result["weak"][-1], result["support"][-1]
    badge = tag("両方が残る", "hold") if result["together"] else ""
    heading = note(key, left)+"<hr>別の材料　"+note(other, right)
    more = ""
    if "B1" in (key, other):
        fixed = result["original_high"][-1]
        more = "<small>当初の高値との比較　"+("下回る", "同水準", "上回る")[fixed+1]+"</small>"
    for k, name in [("crossed", "指摘の関係が最初に反転"), ("lost", "支えが最初に途切れる")]:
        if result[k]:
            more += f'<small>{name}　{esc(result[k])}</small>'
    return badge + heading + more


def link_pairs(records, quality, packets):
    joined = {}
    for h in HORIZONS:
        expected = {(d, lab, key) for d, rows in quality["daily"].items() for lab, group in rows.items()
                    for key, issue in group["issues"].items() if issue["category"] == "限定的"}
        for row in records["horizons"][h]["rows"]:
            d, lab, key = current = row["day"], row["label"], row["left"]
            if current not in expected:
                raise ValueError("応答が重複、または当時の論点と異なります")
            expected.remove(current)
            issue = quality["daily"][d][lab]["issues"][key]
            if (row["code"] != packets[d]["rows"][lab]["code"] or
                    row["response"] != issue["response"] or row["response"] != pairs.team_dialogue.REPLY+row["right"]):
                raise ValueError("対象会社または応答が異なります")
            joined.setdefault(current, {})[h] = row
        if expected:
            raise ValueError("応答の照合に不足があります")
    return joined


def price(d, label, h, report):
    period = report["horizons"][h]
    if d in period["not_due"]:
        return [h+"日目", "未到来", "—", "—"]
    record = period["daily"][d]

    def percent(x):
        return "欠測" if x is None else f"{x:+.2f}%"

    a, b = record["companies"][label], record["benchmark_pct"]
    diff = "比較外" if a is None or b is None else f"{a-b:+.2f}pt"
    return [h+"日目<small>"+esc(record["last"])+"</small>", percent(a), percent(b), diff]


def reference(header, records, group):
    rows = []
    for h in HORIZONS:
        item = records["horizons"][h]["summary"][group]
        statuses = item["counts"]
        grid = item["grid"]
        remaining = sum(grid.get("-1,"+str(i), 0) for i in (-1, 0, 1))
        gap = statuses.get("missing", 0)+statuses.get("incomplete", 0)
        rows.append([h+"日目", item["total"], statuses.get("observed", 0), remaining, item["together"],
                     item["crossed"], item["lost"], statuses.get("filing", 0), statuses.get("not_due", 0), gap])
    return "<h3>"+header+"</h3>"+table(["時点", "全反論", "日足", "弱点が残る", "両方残る", "一度でも反転",
                                       "支えが一度でも途切れる", "開示", "未到来", "不足"], rows)


def detail(d, lab, company, case, rating, concerns, joined, traces, releases, report, show):
    title = display.old.company(company)
    ident = "at-"+d+"-"+lab
    decisions = [[text, *[display.answer(r, case) for r in rating["cells"][key]]]
                 for key, text in display.LABELS.items()]
    first = traces["horizons"]["1"]["daily"].get(d)
    if first:
        original = views.company_block(d, lab, company, concerns, traces["horizons"], releases)
        if show:
            original = original.replace("<details>", "<details open>", 1)
    else:
        original = "<p>翌営業日が未到来です。</p>"
    sides = []
    for key in concerns:
        linked = joined.get((d, lab, key))
        if linked:
            support = linked["1"]["right"]
            reason = note(key, -1) + "<hr>別の材料　" + note(support, 1)
            sides.append([reason]+[both(linked[h]) for h in HORIZONS])
    pairs_table = ""
    if sides:
        pairs_table = "<h3>反論で挙げた材料と当初の指摘</h3>"+table(["当初", *LABELS], sides)
    choices = table(["説明と資料", "通常順", "同じ質問", "選択肢の逆順"], decisions)
    prices = table(["期間", "対象会社", "1306", "ETFとの差"], [price(d, lab, h, report) for h in HORIZONS])
    result = display.CHANGES[rating["reply"]]
    body = f"""<section class="box" id="{ident}"><div class="heading"><h2>{title}</h2>
    <a href="#list">一覧へ</a></div><p>{d}　{tag(result)}　当初の指摘 {len(concerns)}件</p>
    {choices}<h3>弱気側が指摘した点は、その後どうなったか</h3>
    {original}{pairs_table}<details{" open" if show else ""}><summary>翌朝始値からの値動き</summary>
    {prices}</details></section>"""
    index = [d, f'<a href="#{ident}">{title}</a>', result, len(concerns), len(sides)]
    return index, body


def order(row):
    k = row["reply"]
    if k in FIRST:
        return 0
    if k in ONLY:
        return 1
    return 2 if k == "variable" else 3


def render(source, trace, data, releases, report, panels):
    quality = report["quality"]
    packets = source["packets"]
    if (digest(report) != trace["scores"] or digest(quality) != trace["quality"]
            or digest(releases) != data["followup"] or digest(trace) != releases["source"]
            or digest(source) != releases["input"] or digest(source) != panels["source"]
            or set(panels["observations"]) != set(packets)):
        raise ValueError("元の判断・価格・観測資料と異なります")
    joined = link_pairs(data, quality, packets)
    results = []
    for d, day in panels["observations"].items():
        if day["status"] != "compared":
            if quality["daily"][d]:
                raise ValueError("議論のある日が欠けています")
            continue
        cases = pairs.trial.cases_for(packets[d])
        if set(day["rows"]) != set(cases):
            raise ValueError("候補の対応が不正です")
        for lab, item in day["rows"].items():
            issues = quality["daily"][d].get(lab, {}).get("issues", {})
            if set(item["issues"]) != set(issues):
                raise ValueError("統括が確認した論点が異なります")
            if not issues and item["reply"] == "unchanged":
                continue
            name = packets[d]["rows"][lab]
            part = detail(d, lab, name, cases[lab], item, issues, joined, trace, releases, report,
                          item["reply"] in FIRST)
            results.append((order(item), d, lab, *part))
    results.sort()
    summary = panels["scopes"]["full"]["active"]
    measurements = data["horizons"]["5"]["summary"]["full"]
    n = sum(summary["reply"].get(k, 0) for k in FIRST)
    idx = table(["候補日", "会社", "追跡の変化", "指摘", "別の材料"], [v[3] for v in results]) if results else ""
    bodies = "".join(v[4] for v in results)
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜反論を読んだあとに残る疑問</title><style>{css}
    th,td,.tag{{white-space:normal}}hr{{border:0;border-top:1px solid #d3dedc;margin:8px 0}}
    @media(max-width:860px){{.stack td small,.stack td hr,.stack td strong{{grid-column:2}}}}
    </style></head><body><main id="top">
    <header><div>AI投資チーム　／　過去の月初 {len(packets)}回</div><a href="#list">会社別へ</a></header>
    <section class="hero"><div class="eyebrow">{esc(source["date"])} までの日足</div>
    <h1>反論を読んだあとに残る疑問</h1>
    <p>まず、説明や選択肢の順番を変えても、応答を読むと追跡の有無が同じ方向に変わった会社を掲載します。</p>
    <div class="scores"><div><b>{summary["companies"]}件</b><span>追加で議論した会社</span></div>
    <div><b>{n}件</b><span>全6組で同じ追跡変更</span></div>
    <div><b>{measurements["counts"].get("observed", 0)}件</b><span>5日後まで観測できた日足の反論</span></div>
    <div><b>{measurements["together"]}件</b><span>5日目に弱点と支えが両方残る</span></div></div></section>
    <aside class="notice">判断の変化と、元の弱点の変化は別々に確認します。後日の結果は統括には渡していません。
    過去の成績を確認した後に追加した調査です。実際の利益や発注の判断には使いません。</aside>
    <section class="box"><h2>別の指標を根拠に「影響は限定的」と答えた場合</h2>
    <p>弱点を示した関係が反対になった最初の日を「反転」、支えに挙げた指標が正でなくなった場合を
    「途切れる」と数えます。日足の列は当日まで欠けずに調べられた組だけです。決算は開示の列に分けています。</p>
    {reference("月初全体", data, "full")}
    <details><summary>別の試験でも使った候補日を除く</summary>
    <p>除外　{esc("、".join(source["overlap"]) or "なし")}</p>{reference("除外後", data, "new_dates")}</details>
    <p>1社に複数の反論があるため、会社の件数とは異なります。
    高値更新はその時点の直前60日との比較です。当初の高値と比べた結果も併記します。
    引けの位置や商いは同じ関係が再び見られたかを示し、値上がりを意味しません。</p></section>
    <section class="box" id="list"><h2>追跡と根拠を確認する</h2>
    <p>元の説明と注意書きありの2種類で、追加の論点の質問だけを渡した場合と応答も渡した場合を3回ずつ比較しました。
    変動には、同じ資料での再試行と選択肢の逆順による揺れの両方を含みます。会社は候補日ごとに数えます。</p>
    <p>追加の議論があった会社のほか、自社に追加の対話がなくても追跡に変化や揺れがあった会社も表示。
    1・5・20営業日目の値動きは翌営業日の始値から各期限の終値まで。税・配当・費用を含まず、1306との差はポイントです。</p>
    <details><summary>統括への注意書き</summary><p>{esc(debate.TIMING)}</p></details>{idx}</section>{bodies}
    <footer><span>応答と検証</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    pairs.filings.add_options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html":
        parser.error("新しいHTMLファイルを指定してください")
    ref, inputs = pairs.trial.load(args)
    folder, archive = pairs.filings.locations(args)
    data, trace, _, releases = pairs.evaluate(ref, inputs, archive, args.snapshot.isoformat())
    root = folder / "publications"
    report = read(root / "comparisons" / (ref.anchor+".json"))
    panels, *_ = matrix.evaluate(root / "reconsider" / ref.anchor, *debate.archive(ref))
    page = render(ref.enriched, trace, data, releases, report, panels)
    with args.out.open("x", encoding="utf-8") as f:
        f.write(page)
    print("応答と追跡の変化を照合して保存。追加の依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
