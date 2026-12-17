"""全論点の応答と統括への注意書きが判断に及ぼす変化を会社別に表示する。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

import team_deliberation as trial
import team_deliberation_matrix as matrix
import team_deliberation_view as old
from team_elements import evidence, table, tag
from team_inputs import private_folder

LABELS = dict(plain_questions="元の説明に質問だけ", plain_dialogue="元の説明に応答も",
              questions="注意書きと質問だけ", dialogue="注意書きと応答も")
CHANGES = dict(variable="一部の回答が変動", unchanged="両方で変更なし", first_only="元の説明だけで変更",
               second_only="注意書きありだけで変更", opposite="説明で変化の向きが逆",
               added="両方で追跡を追加", removed="両方で追跡を解除")
EDGES = dict(plain="元の説明に応答を追加", guided="注意書きありで応答を追加",
             question_note="質問のみで注意書きを追加", reply_note="全問答で注意書きを追加")


def overview(record):
    rows = []
    for group, name in (("active", "対話あり"), ("others", "他社のみ対話")):
        block = record[group]
        if not block["companies"]:
            continue
        for key, meaning in EDGES.items():
            data = block["pairs"][key]
            actions = data["changes"][0]
            rows.append([meaning+"<small>"+name+"　"+str(block["companies"])+"件</small>",
                         actions.get("added", 0), actions.get("removed", 0), actions.get("rating_only", 0),
                         data["tracking"]["stable"], data["tracking"]["variable"], data["basis"]["primary"]])
    if not rows:
        return "<p>追加対話のある日がありません。</p>"
    return table(["条件", "追跡を追加", "追跡を解除", "慎重と保留の間", "3組共通の追跡変更", "追跡の有無が変動", "根拠を変更"], rows)


def pair_counts(scope):
    data = scope["active"]["reply"]
    summary = []
    for key, name in CHANGES.items():
        if data.get(key, 0):
            summary.append(tag(name+"　"+str(data[key])+"件", "hold" if key == "variable" else "soft"))
    return '<div class="chips">'+"".join(summary)+"</div>"


def answer(cell, case):
    return "<strong>"+esc(cell["評価"])+"</strong><small>"+evidence(case, cell["根拠"])+"</small>"


def card(d, label, item, case, row, original, live):
    address = "case-"+d+"-"+label
    first = row["prior"]
    earlier = [[old.NAMES[k], answer(first[k], case)] for k in ("original", "repeat", "timing")]
    primary = []
    detail = []
    for key, title in LABELS.items():
        series = row["cells"][key]
        detail.append([title]+[answer(v, case) for v in series])
        primary.append(esc(series[0]["評価"]))
    verdict = tag(CHANGES[row["reply"]], "hold" if row["reply"] == "variable" else "soft")
    if not row["active"]:
        verdict += tag("自社の追加対話なし", "soft")
    count = len(row["issues"])
    company = old.company(item)
    body = f"""<article id="{address}"><div class="heading"><h3>{company}</h3>
    <a href="#list-{d}">候補日 {d} の一覧</a></div>
    <p>応答による追跡の変化　{verdict}</p>
    {table(["説明と追加した内容", "通常順", "同文を反復", "選択肢を逆順"], detail)}
    <details><summary>追加の質問を見せる前の統括</summary>{table(["条件", "評価・根拠"], earlier)}</details>
    <details{" open" if live and count else ""}><summary>元の懸念と応答を照合する（{count}件）</summary>
    {old.exchange(case, original, label)}</details></article>"""
    index = [f'<a href="#{address}">{company}</a>', *primary, verdict]
    return index, body


def section(d, items, data, report, original, live):
    heading = (f'<section id="list-{d}" class="box"><div class="heading"><h2>{d}</h2>'
               '<a href="#days">日付一覧</a></div>')
    if report["status"] != "compared":
        status = "追加の対話なし" if report["status"] == "no_dialogue" else "当初の比較対象なし"
        return heading+"<p>"+status+"</p></section>"
    rows = report["rows"]
    if set(rows) != set(items) or set(rows) != set(data["cases"]):
        raise ValueError("比較する会社と入力が対応しません")
    index, cards = zip(*(card(d, k, v, data["cases"][k], rows[k], original, live) for k, v in items.items()))
    return (heading+"<p>下の一覧は通常順の初回です。銘柄を選ぶと3回の判断と根拠を確認できます。</p>"
            + table(["銘柄", *LABELS.values(), "追跡の再現性"], index)+"</section>"+"".join(cards))

def render(source, packets, report, original):
    days = sorted(source["packets"])
    live = packets[days[0]][0]["mode"] == "live"
    groups = report["scopes"]["full"]
    active = groups["active"]
    choices = active["reply"]
    same = sum(choices.get(x, 0) for x in ("added", "removed"))
    values = [(groups["all"]["companies"], "一緒に評価した会社"), (active["companies"], "追加の対話があった会社"),
              (same, "両方で同じ追跡の変更"), (choices.get("variable", 0), "一部の回答で追跡が変動")]
    numbers = "".join(f"<div><b>{v}件</b><span>{name}</span></div>" for v, name in values)
    entries = "".join(section(d, source["packets"][d]["rows"], packets[d][1], report["observations"][d],
                              original[d], live) for d in days)
    links = "".join(f'<a href="#list-{d}">{d}</a>' for d in days)
    notice = ("実測の第4版による参考検査。事前登録の対象に含めません。" if live
              else "過去の決算を加えた月初の事後研究。決算予定の点検前のため優先は選べません。")
    other = ""
    if source["overlap"]:
        other = ("<details><summary>別の検査でも扱った日を除く</summary><p>除外　"
                 +esc("、".join(source["overlap"]))+"</p>"+overview(report["scopes"]["new_dates"])+"</details>")
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜説明と応答で変わる判断</title><style>{css}
    th,td,.tag{{white-space:normal}}small,.tag{{margin-top:4px}}.chips{{margin:12px 0}}
    @media(max-width:860px){{.stack td small{{grid-column:2}}}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>実際のモデルの応答　／　本人用</small></header>
    <nav><a href="#conditions">説明と応答の切り分け</a><a href="#days">会社別の評価・議論</a></nav>
    <section class="hero"><div class="kicker">{days[0]} 〜 {days[-1]}　／　延べ件数</div>
    <h1>同じ論点でも、統括への説明で判断は変わるか</h1>
    <p>元の統括は主な反証と再応答を既に読んでいます。全論点の質問だけを追加した場合から、
    各問への応答も渡した場合に、追跡の有無が変わるかを比較しました。</p>
    <div class="scores">{numbers}</div></section>
    <aside class="notice">{notice} 追跡は観察のための分類です。
    評価が変わっても元の指摘は残ります。利益や売買の判断はここでは検証していません。</aside>
    <section id="conditions" class="box"><h2>説明を変えても同じ方向に変化したか</h2>
    <p>追加の対話があった会社に限った内訳です。元の説明、下記の注意書きありの2通りで、
    それぞれの「質問だけ」「応答あり」を通常順・同じ質問の反復・評価と根拠の逆順で比較しました。</p>
    {pair_counts(groups)}
    <p>4条件のどこかで追跡の有無が揺れた会社は「一部の回答が変動」です。
    残る会社のうち、元の説明でも注意書きありでも応答を加えて同じ方向に変わった場合を「両方で同じ追跡の変更」に数えました。</p>
    <details><summary>実際に追加した注意書き</summary><p>{esc(trial.TIMING)}</p></details>
    {overview(groups)}<p>追加・解除、慎重と保留の間、根拠の変更は通常順の初回。
    3組共通は通常順と反復と逆順の全てで、同じ会社の追跡が同じ方向に変わった件数です。
    変動には順番とは別の回答の揺れも含みます。</p>{other}</section>
    <section id="days" class="box"><h2>候補日を選んで根拠を照合する</h2>
    <nav>{links}</nav><p>同じ会社の情報や同じ発言を独立した裏付けとして数えません。
    Aは強気の応答と統括、Bは別の視点からの判定を担当。指定はA {trial.MODELS[0]}、B {trial.MODELS[1]}です。</p></section>
    {entries}<footer><span>統括の検証</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trial.options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    matrix.cross.common.check(args, parser)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    root, packets, settings, source = trial.inputs(args)
    summary, original, _ = matrix.evaluate(root, packets, settings, source)
    page = render(source, packets, summary, original)
    with args.out.open("x", encoding="utf-8") as f:
        f.write(page)
    print("全論点に対する統括の4条件を照合して保存。追加の実行なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
