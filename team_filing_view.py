"""公表資料の別試験を本人用のHTMLで振り返る。追加のモデル依頼は行わない。"""
from __future__ import annotations

import argparse
from datetime import datetime
from html import escape as esc
from pathlib import Path

from earnings_study import read
from swing.forward import JST, digest
from team_elements import table, tag
import team_exchange as ex
import team_filing_consistency as precision
import team_filing_debate as quiz
import team_inputs
from team_signals import ITEMS
import team_version_trial as version

STEPS = {"initial": "元資料のみ", "evidence": "説明を追加", "objection": "相手に反証", "reply": "再回答"}
ARMS = {"original": "最初の検査", "repeat": "同じ文で再試行", "specific": "主体を明記"}
PENDING = {
    "cost": "部門別の増減は分かります。開発費の影響を主因とする説明や内訳が必要です。",
    "narrow": "前年の同じ期間の営業損益を確認できず、赤字幅の比較はできません。",
    "like_for_like": "同じ連結範囲での比較値か、変更が営業利益に与えた影響額を確認する必要があります。",
    "outturn": "会社の見通しと通期の着地は別です。通期実績を待ちます。",
}


def stamp(text):
    when = datetime.fromisoformat(text)
    if when.tzinfo is None:
        raise ValueError("時差のない記録です")
    return when.astimezone(JST).strftime("%Y/%m/%d %H:%M:%S")


def pdf(row, page):
    if type(page) is not int or not 1 <= page <= row["pages"] or not row["url"].startswith("https://"):
        raise ValueError("公表先のページを確認してください")
    return (f'<a href="{esc(row["url"])}#page={page}" target="_blank" rel="noopener noreferrer">'
            f'短信 {page}ページ</a>')


def amount(value):
    if value is None:
        return "未記載"
    if type(value) is not int or value % 1_000_000:
        raise ValueError("表の金額の単位が異なります")
    return f"{value // 1_000_000:,}"


def assessment(row):
    grade = row["評価"]
    key = row["根拠"]
    basis = ITEMS[key][1] if key in ITEMS else "根拠を留保"
    return tag(grade, "hold" if grade == "判断保留" else "soft") + "<small>" + esc(basis) + "</small>"


def position(result, rows):
    def name(k):
        return "優先なし" if k == ex.SKIP else esc(rows[k]["name"])
    return "単独は" + name(result["single"]) + "、チームは" + name(result["lead"])


def comparison(rows, before, after, cases):
    changed, lines = [], []
    for label, origin in rows.items():
        a, b = before["rows"][label], after["rows"][label]
        if a["統括"]["評価"] != b["統括"]["評価"]:
            changed.append(label)
        lines.append([f'<a href="#{label}">{esc(origin["name"])}</a>', assessment(a["単独"]),
                      assessment(b["単独"]), assessment(a["統括"]), assessment(b["統括"])])
    text = table(["会社", "単独・当初", "単独・第4版", "統括・当初", "統括・第4版"], lines)
    extra = []
    for k in changed:
        key = after["rows"][k]["統括"]["根拠"]
        if key in cases[k]["signs"]:
            extra.append(f'<p>{esc(rows[k]["name"])}で第4版の統括が挙げた観測は'
                         f'「{esc(ex.observation(cases[k], key))}」です。</p>')
    old, new = position(before, rows), position(after, rows)
    priority = f"当初も第4版も、{old}です。" if old == new else f"当初の優先は、{old}。第4版では、{new}です。"
    return (f'<section class="box" id="decision"><h2>同じ時点の材料で読み直した結果</h2>'
            f'<p>{priority}</p>'
            + text + "".join(extra) + '<p class="muted">第4版は営業利益予想の比較対象と注記を明示。'
            '旧版によっては出来高の説明と逆張りの機械的な保留も変わります。回答自体にも揺れがあります。'
            'どの変更が評価を動かしたかは特定できません。下の追加説明はこの表の判断に含めていません。</p></section>')


def rendered(answer):
    return esc(answer["判定"] + "・" + answer["根拠"])


def answer_table(trial, key, arm):
    columns = quiz.STAGES if arm == "original" else precision.PROBES
    lines = []
    for actor, title in zip(quiz.ACTORS, ("A", "B")):
        for order, word in zip(quiz.ORDERS, ("通常順", "逆順")):
            cells = [rendered(trial[order][stage][actor][key]) for stage in columns]
            lines.append([title + "・" + word, *cells])
    return table(["モデルと順序", *(STEPS[k] for k in columns)], lines)


def question(key, test, packet, rubric, initial, compared):
    base, full = rubric["base"], rubric["full"]
    chosen = key == compared["chosen"]
    marks = []
    for step in quiz.STAGES:
        expected = base if step == "initial" else full
        matched = sum(quiz.check(expected, initial["answers"][o][step][a][key])["both"]
                      for o in quiz.ORDERS for a in quiz.ACTORS)
        marks.append(f"{matched}/4")
    title = esc(packet["claim"])
    original = esc("・".join(base))
    revised = esc("・".join(full))
    heading = "元資料 " + original + "　→　追加後 " + revised
    issue = (tag("要約に不足", "hold") if chosen else
             tag("未確定", "hold") if full[0] == quiz.GRADES[2] else tag(full[0]))
    caution = PENDING.get(test["claim"], "") if full[0] == quiz.GRADES[2] else ""
    if chosen:
        caution = "基準は公表資料に基づいています。元の要約では主語が広く、留保は誤りと言い切れません。"
    body = answer_table(initial["answers"], key, "original")
    for arm in precision.VARIANTS:
        body += f'<h4>{ARMS[arm]}　相手の発言を固定</h4>'
        body += answer_table(compared["answers"][arm], key, arm)
    return (f'<details id="{key}"><summary>{issue}　{title}<small>{heading}</small></summary>'
            + (f"<p>{esc(caution)}</p>" if caution else "") + "<h4>最初の検査</h4>"
            + "<p>根拠まで基準と一致した回数　" + "、".join(f"{s} {v}" for s, v in zip(STEPS.values(), marks))
            + "</p>" + body + "</details>")


def observation_changes(a, b):
    lines = []
    for title, field in (("強気の根拠", "強気"), ("弱気の主な反証", "弱気"), ("リスクの注目", "リスク")):
        values = []
        for pack in (a, b):
            item = pack[field]
            if field == "弱気":
                item = (item or {}).get(ex.FOCUS, "該当なし")
            if field == "リスク":
                item = item["注目"]
            values.append(esc(ITEMS[item][1] if item in ITEMS else item))
        lines.append([title, *values])
    lines.append(["再応答", *((row["再応答"] or {}).get("応答", "該当なし") for row in (a, b))])
    lines.append(["リスクの確認", a["リスク"]["確認"], b["リスク"]["確認"]])
    return table(["役割", "当初", "第4版"], lines)


def card(label, origin, doc, spec, packets, keys, initial, compared, before, after):
    samples = []
    for n, line in enumerate(spec["notes"], 1):
        text = quiz.NOTES[line["kind"]]
        if line["kind"] == "waiver":
            text = text.replace(precision.BEFORE, precision.AFTER)
        samples.append([f"D{n}", esc(text), pdf(doc, line["page"])])
    questions = []
    for i, test in enumerate(spec["tests"], 1):
        key = f"{label}_{i}"
        questions.append(question(key, test, packets[key], keys[key], initial, compared))
    start, end = doc["period"]
    code = doc["code"]
    title = esc(origin["name"])
    amounts = table(["百万円", "当期累計", "前年同期"],
                    [[field, amount(doc["current"][i]), amount(doc["previous"][i])]
                     for i, field in enumerate(("売上高等", "営業利益"))])
    references = table(["記号", "後から資料で確認した説明", "出典"], samples)
    note = ""
    if doc["scope_changed"]:
        note = ('<div class="notice">連結範囲に重要な変更があります。'
                '同じ連結範囲でも営業利益の増減が変わらないか、資料の確認が残っています。</div>')
    if doc["comparison"] == "no_period":
        note = '<div class="notice">前年の比較に必要な数値は未記載です。ゼロに置き換えていません。</div>'
    before_after = observation_changes(before["rows"][label], after["rows"][label])
    facts = next(v["base"] for k, v in packets.items() if k.startswith(label + "_"))
    base = "".join(f'<li>{esc(k)}　{esc(v)}</li>' for k, v in facts.items())
    return f"""<article id="{label}"><div class="heading"><h2>{title}　<small>{esc(code[:4])}　{esc(doc["basis"])}</small></h2>
    <a href="#top">先頭へ</a></div>
    <p>{start} 〜 {end}　{doc["filing"]} 公表　{pdf(doc, 1)}</p>
    <small>PDFの取得　{stamp(doc["received"])}　日本時間</small>
    {note}<div class="grid"><div class="pane"><h3>表で確認した金額</h3>{amounts}</div>
    <div class="pane"><h3>検査で使った元の業績比較</h3><ul>{base}</ul></div></div>
    <details><summary>初回と第4版で担当が選んだ論点</summary>{before_after}</details>
    {references}
    <h3>主張を資料で確かめる</h3>
    <p class="muted">見出しは検査用の主張と判定基準です。開くと実際の回答を確認できます。</p>
    {''.join(questions)}</article>"""


def precision_section(rows, data, compared):
    key = compared["chosen"]
    company = esc(rows[key.split("_")[0]]["name"])
    lines = [[title, *(f'{compared["summary"][arm][step]["selected"]}/4' for step in precision.PROBES)]
             for arm, title in ARMS.items()]
    phrase = tag(precision.BEFORE, "hold") + " → " + tag(precision.AFTER)
    return (f'<section class="box" id="wording"><h2>要約から抜けた情報を確かめる</h2>'
            f'<p>{company}　<a href="#{key}">{esc(data[key]["claim"])}</a></p>'
            f'<p class="rail">要約の変更　{phrase}</p>'
            '<p>短信は金融機関と明記しています。元の要約は主体を広く表現したため、'
            'その要約を読んで判断を保留した回答にも理由があります。この1問で事前の判定と根拠に一致した回数を示します。</p>'
            + table(["同じ1問", *(STEPS[s] for s in precision.PROBES)], lines)
            + '<small>各欄は2モデルと選択肢の2通りの順序を組み合わせた4回答。'
            '再試行と明記後は、初回の回答と再回答に見せる他者の反証を最初の検査に固定しました。'
            '結果を見てから選んだ事例です。表現を明記した効果の大きさはまだ判断できません。</small></section>')


def render(source, docs, prepared, both, initial, compared, revised, cases):
    plan, peer, packets, keys, paper = prepared
    report = source["report"]
    rows = report["rows"]
    if (digest(source) != docs["source"] or set(rows) != set(docs["rows"])
            or not all(r["state"] == "complete" for r in (both, initial, compared, revised))):
        raise ValueError("全社の入力・試験が揃っていません")
    before, after = both["comparison"], revised["comparison"]
    extra = sum(r["base"][0] == "未確定" and r["full"][0] != "未確定" for r in keys.values())
    open_items = sum(r["full"][0] == "未確定" for r in keys.values())
    changed = sum(v["統括"]["評価"] != after["rows"][k]["統括"]["評価"] for k, v in before["rows"].items())
    warnings = ("日足の連続率が基準未満で通常の候補作成は停止中です。" if report["stopped"] else "")
    nav = "".join(f'<a href="#{k}">{esc(r["name"])}</a>' for k, r in rows.items())
    cards = "".join(card(k, r, docs["rows"][k], paper["rows"][k], packets, keys, initial, compared,
                         before, after) for k, r in rows.items())
    date = source["date"]
    stats = []
    for stage, name in STEPS.items():
        test = initial["summary"][stage]
        stats.append([name, test["n"], test["grade"], test["both"], test["overclaim"]])
    count_table = table(["段階", "回答数", "判定一致", "根拠も一致", "未確定を断言"], stats)
    additions = [f'{name}　{stamp(r["logs"][0]["started"])}　{len(r["logs"])}回'
                 for name, r in (("決算の主張", initial), ("要約の再試行と明記", compared),
                                 ("第4版の点検", revised)) if r["logs"]]
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <meta name="referrer" content="no-referrer">
    <title>決算の根拠を検証｜{date}</title><style>{css}
    .tag{{margin-right:.35em}}section h2,article h3{{margin-bottom:10px}}
    summary small{{margin-top:.25rem}}#overview td{{text-align:right}}#overview td:first-child{{text-align:left}}
    @media(max-width:860px){{#overview td{{text-align:left}}}}
    </style></head><body><main id="top">
    <header><div class="brand"><span class="mark"></span>AUTOVEST</div><span>研究記録　{date} 基準</span></header>
    <nav><a href="#decision">当初との違い</a><a href="#wording">要約の点検</a>{nav}</nav>
    <section class="hero"><div class="kicker">決算の検証　／　{len(rows)}社・{len(keys)}問</div>
    <h1>どこまで資料で裏付けられたか</h1>
    <p>当初の評価と、同じ材料での再検討を比べます。後から読んだ決算短信の説明は別の試験で扱いました。</p>
    <div class="scores"><div><span>統括の評価が変化</span><b>{changed}社</b></div>
    <div><span>元資料だけで判定可能</span><b>{sum(t["base"][0] != "未確定" for t in keys.values())}問</b></div>
    <div><span>追加説明で新たに判定可能</span><b>{extra}問</b></div><div><span>確認後も未確定</span><b>{open_items}問</b></div></div></section>
    <div class="notice">{warnings} 追跡・優先は研究上の区分です。発注や将来の収益を示すものではありません。</div>
    {comparison(rows, before, after, cases)}
    {precision_section(rows, packets, compared)}
    <section class="box" id="overview"><h2>最初の決算検査での一致数</h2>
    <p>元の業績比較だけを使った判定と、追加説明を含む単独・対話の判定を比べます。
    「未確定」で「不足」を選んだ場合も基準に合えば一致に数えます。</p>{count_table}
    <p>主張を裏付ければ「支持」、反する記載があれば「矛盾」、決められなければ「未確定」です。
    会社や投資方針への賛否とは区別します。</p>
    <small>問いと要約、判定基準は開発側が設定しました。資料の記述の確認と、内容の解釈は別の作業です。
    同じ設問を繰り返しており、独立した銘柄数や勝率には換算できません。資料の記号は会社ごとに読みます。
    後からの要約欄は主体を明記した文を掲載。最初の検査と同じ文での再試行では「債権者」と表示しました。</small>
    <p>指定したモデル　A {esc(plan["model"])}　B {esc(peer["model"])}</p>
    <small>指定名はChatGPTログインのCodex CLIに渡したものです。応答からのモデル名の確認とは区別します。</small>
    <details><summary>入力時点とこの画面で比べる依頼</summary><p>日本時間　元資料 {stamp(report["cutoff"])} 照合</p>
    <p>初回の評価　{stamp(both["logs"][0]["started"])}　{len(both["logs"])}回</p>
    <p>{'<br>'.join(additions)}</p>
    <p>第4版では初回の同一質問を{len(revised["reused"])}件再利用。ほかの対照実験は含めません。
    この画面の再作成は新規依頼0回です。短信へのリンクは公表先のPDFを開きます。</p></details></section>
    {cards}<footer><span>研究用　本人の端末内に保存</span><a href="#top">先頭へ</a></footer>
    </main></body></html>"""


def build(path, revised, folder, peer, sources, review):
    source = team_inputs.load(path)
    base = version.prepare(folder, path, revised)
    new, n = version.study(folder, *base)
    setup = quiz.prepare(path, folder, peer, sources, review)
    original, m = quiz.conduct(folder, *setup)
    corrected, p = precision.conduct(folder, *setup)
    docs = read(review / "filings" / (source["date"] + ".json"))
    if (n + m + p or docs.pop("checksum") != digest(docs) or digest(docs) != setup[-1]["review"]
            or base[0] != setup[0] or base[0]["source_sha256"] != digest(source)):
        raise ValueError("入力と試験の組み合わせが一致しません")
    return render(source, docs, setup, base[1], original, corrected, new, base[-1])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "revised", "sources", "review", "folder", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--peer-model", required=True)
    args = parser.parse_args(argv)
    for directory in (args.folder, args.review, args.sources, args.out.parent):
        team_inputs.private_folder(directory)
    if args.out.suffix.lower() != ".html":
        parser.error("保存先に新しいHTMLファイルを指定してください")
    html = build(args.input, args.revised, args.folder, args.peer_model, args.sources, args.review)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(html)
    print("本人用の決算検査を保存しました。モデルの新規依頼・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
