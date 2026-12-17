"""統括が読んだ追加の応答と、評価・根拠の組を会社別に照合する。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

import team_deliberation as trial
from team_focus_trial import check
from team_dialogue import REPLY
from team_elements import evidence, table, tag
from team_exchange import SKIP
from team_history_view import company as history_company
from team_inputs import private_folder

NAMES = dict(original="元の統括", repeat="元の質問を反復", timing="時点を分ける指示",
             questions="＋全論点の質問", dialogue="＋全論点の応答",
             questions_again="質問のみ　再試行", dialogue_again="応答あり　再試行",
             questions_reverse="質問のみ　逆順", dialogue_reverse="応答あり　逆順")


def company(row):
    # 実測の固定資料は社名のみ。月初の資料に含まれる場合だけコードも表示する。
    return history_company(row) if "code" in row else esc(row["name"])


def verified(args):
    root, packets, settings, source = trial.inputs(args)
    results, n = trial.conduct(root, packets, settings)
    if (n or set(packets) != set(results) or set(results) != set(source["packets"])
            or any(r["state"] not in ("complete", "not_applicable") for r in results.values())):
        raise ValueError("当初の資料と統括の比較記録を再確認してください")
    return source, packets, results


def changes(row, field):
    v = row[field]
    if not row["issues"]:
        return tag("追加の対話なし", "soft")
    if v["stable_change"]:
        return tag("3組で安定した変化")
    labels = [title for k, title in [("repeated", "同文で変動"), ("order", "逆順で変動")] if v[k]]
    return tag("・".join(labels), "hold") if labels else tag("3組とも同じ", "soft")


def comparison(source, results):
    lines = []
    for scope, overlap in [("全日", []), ("既出日を除く", source["overlap"])]:
        if scope != "全日" and not overlap:
            continue
        records = [r for day, item in results.items() if day not in overlap and item.get("compared")
                   for r in item["rows"].values()]
        for field in ("評価", "根拠"):
            for relevant in (True, False):
                group = [r[field] for r in records if bool(r["issues"]) == relevant]
                if not group:
                    continue
                title = "対話あり" if relevant else "他社のみ対話"
                lines.append([scope+"・"+field, title, len(group), sum(r["repeat"] for r in group),
                              sum(r["paired"][0] for r in group), sum(r["repeated"] for r in group),
                              sum(r["order"] for r in group), sum(r["stable_change"] for r in group)])
    if not lines:
        return "<p>応答を追加して比較できる日はありません。</p>"
    return table(["期間と項目", "対象", "件数", "元の質問で変動", "通常順の差", "同文で変動", "逆順で変動", "安定した変化"], lines)


def judgment(row):
    s = esc(row["関連"])+" ／ "+esc(row["影響"])
    if "業績への寄与" in row:
        s += "<small>業績への寄与　"+esc(row["業績への寄与"])+"</small>"
    return s


def response(case, answer):
    if answer.startswith(REPLY):
        key = answer[len(REPLY):]
        return "重みは限定的と応答<small>"+evidence(case, key)+"</small>"
    return esc(answer)


def exchange(case, result, code):
    item = result["topics"].get(code)
    if item is None:
        return "<p>この会社では追加の論点がなく、追加討論を省きました。</p>"
    rounds = result["rounds"]
    lines = []
    for key, question in item["論点"].items():
        name = code+"_"+key
        lines.append([esc(item["根拠資料"][key])+"<small>"+esc(question)+"</small>",
                      judgment(rounds["own"][name]), judgment(rounds["opponent"][name]),
                      response(case, rounds["response"][name]["応答"]), judgment(rounds["after"][name])])
    return ("<p>強気の観測　"+evidence(case, item["強気"])+"</p><p>見直す条件　"+esc(item["見直す条件"])+"</p>"
            + table(["元の指摘と次の確認", "Aの判定", "Bの判定", "強気Aの応答", "Bの再判定"], lines))


def entry(day, code, source, data, result, live):
    case, row = data["cases"][code], result["rows"][code]
    rows = source["packets"][day]["rows"]
    identifier = f"case-{day}-{code}"
    values = []
    for arm, turn in result["turns"].items():
        answer = turn["rows"][code]
        values.append([NAMES[arm], esc(answer["評価"]), evidence(case, answer["根拠"])])
    left, right = "質問のみ", "応答あり"
    headline = []
    for mode in ("questions", "dialogue"):
        if mode in result["turns"]:
            headline.append(esc(result["turns"][mode]["rows"][code]["評価"]))
    before = (" → ".join(headline) if headline else "比較外")
    opening = " open" if live or row["評価"]["stable_change"] else ""
    card = f"""<article id="{identifier}"><div class="heading"><h3>{company(rows[code])}</h3>
    <a href="#day-{day}">{day} の一覧</a></div>
    <p>{left} → {right}　<strong>{before}</strong></p>
    <p>評価　{changes(row, "評価")}　根拠　{changes(row, "根拠")}</p>
    <details{opening}><summary>統括が選んだ根拠と全ての追加の論点</summary>
    {table(["統括への提示", "評価", "選んだ観測"], values)}
    {exchange(case, result, code)}</details></article>"""
    link = f'<a href="#{identifier}">{company(rows[code])}</a>'
    return card, [link, len(row["issues"]), *[esc(result["turns"][arm]["rows"][code]["評価"])
                  if arm in result["turns"] else "比較外" for arm in ("original", "timing", "questions", "dialogue")],
                  changes(row, "評価")]


def section(source, day, data, result, live):
    heading = f'<section class="box" id="day-{day}"><div class="heading"><h2>{day}</h2><a href="#days">日付一覧</a></div>'
    if result["state"] == "not_applicable":
        message = "当初の回答が未確定" if result["initial"] == "held" else "候補なし"
        return heading+"<p>"+message+"のため、対象外です。</p></section>"
    arms, rows = result["turns"], source["packets"][day]["rows"]
    cards, links = zip(*(entry(day, c, source, data, result, live) for c in rows))
    body = table(["銘柄", "論点", "元の統括", "時点を区別", "質問のみ", "応答あり", "評価の変動"], links)
    if live:
        priorities = [[NAMES[k], "優先なし" if v["priority"] == SKIP else company(rows[v["priority"]])]
                      for k, v in arms.items()]
        body += "<details><summary>各条件の研究上の優先</summary>"+table(["条件", "統括の優先"], priorities)+"</details>"
    return heading+body+"</section>"+"".join(cards)


def render(source, packets, results):
    days = sorted(packets)
    live = packets[days[0]][0]["mode"] == "live"
    stats = trial.summary(results)
    dates = "".join(f'<a href="#day-{d}">{d}</a>' for d in days)
    notice = ("実測の第4版の再検査です。初回の判定と記録を維持しています。"
              if live else "過去の資料から復元した事後の研究です。決算発表予定は未確認のため、優先は選べません。")
    repeated = "、".join(source["overlap"]) or "なし"
    totals = "".join(f'<div><b>{stats.get(key, 0)}件</b><span>{title}</span></div>' for key, title in
                     (("対象", "統括が比較した会社"), ("対話あり", "追加の対話あり"),
                      ("通常順の差", "応答で評価が変化"), ("stable_change", "3組で安定した変化")))
    blocks = "".join(section(source, d, packets[d][1], results[d], live) for d in days)
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜統括の見方と再応答</title><style>{css}
    th,td,.tag{{white-space:normal}}.tag{{display:inline-block}}td small{{margin-top:4px}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>統括の再検討　／　個人用</small></header>
    <nav><a href="#comparison">判断の揺れ</a><a href="#changes">評価が変わった会社</a>
    <a href="#days">全ての会社と発言</a></nav>
    <section class="hero"><div class="kicker">{days[0]} 〜 {days[-1]}　／　延べ件数</div>
    <h1>全ての論点への応答を読むと、統括の評価は変わるか</h1>
    <p>元の統括は、強気の主張と主な反証、そのやりとり、リスク担当の判断を既に読んでいます。
    さらに論点を全て並べ、質問だけを追加した場合と、各問への応答も加えた場合を比べました。</p>
    <div class="scores">{totals}</div></section>
    <aside class="notice">{notice} 変化の数はその会社について追加の対話があった場合です。
    この画面は議論の比較です。会社の将来の成績や売買の判断を示すものではありません。</aside>
    <section id="comparison" class="box"><h2>同じ問いでも、答えは変わるか</h2>
    <p>候補日までの強さと翌朝以降の見通しを分ける説明を共通にし、追加の質問と応答の差を比較しました。
    通常順で1回、同文でもう1回、評価と根拠の選択肢を逆順にして1回の計3組です。</p>
    {comparison(source, results)}
    <p>「安定した変化」は、質問だけの3回が同じで、応答ありの3回も同じで、両者の答えが異なる場合です。
    同文や逆順での変動は、どちらかの条件で通常順の初回と異なった件数で、互いに重なります。
    同じ説明に答える際の揺れがあり、順序だけが原因とは限りません。</p>
    <p>「元の質問で変動」は、説明を足す前の統括とその同文の再試行の差です。
    対話のない会社も同じ日にほかの会社と一緒に検討しており、答えが変わることがあります。
    既出日　{esc(repeated)}</p></section>
    <section id="changes" class="box"><h2>3組で安定して評価が変わった会社</h2>{changed(source, results)}</section>
    <section id="days" class="box"><h2>会社を選んで議論を読む</h2><nav>{dates}</nav>
    <p>2モデルに同じ資料で検討を依頼。Aが強気の応答と統括、Bが反証への再判定を担当しました。
    指定モデルはA {trial.MODELS[0]}、B {trial.MODELS[1]}。
    追加の質問は将来の確認事項です。応答で強調されなかった指摘も残しています。</p></section>
    {blocks}<footer><span>全論点への応答と統括の検査</span><a href="#top">先頭へ</a></footer>
    </main></body></html>"""


def changed(source, results):
    rows = []
    for day, item in results.items():
        for code, row in item["rows"].items():
            if row["issues"] and row["評価"]["stable_change"]:
                link = company(source["packets"][day]["rows"][code])
                rows.append([f'<a href="#case-{day}-{code}">{link}</a>', day,
                             *[esc(item["turns"][m]["rows"][code]["評価"]) for m in ("questions", "dialogue")]])
    return table(["銘柄", "候補日", "質問のみ", "応答あり"], rows) if rows else "<p>該当なし</p>"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trial.options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    check(args, parser)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    page = render(*verified(args))
    with args.out.open("x", encoding="utf-8") as f:
        f.write(page)
    print("全論点への応答と統括の比較を保存。追加の依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
