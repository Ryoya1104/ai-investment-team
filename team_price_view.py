"""研究記録の初回試行と切り離した、後日の価格比較欄。"""
from __future__ import annotations

from html import escape as esc

from swing.forward import digest
from team_elements import priority_text, table
import team_exchange as ex
import team_controls_view
import team_forward
import team_hypotheses
import team_issue_path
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


def hypothesis_result(entry):
    status = entry["status"]
    if status in ("review", "recovered"):
        state = "見直し条件に該当" if status == "review" else "最終日には回復"
        return f'{state}<small>初めて該当　{esc(entry["first"])}</small>'
    return {"no_claim": "主張なし", "missing": "日足不足", "needs_filing": "開示の確認が必要",
            "maintained": "全日維持"}[status]


def hypotheses(base, rows, observations):
    headings = ["会社", "初回の見直し条件", *[f"{n}営業日目まで" for n in observations]]
    lines = []
    if not observations:
        headings.append("確認に必要な資料")
    for label, row in base["rows"].items():
        name = f'<a href="#{label}">{esc(rows[label]["name"])}</a>'
        key = row["claim"]
        condition = "強気側が留保" if key == ex.SKIP else ex.CHECKS[key]
        states = [hypothesis_result(by_label[label]) for by_label in observations.values()]
        if not states:
            states = ["対象外" if key == ex.SKIP else "決算開示" if key.startswith("F") else "日足"]
        lines.append([name, esc(condition), *states])
    return f"""<h3>強気の根拠は続いたか</h3>{table(headings, lines)}
    <small>最初の営業日から各期限まで、毎日の終値で点検します。突破した高値は当時の水準を分割等で調整。
    業績の確認は別途必要です。これは議論を見直すための条件で、売買指示ではありません。</small>"""


def section(registration, timeline, rows, now, observations=None, controls=None, issues=None, paths=None):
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
    if observations is not None and set(observations) != {n for n, t in timeline.items() if "companies" in t}:
        raise ValueError("見直し条件の点検と価格比較の期間が異なります")
    return f"""<section class="box" id="prices"><h2>評価を固定した後の値動き</h2>
    <small>初回の登録　{frozen:%Y/%m/%d %H:%M}　／　価格の確認　{now:%Y/%m/%d %H:%M}（日本時間）</small>
    <p>寄り付き前の優先　単独　{priority_text(base["single"], rows)}　／　チーム　{priority_text(base["lead"], rows)}</p>
    {table(["比較期間", "終値の対象日", "取得状況"], periods)}
    <p>{esc(first)}の始値を起点に、各対象日の終値までの騰落率と、同期間の1306との差を示します。</p>
    {prices(base, timeline, rows)}
    <small>単純平均で比較し、資料が欠けた集団は平均を出しません。優先なしは未選択です。
    配当・分配金、手数料、値滑りを含まず、実現損益は計算していません。
    この欄の株価は当初の議論には渡していません。記載した確認時刻の記録です。</small>
    {hypotheses(base, rows, observations) if observations is not None else ""}
    {team_issue_path.block(issues, rows, paths) if issues else ""}
    {team_controls_view.block(registration, controls, timeline, rows) if controls else ""}</section>"""


def report(root, ledger, source, plan, result, now, *, controls=None, issues=None):
    observations, paths = {}, {}

    def collect(reg, horizon, market):
        observations[horizon] = team_hypotheses.inspect(reg, horizon, market)
        if issues:
            paths[horizon] = team_issue_path.inspect(reg, horizon, market, issues)

    reg, timeline = team_prices.evaluate(root, ledger, source["date"], lambda: now, observe=collect)
    verify(reg, source, plan, result)
    claims = {k: row["強気"] for k, row in result["comparison"]["rows"].items()}
    if claims != {k: row["claim"] for k, row in reg["initial"]["rows"].items()}:
        raise ValueError("事前に固定した強気の主張が一致しません")
    return section(reg, timeline, source["report"]["rows"], now, observations, controls, issues, paths), timeline


def build(root, ledger, source, plan, result, now, *, controls=None, issues=None):
    return report(root, ledger, source, plan, result, now, controls=controls, issues=issues)[0]
