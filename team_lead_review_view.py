"""統括の判断の相違を、資料上の矛盾と未解決の確認先に分けて表示する。"""
from __future__ import annotations

import argparse
from collections import Counter
from html import escape as esc
from pathlib import Path

from swing.forward import digest
from team_elements import table, tag
import team_inputs
import team_lead_review as lead
import team_premise as premise
from team_notes import QUESTIONS
from team_note_probe import KINDS
from team_rebuttal import CHECK, SUBJECT
from team_rebuttal_brief import STATUS, REASONS

NAMES = dict(observations="観測のみ", discussion="当時の議論を追加", checked="資料番号も追加", repeat="議論を同じ文で再試行")
ORDERS = dict(base="通常", reverse="逆順")
ACTORS = dict(original="A", peer="B")


def results(args):
    folder, packets, settings, records, names = lead.inputs(args)
    reports, count = lead.conduct(folder, packets, settings)
    if count:
        raise ValueError("表示時は取得済みの回答だけを使います")
    return packets, reports, records, names


def verify(packets, reports, records, names):
    if not packets or any(set(v) != set(packets) for v in (reports, records, names)):
        raise ValueError("比較する営業日の組が異なります")
    for day, (spec, rows) in packets.items():
        report = reports[day]
        if (report["state"] not in ("complete", "not_applicable") or spec["date"] != day or
                (report["state"] == "complete") != bool(rows) or spec["source"] != digest(records[day]) or
                spec["subjects"] != digest(rows) or report["protocol"] != digest(spec) or
                not rows.keys() <= names[day].keys() or rows.keys() != records[day]["rows"].keys() or
                len(report["logs"]) != (lead.LIMIT if rows else 0)):
            raise ValueError("回答・議論・対象の会社を照合できません")
        if rows:
            expected = lead.summary(rows, report["turns"])
            if expected != {k: report[k] for k in expected}:
                raise ValueError("統括の原回答と集計が一致しません")


def answers(report, label):
    for actor in lead.ACTORS:
        for order in lead.ORDERS:
            for mode in lead.MODES:
                yield actor, order, mode, report["turns"][actor][order][mode][label]


def focus(key):
    return "留保" if key == lead.ex.SKIP else CHECK[key]


def need(key, concern):
    if key == "F5":
        specific = [QUESTIONS[k] for k, kind in KINDS.items() if kind in concern]
        if specific:
            return " ".join(specific)
    return CHECK[key]


def context(case):
    current = esc(case["current"]) if case["current"] else "照合できる直接の資料がありません"
    marker = tag(premise.STATUS[case["state"]], "" if case["state"] == "stands" else "hold")
    warn = ""
    if case["key"] == "B1":
        warn = "<small>後日の高値更新は当初の突破水準を維持したかとは別の比較です。</small>"
    votes = case["votes"]["checked"]
    text = "・".join(f"{name} {votes.get(name, 0)}" for name in lead.STANCES)
    return f'<p><strong>今回の同じ指標</strong>{marker}　{current}{warn}</p><small>資料番号付きの統括　{text}</small>'


def premises(data):
    claims = [[premise.STATUS[k], v["cases"], *[v[x] for x in lead.STANCES], v["different"]]
              for k, v in data["states"].items()]
    focus_counts = [[premise.FOCUS[k], v["issues"], v["pending"], v["revisited"],
                     *[v[mode] for mode in lead.MODES]] for k, v in data["selected"].items()]
    shifts = [[field, v["same"], v["shifted"], v["unstable"]] for field, v in data["changes"].items()]
    return f"""<section class="box" id="premises"><h2>当初の強気の根拠と今回の資料</h2>
    <p>同じ指標の現在の状態をプログラムで調べ、資料番号付きの統括の意見を並べました。
    1社・1日につき2モデルが2通りの順で答えています。強気の仮説への支持は他の指標でも変わり得ます。</p>
    {table(["今回の比較", "延べ対象", "維持回答", "弱めた回答", "保留回答", "意見の割れた件数"], claims)}
    <h3>懸念を次の確認先に選んだか</h3>
    <p>当初の議論の前後と、その後の統括の回答を照合しました。「再確認先」は資料番号付きの4回答で
    少なくとも1度選ばれた論点数です。右の4列は条件ごとにその区分を選んだ延べ回答数です。</p>
    {table(["当時の優先", "論点", "保留中", "再確認先", "観測", "議論", "資料番号", "同文反復"], focus_counts)}
    <h3>同じ質問の反復で回答が変わったか</h3>
    {table(["判定", "同文2回・資料番号付きとも同じ", "同文2回は同じで資料番号付きのみ変化", "同文2回で相違"], shifts)}
    <small>反復は同じ会社、役割、選択肢の順番です。資料番号を加えたことが原因とは確定できません。</small></section>"""


def company(day, label, name, row, report, record, case):
    issues = record["rows"][label]["issues"]
    title = esc(name)
    actual = row["material"]["論点"]
    details, warnings = [], []
    votes, priorities = set(), set()
    for actor, order, mode, answer in answers(report, label):
        mark = lead.mark(row, answer)
        problems = [SUBJECT[k] for k in mark["wrong"]]
        if mark["reason_mismatch"]:
            problems.append("選択理由の不一致")
        if problems:
            warnings.append((mode, problems))
        if mode == "checked":
            votes.add(answer["仮説"])
            priorities.add(answer["次に重視"])
        results = " ／ ".join(k+" "+esc(answer[k]) for k in sorted(issues))
        alert = tag("要照合", "hold") + "<small>" + "<br>".join(map(esc, problems)) + "</small>" if problems else tag("一致")
        details.append([ACTORS[actor]+"　"+NAMES[mode]+"<small>"+ORDERS[order]+"</small>",
                        esc(answer["仮説"]), esc(focus(answer["次に重視"]))+"<small>"+esc(answer["選択理由"])+"</small>",
                        results, alert])
    bullets, observed = [], []
    for key, issue in issues.items():
        origin = actual[key]["当時の指摘"]
        pending = bool(issue["reasons"])
        marker = tag(STATUS[issue["status"]], "hold" if pending else "")
        message = esc(issue["fact"]) if issue["fact"] else "・".join(REASONS[r] for r in issue["reasons"])
        next_step = esc(need(key, origin))
        if pending or issue["faded"]:
            reason = "保留" if pending else "対話後に優先から外れた"
            bullets.append(f'<li>{tag(reason, "hold")}　{next_step}</li>')
        note = "当初の別指標での補足" if issue["context"] else "当時の応答"
        counts = case["issues"][key]
        next_step += (f'<small>{esc(premise.FOCUS[counts["sequence"]])}　'
                      f'今回の確認先 {counts["selected"]["checked"]}/4</small>')
        observed.append([f'{esc(key)}　{esc(origin)}<small>{esc(issue["entry"])}</small>',
                         f'{note}<small>{esc(issue["response"])}</small>', marker+"<small>"+message+"</small>", next_step])
    stance = " ／ ".join(esc(v) for v in sorted(votes))
    priority = " ／ ".join(esc(focus(k)) for k in sorted(priorities))
    ident = "c-"+esc(day)+"-"+esc(label)
    if warnings:
        bullets.insert(0, f'<li>{tag("要照合", "hold")}　全条件で方向か選択理由が一致しなかった回答が{len(warnings)}件あります。</li>')
    if len(votes) > 1 or len(priorities) > 1:
        bullets.append("<li>検査済みの資料番号を示しても、担当または順序により見方が分かれました。</li>")
    notice = "<ul>"+"".join(bullets)+"</ul>" if bullets else "<p>未確認・優先から外れた懸念・回答の不一致なし。</p>"
    lead_title = "見方に差" if len(votes) > 1 or len(priorities) > 1 else "見方は一致"
    entry = [f'<a href="#{ident}">{title}</a><small>{esc(day)}</small>', stance, priority, tag(lead_title, "soft"),
             str(len(warnings)), str(sum(bool(v["reasons"]) for v in issues.values()))]
    card = f"""<article id="{ident}"><div class="heading"><h2>{title}　{esc(day)}</h2>
    <a href="#companies">会社一覧</a></div><p><strong>当初の強気</strong>{esc(row["material"]["当初の強気の根拠"])}</p>
    {context(case)}<p><strong>統括の見方</strong>{stance}</p><p><strong>次に重視</strong>{priority}</p>{notice}
    {table(["当時の指摘", "強気の応答", "今回の観測", "確認先"], observed)}
    <details><summary>2モデルの全回答と資料の照合結果</summary>
    {table(["担当と条件", "仮説", "次の確認と理由", "各論点の比較", "事実照合"], details)}
    <small>「一致」は比較方向と選択理由に対する検査です。異なる仮説を支持しても、それだけでは誤答にしません。</small>
    </details></article>"""
    return entry, card


def aggregate(reports):
    counts = {k: Counter() for k in lead.MODES}
    shifts = {}
    for report in reports.values():
        for mode, stats in report.get("stats", {}).items():
            counts[mode].update({k: v for k, v in stats.items() if k != "varied"})
            counts[mode].update(stats["varied"])
        for name, values in report.get("differences", {}).items():
            shifts.setdefault(name, Counter()).update(values)
    return counts, shifts


def overview(counts, shifts):
    facts, changes = [], []
    for name, c in counts.items():
        facts.append([NAMES[name], f'{c["correct"]}/{c["total"]}', str(c["unsupported"]),
                      f'{c["reason_mismatch"]}/{c["companies"]}', str(c["仮説"]), str(c["次に重視"])])
    for k, row in shifts.items():
        a, b = k.split("_")
        changes.append([NAMES[a]+" → "+NAMES[b], str(row["fixed"]), str(row["broken"]),
                        str(row["仮説"]), str(row["次に重視"]), str(row["選択理由"])])
    return ('<section class="box" id="summary"><h2>資料の対応を伝える効果を比べる</h2>'
            + table(["条件", "比較方向の一致", "未確認での断定", "理由の矛盾／回答", "仮説で意見差", "重視する点で意見差"], facts)
            + '<small>比較方向と断定は各論点の回答数、理由の矛盾は各社の回答数です。'
            '意見差は2モデル・両順で1回でも割れた会社の延べ件数です。</small>'
            + '<details><summary>同一の担当と順番で、質問の条件を変えた結果</summary>'
            + table(["条件", "方向を訂正", "方向が不一致に", "仮説が変化", "次の確認が変化", "理由が変化"], changes)
            + '<small>同じ質問を繰り返しても変化し得ます。変化が全て議論によるとは限りません。</small>'
            + '</details></section>')


def render(packets, reports, records, names):
    verify(packets, reports, records, names)
    data = premise.analyze(packets, reports, records)
    counts, shifts = aggregate(reports)
    listings, cards, periods = [], [], []
    for day, (spec, rows) in sorted(packets.items()):
        last = spec["sessions"][-1] if spec["sessions"] else "当初と同じ資料"
        periods.append([esc(day), esc(spec["cutoff"]), esc(last), str(len(rows)),
                        "・".join(esc(v) for k, v in names[day].items() if k not in rows) or "なし"])
        for label in sorted(rows):
            link, html = company(day, label, names[day][label], rows[label], reports[day], records[day],
                                 data["by_day"][day][label])
            listings.append(link)
            cards.append(html)
    h = len(next(iter(packets.values()))[0]["sessions"])
    if any(len(v[0]["sessions"]) != h for v in packets.values()):
        raise ValueError("検査期間をそろえてください")
    calls = [log for record in reports.values() for log in record["logs"]]
    models = " ／ ".join(f"{ACTORS[k]}　{esc(name)}　{sum(r['actor'] == k for r in calls)}依頼"
                         for k, name in zip(lead.ACTORS, lead.run.history.MODELS, strict=True))
    info = counts["checked"]
    figures = "".join(f'<div><span>{k}</span><b>{v}</b></div>' for k, v in (
        ("議論の対象", f"{len(cards)}件"), ("仮説の意見差", f'{info["仮説"]}件'),
        ("次の確認の意見差", f'{info["次に重視"]}件'), ("方向の読み違い", f'{info["total"]-info["correct"]}回答')))
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    css += "summary{cursor:pointer}.tag,th{white-space:normal}details td,th{font-size:14px}article small{margin-top:4px}"
    scope = f"{h}営業日後の日足を追加" if h else "当初と同じ観測を再検討"
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜統括の判断と未確認の論点</title><style>{css}</style></head><body>
    <main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>統括の再検討　／　{scope}　／　個人用</small></header>
    <nav><a href="#companies">会社ごとの確認先</a><a href="#premises">根拠の再確認</a><a href="#summary">条件の比較</a><a href="#dates">資料と対象</a></nav>
    <section class="hero"><div class="kicker">検査済みの資料番号を示した場合　／　{len(records)}日分</div>
    <h1>統括の見方はどこで分かれたか</h1><div class="scores">{figures}</div>
    <p>同じ会社の指摘について、2モデルが独立に統括を担当しました。各モデルは通常と逆の順番で選択肢を読みます。
    読み違いは各論点の比較方向に限ります。株価の予測や売買成績の評価は含みません。</p></section>
    <section class="box" id="companies"><h2>最初に確認したい事項</h2>
    <p>会社名を選ぶと、保留の理由と優先から外れた反証を確認できます。仮説と次の確認は資料番号を示した条件の全回答です。</p>
    {table(["会社と当初の日付", "仮説", "次に確認", "見方の差", "全条件で要照合の回答", "保留の論点"], listings)}
    <small>保留は直接の根拠不足や、その前の検査で資料と回答が合わなかった場合です。売買の指示はありません。</small></section>
    {premises(data)}{"".join(cards)}{overview(counts, shifts)}
    <section class="box" id="dates"><h2>資料の基準と検査した期間</h2>
    {table(["株価の基準日", "初回の入力時点", "今回の時点", "対象", "反証の対象外"], periods)}
    <small>指定モデル　{models}。時刻は日本時間です。過去試験の時刻は当時利用できたと仮定した時点です。
    会社名を表示するのは端末内だけです。複数の条件で同じ論点を扱うため、回答数は独立した事例数ではありません。</small></section>
    <footer><span>J-Quants　検証用の記録</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    lead.run.options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    team_inputs.private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("保存先に新しいHTMLファイルを指定してください")
    html = render(*results(args))
    with args.out.open("x", encoding="utf-8") as file:
        file.write(html)
    print("統括の回答と確認先を保存。追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
