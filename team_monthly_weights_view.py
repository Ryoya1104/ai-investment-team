"""同じ月の追跡先を、等金額と100株の金額比で比べた結果を表示する。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

from team_elements import table
from team_history_view import anchor, company
from team_inputs import private_folder
import team_monthly_attribution as attribution
from team_monthly_cash_view import EXCLUDED, NAMES, PRIMARY, SKIPS, yen
from team_monthly_view import SCOPE
import team_monthly_weights as weights


TITLES = dict(lead_shift="統括に決算を追加", filing_gap="決算を含めて単独から統括へ",
              chart_gap="日足だけで単独から統括へ", single_shift="単独に決算を追加")
LABELS = dict(tracked="追跡先に等分", affordable="終値で枠内に等分", selected="最大2社に等分",
              filled="翌朝も枠内に等分", weighted="100株ずつの金額比", usage="使用割合を反映",
              carried="繰越残高を反映", net="価格ずれを反映")
FOCUS = ("filled", "weighted", "net")


def signed(v):
    return yen(v, True)


def bounds(data):
    return " 〜 ".join(signed(v) for v in data["omit_one"]) if data["omit_one"] else "対象1か月"


def condition(case):
    order, bps = case.split("_")
    return ("候補順" if order == "forward" else "逆順") + f"　片道{int(bps)/100:.2f}%"


def breakdown(summary):
    lines = []
    for k in weights.STAGES:
        g = summary["gaps"][k]
        e = summary["effects"].get(k)
        lines.append([LABELS[k], signed(g["total"]), signed(e["total"]) if e else "起点",
                      f'上 {g["positive"]}・下 {g["negative"]}・同 {summary["months"]-g["positive"]-g["negative"]}',
                      bounds(g), bounds(e) if e else "—"])
    return table(["段階", "合計差", "前段階からの変化", "差の向き（月数）", "1か月除く差", "1か月除く変化"], lines)


def allocation(rows, group, info, month):
    items = []
    for k in info["members"]["tracked"]:
        leg = month["legs"].get(k)
        outcome = (yen(leg["principal"])+" ／ "+signed(leg["net"]) if leg
                   else SKIPS[month["skipped"][k]])
        items.append(company(rows[k])+outcome)
    return (f'<div><h4>{NAMES[group]}</h4><p>開始 {yen(month["start"])} ／ 仮配分 {yen(month["invested"])}</p>'
            + ("<p>配分なし・現金で待機</p>" if not month["legs"] else "")
            + "<ul>"+"".join("<li>"+s+"</li>" for s in items)+"</ul></div>")


def detail(source, day, row, keys, accounts, identifier):
    stocks = source["packets"][day]["rows"]
    a, b = keys
    panels = "".join(allocation(stocks, key, row[side], accounts[key]["history"][day])
                     for key, side in [(a, "before"), (b, "after")])
    steps = [[LABELS[k], signed(row["before"]["levels"][k]), signed(row["after"]["levels"][k]),
              signed(row["gaps"][k]), signed(row["effects"][k]) if k in row["effects"] else "起点"]
             for k in weights.STAGES]
    text = "　→　".join(signed(row["gaps"][k]) for k in FOCUS)
    return (f'<details id="{identifier}-{anchor(day)}"><summary>{esc(day)}　{text}</summary>'
            f'<div class="cols">{panels}</div>'
            + table(["段階", NAMES[a], NAMES[b], "差", "前段階からの変化"], steps)+"</details>")


def panel(source, scope, key, case, report, accounts):
    a, b = keys = attribution.PAIRS[key]
    s = report["summary"]
    identifier = f"{scope}-{key}-{case}"
    missing = s["excluded"]
    dates = "、".join(esc(d) for d in missing["money_only"]) or "なし"
    other = "、".join(esc(d) for d in missing["price_only"]) or "なし"
    text = (f'<p>価格の比較だけが可能な月　{other} ／ 仮の資金試算だけが可能な月　{dates}</p>')
    if s["months"]:
        text += breakdown(s)
        text += ("<p>月別の差　等金額 → 100株の金額比 → 価格ずれ反映後</p>"
                 "<small>各月を開くと、会社別の仮配分額と価格ずれ反映後の増減、または未配分の理由を表示します。</small>")
        text += "".join(detail(source, d, row, keys, accounts, identifier) for d, row in report["rows"].items())
    else:
        text += "<p>比較できる月はありません。</p>"
    opened = " open" if scope == "full" and key == "lead_shift" and case == PRIMARY else ""
    return (f'<details id="{identifier}"{opened}><summary>{condition(case)} ／ {s["months"]}か月</summary>'
            f'<p>{NAMES[b]} から {NAMES[a]} を引いた差</p>{text}</details>')


def summary_table(cases):
    lines = []
    for case, report in cases.items():
        s = report["summary"]
        if s["months"]:
            lines.append([condition(case), *(signed(s["gaps"][k]["total"]) for k in FOCUS)])
    return table(["順と価格ずれ", "翌朝も枠内に等分", "100株の金額比", "価格ずれ反映後"], lines) if lines else ""


def render(source, data, money):
    first = data["results"]["full"]["lead_shift"][PRIMARY]["summary"]
    title = f'比較可能な{first["months"]}か月。候補順、価格ずれは片道0.05%で比較。'
    tiles = ""
    if first["months"]:
        tiles = "".join(f'<div><b>{signed(first["gaps"][k]["total"])}</b><span>{LABELS[k]}</span></div>'
                        for k in FOCUS)
    groups = []
    for scope, pairs in data["results"].items():
        runs = money["results"][scope]["runs"]
        groups.append(f'<section id="{scope}" class="box"><h2>{SCOPE[scope]}</h2>')
        for key, name in TITLES.items():
            block = "".join(panel(source, scope, key, c, r, runs[c]) for c, r in pairs[key].items())
            groups.append(f'<h3 id="{scope}-{key}">{name}</h3>'+summary_table(pairs[key])+block)
        groups.append("</section>")
    excluded = "、".join(f"{esc(d)}（{EXCLUDED[k]}）" for d, k in data["excluded"].items()) or "なし"
    overlap = "、".join(esc(d) for d in source["overlap"]) or "なし"
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜等金額と100株ずつの比較</title><style>{css}
    th,td{{white-space:normal}}.cols{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:12px}}
    .cols div{{background:#f5f8f6;border-radius:10px;padding:12px}}h3{{margin-top:28px}}
    </style></head><body><main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>毎月の初営業日　／　研究用の仮試算　個人用</small></header>
    <nav><a href="#full">全月</a><a href="#new_dates">重複を除く</a>
    <a href="#full-filing_gap">決算ありの統括と単独</a><a href="#method">読み方</a></nav>
    <section class="hero"><div class="kicker">{esc(min(source["packets"])[:7])} 〜 {esc(source["date"])}　／　5営業日目</div>
    <h1>統括に決算を加えた差は、金額の配り方でどう変わるか</h1><p>{title}</p>
    <p>決算ありの統括から日足だけの統括を引いた差です。各方式の中で、初めの2列の配分先は同じです。</p>
    <div class="scores">{tiles}</div></section>
    <aside class="notice">途中の比較額は毎月30万円に戻した合計です。口座の利益ではありません。
    当初の仮の資金試算と同じ残高を使うのは最後の2段階です。実際の売買なし。</aside>
    <section id="method" class="box"><h2>数字の読み方</h2>
    <p>候補日の終値で枠内の追跡先から先に最大2社を選び、翌朝の始値でも枠内の会社を残します。残った会社で30万円を均等に分けた後、
    同じ30万円をそれぞれ100株の金額比で分けた場合と比べます。配分なしは現金のままです。</p>
    <p>続いて元の月初残高に対する投資割合と、元の繰越残高、価格ずれを順に反映。差への寄与は計算の順に依存します。
    「1か月除く」は元の資金推移から各月の数値だけを引いた範囲です。残高は再計算しません。表示は円に丸めます。</p>
    <p>決算予定を未確認の研究です。損切り、税、配当、手数料や約定の可否は未反映です。</p>
    <p>元の資金試算の対象外　{excluded}</p><p>以前に調べた月初　{overlap}</p></section>
    {"".join(groups)}<footer><span>当初の評価と配分は変更なし</span><a href="#top">先頭へ</a></footer>
    </main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    attribution.options(parser)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    folder, inputs, ref = attribution.load(args, parser)
    body = render(inputs[0], *weights.evaluate(folder, inputs, ref))
    with args.out.open("x", encoding="utf-8") as output:
        output.write(body)
    print("等金額の比較と元の金額の試算を表示。追加のモデル依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
