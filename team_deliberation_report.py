"""全論点を追加した統括の判断・値動き・仮の配分を本人用に表示する。"""
from __future__ import annotations

import argparse
from decimal import Decimal as D
from html import escape as esc
from pathlib import Path

from swing.forward import digest
import team_deliberation_cash as study
import team_deliberation_score as score
from team_deliberation_view import NAMES as ARMS
from team_elements import table, tag
from team_history_view import company
from team_inputs import private_folder
from team_monthly_cash_view import SKIPS, yen

NAMES = dict(ARMS, all="全候補", single="元の単独", etf="比較ETF")
PAIRS = dict(primary="応答の追加・初回", again="同じ質問で反復", reverse="選択肢の逆順",
             repeat="元の統括の反復", timing="時点の指示を追加", questions="全質問を追加",
             overall="元の統括と比較", single="元の単独と比較",
             control_repeat="質問のみの反復", dialogue_repeat="応答ありの反復")
SCOPE = dict(full="全期間", new_dates="既出日を除く")
DISPLAY = ("primary", "again", "reverse")
REASONS = dict(no_dialogue="対話なし", incomplete="元の回答不足", not_due="期間未到来",
               missing="価格不足", no_candidates="候補なし")


def pct(value, unit="%"):
    return "比較外" if value is None else f"{value:+.3f}{unit}"


def counts(data):
    return " ／ ".join(str(data[k]) for k in ("positive", "zero", "negative"))


def span(values, convert):
    return "比較外" if not values else " 〜 ".join(map(convert, (min(values), max(values))))


def rate_table(group, pairs, mode):
    rows = []
    for key in pairs:
        left, right = score.PAIRS[key]
        record = group["pairs"][key][mode]
        title = PAIRS[key]+"<small>"+NAMES[right]+" − "+NAMES[left]+"</small>"
        if not record["days"]:
            rows.append([title, "対象なし", *(["—"]*6)])
            continue
        m = record["means"]
        rows.append([title, str(record["days"])+"か月", record["changed"], pct(m[left]), pct(m[right]),
                     pct(record["mean"], "pt"), counts(record["signs"]),
                     span(record["omit_one"], lambda x: pct(x, "pt"))])
    return table(["条件", "対象", "追跡先が変化", "比較元", "比較先", "平均差", "上・同・下", "1か月除いた平均差"], rows)


def rates(prices, scope):
    main = prices["horizons"]["5"]["results"][scope]
    primary = main["pairs"]["primary"]
    visible = primary["measured"]
    side = "主比較の対象月なし"
    if visible["days"]:
        side = "同じ月の平均　"+"　".join(NAMES[k]+" "+pct(visible["means"][k]) for k in score.BASES)
    excluded = "、".join(d+" "+REASONS[r] for d, r in main["excluded"].items()) or "なし"
    waiting = "、".join(primary["no_selection"]) or "なし"
    tests = [k for k in PAIRS if k not in DISPLAY]
    later = []
    for h in ("1", "20"):
        group = prices["horizons"][h]["results"][scope]
        reasons = "、".join(d+" "+REASONS[r] for d, r in group["excluded"].items()) or "なし"
        later.append(f"<h3>{h}営業日目</h3>"+rate_table(group, DISPLAY, "measured")+f"<p>比較外　{reasons}</p>")
    return f"""<h3>翌朝の始値から5営業日目の終値まで</h3>
    {rate_table(main, DISPLAY, "measured")}<p>{side}</p>
    <p>初回にどちらかが全て見送った月　{waiting}<br>その他の比較外　{excluded}</p>
    <details><summary>他の比較・現金待機を加えた場合・1日と20日</summary>
    {rate_table(main, tests, "measured")}
    <h3>5営業日目、全て見送った側を0%とした場合</h3>
    {rate_table(main, PAIRS, "with_cash")}{"".join(later)}</details>"""


def judgments(prices, scope):
    change = prices["changes"][scope]["counts"]
    items = (("companies", "一緒に評価"), ("direct", "追加対話あり"), ("ratings", "評価が変わった"),
             ("rating_only", "慎重と保留の間だけ"), ("added", "追跡を追加"), ("removed", "追跡を解除"),
             ("direct_changed", "対話ありで追跡が変化"), ("unstable_tracking", "追跡の有無が揺れた"))
    same = sum(change.get(k, 0) for k in ("stable_added", "stable_removed"))
    return (table([title for _, title in items], [[change.get(k, 0) for k, _ in items]])+
            f"<p>両側の3回がそれぞれ追跡の有無で一致し、応答の追加で追跡が変わった会社は延べ{same}件です。</p>")


def totals(report):
    if not report["dates"]:
        return "<p>両方の条件を同じ期間で試算できる月がありません。</p>"
    rows, cost = [], []
    primary = report["runs"][study.PRIMARY]
    for name in ("questions", "dialogue", "single", "original", "all", "repeat", "timing",
                 "questions_again", "dialogue_again", "questions_reverse", "dialogue_reverse"):
        r = primary[name]
        label = NAMES[name]
        rows.append([label, yen(r["net"], True)+"<small>"+pct(D(r["net_pct"]))+"</small>", yen(r["end"]),
                     counts(r["monthly"]), str(r["no_selection"])+" ／ "+str(r["unused"]),
                     str(r["positions"])+"件", yen(r["totals"]["etf"], True),
                     f'{D(r["drawdown_pct"]):.2f}%'])
    for key, pairs in report["pairs"].items():
        order, bps = key.split("_")
        title = ("候補順" if order == "forward" else "候補の逆順")+f"・{int(bps)/100:.2f}%"
        cost.append([title, *[yen(pairs[k]["net"], True) for k in DISPLAY],
                     *(yen(pairs[k]["net"], True) for k in ("single", "overall"))])
    changes = report["pairs"][study.PRIMARY]["primary"]
    ranges = {k: span([D(r[k]) for r in report["leave_out"].values()], lambda x: yen(x, True))
              for k in ("rerun", "fixed")}
    note = "当初と同じ対象月。" if report["exact"] else "比較外の月を除き、元の試算と違う対象月で再計算。"
    return f"""<h3>仮の30万円で追跡先に配分した場合</h3><p>{note}
    主比較での差は <strong>{yen(changes["net"], True)}</strong>。
    追跡が変わったのは{len(changes["tracking"])}か月、配分先が変わったのは{len(changes["allocated"])}か月。
    うち{len(changes["carry"])}か月は追跡先が同じでも持ち越した残高によって配分先が変わりました。</p>
    {table(["条件", "仮の損益", "最終残高", "正・零・負の月", "全見送り・全枠外", "仮配分", "同額ETF", "最大下落"], rows)}
    <p>1か月ずつ外した初回の差　残高をやり直すと {ranges["rerun"]}。
    元の配分からその月だけを引くと {ranges["fixed"]}。</p>
    <details><summary>候補順や価格のずれを変えたときの差</summary>
    {table(["順と片道のずれ", "初回", "同じ質問で反復", "選択肢の逆順", "初回対単独", "初回対元の統括"], cost)}
    <p>左から3つの金額の列は、同じ条件同士で応答ありから質問のみを引いた額です。
    右端の2列は初回の応答ありから元の単独、元の統括をそれぞれ引いた額です。</p></details>"""

def disposition(month, code):
    if code in month["legs"]:
        return yen(month["legs"][code]["net"], True)
    if code in month["skipped"]:
        return SKIPS[month["skipped"][code]]
    return "追跡なし"


def details(source, prices, money, studies):
    links, blocks = [], []
    evidence = prices["horizons"]["5"]
    records = money["runs"][study.PRIMARY]
    for d in money["dates"]:
        a, b = [records[key]["history"][d] for key in ("questions", "dialogue")]
        delta = yen(D(b["net"])-D(a["net"]), True)
        omitted = money["leave_out"].get(d)
        rows = evidence["daily"][d]
        compare = rows["groups"]
        change = score.point(rows, "questions", "dialogue")
        difference = pct(change["difference"], "pt") if not change["cash"] else "全見送りあり"
        links.append([f'<a href="#at-{d}">{d}</a>', difference, yen(a["net"], True), yen(b["net"], True), delta,
                      yen(omitted["rerun"], True) if omitted else "—",
                      yen(omitted["fixed"], True) if omitted else "—"])
        lines = []
        for code, item in source["packets"][d]["rows"].items():
            paired = prices["changes"]["full"]["daily"][d][code]
            note = "追跡は同じ" if paired["change"] == "same" else "追跡を追加" if paired["change"] == "added" else "追跡を解除"
            if not paired["stable_tracking"]:
                note += "・反復か逆順で変動"
            values = [esc(studies[d]["turns"][arm]["rows"][code]["評価"]) for arm in ("original", "repeat", "timing")]
            flags = "追跡" if code in compare["single"]["members"] else "追跡なし"
            lines.append([company(item)+tag(note, "soft" if paired["change"] == "same" else "hold"),
                          flags, " → ".join(values), " ／ ".join(map(esc, paired["control"])),
                          " ／ ".join(map(esc, paired["debate"])), pct(rows["companies"][code]),
                          disposition(a, code), disposition(b, code)])
        blocks.append(f"""<article id="at-{d}"><div class="heading"><h3>{d}　仮の損益差 {delta}</h3>
        <a href="#months">月別に戻る</a></div>
        <p>{rows["first"]} 始値 〜 {rows["last"]} 終値　比較ETF {pct(rows["benchmark"])}<br>
        質問のみの残高　{yen(a["start"])} → {yen(a["end"])}　応答あり　{yen(b["start"])} → {yen(b["end"])}</p>
        {table(["銘柄", "単独", "当初 → 反復 → 時点を区別", "質問のみ", "応答あり", "値動き", "質問の配分", "応答の配分"], lines)}
        <small>質問のみと応答ありは初回 ／ 同文の反復 ／ 選択肢の逆順。仮配分の金額は初回に配分した分の損益です。</small>
        </article>""")
    if not links:
        return "<p>同じ月に照合できる記録がありません。</p>"
    return (table(["候補日", "等分の差", "質問のみ", "応答あり", "当月差", "除外して再計算", "当月だけ引く"], links)
            +"".join(blocks))


def render(source, money, prices, studies):
    if (money["prices"] != digest(prices) or prices["trials"] != digest(studies)
            or prices["source"] != digest(source)):
        raise ValueError("価格、統括の回答と試算が対応しません")
    days = sorted(studies)
    all_dates = money["results"]["full"]
    primary = prices["horizons"]["5"]["results"]["full"]["pairs"]["primary"]["measured"]
    net = all_dates["pairs"][study.PRIMARY]["primary"].get("net")
    values = ((str(primary["days"])+"か月", "両方で追跡あり"), (pct(primary.get("mean"), "pt"), "月平均の差"),
              (str(primary["changed"])+"か月" if primary["days"] else "比較外", "うち追跡先が変化"),
              (yen(net, True) if net is not None else "比較外", "仮の損益差・見送り含む"))
    totals_html = "".join(f"<div><b>{value}</b><span>{label}</span></div>" for value, label in values)
    scopes = []
    for scope in score.SCOPES:
        record = money["results"][scope]
        scopes.append(f'<section class="box" id="{scope}"><h2>{SCOPE[scope]}</h2>'
                      +judgments(prices, scope)+rates(prices, scope)+totals(record)+"</section>")
    overlap = "、".join(source["overlap"]) or "なし"
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜議論後の追跡と金額</title><style>{css}
    th,td,.tag{{white-space:normal}}h3{{margin:20px 0 6px}}.heading h3{{margin:0}}
    td small,.tag{{margin-top:4px}}td{{font-size:14px}}.stack td small{{grid-column:2}}
    @media(max-width:860px){{.stack td:first-child:before{{display:block;content:attr(data-label)}}}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>過去の検証　／　本人用</small></header>
    <nav><a href="#full">全期間</a><a href="#new_dates">既出日を除く</a>
    <a href="#months">月別と会社別</a><a href="#terms">読み方</a></nav>
    <section class="hero"><div class="kicker">{days[0]} 〜 {days[-1]} の月初　／　日足 {source["date"]} まで</div>
    <h1>統括が全ての応答を読むと、追跡先と結果はどう変わったか</h1>
    <p>元の統括にも主な反証と再応答を見せています。追加の論点を全て並べ、
    質問だけを見せた場合から、実際の応答も加えた場合への変化を比較しました。</p>
    <div class="scores">{totals_html}</div></section>
    <aside class="notice">過去の結果を一部確認した後の研究です。元の統括の判断や売買ルールには反映しません。
    同じ問いでも答えが揺れます。反復と逆順は同じ資料の再検査で、独立した標本には数えません。</aside>
    <section id="terms" class="box"><h2>読み方</h2>
    <p>主比較は通常順の初回。各月で追跡先に等分し、両方に追跡先がある月の平均差をポイント（pt）で表示。
    上・同・下は比較先が比較元を上回った月、同じ月、下回った月の順です。ゼロは利益がなかったという意味ではありません。</p>
    <p>評価は延べ件数。別の会社にだけ追加の対話がある場合も同じ日に一緒に比較しています。
    既出日は、別の価格検査でも扱った日です。該当日　{overlap}</p>
    <p>金額は仮の30万円。候補の記号順に最大2枠、1社100株を仮定。片道0.05%のずれを含め、
    当日終値と翌朝始値が各枠の予算に収まった場合だけ配分。5営業日目の終値で精算し、残高を繰り越します。
    全社見送りと全社が枠外の月は現金のまま。正・零・負は配分のあった月のみ数えました。</p>
    <p>同額ETFはその月に各条件が配分した額で比較ETF（1306）を持った場合の差益の合計。
    最大下落は過去の最高残高から終値換算での下落率です。決算予定、税・配当、実際の約定や損切りを反映していません。
    金額は円単位に丸めたため、表示の差し引きと合わない場合があります。</p></section>
    {"".join(scopes)}
    <section id="months" class="box"><h2>月別の差と会社の判断</h2>
    <p>候補日を選ぶと、統括の判断と配分の理由を確認できます。最後の2列はその月を外した全期間の損益差です。</p>
    {details(source, prices, all_dates, studies)}</section>
    <footer><span>実際の投資成績や発注とは別の研究</span><a href="#top">先頭へ</a></footer>
    </main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    score.filings.add_options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html":
        parser.error("新しいHTMLファイルを指定してください")
    ref, inputs = score.filing.load(args)
    page = render(inputs[0], *study.evaluate(ref, inputs))
    with args.out.open("x", encoding="utf-8") as f:
        f.write(page)
    print("応答による追跡先と仮配分の差を保存。追加の依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
