"""過去の研究条件・日別の担当者の見方・価格の比較を端末内で照合して表示する。"""
from __future__ import annotations

import argparse
from datetime import date, datetime
from html import escape as esc
from pathlib import Path
from statistics import fmean

from light_windows import root_dir
from swing.forward import JST
from team_elements import table, tag
import team_dialogue
import team_exchange as ex
import team_focus
import team_objections
import team_history as history
import team_history_claims
import team_history_claim_view as hypotheses
import team_history_prior
import team_history_risk
import team_risk_view
import team_prior_view
import team_history_score as scoring
from team_inputs import private_folder
from team_quality_view import brief
from team_signals import ITEMS
from team_synthesis import QUESTIONS

CAPTIONS = dict(initial="初回の比較", A="A 通常順", A_reverse="A 逆順", B="B 通常順", B_reverse="B 逆順")
NOT_MEASURED = dict(no_candidates="候補なし", no_selection="対象の選択なし", missing="日足が不足",
                    no_topics="対話の対象なし", unanswered="回答の不足")


def number(value, unit="%"):
    if value is None:
        return "未測定"
    if value == 0:
        return f"0.00{unit}"
    if abs(value) < 0.005:
        return ("プラス" if value > 0 else "マイナス") + f"0.005{unit}未満"
    return f"{value:+.2f}{unit}"


def points(value):
    return number(value, "ポイント")


def anchor(day):
    return "d" + day.replace("-", "")


def link(day):
    return f'<a href="#{anchor(day)}">{esc(day[5:])}</a>'


def average(group, key):
    mean, diff = group["means"], group["differences"]
    return (number(mean[key]) + "<small>対1306　" + points(diff[f"{key}_etf_pp"])
            + "<br>対全体　" + points(diff[f"{key}_all_pct_pp"]) + "</small>")


def horizon_row(label, item, n):
    if not item["days"]:
        return [label, f"0/{n}日", "比較なし", "比較なし", "比較なし", "対象日なし"]
    counts, means = item["totals"], item["means"]
    dates = (f'{item["days"]}/{n}日<small>構成変化 {counts["changed"]}日<br>'
             f'延べ {counts["before_count"]} → {counts["after_count"]}件、共通 {counts["common"]}件</small>')
    comparison = f'{number(means["all_pct"])}<small>1306　{number(means["etf"])}</small>'
    return [label, dates, average(item, "before"), average(item, "after"), points(means["delta"]), comparison]


def horizons(result, initial):
    data = result["horizons"]
    n = len(next(iter(data.values()))["daily"])
    lines = []
    for period, summary in data.items():
        for k, pair in summary["comparisons"].items():
            if (k == "initial") != initial:
                continue
            name = f"{period}営業日" + ("" if initial else "<br>" + CAPTIONS[k])
            lines.append(horizon_row(name, pair, n))
    titles = ["単独の追跡", "統括の追跡"] if initial else ["観測のみ", "対話を追加"]
    return table(["期間" if initial else "期間・モデル", "比較できた日", *titles, "差", "全体・1306"], lines)


def omitted(group):
    reasons = []
    for day, states in group["skipped"].items():
        parts = [label + "は" + NOT_MEASURED[s] for label, s in zip(("前の群", "後の群", "全体"), states)
                 if s != "measured"]
        reasons.append(link(day) + "　" + "、".join(parts))
    return "<br>".join(reasons)


def missing(result):
    lines = []
    for period, summary in result["horizons"].items():
        for key, group in summary["comparisons"].items():
            if group["skipped"]:
                lines.append([period + "営業日", CAPTIONS[key], omitted(group)])
    if not lines:
        return "<p>比較から除いた日はありません。</p>"
    return ('<details><summary>比較できなかった日と理由</summary><p>前の群は単独または観測のみ、'
            '後の群は統括または対話追加です。日別の候補は下に残しています。</p>'
            + table(["期間", "条件", "対象日と理由"], lines) + "</details>")


VARIANTS = dict(original="初回試験", guarded="機械保留を加えた補助試験")


def first_comparison(result):
    return result["horizons"][str(history.PRIMARY)]["comparisons"]["initial"]


def summary(result):
    pair = first_comparison(result)
    n = sum(result["states"].values())
    count = f'{pair["days"]}/{n}日'
    if not pair["days"]:
        return "比較できる日はありません。"
    means = pair["means"]
    return (f'比較できた{count}で単独の追跡群は平均 <b>{number(means["before"])}</b>、'
            f'統括の追跡群は <b>{number(means["after"])}</b> でした。'
            f'追跡群の構成が変わった日は {pair["totals"]["changed"]}日です。')


def numbers(result):
    pair = first_comparison(result)
    values = (("延べ対象", str(result["cases"]) + "件"), ("会社数", str(result["distinct"]) + "社"),
              ("比較できた日", f'{pair["days"]}/{sum(result["states"].values())}日'),
              ("統括 − 単独", points(pair["means"]["delta"]) if pair["days"] else "未測定"))
    return "".join(f'<div><b>{value}</b><span>{label}</span></div>' for label, value in values)


def breakdown(group):
    if group["status"] != "measured":
        return NOT_MEASURED[group["status"]]
    return f'{number(group["pct"])}<small>{len(group["members"])}件</small>'


def timeline(result):
    five = result["horizons"][str(history.PRIMARY)]
    pair = first_comparison(result)
    lines = []
    for day, snapshot in five["daily"].items():
        row = pair["paired"].get(day)
        delta = points(row["delta"]) if row else "比較なし"
        members = "同じ構成" if row and not row["changed"] else ""
        if row and row["changed"]:
            members = f'追加 {len(row["added"])}件・除外 {len(row["removed"])}件'
        groups = snapshot["groups"]
        lines.append([link(day), breakdown(groups["single"]), breakdown(groups["lead"]),
                      f'{delta}<small>{members}</small>', breakdown(groups["all"]), number(snapshot["benchmark_pct"])])
    return table(["対象日", "単独", "統括", "差と構成変化", "候補全体", "1306"], lines)


def opinions(reports):
    analysis = [r["test"] for r in reports.values() if r["state"] == "complete"
                and r["test"]["state"] == "complete"]
    items = [d for r in reports.values() if r["state"] == "complete"
             for d in r["dialogue"].get("differences", {}).values()]
    if not analysis:
        return "<p>対話と統括を比較できる対象はありません。</p>"
    lines = []
    for key in QUESTIONS:
        for actor, name in (("original", "A"), ("peer", "B")):
            answers = [v[key] for s in analysis for v in s["rows"][actor].values()]
            count = sum(a["stable_difference"] for a in answers)
            flip = sum(a["varied_before"] or a["varied_after"] for a in answers)
            lines.append([f"{key}　{name}", f"{len(answers)}件", f"{count}件", f"{flip}件"])
    matrix = table(["統括の観点", "比較対象", "両順で変化", "順序間で相違"], lines)
    return f"""<p>論点は計{len(items)}件。対話前に2モデルが仮説への影響で一致したのは
    {sum(x["same_effect"] for x in items)}件です。</p>{matrix}
    <small>「両順で変化」は、選択肢を逆にしても各条件内の回答が同じで、対話を加えると回答が変わった件数です。
    「順序間で相違」は観測のみか対話追加のどちらかで順序間に違いがあった件数です。生成ごとの揺れも含みます。</small>"""


def influence(result):
    pairs = first_comparison(result)["paired"]
    if len(pairs) < 2:
        return ""
    lines = []
    for day, pair in pairs.items():
        rest = [r["delta"] for d, r in pairs.items() if d != day]
        lines.append([link(day), points(pair["delta"]), points(fmean(rest))])
    return ('<details><summary>特定の1日に左右されていないか</summary>'
            '<p>結果を見てから追加した確認です。各日を1日ずつ外して残りの日の平均差を計算しました。'
            '当初の平均には比較できる全日を含めています。</p>'
            + table(["除いた日", "その日の差", "残りの日の平均差"], lines) + "</details>")


def decisions(result, reports, source):
    items = []
    totals = first_comparison(result)["paired"]
    prices = result["horizons"][str(history.PRIMARY)]["daily"]
    for day, group in totals.items():
        rows = source["packets"][day]["rows"]
        cases = ex.public_cases(rows, include_flat=True)
        for direction in ("added", "removed"):
            for k in group[direction]:
                row = reports[day]["initial"]["rows"][k]
                focus = row["弱気"][ex.FOCUS] if row["弱気"] else None
                question = ex.observation(cases[k], focus) if focus and focus != ex.SKIP else "該当なし"
                items.append([link(day), company(rows[k]), rationale(cases[k], row["単独"]), esc(question),
                              rationale(cases[k], row["統括"]), number(prices[day]["companies"][k])])
    if not items:
        return ""
    return ('<h3>単独と統括で追跡が変わった会社</h3>'
            '<small>同じ行に弱気側と統括が挙げた根拠を示します。どの発言が判断を変えたかは特定できません。</small>'
            + table(["対象日", "会社", "単独", "主な反証", "統括", "5日目"], items))


def comparison(key, result, reports, source, periods=None):
    held = result["states"].get("held", 0)
    done = result["states"].get("complete", 0)
    items = [v for r in reports.values() if r["state"] == "complete"
             for v in team_objections.extract(r["initial"], r["test"], r["dialogue"]).values()]
    return f"""<section class="box" id="{key}"><div class="heading"><h2>{VARIANTS[key]}</h2>
    {tag(f"完了 {done}日　保留 {held}日", "hold" if held else "soft")}</div>
    <h3>5営業日目の追跡群</h3><p>{summary(result)}</p>{timeline(result)}
    {decisions(result, reports, source)}{influence(result)}
    {team_focus.summary(row for r in reports.values() if r["state"] == "complete" for row in r["initial"]["rows"].values())}
    <details><summary>全期間で単独と統括を比較</summary>{horizons(result, True)}</details>
    <div class="rail"><h3>対話で統括の見方が変わったか</h3>{opinions(reports)}</div>{team_objections.findings(items)}
    <details><summary>観測のみと対話追加で「支持を維持」した群の価格比較</summary>
    <p>両モデル・通常順と逆順をすべて記載。「追跡」とは条件が異なります。
    強気の主張と論点の両方がある会社だけを検討しました。</p>{horizons(result, False)}</details>
    {missing(result)}{hypotheses.summary_box(periods, CAPTIONS) if periods else ""}</section>"""


def company(origin):
    code = origin["code"]
    ticker = code[:4] if code.endswith("0") else code
    return esc(origin["name"]) + "<small>" + esc(ticker) + "</small>"


def rationale(case, view):
    k = view["根拠"]
    detail = ex.observation(case, k) if k != ex.SKIP else "留保"
    return esc(view["評価"]) + "<small>" + esc(detail) + "</small>"


def opinions_by_name(report, rows, cases=None):
    if cases is None:
        cases = ex.public_cases(rows, include_flat=True)
    analysis = report["test"]
    first, contrasts = [], []
    for k, row in rows.items():
        item = report["initial"]["rows"][k]
        claim = item["強気"]
        focus = item["弱気"][ex.FOCUS] if item.get("弱気") else None
        answer = item["再応答"]["応答"] if item.get("再応答") else "対象外"
        issue = ex.observation(cases[k], focus) if focus and focus != ex.SKIP else "該当なし"
        hypothesis = ex.observation(cases[k], claim) if claim != ex.SKIP else ex.SKIP
        first.append([company(row), rationale(cases[k], item["単独"]), rationale(cases[k], item["統括"]),
                      esc(hypothesis), esc(issue) + "<small>再応答　" + esc(answer) + "</small>",
                      team_focus.explanation(cases[k], item)])
        if k in analysis.get("topics", {}):
            contrasts.append([company(row), *[brief(analysis["rows"], k, q, claim) for q in QUESTIONS]])
    html = table(["会社", "単独", "統括", "強気の根拠", "主な反証と再応答", "リスクの注目点"], first)
    if contrasts:
        html += table(["会社", "仮説への支持", "重視する懸念", "次の確認"], contrasts)
    return html


def exchange(report, rows):
    rounds = report["dialogue"].get("rounds")
    if not rounds or not rounds.get("own"):
        return ""
    lines = []
    for topic in report["dialogue"]["differences"]:
        k, key = topic.split("_")

        def position(role):
            view = rounds[role][topic]
            return esc(view["影響"]) + "<small>" + esc(view["関連"]) + "</small>"

        issue = esc(rows[k]["name"]) + "<small>" + esc(ITEMS[key][1]) + "</small>"
        reply = rounds["response"][topic]["応答"]
        if reply.startswith(team_dialogue.REPLY):
            cited = reply.removeprefix(team_dialogue.REPLY)
            reply = "影響は限定的。根拠は" + report["test"]["topics"][k]["根拠資料"][cited]
        lines.append([issue, position("own"), position("opponent"), position("control"),
                      esc(reply), position("after")])
    return ("<details><summary>論点ごとの対話と再検査</summary><p>Bの再検査では応答を見せずにもう一度判定。"
            "意見の一致は予測が当たったことを意味しません。</p>"
            + table(["会社と論点", "Aの見方", "Bの見方", "Bの再検査", "Aの応答", "応答後のB"], lines)
            + "</details>")


def day_trial(key, record, rows, followup="", *, title=None, cases=None):
    name = esc(title) if title else VARIANTS[key]
    if record["state"] != "complete":
        reason = "候補なし" if record["state"] == "no_candidates" else "回答に不足があり、比較を保留"
        return f'<p>{name}　{tag(reason, "hold")}</p>'
    issues = team_objections.extract(record["initial"], record["test"], record["dialogue"])
    flags = "".join(team_objections.company(group, title=rows[label]["name"] + "　議論前後の懸念と確認先")
                    for label, group in issues.items())
    auto = [esc(rows[k]["name"]) for k in record.get("automatic", [])]
    memo = "<p>逆張りを機械保留　" + "、".join(auto) + "</p>" if auto else ""
    return (f"<details><summary>{name}の見方・強気の根拠・議論の記録</summary>{memo}"
            + opinions_by_name(record, rows, cases) + exchange(record, rows) + flags + followup + "</details>")


def day_card(day, source, runs, reports, claims=None):
    rows = source["packets"][day]["rows"]
    observations = [runs["original"]["horizons"][str(n)]["daily"][day] for n in history.PERIODS]
    members = []
    for k, row in rows.items():
        positions = []
        for variant in VARIANTS:
            record = reports[variant][day]
            if record["state"] == "complete":
                item = record["initial"]["rows"][k]
                a, b = (item[role]["評価"] for role in ("単独", "統括"))
                positions.append(esc(a if a == b else f"{a} → {b}"))
            else:
                positions.append("比較なし")
        members.append([company(row), *positions, *[number(p["companies"][k]) for p in observations]])
    members.append(["比較 ETF 1306", "―", "―", *[number(p["benchmark_pct"]) for p in observations]])
    details = table(["会社・証券コード", "初回", "補助試験", *[f'{p["horizon"]}日目' for p in observations]], members)
    endpoint = " ／ ".join(esc(p["last"][5:]) for p in observations)
    sections = ""
    for k in VARIANTS:
        followup = hypotheses.per_day(claims["results"][k], day, rows) if claims else ""
        sections += day_trial(k, reports[k][day], rows, followup)
    return f"""<article id="{anchor(day)}"><div class="heading"><h3>{esc(day)}　{len(rows)}社</h3>
    <small>{esc(observations[0]["first"][5:])} 始値　→　{endpoint} の各終値</small></div>
    {details}{sections}</article>"""


def method(series, reports):
    rows, records = [], []
    for k, run in series["runs"].items():
        trials = reports[k].values()
        reuse = sum(len(t.get("reused", [])) for t in trials)
        auto = sum(len(t.get("automatic", [])) for t in trials)
        records.extend(log["started"] for t in trials for log in t["logs"])
        rows.append([VARIANTS[k], str(run["counts"]["original"]), str(run["counts"]["peer"]), str(reuse), str(auto)])
    counts = table(["試験", "Aの新規", "Bの新規", "再利用", "逆張りの機械保留"], rows)
    start = (datetime.fromisoformat(min(records)).astimezone(JST).strftime("%Y/%m/%d %H:%M")
             if records else "応答記録なし")
    return f"""<section class="box" id="method"><h2>条件と限界</h2>
    <p>各時点までの連続100営業日の日足と当時の上場一覧から、5営業日おきに候補を最大5社抽出。
    トレンド、高値突破、逆張りの観測を匿名で提示し、強気・弱気・再応答、リスク、統括を順に記録しました。
    業績・開示・決算予定を含めず、優先候補は選べません。</p>
    <p>各日の仮説の翌営業日の始値を起点に1・5・20営業日目の終値を比較。分割等を調整し、配当・分配、取引費用は除外。
    1306は同じ期間のETFの価格です。候補全体と両群に欠損がなく、双方に対象がある日だけで比較しています。
    会社は日ごとに等しく、各日も等しく重み付けしました。差は丸め前の値から計算しました。</p>
    <p>20日間の観測期間は重なります。対象には同じ会社の再登場があり、保存資料には事後訂正が含まれる可能性があります。
    後日実行した少数例です。将来の有効性や因果関係、売買損益は検証できません。</p>
    <details><summary>試行と再利用の内訳</summary>{counts}
    <p>実際の回答の記録開始　{start}（日本時間）。指定モデルは A {esc(history.MODELS[0])}、B {esc(history.MODELS[1])}。
    応答側のモデル名が返らない場合も指定名で掲載しています。</p>
    <p>補助試験は初回の結果を見てから追加。前日25日線に触れず終値が5日前以上なら逆張りを機械的に保留し、
    初回と日付・担当・設定・質問が同じ回答を再利用。異なる質問には回答の揺れが含まれます。
    2つの試験を合算していません。</p>
    <small>集計の指紋　{esc(series["checksum"][:16])}</small></details></section>"""


def render(source, series, reports, prior=None, claims=None, visibility=None):
    days = list(source["packets"])
    runs = series["runs"]
    base = runs["original"]
    if claims is not None and claims["scores"] != series["checksum"]:
        raise ValueError("元の価格の集計と見直し条件の記録が違います")
    results = "".join(comparison(k, runs[k], reports[k], source,
                                 claims["results"][k] if claims else None) for k in VARIANTS)
    cards = "".join(day_card(day, source, runs, reports, claims) for day in days)
    menu = "".join(link(d) for d in days)
    study, prior_link = "", ""
    if prior is not None:
        if set(prior) != set(days):
            raise ValueError("初回判定の再検査に不足があります")
        samples = [(d, prior[d], source["packets"][d]["rows"]) for d in days]
        study = team_prior_view.block(samples, history.MODELS[1], historical=True)
        prior_link = '<a href="#prior">前の答えの影響</a>'
    risk, risk_link = "", ""
    if visibility is not None:
        if set(visibility) != set(days):
            raise ValueError("リスクと統括の検査に不足があります")
        samples = [(d, visibility[d], source["packets"][d]["rows"]) for d in days]
        risk = team_risk_view.block(samples, *history.MODELS, historical=True)
        risk_link = '<a href="#visibility">先に意見を読んだ影響</a>'
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜過去の日足による議論の検証</title><style>{css}</style></head>
    <body><main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>AI投資チーム　／　過去の日足を使った個人用の研究記録</small></header>
    <nav><a href="#original">初回試験</a><a href="#guarded">補助試験</a>
    {prior_link}{risk_link}<a href="#daily">日別の会社と議論</a><a href="#method">条件と限界</a></nav>
    <section class="hero"><div class="kicker">{esc(days[0])} 〜 {esc(days[-1])}　｜　対象日 {len(days)}日</div>
    <h1>議論で追跡する会社は変わったか</h1>
    <p>初回試験で、翌営業日の始値から5営業日目の終値までを比べました。{summary(base)}</p>
    <div class="scores">{numbers(base)}</div></section>
    <aside class="notice"><b>これは過去の価格の比較です。</b> 追跡は観察を続ける評価です。売買の操作は不要です。
    補助試験は初回の回答で見つかった逆張りの誤りを調べるため、同じ全日程で実施しました。</aside>
    {results}{study}{risk}<section class="box" id="daily"><h2>日別の会社と議論</h2><nav>{menu}</nav>
    <p>各社の欄は単独から統括への評価の変化です。見方が同じなら1回だけ表示します。
    各日の詳細では、強気の仮説と、観測だけのときから対話を加えたときへの統括の変化も確認できます。</p></section>
    {cards}{method(series, reports)}
    <footer><span>資料　J-Quants 日足・上場銘柄一覧</span><a href="#top">先頭に戻る</a></footer>
    </main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--risk-probe", action="store_true", help="初回のリスク担当と統括の表示範囲の違いを検討")
    parser.add_argument("--claims", action="store_true", help="強気の根拠を見直す条件と株価の変化を併記")
    parser.add_argument("--prior", action="store_true", help="初回試験の弱気役で初回判定と応答の表示を対照")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    folder = private_folder(args.folder)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    root = root_dir()
    source = history.freeze(root, folder, args.as_of.isoformat())
    claims = None
    if args.claims:
        claims, series, reports = team_history_claims.evaluate(root, folder, source)
    else:
        series, reports = scoring.evaluate(root, folder, source)
    prior = team_history_prior.evaluate(folder, source)[0] if args.prior else None
    risk = team_history_risk.evaluate(folder, source)[0] if args.risk_probe else None
    html = render(source, series, reports, prior, claims, risk)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(html)
    print("初回と補助試験の比較を保存しました。追加のモデル依頼なし")


if __name__ == "__main__":
    main()
