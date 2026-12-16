"""候補別の決算を、日次レポートの受信記録と対応付けて表示する。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from html import escape

import light_changes
import light_dates
import light_finance
import light_links
import light_news
import light_packet
from light_fins import local
from light_results import FLAGS
from swing.fundamentals import PERIOD_JA

CSS = """
.earnings article{padding:18px 0;border-top:1px solid #ccdce1;overflow-wrap:anywhere}
.earnings article,#candidates{scroll-margin-top:18px}
.earnings article:target{outline:2px solid #25756c;outline-offset:6px;border-radius:6px}
.earnings .back{font-size:14px;display:inline-block;padding:7px 0}
.earnings article:last-child{padding-bottom:0}
.earnings h3{font-size:18px;margin:0}
.earnings h3 small{font-weight:400;margin-left:.6em}
.earnings .facts{display:grid;grid-template-columns:repeat(4, minmax(0,1fr));gap:10px;margin-top:12px}
.facts div{background:#f1f6f7;padding:10px 12px;border-radius:6px;font-variant-numeric:tabular-nums}
.facts b,.facts small{display:block}.facts b{font-size:19px;color:#173748}
.earnings summary{color:#075e58;font-size:14px}
.earnings .note{font-size:14px;background:#fff6e6;padding:5px 10px;border-radius:4px}
.earnings .source{font-size:14px;color:#486174}
@media(max-width:800px){.earnings .facts{grid-template-columns:repeat(2, minmax(0,1fr))}}
@media(max-width:440px){.facts b{font-size:16px}.facts div{padding:8px}.facts small{font-size:13px}}
@media print{.earnings article{break-inside:avoid}}
"""

STATUS = {
    "pending": "この時間帯の履歴は未取得です。", "error": "履歴を取得できませんでした。",
    "empty": "銘柄別の履歴が空です。", "invalid": "履歴の形式を確認できません。",
    "conflict": "日付別と銘柄別の当日開示を照合できません。",
    "no_statement": "履歴に対象の決算短信がありません。",
    "ambiguous": "同時刻の複数の決算を区別できません。",
    "invalid_statement": "決算の期間・形式・数値を確認できません。",
    "missing_amounts": "最新決算の実績額は未確認です。",
}
REASONS = {
    "no_period": "事業年度と累計期間が一致する前年同期の開示なし",
    "restated": "遡及修正あり", "basis_changed": "連結・単体または会計基準が異なる",
    "ambiguous": "前年同期に同時刻の開示が複数", "invalid_prior": "前年の期間・数値の確認が必要",
}
LABELS = {"Sales": "売上高", "OP": "営業利益", "NP": "純利益"}


def amount(value):
    if value is None:
        return "データなし"
    if abs(value) >= 100_000_000:
        return f"{Decimal(value) / 100_000_000:,.2f}億円"
    if abs(value) >= 10_000:
        return f"{Decimal(value) / 10_000:,.2f}万円"
    return f"{value:,}円"


def movement(entry, key):
    now = entry["current"][key]
    if now is None:
        return "未収録"
    if not entry["previous"]:
        return "前年比は保留"
    delta = entry["changes"][key]
    if delta["delta"] is None:
        return "前年値なし"
    if delta["pct"] is not None:
        return f'前年同期比 {Decimal(delta["pct"]):+.2f}%'
    base = entry["previous"][key]
    if key != "Sales" and base < 0:
        if now > 0:
            return "黒字転換"
        if now < 0 and delta["delta"] != 0:
            return "赤字縮小" if delta["delta"] > 0 else "赤字拡大"
    return "前年差 " + ("+" if delta["delta"] > 0 else "") + amount(delta["delta"])


def title(doc):
    kind = doc["DocType"]
    if "FinancialStatements" in kind:
        return "決算短信"
    return {"DividendForecastRevision": "配当予想修正",
            "EarnForecastRevision": "業績予想修正"}.get(kind, "その他の開示")


def exact(row, label):
    figures = "　".join(f"{name} {row[k]:,}円" if row[k] is not None else f"{name} データなし"
                       for k, name in LABELS.items())
    return (f'<p><b>{label}　{escape(row["CurPerSt"])} 〜 {escape(row["CurPerEn"])}</b><br>'
            f'{figures}<br>公表 {escape(row["DiscDate"])} {escape(row["DiscTime"])}　'
            f'開示番号 {escape(row["DiscNo"])}</p>')


def financial_sources(info):
    roe, out = info["roe"], info["outlook"]
    rows = []
    if info["cash_flow"]["status"] == "reported":
        rows.append(f'営業キャッシュフロー {info["cash_flow"]["value"]:,}円（直近決算）')
    if roe["status"] == "reported":
        source = roe["source"]
        rows.append(f'公表ROE　{escape(source["DiscDate"])} 開示番号 {escape(source["DiscNo"])}')
    if out["status"] == "reported":
        rows.append(f'営業利益の予想対象　{out["start"]} 〜 {out["end"]}')
        for name, data in (("今回", out), ("前回", out.get("previous"))):
            if data:
                source = data["source"]
                rows.append(f'{name} {data["op"]:,}円　{escape(source["DiscDate"])} '
                            f'{title(source)}　開示番号 {escape(source["DiscNo"])}')
    return "<p>" + "<br>".join(rows) + "</p>" if rows else ""


def evidence(entry, info):
    prior = entry["previous"]
    before = exact(prior, "前年同期") if prior else ""
    delta = ""
    if prior:
        differences = "　".join(f"{name} {entry['changes'][k]['delta']:+,}円"
                               for k, name in LABELS.items() if entry["changes"][k]["delta"] is not None)
        if differences:
            delta = f"<p>前年差　{differences}</p>"
    received = local(datetime.fromisoformat(entry["received"]))
    return (f'<details><summary>金額の内訳と出典</summary><div class="source">'
            f'{exact(entry["current"], "直近")}{before}{delta}{financial_sources(info)}'
            f'銘柄別の履歴を受信 {received:%Y-%m-%d %H:%M:%S}　'
            f'記録 {escape(entry["sha256"][:12])}</div></details>')


def financials(info):
    equity, cash, roe, out = (info[k] for k in ("equity_ratio", "cash_flow", "roe", "outlook"))
    missing = {"missing": "データなし", "ambiguous": "同時刻の複数開示",
               "basis_changed": "会計基準等が相違", "unknown_year": "対象年度が不明",
               "different_year": "予想の対象年度が相違", "no_annual": "通期の記録なし"}

    def absent(item):
        return missing.get(item["status"], "要確認")

    eq = equity["value"] + "%" if equity["status"] == "reported" else absent(equity)
    cf = amount(cash["value"]) if cash["status"] == "reported" else absent(cash)
    annual = absent(roe)
    if roe["status"] == "reported":
        annual = f'{roe["pct"]}%（{roe["start"]} 〜 {roe["end"]}・{roe["days"]}日間）'
    target = f'{out["end"]}期 ' if "end" in out else ""
    forecast = absent(out)
    if out["status"] == "reported":
        forecast = f'{amount(out["op"])}（{escape(out["source"]["DiscDate"])}公表）'
        if "previous" in out:
            change = "前回と同額" if out["delta"] == 0 else (
                "前回から" + amount(abs(out["delta"])) + ("増" if out["delta"] > 0 else "減"))
            forecast += f'　{change}（前回 {escape(out["previous"]["source"]["DiscDate"])}）'
    return (f'<p class="source">自己資本比率 {eq}　｜　営業キャッシュフロー {cf}<br>'
            f'直近通期の公表ROE {annual}<br>会社予想・{target}通期営業利益 {forecast}</p>')


def dates_text(plan):
    if not plan or plan["status"] not in ("observed", "empty"):
        return '<p class="source">発表予定の取得・照合は未確認です。</p>'
    lines = []
    for row in plan.get("upcoming", []) + plan.get("undecided", []):
        name = {"1Q": "第1四半期", "2Q": "第2四半期", "3Q": "第3四半期", "FY": "通期"}[row["FQName"]]
        scheduled = row["SchDate"] or "未定"
        changed = f'　以前の予定 {row["previous"]}' if row["previous"] else ""
        lines.append(f'決算発表予定　<b>{scheduled}</b>　{name}（{row["PubDate"]}公表）{changed}')
    if not lines:
        lines.append("次回の決算発表日は取得した履歴から確認できません。")
    if plan.get("match"):
        lines.append(f'直近決算は {plan["match"]} 公表の予定日と一致')
    received = local(datetime.fromisoformat(plan["received"]))
    return '<p class="source">' + "<br>".join(lines) + f'　<small>予定を確認 {received:%m/%d %H:%M}</small></p>'


def card(candidate, entry, info, plan):
    code = escape(entry["code"])
    today = entry["disclosures"]
    day_text = "当日分は未確認" if today is None else (
        "当日の開示なし" if not today else "当日 " + "・".join(title(r) for r in today))
    heading = f'<h3>{escape(candidate["name"] or code)}<small>{code}　{day_text}</small></h3>'
    heading = f'<article id="filing-{code}" tabindex="-1">{heading}'
    end = '<a class="back" href="#candidates">候補一覧に戻る</a></article>'
    if entry["status"] != "linked":
        return f'{heading}<p class="note">{STATUS[entry["status"]]}</p>{dates_text(plan)}{end}'
    row = entry["current"]
    kind = PERIOD_JA.get(row["CurPerType"], row["CurPerType"] + "累計")
    _, scope, standard = row["DocType"].split("_")
    basis = "連結" if scope == "Consolidated" else "単体"
    label = {"JP": "日本基準", "US": "米国基準", "Foreign": "外国基準"}.get(standard, standard)
    metrics = "".join(f'<div><small>{name}</small><b>{amount(row[k])}</b>'
                      f'<small>{movement(entry, k)}</small></div>' for k, name in LABELS.items())
    margin = row["margin_pct"] + "%" if row["margin_pct"] is not None else "データなし"
    prior = entry["previous"]
    note = "営業利益 ÷ 売上高"
    if prior and prior["margin_pct"] is not None:
        note = f'前年同期 {prior["margin_pct"]}%'
    warnings = []
    if not prior:
        warnings.append("前年比は保留　" + REASONS[entry["comparison"]])
    if row["flags"]:
        warnings.append("当期の開示に記載　" + "、".join(FLAGS[k] for k in row["flags"]))
    if entry["subsequent"]:
        extra = "、".join(f'{escape(r["DiscDate"])} {title(r)}' for r in entry["subsequent"])
        warnings.append(f"直近決算と同時刻以降の別の開示　{extra}")
    notices = "".join(f'<p class="note">{msg}</p>' for msg in warnings)
    return f"""{heading}
    <small>{escape(row["CurPerEn"])}までの{escape(kind)}　{basis}・{escape(label)}　｜
    公表 {escape(row["DiscDate"])} {escape(row["DiscTime"][:5])}</small>
    <div class="facts">{metrics}<div><small>営業利益率</small><b>{margin}</b><small>{note}</small></div></div>
    {financials(info)}{dates_text(plan)}{notices}{evidence(entry, info)}{end}"""


def changes(root, data, study):
    if data["slot"] == "prices":
        return '<p class="source">夕方の開示と夜間の更新は未確認です。</p>'
    try:
        result = light_changes.comparison(root, data)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, IndexError):
        return '<p class="note">夕方と夜間の比較を保留しました。参照元を確認してください。</p>'
    if result["status"] == "waiting":
        return '<p class="source">夕方に照合した資料です。夜間の更新は未確認です。</p>'
    if result["status"] == "no_evening":
        return '<p class="note">夜間以降に照合。比較できる夕方の資料がありません。</p>'
    first = local(datetime.fromisoformat(result["evening"]))
    last = local(datetime.fromisoformat(result["overnight"]))
    day = light_changes.describe(result["daily"])
    rows = []
    for c in study["candidates"]:
        item = result["entries"][c["code"]]
        if item is not None and not any(item.values()):
            continue
        impact = ""
        if item is not None:
            impact = "。直近決算・前年比較に変更あり" if item["impact"] else "。直近決算・前年比較は同じ"
        rows.append(f'<li>{escape(c["name"] or c["code"])}　{light_changes.describe(item)}{impact}</li>')
    summary = ("<ul>" + "".join(rows) + "</ul>" if rows else
               f'<p>候補{len(study["candidates"])}社の開示履歴は、受信した2版で同じ内容でした。</p>')
    return f"""<div class="source"><b>夕方と夜間の比較</b>　{first:%m/%d %H:%M} → {last:%m/%d %H:%M}
    <br>市場全体の当日開示　{day}{summary}</div>"""


def morning(root, data, study, names):
    at = local(datetime.fromisoformat(data["inputs"]["decision_time"]))
    if at.date().isoformat() <= data["date"]:
        return ""
    try:
        delta = light_packet.material_changes(root, data)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, IndexError):
        return '<p class="note">業績資料の比較を保留しました。夕方の資料を照合できません。</p>'
    if not delta:
        return ""
    descriptions = {"held": "引き続き保留", "lost": "新たに保留", "ready": "保留を解除"}
    labels = {"annual_op_forecast_yen": "通期営業利益予想（円）", "sales_yen": "売上高（円）",
              "op_yen": "営業利益（円）", "net_profit_yen": "純利益（円）",
              "op_growth_pct": "営業利益の前年同期比（%）", "sales_growth_pct": "売上高の前年同期比（%）",
              "op_margin_pct": "営業利益率（%）", "cfo_yen": "営業キャッシュフロー（円）",
              "equity_ratio_pct": "自己資本比率（%）", "roe_pct": "ROE（%）"}
    rows = []
    for label, item in delta.items():
        code = study["labels"][label]
        status = item["status"]
        if status == "same":
            continue
        if status == "changed":
            text = "、".join(f'{escape(labels.get(key, key))} {escape(a or "項目なし")} → {escape(b or "項目なし")}'
                            for (_, key), a, b in item["fields"])
        else:
            text = descriptions[status]
        rows.append(f'<li><a href="#filing-{code}">{escape(names[code] or code)}</a>　{text}</li>')
    details = "<ul>" + "".join(rows) + "</ul>" if rows else ""
    return (f'<p><b>夕方からの業績資料の変化</b>　受信時刻を除いて一致 '
            f'{len(delta) - len(rows)} / {len(delta)}社</p>{details}')


def preparation(root, event, study):
    if "packet" not in event:
        return '<p class="source">この回の共通入力は未確認です。</p>'
    try:
        data = light_packet.read(root, study["date"], event["reviewed"],
                                 event["sha256"], event["packet"]["sha256"])
        counts = light_packet.counts(data)
        targets = data["inputs"]["candidates"]
        if counts != event["packet"]["counts"] or len(targets) != event["packet"]["targets"]:
            raise ValueError("担当の件数が異なります")
        held = []
        names = {c["code"]: c["name"] for c in study["candidates"]}
        reasons = dict(REASONS, **STATUS, day_unconfirmed="日付別の開示が未確認",
                       growth_unavailable="売上高と営業利益の両方の前年同期比を計算できない")
        for label, parts in targets.items():
            task = parts["fundamental"]
            if task["status"] == "held":
                code = study["labels"][label]
                held.append(f'<li>{escape(names[code] or code)}　{reasons[task["reason"]]}</li>')
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, IndexError):
        return '<p class="note">共通入力と参照元を照合できませんでした。比較は保留です。</p>'
    reasons_html = '<p>業績担当の保留理由</p><ul>' + "".join(held) + '</ul>' if held else ""
    return f"""{morning(root, data, study, names)}<details><summary>比較資料 {sum(counts.values())}件　業績担当の保留 {len(held)}件</summary>
    <p>資料対象 {len(targets)}社　トレンド {counts["trend"]}件、高値突破 {counts["breakout"]}件、
    業績 {counts["fundamental"]}件。この比較にニュースは含めていません。</p>
    {reasons_html}
    <p class="source">プログラム・AI単独・複数担当で、対象と数値が一致することを確認しました。
    AIの評価や運用成績の比較はまだ行っていません。入力の識別子 {data["inputs_sha256"][:12]}</p>
    </details>"""


def disclosures(root, record, event, study):
    if "disclosures_error" in event:
        return '<p class="note">決算関連の開示一覧を作成できませんでした。</p>'
    if "disclosures" not in event:
        return ""
    try:
        data = light_news.build(root, record)
        info = light_news.summary(data)
        if info != event["disclosures"]:
            raise ValueError("受信版が異なります")
        market = data["market"]
        if market is None:
            return '<p class="note">日付別の開示が未確認のため、候補の直近開示は保留です。</p>'
        counts = "、".join(f"{name} {market[k]}件" for k, name in light_news.TITLES.items() if k in market)
        items = []
        for c in study["candidates"]:
            code = c["code"]
            item = data["entries"][code]
            link = f'<a href="#filing-{code}">{escape(c["name"] or code)}</a>'
            if item["status"] == "held":
                items.append(f"<li>{link}　照合保留</li>")
            for row in item["events"]:
                at = local(datetime.fromisoformat(row["published"]))
                items.append(f'<li>{link}　{at:%m/%d %H:%M} {escape(row["headline"])}　'
                             f'{escape(row["fact"])}<br><small>{escape(row["risk"])}'
                             f'　開示番号 {escape(row["number"])}</small></li>')
        body = "<ul>" + "".join(items) + "</ul>" if items else ""
        return f"""<p><b>候補の決算関連開示　{info["hits"]}社 {info["events"]}件</b>　照合保留 {info["held"]}社
        <br><small>{data["since"]} 〜 {data["date"]} の公表分。一般ニュースと決算以外の開示は対象外です。
        <br>市場全体の対象日分　{counts}</small></p>{body}"""
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, IndexError):
        return '<p class="note">決算関連の開示一覧の照合を保留しました。</p>'


def schedules(root, data, event):
    if "dates" not in event or "dates_error" in event:
        return {}
    try:
        plans = light_dates.attach(root, data)
        if light_dates.counts(plans) != event["dates"]:
            return {}
        return plans
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, IndexError):
        return {}


def render(root, run, study, event):
    if not study["candidates"]:
        return "", {}
    header = "<h2>候補ごとの決算</h2>"
    if not event or "reviewed" not in event:
        return header + "<aside>この回の決算照合は未確認です。</aside>", {}
    try:
        reviewed = local(datetime.fromisoformat(event["reviewed"]))
        start = local(datetime.fromisoformat(run["started"]))
        finish = local(datetime.fromisoformat(run["finished"]))
        if not start <= reviewed <= finish:
            raise ValueError("今回の確認時刻が一致しません")
        data = light_links.read(root, study["date"], event["reviewed"], event["sha256"])
        entries = data["entries"]
        if [e["code"] for e in entries] != [c["code"] for c in study["candidates"]]:
            raise ValueError("候補が異なります")
        count = sum(e["status"] == "linked" for e in entries)
        matched = sum(e.get("comparison") == "matched" for e in entries)
        observed = data["daily"]["status"] == "observed"
        if observed and all(e["disclosures"] is not None for e in entries):
            hits = sum(bool(e["disclosures"]) for e in entries)
            day = f'当日開示 {data["daily"]["count"]}件のうち候補に該当するのは{hits}社です。'
        else:
            day = "当日開示は未確認です。銘柄別の履歴で確認できた範囲を表示します。"
        plans = schedules(root, data, event)
        cards = "".join(card(c, e, light_finance.details(root, data, e), plans.get(e["code"]))
                        for c, e in zip(study["candidates"], entries))
        shortcuts = {}
        for entry in entries:
            code = entry["code"]
            label = "決算は保留"
            if entry["status"] == "linked":
                label = datetime.fromisoformat(entry["current"]["DiscDate"]).strftime("%m/%d 公表")
            upcoming = plans.get(code, {}).get("upcoming", [])
            if upcoming:
                label += "　発表予定 " + upcoming[0]["SchDate"]
            elif plans.get(code, {}).get("undecided"):
                label += "　発表日未定"
            shortcuts[code] = label
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, IndexError):
        return header + "<aside>決算と参照元の一致を確認できません。決算の表示を保留しました。</aside>", {}
    return f"""{header}<section class="earnings">
    <b>直近決算 {count} / {len(entries)}社　｜　前年同期が一致 {matched}社</b>
    <p>{day}<br><small>照合 {reviewed:%Y-%m-%d %H:%M:%S}　日足での抽出後に確認した参考情報です。</small></p>
    {changes(root, data, study)}
    {disclosures(root, data, event, study)}
    {preparation(root, event, study)}
    {cards}
    <small>出典はJ-Quantsの決算サマリー。前年同期比は開示履歴から計算し、当期短信の前年値と異なる場合があります。
    前年が0以下のときは増減率を出しません。金額は表示用に丸めています。
    会社予想は実績と分けて表示します。予想の空欄から据え置き・撤回・未定は判断できません。
    決算発表予定は対象日までの公表分です。日程は変更される場合があります。</small></section>""", shortcuts
