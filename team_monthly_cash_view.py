"""研究用の月初の追跡群を仮の金額で比較する。実際の取引は扱わない。"""
from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP
from html import escape as esc
from pathlib import Path

from swing.forward import digest
from team_elements import table
from team_history_view import anchor, company
from team_inputs import private_folder
import team_monthly_cash as cash
import team_monthly_filing_trial as filing_trial
import team_monthly_trial as monthly
from team_monthly_view import SCOPE, link

NAMES = dict(all="全候補から", chart_single="日足　単独", chart_lead="日足　統括",
             filing_single="決算追加　単独", filing_lead="決算追加　統括")
SKIPS = dict(outside="当日終値で枠外", slots="2枠選択済み", opening="翌日の始値で枠外")
EXCLUDED = dict(missing="価格不足", no_candidates="候補なし", not_due="期間未到来",
                chart_incomplete="日足の評価不足", incomplete="決算追加の評価不足")
PRIMARY = "forward_5"


def yen(value, signed=False):
    amount = D(value).quantize(D("1"), rounding=ROUND_HALF_UP) or D(0)
    return ("+" if signed and amount > 0 else "")+f"{amount:,}円"


def percent(v):
    return f'{D(v).quantize(D("0.01"), rounding=ROUND_HALF_UP):.2f}%'


def verify(group, dates):
    if not dates:
        if group["status"] != "no_months":
            raise ValueError("対象のない試算です")
        return
    if list(group["history"]) != dates:
        raise ValueError("試算対象月が異なります")
    remaining = D(cash.CASH)
    for month in group["history"].values():
        if D(month["start"]) != remaining:
            raise ValueError("仮の資金の繰り越しが一致しません")
        remaining = D(month["end"])
        delta = sum(D(leg["net"]) for leg in month["legs"].values())
        if abs(remaining-D(month["start"])-delta) > D("0.000001"):
            raise ValueError("仮配分した明細と残高が一致しません")
    if abs(remaining-cash.CASH-D(group["net"])) > D("0.000001"):
        raise ValueError("試算額が一致しません")


def groups(result, scope):
    runs, dates = result["runs"], result["dates"]
    title = SCOPE[scope]
    if not dates:
        return f'<section class="box" id="{scope}"><h2>{title}</h2><p>試算できる月なし</p></section>'
    labels = list(runs[PRIMARY])
    lines, variants = [], []
    for name, group in runs[PRIMARY].items():
        verify(group, dates)
        marks = group["monthly"]
        months = (f'{group["active"]}か月<small>プラス{marks["positive"]}・マイナス{marks["negative"]}・'
                  f'同額{marks["zero"]}</small>')
        total = group["totals"]
        net = yen(group["net"], True)+"<small>"+percent(group["net_pct"])+"</small>"
        idle = f'追跡なし {group["no_selection"]}<br>枠外 {group["unused"]}'
        lines.append([NAMES[name], net, months, idle, percent(group["drawdown_pct"]), yen(total["fees"]),
                      yen(total["etf"], True)])
    for order in cash.ORDER:
        for bps in cash.COSTS:
            key = f"{order}_{bps}"
            stats = runs[key]
            for g in stats.values():
                verify(g, dates)
            condition = "候補順" if order == "forward" else "逆順"
            if key == PRIMARY:
                condition += "（基本）"
            variants.append([condition, f'{bps/100:.2f}%', *[yen(stats[n]["net"], True) for n in labels]])
    return f"""<section class="box" id="{scope}"><h2>{title}　{len(dates)}か月</h2>
    {table(["対象", "試算した増減", "配分した月", "現金の月数", "最大下落", "価格ずれ", "同額のETF"], lines)}
    <p>全候補からの行は、モデルの判定を使わず同じ仮条件を当てたものです。
    ETFは各方式で仮に配分した金額を同じ期間だけ1306に充てた理論上の増減です。投資額は行ごとに異なります。</p>
    <details><summary>価格ずれや選ぶ順番を変えた場合の増減</summary>
    <p>表の片道費用は仮の価格ずれです。別々の残高で毎月の配分を計算し直しています。基本の試算は変更しません。</p>
    {table(["候補の順", "片道", *[NAMES[n] for n in labels]], variants)}</details></section>"""


def detail(source, d, accounts):
    rows = source["packets"][d]["rows"]
    lines = []
    for name, group in accounts.items():
        r = group["history"][d]
        entries = [company(rows[k]) + yen(v["net"], True) + ("（調整あり）" if v["events"] else "")
                   for k, v in r["legs"].items()]
        reasons = [company(rows[k]) + esc(SKIPS[reason]) for k, reason in r["skipped"].items()]
        status = "追跡なし" if not entries and not reasons else "全件枠外"
        lines.append([NAMES[name], "<br>".join(entries) or status, "<br>".join(reasons) or "—",
                      yen(r["invested"]), yen(r["net"], True), yen(r["end"])])
    return f"""<article id="{anchor(d)}"><div class="heading"><h3>{esc(d)}</h3><a href="#months">一覧へ</a></div>
    {table(["対象", "仮配分と増減", "未配分の理由", "配分額", "月の増減", "その後の残高"], lines)}</article>"""


def render(source, plan, data):
    if data["plan"] != digest(plan) or plan["source"] != digest(source):
        raise ValueError("金額の試算条件が異なります")
    report = data["results"]["full"]
    complete = data["extra"] is not None
    final = report["runs"][PRIMARY]["filing_lead" if complete else "chart_lead"]
    title = "決算追加の統括" if complete else "日足の統括"
    detail_text = "試算対象の月なし"
    if final["months"]:
        detail_text = (f'{title}は、対象{final["months"]}か月のうち{final["active"]}か月に仮配分しました。'
                       f'累計の試算額は<strong>{yen(final["net"], True)}</strong>、'
                       f'最後の仮の残高は{yen(final["end"])}です。')
    methods = "".join(groups(r, key) for key, r in data["results"].items())
    cards = "".join(detail(source, d, report["runs"][PRIMARY]) for d in report["dates"])
    dates = "".join(link(d) for d in report["dates"])
    excluded = "、".join(f"{esc(d)}（{EXCLUDED[r]}）" for d, r in data["excluded"].items()) or "なし"
    overlap = "、".join(esc(d) for d in source["overlap"]) or "なし"
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜仮の配分額の比較</title><style>{css}th{{white-space:normal}}</style></head>
    <body><main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>月初の検査　／　仮の資金試算　個人用</small></header>
    <nav><a href="#full">全月</a><a href="#new_dates">重複を除く</a><a href="#months">月別の内訳</a>
    <a href="#method">前提</a></nav>
    <section class="hero"><div class="kicker">{esc(min(source["packets"])[:7])} 〜 {esc(source["date"])}　
    ｜　仮の元手30万円　2枠　100株ずつ</div>
    <h1>追跡した会社を5営業日だけ保有したと仮定すると</h1><p>{detail_text}</p>
    <p>当初は30万円、各月の末に残高を次の月へ繰り越す想定です。価格ずれは片道0.05%で試算しました。</p></section>
    <aside class="notice">決算予定が未確認で、通常の確認なら優先できない会社を含んでいます。
    売買はしていません。損切り、税、配当、手数料、システム利用料や注文の成立を考慮していない仮の計算です。</aside>
    <section class="box"><h2>比較の対象</h2>
    <p>試算対象外　{excluded}</p><p>以前に調べた月初　{overlap}</p>
    <p>仮配分しなかった月は現金のまま繰り越し、増減した月数の分母には含めません。
    回答や価格が不足した月は試算から除きました。</p></section>
    {methods}<section class="box" id="method"><h2>試算の前提</h2>
    <p>前の残高を2枠に分け、各枠に終値で100株と仮の買い費用が収まる会社を候補記号順に最大2社選びました。
    翌営業日始値でも費用を含めて枠内なら仮配分し、5営業日目終値で精算。枠外ならその分は現金のままです。
    途中の価格調整は理論値です。最大下落は元手と保有中の各終値時点での資産額から計算しました。</p>
    <p>決算情報は後で取得した履歴が含まれ得ます。実際の注文条件や2%の損失制限は適用していません。
    最初から保有するETFや、別に行った30社の検証とは前提が異なります。金額は表示時に円単位で丸めました。</p></section>
    <section class="box" id="months"><h2>全月の基本の試算</h2><nav>{dates}</nav>
    <p>会社ごとの増減には、買いと売りの価格ずれを含みます。配分額は購入時の価格で、費用を含みません。</p></section>
    {cards}<footer><span>J-Quants 日足と上場銘柄一覧</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    monthly.add_options(parser)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--snapshot", type=date.fromisoformat)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    folder = private_folder(args.folder)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    if bool(args.archive) != bool(args.snapshot):
        parser.error("履歴の保存先と取得版を併記してください")
    if args.archive:
        ref, inputs = filing_trial.load(args)
    else:
        inputs = monthly.load(folder, args.from_month, args.as_of, args.prior)
        ref = None
    data = cash.evaluate(folder, inputs, ref)
    html = render(inputs[0], cash.plan(folder, inputs[0]), data)
    with args.out.open("x", encoding="utf-8") as output:
        output.write(html)
    print("仮の金額比較を保存しました。データ取り直し・モデル依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
