"""月初の同じ会社を決算の有無で比較する本人用画面。"""
from __future__ import annotations

import argparse
from datetime import datetime
from html import escape as esc
from pathlib import Path

from swing.forward import digest
from team_elements import table, tag
import team_exchange as ex
from team_history import MODELS
import team_history_view as base
from team_history_view import number, points
from team_inputs import private_folder
import team_monthly_comparison as compare
import team_monthly_filing_trial as trials
import team_monthly_filings as filings
import team_monthly_view as monthly

GROUPS = dict(chart_single="日足の単独", chart_lead="日足の統括", filing_single="決算追加の単独",
              filing_lead="決算追加の統括", all="全候補")


def headline(data):
    stats = data["summary"]["full"]
    lead = stats["changes"]["統括"]
    cards = "".join(f'<div><span>{key}</span><b>{v}件</b></div>' for key, v in (
        ("追跡に変更", lead["added"]), ("追跡から外れた", lead["removed"]),
        ("評価が変化", lead["changed"]), ("根拠の項目が変化", lead["reason_changed"])))
    return f"""<section class="hero"><div class="kicker">全{stats["days"]}か月　延べ{stats["cases"]}件
    （{stats["companies"]}社）　｜　当日15時30分までの公表</div>
    <h1>決算を読むと、統括の見方はどう変わったか</h1>
    <p>両方の試験を完了した{stats["complete"]}日、延べ{stats["matched"]}件が対象です。
    日足に業績と決算関連の開示を加えた後の変化を示します。各項目には重なりがあります。</p>
    <div class="scores">{cards}</div></section>
    <aside class="notice">後日取得した資料を使った研究です。決算の訂正、質問文や回答の揺れも影響します。
    追跡は観察を続ける評価です。決算発表の予定は未確認で、売買や利益の判定は行いません。</aside>"""


def compare_groups(data):
    first = data["horizons"]["5"]["comparisons"]["full"]
    primary = "4群を比較できる日はありません。"
    if first["days"]:
        m = first["means"]
        primary = (f'5営業日目の比較は{first["days"]}日。決算を足す前後の平均値の差は、'
                   f'単独で{points(m["single_shift"])}、統括で{points(m["lead_shift"])}です。')
    lines, gaps, missing = [], [], []
    for scope, label in monthly.SCOPE.items():
        stats = data["summary"][scope]
        for h in ("5", "1", "20"):
            r = data["horizons"][h]["comparisons"][scope]
            title = f'{label}　{h}日目<small>{r["days"]}/{stats["days"]}日</small>'
            v = r.get("means", {})
            lines.append([title, *[number(v.get(k)) for k in compare.FOUR], number(v.get("all")), number(v.get("etf"))])
            spread = r.get("excluding_one", {}).get("gap_shift")
            interval = "—" if not spread else points(spread["low"])+" 〜 "+points(spread["high"])
            gaps.append([title, *[points(v.get(k)) for k in ("chart_gap", "filing_gap", "gap_shift")], interval])
            if scope == "full":
                for d, miss in r["skipped"].items():
                    detail = "、".join(GROUPS[k]+"　"+base.NOT_MEASURED[v] for k, v in miss.items())
                    missing.append([monthly.link(d), h+"日目", detail])
                for d in r["pending"]:
                    missing.append([monthly.link(d), h+"日目", "期間未到来"])
    notes = table(["月", "期間", "比較対象外の理由"], missing) if missing else "全日を比較できました。"
    overlap = "、".join(esc(d) for d in data["overlap"]) or "なし"
    return f"""<section id="prices" class="box"><h2>同じ日の追跡先の値動き</h2>
    <p>{primary}</p><p>翌営業日始値から各終値まで。全候補と4群すべてを比べられる日だけを等しく平均。
    全社を見送った日は含めません。先の検査と重なる日　{overlap}。</p>
    {table(["対象", "日足の単独", "日足の統括", "決算追加の単独", "決算追加の統括", "全候補", "ETF"], lines)}
    <details><summary>単独に対する統括の差は広がったか</summary>
    <p>日足と決算追加のそれぞれで、統括の平均から単独の平均を引きます。
    差の変化は決算追加の差から日足の差を引いた数値です。最後の欄は各月を一つずつ外した場合の幅です。</p>
    {table(["対象", "日足の差", "決算追加の差", "差の変化", "1か月ずつ除外"], gaps)}</details>
    <details><summary>比較できなかった日</summary>{notes}</details></section>"""


def observed(case, item):
    current = item["summary"].get("current")
    at = "決算短信未確認" if not current else esc(current["DiscDate"]+" "+current["DiscTime"])
    actual = ex.observations(case, "fundamental")
    gaps = ex.pack(case)["不足"]
    if actual:
        description = "<br>".join(esc(word) for word in actual.values())
    else:
        description = esc(gaps["fundamental"])
    events = [esc(v["DiscDate"]+" "+v["DiscTime"]) for v in item["recent"]]
    notice = "<br>".join(esc(v) for v in ex.observations(case, "news").values()) or esc(gaps["news"])
    received = esc(datetime.fromisoformat(item["received"]).strftime("%Y-%m-%d %H:%M:%S"))
    return [description, at+"<small>履歴取得　"+received+"</small>", notice+"<small>"+"<br>".join(events)+"</small>"]


def day(d, data, ref, results, source):
    pkt = ref.enriched["packets"][d]
    cases = trials.cases_for(pkt)
    changes = data["checks"][d]["changes"]
    before, after = ref.reports[d], results[d]
    items, sources = [], []
    window = data["horizons"]["5"]["daily"].get(d)
    for label, row in pkt["rows"].items():
        title = base.company(row)
        val = number(window["companies"][label]) if window else "期間未到来"
        opinions = []
        for role in ("単独", "統括"):
            if not changes:
                opinions.append("比較なし")
                continue
            c = changes[label][role]
            a, b = (v["評価"] for v in (c["before"], c["after"]))
            note = "<small>根拠が変化</small>" if c["reason_changed"] else ""
            opinions.append((tag(a+" → "+b) if a != b else esc(a))+note)
        items.append([title, *opinions, val])
        sources.append([title, *observed(cases[label], pkt["evidence"][label])])
    state = " ／ ".join(name+" "+monthly.STATE[r["state"]] for name, r in (("日足", before), ("決算追加", after)))
    detail = base.day_trial("guarded", after, pkt["rows"], title="決算追加", cases=cases)
    chart = base.day_trial("guarded", before, source["packets"][d]["rows"], title="日足のみ")
    stamp = "" if not window else f'　{esc(window["first"])}始値 〜 {esc(window["last"])}終値'
    return f"""<article id="{base.anchor(d)}"><div class="heading"><h3>{esc(d)}　{len(items)}社</h3>
    <a href="#months">月の一覧へ</a></div>
    <small>{state}{stamp}</small>{table(["会社", "単独の変化", "統括の変化", "5日目"], items)}
    <details><summary>業績の比較と公表日時・履歴の取得日時</summary>
    {table(["会社", "比較と注意点", "決算の公表", "7暦日の開示"], sources)}
    <small>比較できない項目はゼロとみなしません。開示は決算関連の種類を確認しただけで、本文・理由は未確認です。</small>
    </details>{detail}{chart}</article>"""


def render(source, ref, data, results):
    if (digest(source) != ref.enriched["history"] or digest(ref.enriched) != data["source"]
            or digest(results) != data["answers"] or set(results) != set(source["packets"])):
        raise ValueError("当初の比較と資料が一致しません")
    rows = []
    for name, item in data["summary"].items():
        for role, values in item["changes"].items():
            rows.append([monthly.SCOPE[name]+"　"+role, f'{item["matched"]}件',
                         *[str(values[k])+"件" for k in ("changed", "reason_changed", "added", "removed")]])
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    css += "#prices th{white-space:normal}td .tag{white-space:normal}"
    stats = data["summary"]["full"]
    links = "".join(monthly.link(d) for d in results)
    cards = "".join(day(d, data, ref, results, source) for d in results)
    models = " ／ ".join(f'{k} {esc(model)}　追加{data["counts"][actor]}件・日足から再利用{data["reused"][actor]}件'
                        for k, model, actor in zip(("A", "B"), MODELS, ("original", "peer"), strict=True))
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜月初に決算を加えた場合</title><style>{css}</style></head><body>
    <main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>各月の最初の営業日　／　{esc(min(results)[:7])} 〜 {esc(data["date"])}　個人用</small></header>
    <nav><a href="#changes">見方の変化</a><a href="#prices">価格</a><a href="#discussion">議論</a>
    <a href="#months">会社別の根拠</a></nav>{headline(data)}
    <section id="changes" class="box"><h2>単独と統括、それぞれの評価の変化</h2>
    <p>全対象の延べ{stats["cases"]}件中、前年同期との業績の比較ができたのは{stats["financial"]}件。
    うち比較上の注記ありは{stats["notes"]}件です。7暦日の決算関連の開示を確認したのは{stats["recent"]}件です。</p>
    {table(["対象", "比較可能", "評価変更", "根拠の変更", "追跡を追加", "追跡から除外"], rows)}
    <small>対象は同じ日に同じ役が両試験で評価した会社です。評価変更には慎重と保留の間の変化も含みます。
    日足から選んだ候補は共通で、決算情報で候補自体が増えたり減ったりする効果は測れません。</small></section>
    {compare_groups(data)}{monthly.discussion(data["quality"])}
    <section class="box" id="months"><h2>各月の会社と判断根拠</h2><nav>{links}</nav>
    <p>単独と統括のどちらも、日足のみ → 決算追加の変化です。評価が変わらなかった場合は1回表示します。
    議論の詳細で使った比較文、主な反証、再応答を確認できます。</p>
    <small>指定モデル　{models}。時刻は日本時間。議論の集計は決算追加後で、価格は配当・分配・費用を除きます。</small>
    </section>{cards}<footer><span>J-Quants 日足・上場銘柄一覧・財務情報</span>
    <a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    filings.add_options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    ref, inputs = trials.load(args)
    data, result = compare.evaluate(ref, inputs)
    html = render(inputs[0], ref, data, result)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(html)
    print("月初の2試験の比較を保存しました。追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
