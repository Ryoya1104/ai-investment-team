"""統括の検査で追加の説明と応答による価格と仮配分の違いを表示する。"""
from __future__ import annotations

import argparse
from decimal import Decimal as D
from html import escape as esc
from pathlib import Path

from swing.forward import digest
import team_deliberation_budget as test
from team_deliberation_cash import PRIMARY
from team_deliberation_effects import REPEATS
from team_deliberation_matrix import CELLS
from team_deliberation_report import REASONS, SCOPE, counts, disposition, pct, span
from team_elements import table
from team_history_view import company
from team_inputs import private_folder
from team_monthly_cash_view import yen

MODES = dict(primary="通常順の初回", again="同文を反復", reverse="選択肢の逆順")
LABELS = dict(plain_questions="元の説明・質問", plain_dialogue="元の説明・応答",
              questions="注意あり・質問", dialogue="注意あり・応答")
STEPS = dict(plain="元の説明で応答を追加", guided="注意書き付きで応答を追加",
             interaction="後者の差から前者の差を引く", question_note="質問のみに注意書きを追加",
             reply_note="全問答に注意書きを追加")
REFERENCE = dict(original="当初の統括", repeat="当初の問いを反復", timing="注意書きだけを追加",
                 single="当初の単独", all="全候補", etf="比較ETF")


def pt(value):
    return pct(value, "pt")


def amount(value):
    return yen(value, True)


def rate_table(groups, mode, scope):
    lines = []
    for k, title in MODES.items():
        record = groups[k]["results"][scope][mode]
        if not record["months"]:
            lines.append([title, "対象なし", *(["—"]*5)])
            continue
        effects = record["effects"]
        lines.append([title, str(record["months"])+"か月", *[pt(effects[name]["mean"]) for name in STEPS]])
    return table(["検査", "対象", "元の説明での差", "注意ありでの差", "後者 − 前者", "質問で注意を追加", "応答で注意を追加"], lines)


def rates(groups, scope):
    five = groups["5"]
    primary = five["primary"]["results"][scope]
    sample = primary["measured"]
    subtitle = "<p>4条件全ての追跡先がある月はありません。</p>"
    if sample["months"]:
        means = sample["means"]
        answers = table(["統括への説明", "質問のみ", "応答あり", "応答追加の差"], [
            [title, pct(means[a]), pct(means[b]), pt(sample["effects"][key]["mean"])]
            for title, (a, b), key in [("元の説明", CELLS[:2], "plain"), ("注意あり", CELLS[2:], "guided")]])
        anchors = "　".join(label+" "+pct(means[k]) for k, label in REFERENCE.items())
        stability = []
        for k in ("plain", "guided", "interaction"):
            row = sample["effects"][k]
            stability.append([STEPS[k], counts(row["signs"]), span(row["omit_one"], pt),
                              row.get("changed", "—")])
        subtitle = (answers+f"<p>同じ{sample['months']}か月　{anchors}</p>"+
                    table(["比較", "上・同・下の月数", "1か月ずつ除いた差", "追跡が変化した月数"], stability))
    supplemental = []
    for h in ("1", "5", "20"):
        group = groups[h]
        pending = group["primary"]["results"][scope]["excluded"]
        why = "、".join(day+" "+REASONS[reason] for day, reason in pending.items()) or "なし"
        skips = []
        for k, mode in MODES.items():
            values = group[k]["results"][scope]["waiting"]
            desc = "、".join(d+"（"+"・".join(LABELS[z] for z in keys)+"）" for d, keys in values.items())
            if desc:
                skips.append(mode+"　"+desc)
        omissions = " ／ ".join(skips) or "なし"
        supplemental.append(f"<h3>{h}営業日目</h3><p>比較外　{why}</p><p>全て見送りの条件　{omissions}</p>")
        if h != "5":
            supplemental.append(rate_table(group, "measured", scope))
        supplemental.append("<p>全て見送りを0%とした補足</p>"+rate_table(group, "with_cash", scope))
    return ("<h3>月ごとに等分した5営業日目の平均</h3>"+subtitle+
            "<h3>応答の有無と注意書きの有無、それぞれの差</h3>"+rate_table(five, "measured", scope)
            +"<details><summary>比較外・全て見送り・他の期間の差も見る</summary>"+"".join(supplemental)+"</details>")


def amounts(current, earlier):
    if not current["dates"]:
        return "<p>配分を比較できる月がありません。</p>"
    lines = []
    for label, account in ledger(current, earlier, PRIMARY).values():
        lines.append([label, amount(account["net"]), yen(account["end"]), counts(account["monthly"]),
                      account["positions"], amount(account["totals"]["etf"]), f'{D(account["drawdown_pct"]):.2f}%'])
    changes = []
    for case, part in current["effects"].items():
        order, cost = case.split("_")
        for name, effect in part.items():
            title = ("候補順" if order == "forward" else "候補の逆順")+f"・{int(cost)/100:.2f}%"
            delta = effect["pairs"]
            changes.append([title, MODES[name], amount(delta["plain"]["net"]), amount(delta["guided"]["net"]),
                            amount(effect["interaction"]), amount(delta["question_note"]["net"]),
                            amount(delta["reply_note"]["net"])])
    ranges = []
    for k in ("plain", "guided", "interaction"):
        values = [span([D(item[m][k]) for item in current["leave_out"].values()], amount) for m in ("rerun", "fixed")]
        ranges.append([STEPS[k], *values])
    return ("<h3>同じ対象月に仮の30万円から始めた場合</h3>"+
            table(["条件", "損益", "最終残高", "正・零・負の月数", "仮配分件数", "同額ETF", "最大下落"], lines)
            +"<h3>1か月を外した場合の初回の差</h3>"+table(["比較", "元手から再計算", "その月の差だけを引く"], ranges)
            +"<details><summary>候補の順・価格のずれ・反復での損益の差</summary>"+
            table(["配分順・片道のずれ", "検査", "元の説明での差", "注意ありでの差", "後者 − 前者", "質問で注意を追加",
                   "応答で注意を追加"], changes)+"</details>")


def ledger(current, earlier, case):
    accounts = dict(earlier["runs"][case], **current["runs"][case])
    return {k: (label, accounts[k]) for k, label in {**LABELS, **REFERENCE}.items() if k != "etf"}

def detail(source, current, earlier, effects, panels):
    links, weeks = [], []
    accounts = ledger(current, earlier, PRIMARY)
    for d in current["dates"]:
        record = effects["horizons"]["5"]["primary"]["daily"][d]
        day = panels["observations"][d]
        pnl = {k: accounts[k][1]["history"][d] for k in CELLS}
        equal = [pt(record["deltas"][k]) if not record["waiting"] else "全て見送りあり" for k in ("plain", "guided")]
        links.append([f'<a href="#at-{d}">{d}</a>', *equal,
                      amount(D(pnl["plain_dialogue"]["net"])-D(pnl["plain_questions"]["net"])),
                      amount(D(pnl["dialogue"]["net"])-D(pnl["questions"]["net"]))])
        moves = []
        for k in CELLS:
            month = pnl[k]
            members = day["chosen"][k]
            text = "、".join(esc(source["packets"][d]["rows"][c]["name"]) for c in members) or "全て見送り"
            moves.append([LABELS[k], text, pct(record["values"][k]) if members else "全て見送り",
                          yen(month["start"]), amount(month["net"]), yen(month["end"])])
        choices = []
        for code, item in source["packets"][d]["rows"].items():
            views = day["rows"][code]["cells"]
            choices.append([company(item), *[esc(views[k][0]["評価"])+"<small>"+disposition(pnl[k], code)+"</small>"
                                             for k in CELLS]])
        weeks.append(f"""<article id="at-{d}"><div class="heading"><h3>{d}</h3><a href="#months">月別に戻る</a></div>
        <p>比較ETF　{pct(record["values"]["etf"])}　当初の統括　{pct(record["values"]["original"])}</p>
        {table(["説明と追加資料", "追跡先", "等分", "開始時", "当月損益", "精算後残高"], moves)}
        {table(["銘柄", *LABELS.values()], choices)}
        <small>各欄の下段は仮配分した銘柄ごとの損益か、配分しなかった理由です。</small></article>""")
    if not links:
        return "<p>照合できる月がありません。</p>"
    return (table(["候補日", "元の説明・等分の差", "注意あり・等分の差", "元の説明・仮の差", "注意あり・仮の差"], links)
            +"".join(weeks))


def render(source, money, earlier, effects, panels):
    if (money["baseline"] != digest(earlier) or money["effects"] != digest(effects)
            or effects["matrix"] != digest(panels) or money["date"] != source["date"]
            or sorted(panels["observations"]) != sorted(source["packets"])):
        raise ValueError("資料・統括・価格と仮配分を照合できません")
    cash = money["results"]["full"]
    previous = earlier["results"]["full"]
    primary = effects["horizons"]["5"]["primary"]["results"]["full"]["measured"]
    nominal = cash["effects"][PRIMARY]["primary"]["pairs"]
    summary = []
    for k, label in [("plain", "元の説明"), ("guided", "注意あり")]:
        rate = pt(primary["effects"][k]["mean"]) if primary["months"] else "比較外"
        change = amount(nominal[k]["net"]) if cash["dates"] else "比較外"
        summary.append(f"<div><b>{rate}</b><span>{label}・等分の差</span></div>")
        summary.append(f"<div><b>{change}</b><span>{label}・仮の損益差</span></div>")
    content = ""
    for scope, title in SCOPE.items():
        current = money["results"][scope]
        page = rates(effects["horizons"], scope)+amounts(current, earlier["results"][scope])
        content += f'<section class="box" id="{scope}"><h2>{title}</h2>{page}</section>'
    months = detail(source, cash, previous, effects, panels)
    days = sorted(source["packets"])
    repeated = "、".join(source["overlap"]) or "なし"
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜応答を加えた差と説明</title><style>{css}
    th,td{{white-space:normal}}td{{font-size:14px}}h3{{margin:18px 0 4px}}.heading h3{{margin:0}}
    .stack td small{{grid-column:2}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>過去の照合　／　本人用</small></header>
    <nav><a href="#full">全期間</a><a href="#new_dates">既出日を除く</a><a href="#months">月と会社を確認</a>
    <a href="#how">読み方</a></nav>
    <section class="hero"><div class="kicker">{days[0]} 〜 {days[-1]} の月初　／　{source["date"]} までの日足</div>
    <h1>全論点の応答を加えた差は、統括への説明を変えても同じか</h1>
    <p>通常順初回。全ての質問に応答も加えた場合から、質問だけを追加した場合を引きました。
    等分は共通の{primary["months"]}か月、仮の損益は現金待機を含む{len(cash["dates"])}か月です。</p>
    <div class="scores">{"".join(summary)}</div></section>
    <aside class="notice">プラスの差でも損失の場合があります。実際の問答と過去のデータを使い、
    一部の結果を見てから条件を追加した事後研究です。採用や発注には使いません。</aside>
    <section id="how" class="box"><h2>読み方</h2>
    <p>最初の統括も主な反証と再応答は読んでいます。そこに全論点の質問を加え、応答の有無を比べました。
    「注意あり」は、候補日までの強さと翌朝以降の見通しを分けることなどを説明に足した条件です。</p>
    <p>主比較は翌朝始値から5営業日目終値まで。4条件全てで追跡先がある月に追跡先を等分し、月の単純平均を比較。
    ptはポイント、上・同・下は差が正・零・負の月数です。反復・選択肢の逆順は再現の検査で、標本数に加えません。
    別の検査で扱った既出日　{repeated}</p>
    <p>仮試算は元手30万円、最大2社、100株ずつ。候補順に片道0.05%のずれを加え、当日終値で予算枠に入り、
    翌朝始値でも入る場合に配分。残高を繰り越し、全て見送りと全て枠外は待機。月の勝敗は配分のあった月を使います。
    同額ETFは実際に仮配分した分を1306で比べた合計損益、最大下落は日々の終値換算。
    税・配当、損切り、実際の約定や決算予定は含みません。四捨五入により表示の差にずれが出ます。</p></section>
    {content}<section class="box" id="months"><h2>月ごとの応答を追加した差</h2>
    <p>候補日を選ぶと通常順初回の判断と配分を確認できます。</p>{months}</section>
    <footer><span>統括の検査　／　事後比較</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    test.effects.score.filings.add_options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html":
        parser.error("新しいHTMLファイルを指定してください")
    ref, inputs = test.effects.score.filing.load(args)
    page = render(inputs[0], *test.evaluate(ref, inputs))
    with args.out.open("x", encoding="utf-8") as f:
        f.write(page)
    print("4条件の価格と仮の配分を照合して保存。追加の依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
