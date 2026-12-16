"""当初に繰り返し重視した懸念が留保に変わった場合も、その後の観測を残す。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

from team_elements import table, tag
import team_focus_followup as follow
from team_focus_optional_view import TITLES, VIEWS
from team_monthly_claim_view import financial
from team_signals import describe

LABELS = dict(negative_throughout="同じ方向が継続", negative_again="反対の方向を経て再発",
              negative_after_equal="同値を経て再発", positive="当初と反対の方向", equal="同値",
              missing="日足が不足", incomplete="期間中に指標の欠測あり", not_due="未到来")
PROGRESS = dict(any="一部でも留保へ", absent="うち全員の重点から外れた",
                neither="さらに次の確認にも残らない", no_drop="留保への変化なし")


def result(row):
    state = row["state"]
    if state.startswith("filing_"):
        return financial(row["key"], row["detail"])
    return LABELS[state]


def outcome(item, period):
    row = item["observations"][period]
    text = result(dict(row, key=item["key"]))
    if row["state"] == "not_due":
        return text+f'（{row["days"]}営業日経過）'
    detail = row.get("detail", {})
    tail = ""
    if row["state"] in LABELS and detail.get("first"):
        tail = f'<small>初めて反対の方向になった日　{esc(detail["first"])}</small>'
    return text+f'<small>{esc(row["last"])} まで</small>'+tail


def overview(data):
    rows = []
    for scope, scope_title in (("full", "全対象"), ("new_dates", "既出日を除く")):
        for mode, study in data["summary"][scope].items():
            groups = study["groups"]
            rows.append([scope_title+"・"+TITLES[mode], study["issues"], sum(study["votes"].values()),
                         study["votes"].get("dropped", 0), *[groups[k]["total"] for k in ("any", "absent", "neither")]])
    stages = []
    for key, group in data["summary"]["full"]["optional"]["groups"].items():
        stats = group["outcomes"]["5"]
        seen = sum(stats.get(k, 0) for k in ("positive", "equal"))
        same = sum(v for k, v in stats.items() if k.startswith("negative"))
        published = stats.get("filing_above", 0)+stats.get("filing_not_above", 0)
        stages.append([PROGRESS[key], group["total"], same, seen, published, group["total"]-same-seen-published])
    return f"""<section id="overview" class="box"><h2>誰かが懸念を引き続き調べているか</h2>
    <p>同じモデルと選択肢順で、元の質問に2回同じ懸念を選んだ回答を追います。
    同じ候補日、会社、懸念なら複数の回答を1論点として扱います。</p>
    {table(["範囲と質問", "論点数", "回答数", "留保に変化した回答数", "留保ありの論点", "うち重点なし", "さらに確認なし"], rows)}
    <p>重点なしは、留保に変わった回答があり、かつ4回答がどれも重点に選ばなかった論点です。
    さらに確認なしは、次の確認にも選ばれなかった論点です。いずれも記録には残っています。</p>
    <h3>留保を明記した場合の5営業日目</h3>
    {table(["範囲", "論点数", "日足で元と同方向", "日足で同値・反対", "決算の比較あり", "未到来・確認不能"], stages)}
    <small>最初の3行には重なりがあります。日足は当初の指標との比較です。決算は期限までの次の対象開示を確認します。
    未到来、期間中の欠測、開示なしや注記確認は最後の列です。</small></section>"""


def card(item, company, anchor):
    key = item["key"]
    original = item["original"]
    bullish = item["bull"]
    support = describe(bullish, company["research"]["signals"][bullish], include_flat=True, forecast=True)
    change_rows, summary = [], []
    for mode in follow.MODES:
        info = item[mode]
        summary.append([TITLES[mode], info["votes"].get("dropped", 0), info["main"], info["next"]])
        for v in info["changes"]:
            who = VIEWS[follow.ORDER.index((v["actor"], v["order"]))]
            change_rows.append([TITLES[mode]+"・"+who, esc(key), esc(v["answer"]), esc(v["next"]),
                                esc(v["before"])+" → "+esc(v["stance"])])
    row = item["optional"]
    info = "留保への変化なし" if not row["dropped"] else "次の確認にも残らず" if row["neither"] else (
        "次の確認には残る" if row["absent"] else "他の回答の重点に残る")
    date = esc(item["day"])
    return f"""<article id="{anchor}"><div class="heading"><h3>{date}　{esc(company["name"])}　{esc(key)}</h3>{tag(info)}</div>
    <dl><dt>当初の強気</dt><dd>{esc(bullish)}　{esc(support)}</dd><dt>見直し条件</dt><dd>{esc(item["test"])}</dd>
    <dt>懸念の根拠</dt><dd>{esc(original["observation"])}</dd>
    <dt>応答</dt><dd>強気側は「{esc(original["response"])}」。応答後の相手の判定は「{esc(original["effect"])}」。</dd>
    <dt>確認すること</dt><dd>{esc(original["check"])}</dd></dl>
    <div class="observations">{table(["1営業日", "5営業日", "20営業日"], [[outcome(item, n) for n in ("1", "5", "20")]])}</div>
    <details><summary>モデルと順番ごとの回答を確認</summary>
    {table(["条件", "留保に変化", "4回答での重点", "4回答での次の確認"], summary)}
    <p>以下は元の質問とその反復で重点が一致した回答です。記号は資料上の論点を表します。</p>
    {table(["質問と順", "元の重点", "変更後の重点", "次の確認", "仮説の支持"], change_rows)}</details>
    <a href="#companies">一覧へ戻る</a></article>"""


def render(data, source):
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    full = data["summary"]["full"]["optional"]
    labels = [("同文でも重視", full["issues"])]
    labels.extend((PROGRESS[k], full["groups"][k]["total"]) for k in ("any", "absent", "neither"))
    scores = "".join(f'<div><b>{n}件</b><span>{text}</span></div>' for text, n in labels)
    links, cards = [], []
    items = sorted(data["items"], key=lambda x: (not x["optional"]["dropped"], not x["optional"]["neither"],
                                                not x["optional"]["absent"], x["day"], x["label"], x["key"]))
    for i, item in enumerate(items):
        company = source["packets"][item["day"]]["rows"][item["label"]]
        if item["code"] != company["code"]:
            raise ValueError("検査した会社と表示する会社が異なります")
        title = f'{esc(item["day"])} {esc(company["name"])} {esc(item["key"])}'
        anchor = f"issue-{i+1}"
        cards.append(card(item, company, anchor))
        links.append(f'<a href="#{anchor}">{title}</a>')
    dropped = full["groups"]["any"]["total"]
    names = "".join(links[:dropped]) or "留保に変わった論点はありません。"
    kind = "日足と決算" if data["follow"] else "日足"
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜留保に変わった懸念</title><style>{css}
    th,td,.tag{{white-space:normal}}td small{{display:block}}.heading h3{{margin-top:0}}
    @media(max-width:860px){{.observations .stack td:first-child{{display:grid;font-size:15px}}.observations .stack td:first-child:before{{display:block}}.observations .stack td small{{grid-column:2}}}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>懸念の追跡　／　個人用</small></header>
    <nav><a href="#overview">集計</a><a href="#companies">会社と論点</a></nav>
    <section class="hero"><div class="kicker">月初の{kind}　／　{esc(data["date"])} 時点</div>
    <h1>重視しなくなった懸念を追う</h1><p>重視する懸念を無理に選ばなくてよいと伝えた場合です。</p>
    <div class="scores">{scores}</div></section>
    <aside class="notice">両モデルに通常順と逆順で聞いた4回答です。重点から外れても、観測の記録は残ります。
    高値の比較対象などは日ごとに動きます。懸念の継続は、株価下落や予測の的中を意味しません。</aside>
    {overview(data)}<section class="box" id="companies"><h2>留保に変わった会社と論点</h2>
    <p>重点にも次の確認にも選ばれなかったものを先に示します。「留保も明示」の条件です。</p><nav>{names}</nav>
    <details><summary>ほかの論点　{len(links)-dropped}件</summary><nav>{"".join(links[dropped:])}</nav></details>
    <small>既出日　{"、".join(esc(d) for d in source["overlap"]) or "なし"}。
    既出日を除く集計では以前の検査でも使った日を丸ごと外しています。</small></section>
    {"".join(cards)}<footer><span>元の判断の後に行った質問の比較</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    follow.options(parser)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    follow.trial.check(args, parser)
    follow.claims.private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    html = render(*follow.evaluate(args))
    with args.out.open("x", encoding="utf-8") as dst:
        dst.write(html)
    print("留保に変わった懸念の追跡を保存。モデルの新規依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
