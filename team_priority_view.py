"""月初の仮条件から優先に至る過程、追跡と優先の金額を分けた本人用の画面。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from decimal import Decimal as D
from html import escape as esc
import math
from pathlib import Path

from swing.forward import digest
import team_budget_review as money
from team_elements import evidence, table
import team_exchange as ex
import team_exit_review as exits
import team_independent_review as extra
import team_priority_exits as simulations
from team_history_view import anchor, company
from team_inputs import private_folder
from team_monthly_cash_view import percent, yen
import team_priority_score as score
import team_risk_notes as risks

LABEL = dict(single="単独の優先", lead="統括の優先", first_single="単独の選択肢の先頭",
             first_lead="統括の選択肢の先頭", questions="質問のみ", dialogue="応答あり",
             questions_again="質問のみ・反復", dialogue_again="応答あり・反復",
             questions_reverse="質問のみ・逆順", dialogue_reverse="応答あり・逆順",
             tracked_single="単独の追跡", tracked_lead="統括の追跡", tracked_dialogue="応答ありの追跡",
             gated_single="単独の追跡＋仮条件", gated_lead="統括の追跡＋仮条件", gated_dialogue="応答ありの追跡＋仮条件")
STATE = dict(screened="全社が仮条件外", no_options="選択肢なし", declined="選べるが留保")
REASON = dict(outside="候補日終値で枠超過", opening="翌始値で枠超過")
DATES = dict(empty="履歴は空", no_upcoming="次回予定を確認できず", undecided="日付は未定",
             period_unconfirmed="実績と予定の対応を確認できず")


def signed(value):
    return yen(value, signed=True)


def wins(group):
    return f'{group["positive"]}勝 {group["negative"]}敗' + (f' {group["zero"]}分' if group["zero"] else "")


def outcomes(accounts, keys):
    rows = []
    for key in keys:
        info = accounts[key]
        rows.append([LABEL[key], str(info["positions"]), wins(info["monthly"]), signed(info["net"]),
                     percent(info["net_pct"]), signed(info["totals"]["etf"]), percent(info["drawdown_pct"])])
    return table(["比較", "配分件数", "月ごとの勝敗", "仮の損益", "収益率", "同額のETF", "最大下落率"], rows)


def chart(batch, days):
    tracks = {}
    for arm in ("single", "lead"):
        history = batch[arm]["history"]
        if list(history) != days:
            raise ValueError("残高と月初の日付が違います")
        tracks[arm] = [score.cash.CASH]+[float(history[d]["end"]) for d in days]
    values = [v/10000 for line in tracks.values() for v in line]
    lo, hi = min(29, math.floor(min(values))), max(30, math.ceil(max(values)))
    lines = ['<svg class="balance" role="img" aria-labelledby="plot" viewBox="0 0 700 228">',
             '<title id="plot">各月の比較後の仮残高。統括が緑の実線、単独が茶の破線。下の表に各月の損益。</title>']

    def y(v):
        return 184-160*(v-lo)/(hi-lo)
    for v in sorted({lo, (lo+hi)/2, hi, 30}):
        if v not in (lo, hi, 30) and abs(v-30)/(hi-lo) < .16:
            continue
        lines.append(f'<path d="M72 {y(v)} H686" stroke="#cfddda" />'
                     f'<text x="63" y="{y(v)+5}" text-anchor="end">{v:g}万</text>')
    for arm, paint in (("lead", 'stroke="#0a695c"'), ("single", 'stroke="#9a510d" stroke-dasharray="7 5"')):
        coords = " ".join(f"{72+614*i/len(days):.1f},{y(v/10000):.1f}" for i, v in enumerate(tracks[arm]))
        lines.append(f'<polyline points="{coords}" {paint} stroke-width="3" fill="none" />')
    lines.append(f'<text x="72" y="215">開始</text><text x="686" y="215" text-anchor="end">{days[-1][:7]}</text>')
    return "".join(lines)+'</svg>'


def pick(row, arm, checks):
    state = row["states"][arm]
    if state != "selected":
        return STATE[state]
    label, = row["groups"][arm]
    return esc(checks[label]["name"])


def market_result(account):
    if account["legs"]:
        return signed(account["net"])
    if account["skipped"]:
        reason, = account["skipped"].values()
        return REASON[reason]
    return "—"


def decision_line(day, row, checks, batch):
    line = [f'<a href="#{anchor(day)}">{day}</a>', str(len(row["passed"])), str(len(row["options"]["lead"]))]
    for key in ("single", "lead"):
        month = batch[key]["history"][day]
        line.extend([pick(row, key, checks), market_result(month)])
    return line


def calendar(item):
    appointment = item["calendar"]
    upcoming = appointment["next"]
    if appointment["status"] != "known":
        if upcoming:
            raise ValueError("未確認の予定に日付が指定されています")
        value = DATES[appointment["status"]]
    elif not upcoming or upcoming["PubDate"] > appointment["as_of"]:
        raise ValueError("当時の公表日ではありません")
    else:
        value = f'{upcoming["SchDate"]}予定（{upcoming["PubDate"]}公表）'
    ignored = appointment["same_day"]
    return esc(value) + (f"。当日公表{ignored}件は除外" if ignored else "")


def opinion(case, thought):
    if not thought:
        return "—"
    return f'{esc(thought["評価"])}<small>{evidence(case, thought["根拠"])}</small>'


def review(case, prior, risk):
    key = risk["注目"]
    concern = (prior.get("弱気") or {}).get(ex.FOCUS, ex.SKIP)
    if key == "仮条件":
        text = esc(ex.SCREENS[case["gate"]])
    elif key == "資料不足":
        text = "、".join(esc(t) for t in ex.pack(case)["不足"].values())
    else:
        text = evidence(case, key)
    focus = "主な反証と同じ" if concern == key else "主な反証　"+evidence(case, concern)
    reply = (prior.get("再応答") or {}).get("応答")
    return (f'{esc(risk["確認"])}<small>{text}</small>', focus+(" ／ "+esc(reply) if reply else ""))


def card(day, row, checks, result, data, amounts, batch, independent=None, exit_block="", additions=""):
    header, notes = [], []
    reviewed = []
    if independent is not None and set(independent) != set(row["passed"]):
        raise ValueError("リスク確認の会社が異なります")
    for label, item in checks.items():
        amount = amounts[day, label]
        money.verify(amount, row["codes"][label], day, item["screen"])
        status = item["screen"]["status"]
        condition = esc(money.LABELS[amount["reason"]] if amount else ex.SCREENS[status])
        condition += "<small>"+calendar(item)+"</small>"
        single = lead = risk = debate = "—"
        if status == "passed":
            case = data["cases"][label]
            if independent is not None:
                reviewed.append(risks.display(independent[label], result["risks"][label], company=item["name"]))
            risk, debate = review(case, data["prior"][label], result["risks"][label])
            for arm in ("single", "lead"):
                thought = result["turns"].get(arm, {}).get("rows", {}).get(label)
                value = opinion(case, thought)
                if arm == "single":
                    single = value
                else:
                    lead = value
            if label in row["options"]["lead"]:
                risk += "<small>統括で選択可</small>"
            elif result["risks"][label]["確認"] == "追跡可":
                risk += "<small>主張の条件で対象外</small>"
        name = company(item)
        header.append([name, condition, single, debate, risk, lead, percent(row["changes"][item["code"]])])
        if amount:
            notes.append(f'<section class="rail"><h4>{esc(item["name"])}</h4>{money.render(amount)}</section>')
    bodies = table(["候補", "仮条件と決算日", "単独", "主な反証・応答", "リスク担当", "統括", "値動き"], header)
    focus = []
    for arm in score.PRIORITY:
        transaction = batch[arm]["history"][day]
        focus.append([LABEL[arm], pick(row, arm, checks), market_result(transaction), yen(transaction["end"])])
    days = row["sessions"]
    which = "、".join(esc(checks[key]["name"]) for key in row["options"]["lead"]) or "なし"
    return f"""<article id="{anchor(day)}"><div class="heading"><h2>{day}</h2><a href="#months">一覧へ</a></div>
    <p>統括で選べた会社　{which}。統括の優先　{pick(row, "lead", checks)}。</p>
    <small>値動きは{days[0]}の始値から{days[-1]}の終値まで。候補ごとの参考値で費用を含みません。</small>
    {bodies}
    <small>仮条件外の会社について判断欄は省略。統括を呼ぶ条件がそろわなければ統括の欄は「—」です。</small>
    <details><summary>単独・統括と、質問と応答を比較した各回の優先</summary>
    {table(["条件", "優先", "仮の損益", "仮残高"], focus)}</details>
    {('<details><summary>仮の購入金額と想定損失</summary>'+"".join(notes)+'</details>') if notes else ""}
    {exit_block}{"".join(reviewed)}{additions}</article>"""


def other_runs(report):
    records = report["results"]
    body = []
    for key, title in (("common", "単独と統括の両方に選択肢がある月"),
                       ("new_dates", "以前の研究と重なる月を除外")):
        block = records[key]
        size = len(block["dates"])
        details = outcomes(block["runs"][report["primary"]], ("single", "lead", *score.FIRST)) if size else ""
        body.append(f"<details><summary>{title}（{size}回）</summary>{details}</details>")
    rows = []
    for bps in sorted(score.cash.COSTS):
        pair = records["full"]["runs"][f'{report["plan"]["order"]}_{bps}']
        rows.append([f"片道 {bps/100:.2f}%", *[signed(pair[k]["net"]) for k in ("single", "lead", "dialogue")]])
    return "".join(body)+table(["費用の仮定", "単独の優先", "統括の優先", "応答ありの優先"], rows)


def render(report, bundle, decisions, amounts, independent=None, closing=None, replay=None):
    _, samples, _, verified, source, _ = bundle
    days = sorted(samples)
    if independent is not None and sorted(independent) != days:
        raise ValueError("リスクの比較日が違います")
    if (not days or report.get("checksum") != digest({k: v for k, v in report.items() if k != "checksum"})
            or report["schedule"] != digest(verified) or report["source"] != digest(source)
            or report["decisions"] != digest(decisions) or report["plan"] != score.PLAN
            or list(report["daily"]) != days or days != sorted(decisions)
            or any(date.fromisoformat(d).isoformat() != d for d in days) or report["primary"] != score.old_cash.PRIMARY
            or set(amounts) != {(d, lab) for d in days for lab in verified["daily"][d]}):
        raise ValueError("当初の判断と金額の照合が必要です")
    supplement, by_day = extra.sections(replay, bundle, decisions, independent)
    scenarios = exits.overview(closing, report)
    records = report["results"]["full"]
    primary = report["primary"]
    batch = records["runs"][primary]
    lead = batch["lead"]
    rows, details = [], []
    counts = Counter()
    for d in days:
        row, checks = report["daily"][d], verified["daily"][d]
        result, data = decisions[d], samples[d][1]
        if (row["codes"] != {label: r["code"] for label, r in checks.items()}
                or bool(data) != bool(row["passed"]) or data and set(result["risks"]) != set(checks)
                or data and (result["date"] != d or set(data["prior"]) != set(checks))
                or row["options"] != result.get("available", dict(single=[], lead=[]))):
            raise ValueError("月初の会社や選択肢とリスクが一致しません")
        for k in score.PRIORITY:
            state = score.trial.status(result, k)
            pick_list = [result["turns"][k]["priority"]] if state == "selected" else []
            if state != row["states"][k] or pick_list != row["groups"][k]:
                raise ValueError("選択と理由が一致しません")
        counts[row["states"]["lead"]] += 1
        counts["one"] += len(row["options"]["lead"]) == 1
        counts["open"] += bool(row["options"]["lead"])
        counts["companies"] += len(checks)
        counts["passed"] += len(row["passed"])
        counts["same"] += (bool(row["groups"]["lead"]) and row["groups"]["single"] == row["groups"]["lead"])
        counts["difference"] += row["groups"]["questions"] != row["groups"]["dialogue"]
        rows.append(decision_line(d, row, checks, batch))
        more = independent[d] if independent is not None else None
        assumptions = exits.blocks(d, row, checks, closing, bundle[-1])
        details.append(card(d, row, checks, result, data, amounts, batch, more, assumptions, by_day.get(d, "")))
    worst = min((d for d in days if lead["history"][d]["legs"]),
                key=lambda d: D(lead["history"][d]["net"]), default=None)
    loss = ""
    if worst and D(lead["history"][worst]["net"]) < 0:
        title = pick(report["daily"][worst], "lead", verified["daily"][worst])
        loss = (f'統括の最大損失は<a href="#{anchor(worst)}">{worst}　{title}</a>の'
                f'{signed(lead["history"][worst]["net"])}。')
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    style = (".balance{width:100%;display:block;max-width:840px;margin:auto;font-size:16px;fill:#415d5c}"
             ".keys{display:flex;gap:1em;flex-wrap:wrap;justify-content:center;font-weight:600;font-size:14px}"
             ".keys span:first-child{color:#0a695c}.keys span:last-child{color:#9a510d}"
             "article .stack td{font-size:14px;vertical-align:top}"
             "article .stack td small{font-size:13px;margin-top:4px}article a{font-size:14px}"
             "@media(max-width:860px){article .stack td{display:block;padding:5px 0}"
             "article .stack td:before{display:inline-block;width:7.5em}}")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>月初の優先と仮の損益</title><style>{css}{style}</style></head><body>
    <main id="top"><header><div class="brand"><span class="mark"></span>AUTOVEST</div>
    <small>事後検証　／　日本株　／　発注なし</small></header>
    <nav><a href="#balance">仮の残高</a><a href="#months">各月の候補</a>
    {'<a href="#exits">売り方の比較</a>' if scenarios else ""}
    {'<a href="#independent">独立確認で追加した点</a>' if supplement else ""}
    <a href="#comparison">追跡との違い</a><a href="#about">試算の前提</a></nav>
    <section class="hero"><div class="kicker">{days[0][:7]} 〜 {days[-1][:7]}　／　月初 {len(days)}回</div>
    <h1>統括が優先した1社に仮配分した結果</h1>
    <p>仮資金{yen(score.cash.CASH)}から、優先した会社に100株ずつ、翌始値から5営業日目の終値まで。
    候補を選ばない月や金額が枠を超える月は現金のままです。</p>
    <div class="scores"><div><span>仮の損益</span><b>{signed(lead["net"])}</b></div>
    <div><span>最終残高</span><b>{yen(lead["end"])}</b></div>
    <div><span>収益率</span><b>{percent(lead["net_pct"])}</b></div>
    <div><span>配分した{lead["active"]}回</span><b>{wins(lead["monthly"])}</b></div></div></section>
    <aside class="notice">{loss}冒頭の主比較では損切りは最初の候補検査だけで使用。保有中に損切りを実行した結果ではありません。
    決算予定を後から復元した試算で、実際の売買や当時の実測とは区別しています。</aside>
    <section class="box" id="balance"><h2>どこで候補が減ったか</h2>
    <div class="grid"><div class="pane"><h3>延べ{counts["companies"]}社のうち仮条件内は{counts["passed"]}社</h3>
    <p>全社が条件外で{counts["screened"]}回、主張とリスク確認後に選択肢がなく{counts["no_options"]}回、
    選べる会社があって留保したのは{counts["declined"]}回。</p></div>
    <div class="pane"><h3>統括で選べた{counts["open"]}回のうち{counts["one"]}回は選択肢が1社</h3>
    <p>統括が優先した{counts["selected"]}回のうち単独と同じ会社は{counts["same"]}回。
    全ての質問に応答も加え、最初の試行で優先が変わったのは{counts["difference"]}回。</p></div></div>
    <h3>各月の仮残高</h3>{chart(batch, days)}
    <div class="keys"><span>実線　統括</span><span>破線　単独</span></div>
    {outcomes(batch, ("single", "lead"))}
    <small>各月の保有期間終了時点の残高。最大下落率は仮の日次残高のピークからの最大の落ち込みです。</small>
    <details><summary>条件をそろえた月だけの比較と、費用を変えた結果</summary>
    {other_runs(report)}</details></section>
    {scenarios}{risks.overview(independent)}{supplement}
    <section class="box" id="months"><h2>月初ごとの判断</h2>
    <p>日付を選ぶと、その月の全候補の仮条件・指摘・値動きに移ります。「—」は仮の配分なし。</p>
    {table(["候補日", "通過社数", "統括の選択肢", "単独の優先", "単独の損益", "統括の優先", "統括の損益"], rows)}</section>
    <section class="box" id="comparison"><h2>追跡と優先で変わる仮配分</h2>
    <p>追跡は上昇仮説の観察対象。候補の記号順で最大2社。「＋仮条件」は元の追跡のうち決算予定や
    金額などの条件内だけです。優先は最大1社。配分額や回数の違いが損益にも影響します。</p>
    {outcomes(batch, (*score.TRACK, *score.GATED, "single", "lead"))}
    <details><summary>応答を読む前後、同文反復と逆順の試行、機械的な比較</summary>
    <p>同じリスク判定の下で質問に対する応答を加えました。逆順は評価等の選択肢の提示順です。
    先頭の比較は、選べる会社のうち記号順の最初を機械的に1社選んだものです。</p>
    {outcomes(batch, (*score.trial.ARMS, *score.FIRST))}</details></section>
    <section id="about" class="box"><h2>試算の前提</h2>
    <ul><li>候補日の前日までに公表された決算予定を後日取得。公表時刻の分からない当日分は除外し、訂正の影響は残ります。
    当初の専門5役・強気・弱気・応答を固定し、仮条件に応じて単独・リスク・統括を再検査しました。</li>
    <li>各月の仮残高の半額が1社の枠。終値と翌始値で100株と費用を確認。枠超過時の補充なし。
    主比較は保有中の損切りなし。片道0.05%を仮定し、配当、税、実際の手数料は含みません。1円単位の表示には丸めの差があります。</li>
    <li>比較用ETF（1306）は同じ期間、同じ金額と費用率での理論値。月ごとの勝敗は配分のあった月だけです。
    収益率は30万円を基準とし、年率換算していません。結果は運用条件に反映されません。</li></ul></section>
    {"".join(details)}<footer><span>本人用の研究資料　／　発注なし</span>
    <a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    score.trial.dates.filings.add_options(parser)
    parser.add_argument("--independent-dialogue", action="store_true")
    parser.add_argument("--exit-review", action="store_true")
    parser.add_argument("--risk-review", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html":
        parser.error("新規のHTMLを指定してください")
    report, bundle, decisions = score.evaluate(args)
    values = money.monthly(*bundle[3:])
    show_risk = args.risk_review or args.independent_dialogue
    independent = risks.monthly(bundle, decisions) if show_risk else None
    replay = extra.review(bundle, decisions, independent) if args.independent_dialogue else None
    closing = simulations.from_priority(report, bundle)[0] if args.exit_review else None
    page = render(report, bundle, decisions, values, independent, closing, replay)
    with args.out.open("x", encoding="utf-8") as output:
        output.write(page)
    print("月初の優先と仮の配分を保存。モデルへの新規依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
