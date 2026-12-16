"""再検査の発言と照合先、以前の見方を示した場合の差を本人用に表示する。"""
from __future__ import annotations

import argparse
from collections import Counter
from html import escape as esc
from pathlib import Path

from earnings_study import read
from swing.forward import digest
from team_elements import table, tag
import team_inputs
import team_rebuttal as debate
import team_rebuttal_run as run

NAMES = dict(strong="強気の応答", independent="弱気が独立に検査", repeat="独立のまま繰り返す",
             prior="自分の初回だけ追加", reply="今回の強気だけ追加", both="両方を追加")
ORDERS = dict(base="通常順", reverse="逆順")
MODES = dict(normal="通常の資料", masked="指摘対象の資料を伏せる対照")


def verify(packets, reports, companies):
    if not reports or set(reports) != set(packets) or set(packets) != set(companies):
        raise ValueError("全対象の再検査が必要です")
    for day, report in reports.items():
        spec, items = packets[day]
        if (report["state"] not in ("complete", "not_applicable") or spec["date"] != day
                or report["protocol"] != digest(spec) or digest(report["items"]) != spec["items"]
                or digest(items) != spec["items"] or (report["state"] == "complete") != bool(items)
                or len(report["logs"]) != (debate.MAX_CALLS if items else 0)
                or not {v["label"] for v in items.values()} <= companies[day].keys()):
            raise ValueError("確定した応答の会社と検査条件を確認できません")


def totals(reports, vis, group="any"):
    output = {k: Counter() for k in NAMES}
    changes = {}
    for day in reports.values():
        if not day["items"]:
            continue
        result = day["results"][vis]["summaries"][group]
        for name, row in result["by_name"].items():
            counts = output[name]
            counts.update({k: v for k, v in row.items() if k != "mistakes"})
            counts.update(row["mistakes"])
        for key, stats in result["effects"].items():
            changes.setdefault(key, Counter()).update(stats)
    return output, changes


def summary(reports, vis):
    scores, deltas = totals(reports, vis)
    rows = []
    for key, name in NAMES.items():
        c = scores[key]
        suffix = f'判定 {c["判定"]}　根拠 {c["直接の根拠"]}　照合先 {c["次の照合先"]}'
        rows.append([name, f'{c["correct"]}/{c["total"]}', str(c["both_correct"]), str(c["order"]),
                     str(c["unsupported"]), suffix])
    details = []
    for k, v in deltas.items():
        a, b = k.split("_")
        details.append([NAMES[a]+" → "+NAMES[b], str(v["changed"]), str(v["improved"]), str(v["worse"])])
    return (f'<section class="box" id="{vis}"><h2>{MODES[vis]}</h2>'
            + table(["担当と条件", "3点一致", "両順で一致した論点", "順番で相違", "根拠なしの断定", "項目別の不一致"], rows)
            + '<small>3点は比較方向、直接の根拠、次の照合先です。両順の列は論点数、それ以外の不一致は回答数です。'
            '1回答で複数の項目が異なることがあります。断定には存在しない直接根拠を選んだ場合も含みます。</small>'
            + '<details><summary>条件を変えたときの回答の違い</summary>'
            + table(["比べる条件", "回答が変化", "3点一致に変化", "3点一致から外れた"], details)
            + '</details></section>')


def quote(row):
    return esc(" ／ ".join(row[k] for k in ("判定", "直接の根拠", "次の照合先")))


def result_table(q, panels, result, mode):
    item = panels[mode][q]
    evidence = item["question"]["今回の資料"]
    materials = "<br>".join(k+"　"+esc(v) for k, v in evidence.items()) or "該当資料なし"
    lines = []
    for name, desc in NAMES.items():
        answers = []
        for order in ORDERS:
            data = result["rounds"][order][name]
            wrong = data["marks"][q]["wrong"]
            marker = tag("不一致　"+"・".join(wrong), "hold") if wrong else tag("一致")
            answers.append(quote(data["answers"][q])+"<small>"+marker+"</small>")
        lines.append([desc, *answers])
    return (f'<h4>{MODES[mode]}</h4><p>{materials}</p>'
            f'<p><strong>照合基準</strong>{quote(item["expected"])}</p>'
            + table(["担当と条件", "通常順", "逆順"], lines))


def company_rows(report, companies):
    rows, details = [], []
    panels = {vis: debate.panel(report["items"], vis) for vis in MODES}
    for q, item in sorted(report["items"].items(), key=lambda p: (p[1]["label"], p[0])):
        label, key = item["label"], item["key"]
        title = esc(companies[label]) + "　" + esc(debate.SUBJECT[key])
        base = report["results"]["normal"]["rounds"]["base"]
        issues = sum(bool(check["marks"][q]["wrong"]) for v in report["results"].values()
                     for r in v["rounds"].values() for check in r.values())
        current = panels["normal"][q]
        direction = current["expected"]["判定"]
        proof = current["expected"]["直接の根拠"]
        evidence = current["question"]["今回の資料"].get(proof, "今回の資料では確認できません")
        marker = tag(f"要確認 {issues}回答", "hold") if issues else tag("3点一致")
        rows.append([title, esc(item["objection"]), esc(evidence), esc(direction)+"<small>"+marker+"</small>"])
        history = (f'<p><strong>当初の強気</strong>{esc(item["claim"])}</p>'
                   f'<p><strong>当時の指摘</strong>{esc(item["objection"])}</p>'
                   f'<p><strong>当時の応答</strong>{esc(item["old_reply"])}</p>'
                   f'<p><strong>弱気の初回判定</strong>{esc(" ／ ".join(item["prior"].values()))}</p>'
                   f'<p><strong>今回の強気</strong>{quote(base["strong"]["answers"][q])}</p>'
                   f'<p><strong>今回の弱気が独立に検査</strong>{quote(base["independent"]["answers"][q])}</p>')
        cases = "".join(result_table(q, panels, report["results"][mode], mode) for mode in MODES)
        details.append(f'<details><summary>{title}　{marker}</summary>{history}{cases}</details>')
    absent = [esc(name) for label, name in companies.items() if label not in {i["label"] for i in report["items"].values()}]
    notice = "<small>再検査対象の反証なし　"+"・".join(absent)+"</small>" if absent else ""
    return (table(["対象の論点", "当初", "今回の観測", "照合基準"], rows) if rows else "") + notice + "".join(details)


def render(packets, reports, companies):
    verify(packets, reports, companies)
    calls = [log for record in reports.values() for log in record["logs"]]
    models = [esc(name)+" "+str(sum(x["actor"] == actor for x in calls))+"件"
              for name, actor in zip(run.history.MODELS, ("original", "peer"), strict=True)]
    scores = {k: totals(reports, k)[0] for k in MODES}
    n = sum(len(r["items"]) for r in reports.values())
    correct = {k: sum(x["correct"] for x in group.values()) for k, group in scores.items()}
    counts = {k: sum(x["total"] for x in group.values()) for k, group in scores.items()}
    unknown = sum(x["unsupported"] for x in scores["masked"].values())
    links, cards = [], []
    horizon = next(iter(packets.values()))[0]["horizon"]
    for d, record in sorted(reports.items()):
        info, _ = packets[d]
        if info["horizon"] != horizon or len(info["sessions"]) != horizon:
            raise ValueError("異なる期間をまとめられません")
        last = esc(info["sessions"][-1]) if horizon else "当初と同じ時点"
        links.append(f'<a href="#day-{esc(d)}">{esc(d)}</a>')
        cards.append(f'<article id="day-{esc(d)}"><div class="heading"><h2>{esc(d)}　→　{last}</h2>'
                     '<a href="#days">日付を選ぶ</a></div>'
                     f'<small>初回の資料の基準　{esc(info["cutoff"])}　／　論点 {len(record["items"])}件</small>'
                     + company_rows(record, companies[d]) + "</article>")
    when = ("依頼期間　" + esc(min(r["started"] for r in calls)) + " 〜 " +
            esc(max(r["finished"] for r in calls))) if calls else "対象となる論点がありません"
    figures = "".join(f'<div><span>{k}</span><b>{v}</b></div>' for k, v in (
        ("指摘", f"{n}論点"), ("通常の3点一致", f'{correct["normal"]}/{counts["normal"]}'),
        ("伏せた場合の3点一致", f'{correct["masked"]}/{counts["masked"]}'),
        ("伏せた場合の断定", f"{unknown}件")))
    period = f"{horizon}営業日後の日足を追加" if horizon else "当時と同じ資料で再確認"
    detail = ("当初の業績・予想は今回の日足だけでは更新を判断できません。"
              if horizon else "情報が更新された後の判断の切り替えは、この試験では分かりません。")
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    css += "th,.tag{white-space:normal}summary{cursor:pointer}details h4{margin:18px 0 5px}article small{margin:6px 0}"
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜反証の再検査</title><style>{css}</style></head><body>
    <main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>反証の再検査　／　{len(reports)}日分　／　個人用</small></header>
    <nav><a href="#normal">通常</a><a href="#masked">資料を伏せた場合</a><a href="#days">各社の発言</a></nav>
    <section class="hero"><div class="kicker">{period}　／　実測・過去検証の研究用</div>
    <h1>反論を受けたあと、何を根拠に答えたか</h1><div class="scores">{figures}</div>
    <p>一つの指摘を条件ごとに繰り返し検査しました。数字は同じ論点への回答を含みます。
    資料を正しく読めても、将来の利益や投資判断の正しさは分かりません。{detail}</p></section>
    {summary(reports, "normal")}{summary(reports, "masked")}
    <section id="days" class="box"><h2>日付と会社から発言を確認する</h2><nav>{"".join(links)}</nav>
    <p>会社名の行を開くと、当初の観測とやりとりの要点、今回の発言・引用した資料・照合先を読めます。
    誤答がある場合は担当と項目を示します。通常順の強気の発言を両方の順で使い、逆順の発言は別に照合します。</p>
    <small>指定モデル　{" ／ ".join(models)}。{when}。日付と時刻は日本時間です。</small>
    <small>当初の見方は上昇仮説との関連と影響を扱います。今回の検査では各指標の比較と資料の対応だけを扱い、
    意見や売買判断の正しさは採点していません。表示文は定型の選択肢をもとに構成しています。</small></section>
    {"".join(cards)}<footer><span>J-Quants　本人用の照合記録</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def load(args):
    folder, packets, settings = run.inputs(args)
    reports, count = run.conduct(folder, packets, settings)
    if count:
        raise ValueError("新規依頼は使えません")
    if args.input:
        data = team_inputs.load(args.input)
        rows = {data["date"]: data["report"]["rows"]}
    else:
        source = read(folder / "history" / (args.as_of.isoformat()+".json"))
        rows = {d: v["rows"] for d, v in source["packets"].items()}
    names = {d: {k: v["name"] for k, v in group.items()} for d, group in rows.items()}
    return packets, reports, names


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    run.options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    team_inputs.private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("保存先に新しいHTMLファイルを指定してください")
    html = render(*load(args))
    with args.out.open("x", encoding="utf-8") as file:
        file.write(html)
    print("指摘の再検査を保存。新規の依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
