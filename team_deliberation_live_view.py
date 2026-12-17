"""実測の全論点と追跡先を登録時刻・比較する日足とともに確認する。"""
from __future__ import annotations

import argparse
from datetime import datetime
from html import escape as esc
from pathlib import Path

from swing.forward import JST, digest
import team_deliberation_prices as follow
import team_deliberation_view as debate
from team_elements import evidence, priority_text, table, tag
from team_history_view import company
from team_inputs import private_folder
import team_reply_watch as watch
import team_session

GROUPS = dict(all="全候補", single="初回の単独", registered_lead="初回の統括", **debate.NAMES)
STATUS = dict(not_due="期間未到来", awaiting_data="日足の未受信", partial="一部の価格不足",
              no_dialogue="追加の討論なし", measured="照合済み")
TESTS = (("primary", "初回"), ("again", "同文で反復"), ("reverse", "選択肢を逆順"))


def time_label(stamp):
    return follow.forward.stamp(stamp).strftime("%Y/%m/%d %H:%M:%S")


def pct(item):
    if item["status"] == "measured":
        return f'{item["pct"]:+.2f}%'
    if item["status"] == "no_selection":
        return "全て見送り"
    return "価格不足"


def horizon(n, data, items):
    name = f"{n}営業日目" + ("・主比較" if n == "5" else "")
    title = f'<section class="box" id="period-{n}"><h2>{name}　{STATUS[data["status"]]}</h2>'
    dates = f'<p>{data["first"]} 始値 〜 {data["last"]} 終値</p>'
    if "groups" not in data:
        return title+dates+"<p>まだ比較できません。</p></section>"
    groups = []
    for arm, label in GROUPS.items():
        if arm not in data["groups"]:
            continue
        group = data["groups"][arm]
        links = "、".join(f'<a href="#{k}">{esc(items[k]["name"])}</a>' for k in group["members"])
        groups.append([label, links or "なし", pct(group)])
    body = table(["追跡の条件", "追跡先", "平均騰落率"], groups)
    plus = f'<p>比較ETF（1306）　{data["benchmark"]:+.2f}%</p>'
    if data["pairs"]:
        diffs = []
        for key, meaning in TESTS:
            result = data["pairs"][key]
            value = result["measured"]
            diffs.append([meaning, f"{value:+.3f}pt" if value is not None else "全て見送りあり",
                          f'{result["with_cash"]:+.3f}pt'])
        plus += table(["応答追加の差", "両方で追跡あり", "全て見送りの側を0%と仮定"], diffs)
    else:
        plus += "<p>"+STATUS[data["status"]]+"のため差を集計しません。</p>"
    return title+dates+plus+body+"</section>"


def per_code(label, case, reg, data, result, rows):
    single, lead = [reg["initial"]["rows"][label][m] for m in ("single", "lead")]
    comparisons = []
    for k, answer in result["turns"].items():
        row = answer["rows"][label]
        comparisons.append([debate.NAMES[k], esc(row["評価"]), evidence(case, row["根拠"])])
    names, values = ["期間"], ["銘柄の値動き"]
    for n, sample in data["horizons"].items():
        names.append(n+"営業日目")
        quote = sample.get("companies", {}).get(label)
        values.append(f"{quote:+.2f}%" if quote is not None else
                      "価格不足" if "companies" in sample else STATUS[sample["status"]])
    angle = result["rows"][label]
    note = debate.changes(angle, "評価")
    return f"""<article id="{label}">
    <div class="heading"><h3>{company(rows[label])}</h3><a href="#candidates">一覧へ</a></div>
    <p>初回単独　{esc(single["評価"])}　／　初回統括　{esc(lead["評価"])}　{note}</p>
    {table(names, [values])}{table(["第4版の統括", "評価", "根拠"], comparisons)}
    <details><summary>全ての追加の論点と応答（{len(angle["issues"])}件）</summary>
    {debate.exchange(case, result, label)}</details></article>"""

def render(bundle, cases, markets=None):
    data, reg, record, result, snapshot = bundle
    base = reg["initial"]
    if (digest(record) != data["registration"] or record["result"] != digest(result)
            or record["source"] != digest(snapshot) or set(cases) != set(base["rows"])):
        raise ValueError("入力と統括の回答が一致しません")
    rows = {k: dict(v, code=base["rows"][k]["code"]) for k, v in snapshot["report"]["rows"].items()}
    if set(rows) != set(cases):
        raise ValueError("当初の判断と表示する会社が異なります")
    if data["supplemental"]:
        headline = "事前登録の成績に含めない補足"
        mode = "締め切り後に完了" if data["late"] else "事前登録として扱わない照合"
    else:
        headline = "寄り付き前に別枠で登録済み"
        mode = "追加登録　"+time_label(record["frozen_at"])
    if data["revised"]:
        mode += "。初回と同じ時点の資料を第4版で再検査"
    navigation = "".join(f'<a href="#period-{h}">{h}営業日目</a>' for h in data["horizons"])
    replies = watch.timeline(bundle, cases, markets or {})
    periods = "".join(horizon(n, x, rows) for n, x in data["horizons"].items())
    by_code = "".join(per_code(k, cases[k], reg, data, result, rows) for k in rows)
    summary = []
    for k, row in rows.items():
        first = base["rows"][k]
        changed = [esc(result["turns"][t]["rows"][k]["評価"]) if t in result["turns"] else "対話なし"
                   for t in ("original", "timing", "questions", "dialogue")]
        summary.append([f'<a href="#{k}">{company(row)}</a>', esc(first["single"]["評価"]),
                        esc(first["lead"]["評価"]), *changed, debate.changes(result["rows"][k], "評価")])
    name = lambda k: priority_text(base[k], rows)
    latest = result["turns"].get("dialogue")
    last = priority_text(latest["priority"], rows) if latest else "追加の対話なし"
    condition = "当初の通常候補は停止中" if base["stopped"] else "通常候補とは別の研究"
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜実測の再検討と価格</title><style>{css}
    th,td,.tag{{white-space:normal}}.tag{{display:inline-block}}small{{margin-top:3px}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>本人用　／　{reg["date"]}の候補</small></header>
    <nav><a href="#candidates">判断と根拠</a><a href="#responses">反論のその後</a>{navigation}<a href="#time">記録時刻</a></nav>
    <section class="hero"><div class="kicker">{condition}　／　{len(rows)}社</div>
    <h1>{headline}</h1><p>{mode}。応答を加えた検査の完了　{time_label(record["finished"])}。
    締め切り　{time_label(reg["deadline"])}より前（日本時間）。</p></section>
    <aside class="notice">初回の研究上の優先　単独 {name("single")}　統括 {name("lead")}。
    応答ありの初回　{last}。初回登録を維持します。追跡は観察の対象です。発注は行いません。</aside>
    <section id="candidates" class="box"><h2>応答を読んで評価が変わったか</h2>
    <p>元の統括には、主な反証と再応答を既に提示。候補日の観測と将来を分ける注意を加え、
    全論点の質問だけを追加した結果と、同じ質問に実際の応答まで加えた結果を比較しました。</p>
    {table(["会社", "初回単独", "初回統括", "第4版の統括", "時点を区別", "質問のみ", "応答あり", "評価の再現性"], summary)}
    <p>通常順の初回、同文の反復、評価・根拠の選択肢の逆順を比較。3組で安定した変化は、
    質問のみで3回答が一致し、応答ありでも3回答が一致し、両者が異なる場合です。
    強気が別の材料を挙げても元の論点を消しません。</p></section>
    <section class="box" id="responses"><h2>反論で挙げた指標と元の弱点</h2>{replies}</section>
    <section class="box" id="time"><h2>どの時点で決めたか</h2>
    <p>時刻は日本時間です。資料の締め　{time_label(base["cutoff"])}。初回登録　{time_label(reg["frozen_at"])}。</p>
    <p>主比較は5営業日目。各条件で追跡した会社を等分し、応答ありから質問のみを引いた差をポイント（pt）で示します。
    全社見送りの側を0%とする計算は参考です。税、配当、費用を含みません。少数の事例で結果を一般化できません。</p>
    <p>追加の対話はAが強気、Bが別の視点で再判定し、Aが統括を担当。指定はA {debate.trial.MODELS[0]}、
    B {debate.trial.MODELS[1]}です。</p></section>
    {periods}{by_code}
    <footer><span>実測の研究　／　仮の判断</span><a href="#top">先頭へ</a></footer>
    </main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    follow.arguments(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.revised and not args.supplement:
        parser.error("入力の版が異なる場合は補足を指定してください")
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html":
        parser.error("新しいHTMLファイルを指定してください")
    markets = {}
    bundle = follow.evaluate(follow.guard.root_dir(), follow.forward.ledger_path(), args, lambda: datetime.now(JST),
                             observe=watch.collect(markets))
    info, cases = team_session.source(args.revised or args.input)
    if info["source_sha256"] != bundle[2]["source"]:
        raise ValueError("表示中に対象の資料が変わりました")
    page = render(bundle, cases, markets)
    with args.out.open("x", encoding="utf-8") as f:
        f.write(page)
    print("全論点の統括と実測の値動きを保存。追加の実行なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
