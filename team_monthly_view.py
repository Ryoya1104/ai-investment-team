"""月初の過去検証。議論で変わった内容とその後の値動きを本人用に表示する。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

from swing.forward import digest
from team_elements import table, tag
import team_history as history
import team_history_view as old
from team_history_view import number, points
from team_inputs import private_folder
import team_monthly_quality as quality
import team_monthly_score as scores
import team_monthly_trial as trials


SCOPE = dict(full="全月", new_dates="既に調べた日を除く")
STATE = dict(no_candidates="候補なし", held="回答保留", complete="完了")


def link(day):
    return f'<a href="#{old.anchor(day)}">{esc(day[:7])}</a>'


def main_result(data):
    return data["horizons"][str(history.PRIMARY)]["comparisons"]["full"]["initial"]


def headline(source, data):
    main = main_result(data)
    n = len(source["packets"])
    days = main["days"]
    if days:
        cards = "".join(f'<div><span>{label}</span><b>{number(main["means"][k])}</b></div>'
                        for k, label in (("before", "単独の追跡"), ("after", "統括の追跡"),
                                         ("all_pct", "候補全体"), ("etf", "比較ETF 1306")))
        summary = (f'同じ条件で比べられた{days}日の平均で、統括と単独の差は'
                   f'<strong>{points(main["means"]["delta"])}</strong>でした。'
                   f'追跡した会社が変わったのは{main["totals"]["changed"]}日です。')
        body = f'<p>{summary}</p><div class="scores">{cards}</div>'
    else:
        body = '<p>5営業日目まで両方の追跡対象を比較できる月はありません。</p>'
    return f"""<section class="hero"><div class="kicker">{esc(min(source["packets"])[:7])} 〜
    {esc(source["date"])}　｜　月初 {n}日　延べ{data["cases"]}件（{data["distinct"]}社）</div>
    <h1>議論を経た後の追跡先と、5営業日間の値動き</h1>{body}</section>
    <aside class="notice">過去の日足から候補を復元した研究です。追跡は観察を続ける評価です。
    翌営業日の始値から5営業日目の終値までを比べています。売買は行っておらず、金額の損益は表していません。</aside>"""


def coverage(data, n):
    rows, controls, omitted = [], [], []
    for scope, name in SCOPE.items():
        total = n - (len(data["overlap"]) if scope == "new_dates" else 0)
        for h in (5, 1, 20):
            item = data["horizons"][str(h)]
            for kind, pair in item["comparisons"][scope].items():
                label = f"{name}　{h}日目"
                if kind == "initial":
                    rows.append(old.horizon_row(label, pair, total))
                else:
                    controls.append(old.horizon_row(label+"<small>"+old.CAPTIONS[kind]+"</small>", pair, total))
                if scope == "full":
                    for d, flags in pair["skipped"].items():
                        reasons = [old.NOT_MEASURED.get(k, "測定可") for k in flags]
                        omitted.append([link(d), f"{h}日目", old.CAPTIONS[kind], *reasons])
    due = [f'{link(d)}　{h}営業日目は未到来（{m}営業日経過）'
           for h, item in data["horizons"].items() for d, m in item["not_due"].items()]
    pending = "<br>".join(due) if due else "全期間が到来済み"
    overlap = "、".join(esc(day) for day in data["overlap"]) or "なし"
    issues = (table(["月", "期間", "対照", "前", "後", "全候補"], omitted) if omitted
              else "<p>期間到来後に除外された日はありません。</p>")
    return f"""<section class="box" id="groups"><h2>どの日を比べたか</h2>
    <p>各日で追跡した会社を同じ重みで平均し、両群と全候補を比べられる日だけを同じ重みで集計しました。
    前の試験と重なる日　{overlap}。この日を除く結果も併記しています。</p>
    {table(["範囲と期間", "比較日数", "単独", "統括", "統括の差", "全候補とETF"], rows)}
    <p>{pending}</p>
    <details><summary>別の問い　対話が加わったときに仮説への支持は変わるか</summary>
    <p>強気の主張に懸念があったケースについて、仮説を支持した会社だけを集計します。
    同じ仮説と観測を示し、対話の有無だけを変えた対照です。上の追跡先の比較とは会社も日数も異なります。</p>
    {table(["条件", "比較日数", "観測のみ", "対話あり", "対話ありの差", "全候補とETF"], controls)}</details>
    <details><summary>比較から外れた日と理由</summary>
    <p>初回の前後は単独・統括、AとBの前後は観測のみ・対話ありを表します。</p>{issues}</details></section>"""


def timeline(source, data):
    result = main_result(data)
    days = result["paired"]
    text = ""
    if days:
        signs = result["directions"]
        sense = result.get("excluding_one")
        directions = signs["delta"]
        text = (f'統括の追跡群が上回った日が{directions["positive"]}日、同じ日が{directions["zero"]}日、'
                f'下回った日が{directions["negative"]}日。価格変化がプラスだった日数は'
                f'単独{signs["before"]["positive"]}日、統括{signs["after"]["positive"]}日です。')
        if sense:
            text += (f'比較日を一つずつ外したときの平均差は、{points(sense["low"])}から'
                     f'{points(sense["high"])}まで変わります。')
    maximum = max((abs(v["delta"]) for v in days.values()), default=0)
    lines = []
    for day, packet in source["packets"].items():
        name = link(day) + (tag("再利用", "soft") if day in source["overlap"] else "")
        if day not in days:
            desc = "未到来" if day not in result["skipped"] else "比較なし"
            lines.append([name, str(len(packet["rows"])), "—", "—", desc, "—"])
            continue
        pair = days[day]
        delta = pair["delta"]
        pos = delta >= 0
        width = 50*abs(delta)/maximum if maximum else 0
        start = 50 if pos else 50-width
        style = f'left:{start:.3f}%;width:{width:.3f}%;background:{"#18786c" if pos else "#ad6030"}'
        chart = f'<div aria-hidden="true" class="scale"><i style="{style}"></i></div>'
        lines.append([name, str(len(packet["rows"])), number(pair["before"]), number(pair["after"]),
                      points(delta)+chart, number(pair["etf"])])
    return f"""<section class="box" id="timeline"><h2>5営業日目までの差</h2><p>{text}</p>
    <p>月を選ぶと、各社の見方と根拠を確認できます。棒の中央は差がゼロ、右側が統括の方が高かった月です。</p>
    {table(["月", "候補数", "単独", "統括", "統括と単独の差", "ETF"], lines)}</section>"""


def discussion(report):
    parts = []
    for scope, name in SCOPE.items():
        s = report[scope]
        if not s["issues"]:
            parts.append(f'<h3>{name}</h3><p>比較できる論点はありません。</p>')
            continue
        lines = []
        for topic, fields in s["choices"].items():
            def pair(k):
                return f'{fields[k+"_before"]} → {fields[k+"_after"]}'
            lines.append([topic, pair("order"), pair("models"), pair("unanimous"),
                          str(fields["changed"]), str(fields["unanimous_change"])])
        replies = "、".join(f"{esc(k)} {v}件" for k, v in s["categories"].items())
        parts.append(f"""<div class="rail"><h3>{name}　検討した会社 延べ{s["companies"]}件</h3>
        <p>初回を含め比較が成立した{s["completed_cases"]}件のうち、強気の主張に懸念があったのは{s["companies"]}件。
        {s["issues"]}論点中、初回は{s["initial"]}件に応答しました。個別に尋ねた後の内訳は{replies}です。</p>
        <p>弱気役の判定は、同じ質問の再試行で{s["varied"]}件、初回と相手の応答を見せた場合に{s["changed"]}件で変化。
        後者のうち、再試行では変化がなかったのは{s["changed_only_after"]}件です。</p>
        <p>対話を読む前は重視され、後にどの回答でも最優先に挙がらなかった懸念は{s["faded"]}件。
        議論に残した確認先は各月の詳細にあります。</p></div>
        {table(["統括への問い", "順序で相違", "モデルで相違", "4条件一致", "変化あり", "全て同じ変化"], lines)}""")
    return f"""<section class="box" id="discussion"><h2>反論への応答と、判定の揺れ</h2>
    <p>矢印は観測のみ → 対話ありの会社数です。2モデルで選択肢を通常順・逆順にした4条件を比較します。
    変化ありは少なくとも一つで選択が変わった数、全て同じ変化は変化の前後それぞれで4条件とも一致した数です。</p>
    {"".join(parts)}<small>全論点の応答を求める設計です。回答数だけでは質は分かりません。
    同じ資料での再回答の揺れや自分の初回回答を読んだ影響もあるため、相手の説得で変わったとは断定できません。</small></section>"""


def day_card(day, source, results, data):
    packet = source["packets"][day]
    rows, report = packet["rows"], results[day]
    periods = [data["horizons"][str(h)]["daily"].get(day) for h in history.PERIODS]

    def prices(label):
        return ["未到来" if not p else number(p["companies"][label] if label else p["benchmark_pct"])
                for p in periods]

    grid = []
    for label, row in rows.items():
        if report["state"] == "complete":
            first = report["initial"]["rows"][label]
            views = [esc(first[role]["評価"]) for role in ("単独", "統括")]
        else:
            views = ["比較なし"]*2
        grid.append([old.company(row), *views, *prices(label)])
    grid.append(["比較ETF 1306", "—", "—", *prices(None)])
    ends = [esc(p["last"]) if p else "期間不足" for p in periods]
    start = esc(periods[0]["first"])+" 始値" if periods[0] else "始値は未到来"
    marker = tag("前の試験を再利用", "soft") if day in source["overlap"] else tag(STATE[report["state"]])
    extra = ""
    if report["state"] == "held":
        extra = '<p>試行が止まった段階　' + esc(report.get("stopped_at", "不明")) + '</p>'
    return f"""<article id="{old.anchor(day)}"><div class="heading"><h3>{esc(day)}　{len(rows)}社 {marker}</h3>
    <a href="#timeline">月の一覧へ</a></div>
    <small>100営業日の起点　{esc(packet["start"])}　連続日足 {packet["continuous"]:,}社　一次候補 {packet["candidates"]}社</small>
    <small>価格の比較　{start} → {" ／ ".join(ends)} の各終値</small>
    {table(["会社", "単独", "統括", "1日目", "5日目", "20日目"], grid)}
    {extra}{old.day_trial("guarded", report, rows, title="この日")}</article>"""


def render(source, results, data, audit):
    if (any(p["source"] != digest(source) or p["trials"] != digest(results) for p in (data, audit))
            or list(source["packets"]) != sorted(results)):
        raise ValueError("会社・日付または集計対象が一致しません")
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    css += (".scale{grid-column:2;width:100%;max-width:200px;height:10px;position:relative;margin:4px 0;"
            "background:linear-gradient(90deg,#e8efec 49.6%,#738989 49.6% 50.4%,#e8efec 50.4%)}"
            ".scale i{display:block;height:100%;position:absolute}#timeline td .tag{margin-left:6px}")
    days = list(source["packets"])
    cards = "".join(day_card(day, source, results, data) for day in days)
    calls, reused = data["counts"], data["reused"]
    models = " ／ ".join(f'{key} {esc(m)}　新規{calls[a]}件・再利用{reused[a]}件'
                        for key, a, m in zip(("A", "B"), ("original", "peer"), history.MODELS, strict=True))
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜各月の議論と価格の検証</title><style>{css}</style></head><body>
    <main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>AI投資チーム　／　月初の比較　個人用</small></header>
    <nav><a href="#discussion">議論の質</a><a href="#groups">比較条件</a>
    <a href="#timeline">月ごとの結果</a><a href="#method">条件と限界</a></nav>
    {headline(source, data)}{discussion(audit)}{coverage(data, len(days))}{timeline(source, data)}
    <section id="method" class="box"><h2>条件と限界</h2>
    <p>各月の最初の営業日に上場していた会社のうち、当日まで100営業日続けて日足がある会社から最大5社を抽出。
    日足の3担当が検討し、平均線に接触せずマイナスの観測もない逆張りは機械的に保留しています。
    全社で決算予定が未確認のため、優先先は選びません。</p>
    <p>当時の記録として入手できなかった訂正が反映されている可能性があります。業績・開示・一般ニュース、配当、
    分配金、売買単位、約定、費用、資金管理は含みません。期間・銘柄には重なりがあります。</p>
    <p>指定したモデル　{models}。同一日の同一役の回答を再利用した件数を分けています。モデル名は依頼時の指定です。</p>
    </section>{cards}<footer><span>J-Quants 日足と上場銘柄一覧</span><a href="#top">先頭へ</a></footer>
    </main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trials.add_options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    folder = private_folder(args.folder)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    inputs = trials.load(folder, args.from_month, args.as_of, args.prior)
    audit = quality.evaluate(folder, inputs)
    data, results = scores.evaluate(folder, inputs)
    html = render(inputs[0], results, data, audit)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(html)
    print("月初の検証を個人用に保存。モデルの追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
