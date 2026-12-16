"""直近の実行状況と比較研究の資料をローカルHTMLに出す。通信は行わない。"""
from __future__ import annotations

import os
import uuid
from datetime import datetime
from html import escape

import light_archive
import light_fins
import light_health
import light_earnings_view
import light_study
from light_roster import read_snapshot
from light_windows import root_dir

CSS = """body{background:#eef3f5;color:#162d3e;font:16px/1.7 'Yu Gothic UI',Meiryo,sans-serif;margin:0}
main{max-width:1040px;margin:auto;padding:28px 5%}
header{display:flex;gap:16px;align-items:center;justify-content:space-between;border-bottom:2px solid #245265;padding-bottom:14px}
header strong{letter-spacing:.14em}small,dt,footer{color:#486174;font-size:14px}
h1{font-size:clamp(24px,4vw,34px);margin:26px 0 8px}h2{font-size:21px;margin:26px 0 10px}
p{margin:8px 0}section{padding:18px 22px;background:white;border:1px solid #d8e3e6;border-radius:12px}
dl{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:18px 0}
dl div{background:#173748;color:white;padding:16px 19px;border-radius:10px}
dt{color:#bddee4}dd{font-size:26px;margin:4px 0;font-weight:600;font-variant-numeric:tabular-nums}
aside{border-left:4px solid #ce8d36;padding:10px 16px;background:#fff6e6;margin:12px 0}
table{border-collapse:collapse;width:100%;font-size:15px;text-align:right;font-variant-numeric:tabular-nums}
td,th{padding:11px 8px;white-space:nowrap;border-bottom:1px solid #e1e8eb}
th{color:#4b6475;font-size:13px;font-weight:600}td:first-child,th:first-child{text-align:left}
td b{color:#075e58}td small{display:block}.scroll{overflow-x:auto}footer{margin:24px 0}
summary{cursor:pointer;font-weight:600}details{padding:8px 0}
a{color:#075e58;text-underline-offset:3px;font-weight:600}
@media(max-width:700px){dl{grid-template-columns:repeat(2,1fr)}section{padding:12px}main{padding:18px 4%}header{flex-wrap:wrap;gap:4px}dl div{padding:12px}dd{font-size:23px}}
@media print{body{background:white}dl div,dt{background:white;color:#173748}.scroll{overflow:visible}table{font-size:11px}th,td{padding:6px 3px}}"""


def history(root):
    starts = sorted((root / "runs").glob("*/start/*.json"), reverse=True)
    latest = None
    dates = {}
    for start in starts:
        path = start.parent.parent / start.name
        if not path.exists():
            if start == starts[0]:
                raise ValueError("未完了の起動があります")
            continue
        run, _ = read_snapshot(path, path.stem)
        if latest is None:
            latest = run
        for e in run.get("events", []):
            if e["kind"] != "prices":
                continue
            day = e["date"]
            row = dates.setdefault(day, {"day": day, "state": e["status"], "when": "未確認"})
            if e["status"] == "received" or e.get("first_collection"):
                row["when"] = "後日回収" if e["later_day"] else "当日取得"
            elif row["when"] == "未確認" and e["status"] in ("history_shortfall", "saved"):
                row["when"] = "取得時刻不明"
        if len(dates) >= 20 and path.stem < sorted(dates)[-20]:
            break
    return latest, [dates[d] for d in sorted(dates, reverse=True)[:20]]


def table(headers, rows):
    head = "".join(f"<th>{escape(t)}</th>" for t in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def candidate_table(study, shortcuts=None):
    fields = {(t["code"], t["ai"]): {m["field"]: m["value"] for m in t["materials"]}
              for t in study["tasks"]}
    rows = []
    for item in study["candidates"]:
        code = item["code"]
        trend = fields.get((code, "trend"), {})
        breakout = fields.get((code, "breakout"), {})
        reason = "・".join({"trend": "トレンド", "breakout": "高値突破"}[s] for s in item["viewpoints"])
        def value(source, key, unit):
            return escape(source[key]) + unit if key in source else "—"
        name = escape(item["name"] or code)
        company = f'<b>{name}</b><small>{escape(code)}</small>'
        if shortcuts and code in shortcuts:
            company = (f'<a href="#filing-{escape(code)}">{name}</a><small>{escape(code)}</small>'
                       f'<small>{escape(shortcuts[code])}</small>')
        rows.append([company,
                     reason, value(trend or breakout, "close", "円"),
                     value(trend, "dev_sma_short_pct", "%"), value(breakout, "breakout_pct", "%"),
                     value(breakout, "volume_ratio", "倍"),
                     "対象" if item["selected"] else "上限外"])
    if not rows:
        return "<p>今回の条件を満たす銘柄はありません。</p>"
    return table(["会社名・コード", "抽出理由", "終値", "25日線乖離", "60日高値比", "出来高比", "資料"], rows)


def research(root, run, day):
    events = {e["kind"]: e for e in run["events"] if e["date"] == day}
    check = events.get("roster", {})
    if (check.get("status") != "checked" or "study" not in check
            or events["prices"]["status"] not in ("history_shortfall", "saved", "received")):
        return "<aside>この実行で比較資料の照合を確認できません。候補は非表示です。</aside>"
    audit, _, sha = light_study.inputs(root, day)
    study = light_study.read_saved(root, day, sha)
    if study["created"] != check["study"]["created"] or study["created"] > run["finished"]:
        raise ValueError("資料の作成時刻が一致しません")
    expected, complete = audit["expected"], audit["usable"]
    items = [("対象株式", f"{expected-1:,}社"), ("全日分あり", f"{complete-1:,}社"),
             ("一次候補", f"{len(study['candidates'])}社"), ("日足の担当別資料", f"{len(study['tasks'])}件")]
    cards = "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in items)
    warning = ""
    if events["prices"]["status"] == "history_shortfall":
        warning = (f"<aside>通常の候補作成は停止中です。比較ETFを含む150営業日の連続率は"
                   f"{complete / expected:.1%}で、基準の90%を下回りました。</aside>")
    created = datetime.fromisoformat(study["created"])
    earnings, shortcuts = light_earnings_view.render(root, run, study, events.get("links"))
    guide = '<p><small>会社名を押すとその候補の決算と発表予定に移動します。</small></p>' if shortcuts else ""
    return f"""<dl>{cards}</dl>{warning}
    <h2 id="candidates" tabindex="-1">比較研究で条件に合った銘柄</h2>
    <section><small>作成 {created:%Y年%m月%d日 %H時%M分}　｜　研究用の仮条件・コード順</small>
    {guide}{candidate_table(study, shortcuts)}
    <p><small>60日高値比は当日を除く過去60日の高値との差。出来高比は直近20日の平均との比較。
    資料対象は最大{study['cap']}社。未作成の数値は「—」と表示します。</small></p></section>
    {earnings}
    <h2>除外した理由</h2><section>
    <p>除外した{audit['excluded']}社のうち、約定がない日を含むのは{len(audit['no_trade'])}社、
    当時の上場一覧にない日を含むのは{len(audit['outside_roster'])}社です。重複は{audit['overlap']}社です。</p>
    <small>上場対象で未解決の行不足は0件。空欄は前日の株価で補っていません。</small></section>"""


def timing_report(root, stamp):
    try:
        data = light_health.inspect(root, stamp)
        slots = table(["対象営業日", *light_health.SLOTS],
                      [[row["date"], *(light_health.label(s) for s in row["slots"])] for row in data["rows"]])
        arrivals = table(["対象営業日", "日足の初回検査", "夕方の開示", "夜間の開示"],
                         [[row["date"], *(light_health.timing(row["date"], row[k])
                                         for k in ("prices", "evening", "overnight"))] for row in data["rows"]])
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        return "<aside>起動時刻の照合は保留中です。</aside>"
    return f"""<p>{light_health.progress(data)}</p>
    <small>仮の点検時刻を過ぎた日が対象です。初日の途中からの記録は除きます。
    データが届いた場合も連続率不足で通常の資料作成を停止することがあります。</small>
    <details><summary>予定ごとの起動と取得時刻</summary>
    <p>{light_health.summary(data)}</p>{slots}
    <p><small>次の予定までの最初の起動を集計。手動・ログオン起動も含みます。
    記録開始前と予定前は対象外。起動の有無と実際の取得を分けています。</small></p>
    {arrivals}<small>日足は初回の検査完了時刻、開示は各時間帯に受信した版の時刻です。
    夜間分は翌日16時45分を過ぎて取得した場合に後日回収と表示します。</small></details>"""


def body(root, snapshot=None):
    run, rows = snapshot if snapshot is not None else history(root)
    if not run or not run.get("events") or not rows:
        return "<aside>最新の実行で対象日を確認できません。候補は非表示です。</aside>"
    day = rows[0]["day"]
    stamp = datetime.fromisoformat(run["finished"])
    if not any(e["date"] == day and e["kind"] == "prices" for e in run["events"]):
        raise ValueError("対象日が異なります")
    try:
        data = light_fins.as_of(root, day, stamp)
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        data = None
    message = "決算を確認できていません。"
    if data:
        slot = "夕方" if data["slot"] == "evening" else "夜間以降"
        message = f"決算・予想修正などの開示は{slot}に{len(data['rows'])}件取得。"
        if data["status"] != "observed":
            message += " 最新版は未確認です。"
    stopped = sum(row["state"] == "history_shortfall" for row in rows)
    states = {"history_shortfall": "連続率不足", "error": "要確認", "received": "作成済み", "saved": "作成済み"}
    log = table(["対象営業日", "日足の取得", "通常の資料"],
                [[escape(row["day"]), row["when"], states[row["state"]]] for row in rows])
    return f"""<h1>{escape(day)}　日足の比較研究</h1>
    <p>最終点検 {stamp:%Y年%m月%d日 %H時%M分}　｜　{int(run['calls'])}回の通信・{float(run['seconds']):.1f}秒</p>
    <p>{message} 今回の絞り込みには日足のみを使用しています。</p>
    {research(root, run, day)}
    <h2>取得状況 <small>直近20対象営業日まで</small></h2>
    <section><p>記録のある{len(rows)}日のうち、連続率不足による停止は{stopped}日。</p>{log}
    <small>当日と後日は日本時間の取得完了日で区別します。初回の時刻が記録されていない日は不明とします。</small>
    {timing_report(root, stamp)}</section>"""


def page(content, saved=None):
    note = "再読み込みで保存済みの最新版を表示します。"
    if saved:
        at, slot = saved
        content = (f'<aside><b>保存版　{light_archive.SLOTS[slot]}</b>　'
                   f'照合 {at:%Y-%m-%d %H:%M:%S}　<a href="../latest.html">最新レポートへ戻る</a></aside>'
                   + content)
        note = "これは上記の確認時点で保存した資料です。"
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
        <title>AUTOVEST｜日足と決算の比較研究</title><style>{CSS}{light_earnings_view.CSS}</style>
        <main><header><strong>AUTOVEST</strong><small>個人用　／　日本時間</small></header>
        {content}<footer>研究用の機械的な抽出です。AIの評価・外部送信・発注はしていません。
        数値や資料は個人利用に限ります。{note}</footer></main></html>"""


def previous(root, snapshot, content):
    run, rows = snapshot
    if not run or not rows:
        return ""
    try:
        day = rows[0]["day"]
        ref = light_archive.reference(root, run, day) if run.get("events") else None
        if ref:
            light_archive.archive(root, day, *ref, page(content, ref))
        entries = light_archive.index(root, [r["day"] for r in rows])
        if not entries:
            return ""
        links = table(["対象日", *light_archive.SLOTS.values()], entries)
        return f"""<h2>保存版を見返す</h2><section>
        <small>各時間帯で最後に保存した資料です。照合時刻を押すと開きます。「—」は保存版なし。</small>
        {links}</section>"""
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError):
        return "<aside>保存版の作成または照合を保留しました。</aside>"


def publish(root):
    error = None
    try:
        snapshot = history(root)
        content = body(root, snapshot)
        content += previous(root, snapshot, content)
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
        content = "<aside>データの照合に失敗しました。候補は非表示です。実行記録を確認してください。</aside>"
        error = exc
    path = root / "latest.html"
    tmp = root / f"{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_text(page(content), encoding="utf8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    if error:
        raise error
    return path


if __name__ == "__main__":
    print(publish(root_dir()))
