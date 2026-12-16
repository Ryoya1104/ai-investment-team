"""AIの前に候補を絞る各段階を、同じ日の価格で比べる個人用の画面。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

from swing.forward import digest
from team_elements import table
from team_history_view import number, points
import team_screen_history as screen
import team_screen_prices as prices

STAGES = dict(continuous="100日連続で日足あり", eligible="共通条件を通過", active="観点に該当",
              new="新たに該当", shown="最大5社の抽出後")
SUBSETS = dict(trend="トレンドのみ", breakout="高値更新のみ", both="両方", ongoing="前日も該当")
SCOPES = dict(full="全期間", first="月初", other="月初以外")
PHASES = {f"phase{i}": f"{i+1}営業日目から" for i in range(prices.HORIZON)}


def checked(args):
    folder, spec, source, _ = screen.inputs(args)
    file = spec["date"]+".json"
    selected = prices.checked(folder / "screen-history" / file)
    actual = prices.checked(folder / "screen-prices" / file)
    scores = prices.checked(folder / "scores" / file)
    if (selected["source"] != digest(source) or actual["screen"] != digest(selected)
            or actual["original"] != digest(scores) or scores["source"] != digest(source)
            or selected["stage_names"] != list(STAGES) or actual["horizon"] != prices.HORIZON
            or actual["summary"] != prices.summarize(actual["rows"], actual["pending"])
            or list(selected["rows"]) != list(actual["rows"])+list(actual["pending"])):
        raise ValueError("元の資料と段階別の比較が一致しません")
    for day, item in actual["rows"].items():
        pools = prices.pools(selected["rows"][day])
        if (item["monthly"] != (day in spec["dates"]) or set(pools["new"]) != set(item["candidates"])
                or any(len(v) != item["groups"][k]["total"] for k, v in pools.items())):
            raise ValueError("元の会社数・候補日を照合できません")
        if item["monthly"]:
            company = source["packets"][day]["rows"]
            expected = scores["horizons"][str(prices.HORIZON)]["daily"][day]
            if (item["etf"] != expected["benchmark_pct"] or
                    {k: item["candidates"][v["code"]] for k, v in company.items()} != expected["companies"]):
                raise ValueError("月初の価格と照合できません")
    return actual


def chart(means):
    if not means:
        return "<p>比較に必要な日数がそろっていません。</p>"
    scale = max(0.01, *[abs(v) for v in means.values()])
    bars = []
    for key, title in dict(etf="比較ETF", **STAGES).items():
        val = means[key]
        color = "up" if val >= 0 else "down"
        size = 49*abs(val)/scale
        bars.append(f'<div class="bar"><span>{title}</span>'
                    f'<i aria-hidden="true"><b class="{color}" style="width:{size:.3f}%"></b></i>'
                    f'<strong>{number(val)}</strong></div>')
    return '<div class="chart">'+"".join(bars)+"</div>"


def common_row(title, data):
    means = data.get("means", {})
    return [title, data["days"], *[number(means.get(k)) for k in ("etf", *STAGES)], points(data.get("gap"))]


def stages(summary):
    common = summary["full"]["common"]
    step = common.get("steps", {})
    rows = []
    before = "比較ETF"
    for key, title in STAGES.items():
        s = step.get(key, {})
        rows.append([title, before, points(s.get("mean")), points(s.get("median")),
                     s.get("up", "—"), s.get("equal", "—"), s.get("down", "—")])
        before = title
    head = ["範囲", "日数", "ETF", "連続日足", "共通条件", "観点該当", "新たに該当", "最大5社", "最大5社−ETF"]
    periods = [common_row(title, summary[key]["common"]) for key, title in SCOPES.items()]
    phases = [common_row(title, summary[key]["common"]) for key, title in PHASES.items()]
    return f"""<section class="box" id="stages"><h2>どの段階で差が生じたか</h2>
    <p>同じ{common["days"]}日で比較しています。翌営業日始値から5営業日目終値までの騰落率を、
    同じ日の各社で単純平均し、各日を同じ重みで平均しました。</p>
    {chart(common.get("means"))}
    <small>棒の中心は0%。初めは100日連続で日足がある東証3市場の会社です。
    共通条件には金額・売買代金などの仮条件があります。観点はトレンドと高値更新です。
    前日にどちらにも該当しなかった会社を「新たに該当」とします。</small>
    {table(["段階", "比較先", "平均差", "差の中央値", "上回る日", "同じ日", "下回る日"], rows)}
    <p>隣り合う段階の平均との差を足すと最大5社とETFの差になります。銘柄の構成が異なり、因果関係を示すものではありません。</p>
    </section><section class="box" id="calendar"><h2>月初だけで見た場合と比べる</h2>
    {table(head, periods)}<p>各月の最初の営業日が月初です。それ以外の日の結果も同じ方法で計算しました。</p>
    <h3>開始位置をずらし、5営業日おきに比較</h3>
    {table(head, phases)}
    <small>1行の中では観測期間が重なりません。行と行の間では期間が重なるので別々の独立した検査にはなりません。</small></section>"""


def selection(summary):
    pool, draw, views = [], [], []
    for key, title in SCOPES.items():
        data = summary[key]
        for subset, first, lines in (("full_pool", "new", pool), ("drawings", "omitted", draw)):
            s = data[subset]
            m = s.get("means", {})
            gap = s.get("steps", {}).get("shown", {})
            lines.append([title, s["days"], number(m.get(first)), number(m.get("shown")), points(gap.get("mean")),
                          gap.get("up", "—"), gap.get("down", "—")])
    for key, title in SUBSETS.items():
        row = summary["full"]["groups"][key]
        s = row["study"]
        m = s.get("means", {})
        counts = row["counts"]
        views.append([title, s["days"], counts["priced"], counts["missing"],
                      number(m.get(key)), number(m.get("etf")), points(s.get("gap"))])
    return f"""<section class="box" id="selection"><h2>観点ごとに最大5社に絞った影響</h2>
    <p>日付ごとに順番を固定した抽選です。新たに該当した全社の価格がそろう日で比べます。
    株価や業績の良い順に5社を選んだ結果ではありません。</p>
    {table(["範囲", "日数", "新たに該当", "最大5社", "抽出後−前", "上回る日", "下回る日"], pool)}
    <small>抽出後−前は、最大5社の平均から新たに該当した全社の平均を引いた値です。5社以下の日を含みます。</small>
    <h3>上限を超えた日のみ</h3>
    {table(["範囲", "日数", "抽選外", "抽選内", "抽選内−外", "上回る日", "下回る日"], draw)}
    <p>両群の差には観点に割り当てた枠数の影響と、並べ替えによる偶然が含まれます。</p>
    <details><summary>どの観点に該当したか</summary>
    <p>初めの3群は新たに該当した会社です。各群に1社以上の価格がある日と同じ日のETFを比べます。
    日数が異なるため、観点同士の優劣を直接示しません。</p>
    {table(["群", "日数", "延べ観測数", "欠測", "価格平均", "同じ日のETF", "ETFとの差"], views)}</details></section>"""


def missing(report):
    summary = report["summary"]["full"]
    counts, rows = [], []
    for key, title in STAGES.items():
        c = summary["groups"][key]["counts"]
        counts.append([title, f'{c["total"]:,}', f'{c["priced"]:,}', f'{c["missing"]:,}'])
    for key, title in SCOPES.items():
        data = report["summary"][key]["complete"]
        rows.append(common_row(title, data))
    empty = [esc(day) for day, rec in report["rows"].items() if not rec["groups"]["shown"]["total"]]
    waiting = [esc(day)+f'（{info["available"]}日経過）' for day, info in report["pending"].items()]
    bounds = []
    for d, r in report["rows"].items():
        missed = r["groups"]["new"]["missing"]
        if missed:
            bounds.append([esc(d), missed, r["groups"]["shown"]["missing"]])
    details = table(["候補日", "新たに該当の欠測", "最大5社の欠測"], bounds) if bounds else "該当なし"
    return f"""<section id="missing" class="box"><h2>集計に入らなかった日と会社</h2>
    <p>価格の期間が到来　{summary["available"]}日。以下はこの期間に各段階で数えた延べ件数です。</p>
    {table(["段階", "延べ候補", "観測できた会社", "日足が足りない会社"], counts)}
    <p>抽出した会社がない日　{"、".join(empty) or "なし"}</p>
    <p>期間が未到来　{"、".join(waiting) or "なし"}</p>
    <details><summary>新たに該当した会社で欠測があった日</summary>{details}</details>
    <details><summary>最初の段階から全社の価格がある日に限ると</summary>
    <p>最初の段階の数千社のうち1社でも日足の不足があると外れます。日数が少なくなり、対象となる日も偏ります。</p>
    {table(["範囲", "日数", "ETF", "連続日足", "共通条件", "観点該当", "初日分", "最大5社", "最大5社−ETF"], rows)}
    </details></section>"""


def render(report):
    summary = report["summary"]
    common = summary["full"]["common"]
    means = common.get("means", {})
    opening = min([*report["rows"], *report["pending"]])
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    cards = "".join(f'<div><b>{number(means.get(k))}</b><span>{label}</span></div>' for k, label in
                    (("etf", "比較ETF"), ("active", "観点に該当"), ("new", "新たに該当"), ("shown", "最大5社")))
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜候補を絞る前後の5営業日</title><style>{css}
    th,td{{white-space:normal}}.chart{{margin:20px 0}}.bar{{display:grid;align-items:center;gap:1em;
    grid-template-columns:minmax(10em,25%) 1fr 6em;font-size:15px;border-bottom:1px solid var(--line)}}
    .bar i{{position:relative;height:38px}}.bar i:before{{content:"";position:absolute;
    width:1px;left:50%;height:100%;background:var(--soft)}}.bar b{{position:absolute;top:9px;height:20px}}
    .bar strong{{text-align:right}}.up{{left:50%;background:#127462;border-radius:0 4px 4px 0}}
    .down{{right:50%;background:#b4563b;border-radius:4px 0 0 4px}}.box h3{{margin-top:1.4em}}
    @media(max-width:660px){{.bar{{grid-template-columns:7em 1fr 5em;gap:5px;font-size:13px}}}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>候補抽出　／　個人用</small></header>
    <nav><a href="#stages">絞り込み</a><a href="#calendar">月初とその他</a>
    <a href="#selection">抽選</a><a href="#missing">欠測</a></nav>
    <section class="hero"><div class="kicker">{esc(opening)} 〜 {esc(report["date"])}　／　{summary["full"]["cases"]}営業日</div>
    <h1>AIが見る前に、候補はどう変わったか</h1>
    <p>各段階で比較できた{common["days"]}日の5営業日平均。比較ETFは1306です。</p>
    <div class="scores">{cards}</div></section>
    <aside class="notice">各段階で1社以上の観測がある日の比較です。日足が欠けた会社は騰落率に含めていません。
    前後の観測期間が重なります。配当・費用・税や売買の可否、AIの判断は含みません。</aside>
    {stages(summary)}{selection(summary)}{missing(report)}
    <footer><span>J-Quants　当時の上場一覧と日足の事後検査</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    screen.add_options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    screen.private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    html = render(checked(args))
    with args.out.open("x", encoding="utf-8") as target:
        target.write(html)
    print("抽出と価格の確認画面を保存。モデル・データへの追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
