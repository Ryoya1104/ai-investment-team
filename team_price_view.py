"""研究記録の初回試行と切り離した、後日の価格比較欄。"""
from __future__ import annotations

from html import escape as esc

from swing.forward import digest
from team_elements import priority_text, table
import team_forward
import team_prices


STATES = dict(not_due="採点時刻前", awaiting_data="日足の照合待ち", measured="照合済み", partial="一部未採点")


def verify(registration, source, plan, result):
    base = registration["initial"]
    if (registration["date"] != source["date"] or base["source"] != digest(source)
            or base["plan"] != digest(plan) or base["trial"] != digest(result)):
        raise ValueError("事前登録と表示する資料・初回評価が異なります")


def change(item, *, priority=False):
    if item["status"] == "no_selection":
        return "優先なし" if priority else "対象なし"
    if item["status"] == "missing":
        return f'未採点<small>{len(item["absent"])}社の資料不足</small>'
    if item["status"] != "measured":
        raise ValueError("価格比較の状態が不明です")
    return f'{item["pct"]:+.2f}%<small>対1306　{item["difference_pp"]:+.2f}ポイント</small>'


def prices(base, timeline, rows):
    headings = ["会社・比較対象"]
    for n, stage in timeline.items():
        if "companies" in stage:
            headings.append(f"{n}営業日目")
    if len(headings) == 1:
        return "<p>まだ表示できる価格比較はありません。</p>"
    lines = []
    stages = [v for v in timeline.values() if "companies" in v]
    for label in base["rows"]:
        title = f'<a href="#{label}">{esc(rows[label]["name"])}</a>'
        lines.append([title, *[change(v["companies"][label]) for v in stages]])
    lines.append(["比較ETF　1306", *[f'{v["benchmark_pct"]:+.2f}%' for v in stages]])
    for k, title in (("all", "全社平均"), ("screen", "仮条件内の平均"), ("single", "単独の優先"), ("lead", "チームの優先")):
        chosen = k in ("single", "lead")
        lines.append([title, *[change(v["groups"][k], priority=chosen) for v in stages]])
    return table(headings, lines)


def section(registration, timeline, rows, now):
    base = registration["initial"]
    frozen = team_forward.stamp(registration["frozen_at"])
    first = registration["scheduled"][0]
    if tuple(timeline) != team_forward.HORIZONS:
        raise ValueError("登録した比較期間が不足しています")
    periods = []
    for n, stage in timeline.items():
        if stage["last"] != registration["scheduled"][n-1]:
            raise ValueError("事前に固定した比較日と異なります")
        status = STATES[stage["status"]]
        if "companies" in stage:
            if (stage["registration"] != registration["checksum"] or stage["first"] != first
                    or stage["horizon"] != n or set(stage["companies"]) != set(base["rows"])):
                raise ValueError("初回の評価・銘柄と後日の採点が一致しません")
        periods.append([f"{n}営業日目", esc(stage["last"]), status])
    return f"""<section class="box" id="prices"><h2>評価を固定した後の値動き</h2>
    <small>初回の登録　{frozen:%Y/%m/%d %H:%M}　／　価格の確認　{now:%Y/%m/%d %H:%M}（日本時間）</small>
    <p>寄り付き前の優先　単独　{priority_text(base["single"], rows)}　／　チーム　{priority_text(base["lead"], rows)}</p>
    {table(["比較期間", "終値の対象日", "取得状況"], periods)}
    <p>{esc(first)}の始値を起点に、各対象日の終値までの騰落率と、同期間の1306との差を示します。</p>
    {prices(base, timeline, rows)}
    <small>単純平均で比較し、資料が欠けた集団は平均を出しません。優先なしは未選択です。
    配当・分配金、手数料、値滑りを含まず、実現損益は計算していません。
    この欄の株価は当初の議論には渡していません。記載した確認時刻の記録です。</small></section>"""


def build(root, ledger, source, plan, result, now):
    reg, timeline = team_prices.evaluate(root, ledger, source["date"], lambda: now)
    verify(reg, source, plan, result)
    return section(reg, timeline, source["report"]["rows"], now)
