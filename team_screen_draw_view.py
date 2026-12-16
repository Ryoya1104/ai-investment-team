"""現在の観点別の枠を使った場合の平均と、当初の抽選で生じた差を表示。"""
from __future__ import annotations

import argparse
from html import escape as esc
import math
from pathlib import Path

from team_elements import table
from team_history_view import number, points
import team_screen_draw as draw
import team_screen_history as screen
from team_screen_view import PHASES, SCOPES, SUBSETS

COLUMNS = ["全候補", "枠ありの平均", "当初の5社", "枠の差", "順の差", "合計差"]
EXCLUSIONS = dict(no_draw="5社以下", missing="初日分で価格が欠測", pending="5営業日未到来")


def line(row):
    return [number(row.get(k)) for k in ("pool", "expected", "actual")]+[
        points(row.get(k)) for k in ("allocation", "order", "difference")]


def summary(stats):
    rows = []
    for key, title in {**SCOPES, **PHASES}.items():
        info = stats[key]
        rows.append([title, info["days"], *line(info.get("means", {}))])
    return f"""<section class="box" id="effect"><h2>抽選すると平均はどれだけ変わるか</h2>
    <p>全候補は、前日に該当せず当日どちらかの観点に新たに該当した全社です。
    枠を使わず5社を一様に選ぶと、抽選の期待値は全候補の平均と同じです。</p>
    <div class="grid"><div class="pane"><b>枠の差</b><p>当初の枠を使う抽選の平均 − 全候補の平均。
    トレンドを最大3社、次に未選択の高値更新を最大2社選び、残りから5社まで補います。</p></div>
    <div class="pane"><b>順の差</b><p>当初の並び順で選んだ5社の平均 − 枠ありの抽選の平均。
    同じ並び順で二つの枠を順に埋めます。全ての順が等確率のときの平均と比べています。</p></div></div>
    {table(["範囲", "日数", *COLUMNS], rows)}
    <small>単位は騰落率が%、差がポイント。表示前に計算したため丸めで合計にずれが生じます。
    後半の5行は開始日をずらし、5営業日おきに集計したものです。1行の中での期間重複はありません。
    月初と月初以外の比較でも、観測日が重なります。</small></section>"""


def mix(stats):
    rows, scale = [], []
    for k, title in SCOPES.items():
        info = stats[k]
        if not info["days"]:
            continue
        for name in draw.TYPES:
            slots = info["slots"][name]
            rows.append([f"{title}・{SUBSETS[name]}", *[f"{slots[x]:.2f}社" for x in ("uniform", "expected", "actual")]])
        v = info["variance"]
        scale.append([title, points(info["means"]["order"]), points(info["shuffle_sd"]),
                      points(math.sqrt(v["composition"])), points(math.sqrt(v["within"]))])
    if not rows:
        return '<section class="box" id="mix"><h2>観点ごとの社数</h2><p>対象日がありません。</p></section>'
    return f"""<section class="box" id="mix"><h2>5社のうち、どちらの観点が増えるか</h2>
    <p>1日あたりの平均です。両方に当てはまる会社はどちらの枠で選ばれても「両方」に1回だけ含みます。</p>
    {table(["範囲と観点", "枠なしの平均", "枠ありの平均", "当初の5社"], rows)}
    <details><summary>並べ替えたときの平均のばらつき</summary>
    {table(["範囲", "当初の順の差", "全体の標準偏差", "構成の標準偏差", "同じ構成内の標準偏差"], scale)}
    <p>候補の価格を固定し、日ごとに独立に並べ替えたと仮定した全期間または各範囲の平均の標準偏差です。
    構成の違いと同じ構成内での会社の違いは、各列の標準偏差を二乗して足すと全体の分散になります。
    将来の株価変動や運用損益の予測には使えません。</p></details></section>"""


def by_date(data):
    rows = data["rows"]

    def show(days):
        return table(["候補日", "候補数", *COLUMNS],
                     [[esc(d), sum(v["total"] for v in rows[d]["mix"].values()), *line(rows[d])] for d in days])

    down = sorted([d for d, r in rows.items() if r["order"] < 0], key=lambda d: rows[d]["order"])[:3]
    up = sorted([d for d, r in rows.items() if r["order"] > 0], key=lambda d: -rows[d]["order"])[:3]
    sample = show(down+up) if down or up else "<p>順の差がある対象日はありません。</p>"
    reasons = [[esc(d), EXCLUSIONS[reason]] for d, reason in data["skipped"].items()]
    return f"""<section class="box" id="days"><h2>当初の順で差が大きかった日</h2>
    <p>順の差がマイナス、プラスの順にそれぞれ絶対値の大きい日を最大3日ずつ表示しています。</p>
    {sample}<details><summary>全{len(rows)}日の内訳</summary>{show(rows)}</details>
    <details><summary>比較から外れた{len(reasons)}日の理由</summary>
    {table(["候補日", "除外理由"], reasons)}</details></section>"""


def render(data):
    overall = data["summary"]["full"]
    means = overall.get("means", {})
    first = min([*data["rows"], *data["skipped"]])
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    counts = overall["excluded"]
    cards = "".join(f'<div><b>{number(means.get(k))}</b><span>{v}</span></div>' for k, v in
                    dict(pool="全候補", expected="枠ありの平均", actual="当初の5社", etf="比較ETF").items())
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜5社に絞った影響</title><style>{css}
    th,td{{white-space:normal}}.box h3{{margin-top:1em}}.pane{{background:#f3f6f5;padding:16px;border-radius:10px}}
    </style></head><body><main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>候補の抽選　／　個人用</small></header><nav><a href="#effect">枠と順の差</a>
    <a href="#mix">選ばれた観点</a><a href="#days">日別の確認</a></nav>
    <section class="hero"><div class="kicker">{esc(first)} 〜 {esc(data["date"])}　／　抽選のあった{overall["days"]}日を比較</div>
    <h1>5社に絞ると、何が変わったか</h1>
    <p>候補日翌営業日の始値から5営業日目終値までの騰落率。各日の平均を同じ重みで集計。</p>
    <div class="scores">{cards}</div></section><aside class="notice">対象の{overall["total"]}営業日から、
    5営業日未到来{counts["pending"]}日、5社以下{counts["no_draw"]}日、抽選対象に価格の欠測がある{counts["missing"]}日を除外。
    比較ETFは1306です。観測期間は重なります。費用・税・配当・実売買やAIの判断を含みません。</aside>
    {summary(data["summary"])}{mix(data["summary"])}{by_date(data)}
    <footer><span>J-Quants　候補抽出の事後検証</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    screen.add_options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    screen.private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    html = render(draw.evaluate(args))
    with args.out.open("x", encoding="utf-8") as target:
        target.write(html)
    print("抽選の確認画面を保存。モデル・データへの追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
