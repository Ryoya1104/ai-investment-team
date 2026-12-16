"""同じ月に選んだ会社の違いと、価格や仮配分の差を本人用に表示する。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

from swing.forward import digest
from team_elements import table, tag
import team_exchange as ex
from team_history_view import anchor, company, number, points, rationale
from team_inputs import private_folder
import team_monthly_attribution as attrib
from team_monthly_cash_view import EXCLUDED, NAMES, SKIPS, yen
from team_monthly_filing_trial import cases_for
from team_monthly_view import SCOPE, link

NAMES_PAIR = dict(chart_gap="日足で統括に変更", filing_gap="決算込みで統括に変更",
                  single_shift="単独に決算を追加", lead_shift="統括に決算を追加")
CHOICE = dict(added="追加", removed="除外", common="共通", neither="配分なし")
GAPS = dict(no_selection="追跡なし", missing="価格不足", no_candidates="候補なし",
            unanswered="回答不足", measured="測定済み")
PRIMARY = str(attrib.cash.HORIZON)


def opinions(packet, record, financial=False):
    if record["state"] != "complete":
        return {}
    rows = record["initial"]["rows"]
    cases = cases_for(packet) if financial else ex.public_cases(packet["rows"], include_flat=True)
    if set(cases) != set(rows):
        raise ValueError("観測した会社と判断した会社が異なります")
    prefix = "filing_" if financial else "chart_"
    return {prefix+key: {k: dict(selected=v[role]["評価"] == "追跡", text=rationale(cases[k], v[role]))
                         for k, v in rows.items()} for key, role in (("single", "単独"), ("lead", "統括"))}


def skipped(status):
    items = list(status.values()) if isinstance(status, dict) else status
    return "・".join(dict.fromkeys(GAPS[k] for k in items if k != "measured")) or "比較対象外"


def scope_table(pairs, scope):
    rows, amounts, extras = [], [], []
    for key, item in pairs.items():
        name = NAMES_PAIR[key]
        cash = item["amounts"][scope]
        if cash["days"]:
            amounts.append([name, cash["days"], cash["changed"], cash["allocated_changed"],
                            yen(cash["net"], True), yen(cash["etf"], True), yen(cash["relative"], True)])
        for h, period in item["returns"].items():
            summary = period["summary"][scope]
            excluded = summary["excluded"]
            if not summary["days"]:
                line = [name, 0, "—", "比較なし", "—", "—"]
            else:
                omit = summary["excluding_one"]
                span = "1回のみ"
                if omit:
                    low = min(omit, key=omit.get)
                    high = max(omit, key=omit.get)
                    span = (points(omit[low])+" 〜 "+points(omit[high])
                            + f"<small>除外月　{link(low)} ／ {link(high)}</small>")
                signs = f'上 {summary["positive"]}・下 {summary["negative"]}・同 {summary["zero"]}'
                by = "<br>".join(f"{CHOICE[k]}　{points(v)}" for k, v in summary["terms"].items())
                line = [name, summary["days"], f'{summary["changed"]}回<small>{signs}</small>',
                        points(summary["mean"]), by, span]
            if h == PRIMARY:
                rows.append(line)
            else:
                reason = "、".join(f"{link(d)} {skipped(v)}" for d, v in excluded.items()) or "なし"
                extras.append([name, h+"日目", *line[1:4], reason])
    price_table = table(["比較", "対象月", "追跡先変更", "平均差", "内訳", "1か月ずつ除外した平均差"], rows)
    amounts_table = (table(["比較", "対象月", "追跡先変更", "仮配分変更", "損益差", "ETF差", "差し引き"], amounts)
                     if amounts else "<p>仮の配分を計算できる月なし</p>")
    other = table(["比較", "期間", "対象月", "追跡先変更", "平均差", "到来した月の比較除外"], extras)
    return f"""<section class="box" id="{scope}"><h2>{SCOPE[scope]}　5営業日目</h2>
    <p>各月で追跡した会社に等分し、変更後から変更前を引いた差です。
    上・下・同は追跡先が変わった月に、変更後の平均が上回った・下回った・同じだった回数です。</p>
    {price_table}<h3>30万円で仮に配分した場合</h3>
    <p>配分した会社が変わった月と、費用後の損益差を示します。ETF差はそれぞれと同じ投下額の試算同士の差で、
    差し引きは損益差からETF差を引いた金額です。</p>{amounts_table}
    <details><summary>1・20営業日目の比較</summary>{other}</details></section>"""


def timeline(source, result):
    pairs = result["pairs"]
    rows = []
    for day in sorted(source["packets"]):
        row = [link(day)+("<small>既出日</small>" if day in source["overlap"] else "")]
        for item in pairs.values():
            prices = item["returns"][PRIMARY]
            amount = item["amounts"]["full"].get("daily", {}).get(day)
            if day in prices["daily"]:
                value = prices["daily"][day]
                title = points(value["gap"]) if value["changed"] else "追跡先は同じ"
            elif day in prices["not_due"]:
                title = "未到来"
            else:
                title = skipped(prices["summary"]["full"]["excluded"][day])
            below = yen(amount["net"], True) if amount else EXCLUDED[result["excluded"][day]]
            row.append(title+"<small>"+below+"</small>")
        rows.append(row)
    grid = table(["判断月", *[NAMES_PAIR[k] for k in pairs]], rows)
    not_due = []
    for n, period in pairs["chart_gap"]["returns"].items():
        not_due.extend(f"{link(d)}の{n}日目" for d in period["not_due"])
    future = "、".join(not_due) or "なし"
    return f"""<section class="box" id="months"><h2>月ごとの違い</h2>
    <p>上に5営業日目の価格の平均差、下に試算した金額の差を示します。月を選ぶと各社の判断と内訳を読めます。</p>
    {grid}<small>期間未到来　{future}</small></section>"""


def allocation(part):
    if part is None:
        return "対象外"
    notes = [f"{name}　{SKIPS[part[k]]}" for k, name in (("before_skip", "前"), ("after_skip", "後")) if part[k]]
    note = "・".join(notes)
    change = CHOICE[part["allocation"]]
    return yen(part["contribution"], True) + f"<small>{change}　{note}</small>"


def detail(day, rows, item, views, scope):
    before, after = item["groups"]
    lead = f'{NAMES[before]} → {NAMES[after]}'
    quote = item["returns"][PRIMARY]["daily"].get(day)
    money = item["amounts"][scope].get("daily", {}).get(day)
    names = [k for k in rows if any(views.get(g, {}).get(k, {}).get("selected") for g in (before, after))]
    for record, field in ((quote, "change"), (money, "choice")):
        if record is None:
            continue
        if set(record["companies"]) != set(names):
            raise ValueError("各社の判断と追跡先の対応が異なります")
        for k, v in record["companies"].items():
            first = [k] if views[before][k]["selected"] else []
            last = [k] if views[after][k]["selected"] else []
            if attrib.kind(k, first, last) != v[field]:
                raise ValueError("提案と追跡の変更内容が異なります")
    if quote is None and money is None:
        return f"<p>{lead}　比較対象外</p>"
    changes = []
    for k in names:
        price = quote["companies"][k] if quote else None
        part = money["companies"][k] if money else None
        state = price["change"] if price else part["choice"]
        inputs = [views[group][k]["text"] for group in (before, after)]
        if price:
            weights = f'{price["before"]:.1%} → {price["after"]:.1%}'
            contribution = points(price["contribution"])+"<small>"+weights+"</small>"
        else:
            contribution = "比較なし"
        changes.append([company(rows[k])+tag(CHOICE[state]), *inputs, number(price["price"]) if price else "比較なし",
                        contribution, allocation(part)])
    grid = table(["会社", NAMES[before], NAMES[after], "騰落率", "平均差への寄与", "試算差への寄与"], changes)
    if not names:
        grid = "<p>両方とも追跡先なし。両者とも現金待機。</p>"
    gap = points(quote["gap"]) if quote else "比較なし"
    amount = yen(money["net"], True) if money else "対象外"
    return f'<details><summary>{lead}　{gap} ／ {amount}</summary>{grid}</details>'


def month_card(day, rows, result, views):
    groups = result["pairs"]
    lines = "".join(detail(day, rows, item, views, "full") for item in groups.values())
    for item in groups.values():
        monthly = {s: v.get("daily", {}).get(day) for s, v in item["amounts"].items()}
        if monthly["new_dates"] and monthly["full"] != monthly["new_dates"]:
            lines += "<p>既出日を除いて残高を繰り越した場合</p>"+detail(day, rows, item, views, "new_dates")
    return f"""<article id="{anchor(day)}"><div class="heading"><h3>{esc(day)}の判断</h3>
    <a href="#months">月の一覧へ</a></div>{lines}</article>"""


def render(source, result, views):
    if (result["source"] != digest(source) or result["checksum"] != digest({k: v for k, v in result.items()
                                                                         if k != "checksum"})
            or set(views) != set(source["packets"])):
        raise ValueError("寄与の集計と判断の記録が異なります")
    key = "filing_gap" if result["with_filings"] else "chart_gap"
    pairs = result["pairs"]
    item = pairs[key]
    price = item["returns"][PRIMARY]["summary"]["full"]
    money = item["amounts"]["full"]
    condition = "決算を追加した場合" if result["with_filings"] else "日足の場合"
    overview = "価格の比較に必要な月がありません。"
    if price["days"]:
        overview = (f'{condition}、比較できた{price["days"]}か月のうち{price["changed"]}か月で追跡先が変わり、'
                    f'平均の差は{points(price["mean"])}でした。')
    if money["days"]:
        overview += (f'仮の配分先は{money["days"]}か月のうち{money["allocated_changed"]}か月で変わり、'
                     f'損益の差は{yen(money["net"], True)}でした。')
    sections = "".join(scope_table(pairs, s) for s in SCOPE)
    cards = "".join(month_card(d, source["packets"][d]["rows"], result, views[d]) for d in sorted(views))
    rule = "日足と決算追加の単独・統括の4方式" if result["with_filings"] else "日足の単独・統括の両方式"
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜追跡先の違いと結果</title><style>{css}
    th,td{{overflow-wrap:anywhere}}.box h3{{margin-top:20px}}summary{{cursor:pointer}}
    </style></head><body><main id="top"><header><div class="brand"><span class="mark"></span>AUTOVEST</div>
    <small>研究用　毎月の初営業日</small></header><nav><a href="#full">全月</a>
    <a href="#new_dates">既出日を除く</a><a href="#months">会社と判断</a></nav>
    <section class="hero"><div class="kicker">{esc(min(views)[:7])} 〜 {esc(source["date"])}　｜　5営業日目</div>
    <h1>単独と統括で、どの会社の判断が違ったか</h1><p>{overview}</p></section>
    <aside class="notice">研究用の追跡記録。利益や発注の実績ではありません。決算予定は未確認で、
    実際の売買条件や損切り、税、配当、手数料、システム費用は含めていません。</aside>
    <section class="box"><h2>数字の読み方</h2>
    <p>価格の差は{rule}がいずれも追跡先を選び、全候補と比較ETFの価格がそろった月の平均です。
    翌営業日の始値から各期間の終値までを比べました。追加・除外・共通の内訳は、
    比較ETF 1306を基準にした騰落率に追跡先の比重の差を掛けています。</p>
    <p>金額は追跡なしの月も現金待機として含みます。仮の残高を2枠に分け、候補記号順に100株ずつ、
    片道0.05%の価格ずれで試算しました。残高の繰り越しで、同じ会社を選んでも配分が変わる場合があります。
    結果は表示時に丸めています。</p></section>{sections}{timeline(source, result)}
    {cards}<footer><span>J-Quants　個人用の検証</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    attrib.options(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    folder, inputs, ref = attrib.load(args, parser)
    result = attrib.evaluate(folder, inputs, ref)
    source = inputs[0]
    old = ref.reports if ref else attrib.monthly.verified_results(folder, inputs)
    new = ref.verified() if ref else None
    views = {}
    for day, packet in source["packets"].items():
        views[day] = opinions(packet, old[day])
        if ref:
            views[day].update(opinions(ref.enriched["packets"][day], new[day], True))
    html = render(source, result, views)
    with args.out.open("x", encoding="utf-8") as out:
        out.write(html)
    print("追跡先と配分の違いを保存。追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
