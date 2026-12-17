"""最新のLightの研究候補でAIチームの入力を点検する。AI・通信・発注なし。"""
from __future__ import annotations

import argparse
from datetime import datetime
from html import escape
from pathlib import Path

import light_archive
import light_brief
import light_dates
import light_links
import light_news
import light_review
import light_study
import team_debate
import team_signals
from light_windows import root_dir
from swing.forward import JST, digest
from team_review import rebound_facts

ROLES = {k: v[0] for k, v in team_debate.VIEWS.items()} | {"rebound": "逆張り（研究）"}
MISSING = {"no_period": "前年同期不足", "growth_unavailable": "前年同期比が未確認",
           "no_recent": "直近の対象開示なし", "day_unconfirmed": "当日分未確認",
           "unknown_type": "種類未確認", "price_unavailable": "日足の項目不足"}


def calendar_label(plan):
    if plan.get("undecided"):
        return "発表日未定"
    if plan.get("status") == "observed" and plan.get("upcoming"):
        return plan["upcoming"][0]["SchDate"]
    return "予定未確認"


def inspect(root, run, day, *, budget=None, archived=False):
    items = [e for e in run["events"] if e["date"] == day]
    events = {e["kind"]: e for e in items}
    if len(events) != len(items) or not light_archive.reference(root, run, day):
        raise ValueError("今回の照合が完了していません")
    link = events["links"]
    record = light_links.read(root, day, link["reviewed"], link["sha256"])
    if archived:
        brief = light_brief.prepare(root, day, link["reviewed"], link["sha256"], link["packet"]["sha256"])
    else:
        brief = light_brief.latest(root, day)
    if (digest(brief["packet"]) != link["packet"]["sha256"]
            or light_news.summary(light_news.build(root, record)) != link.get("disclosures")):
        raise ValueError("実行記録と資料が一致しません")
    plans = {}
    if "dates" in link and "dates_error" not in link:
        plans = light_dates.attach(root, record)
        if light_dates.counts(plans) != link["dates"]:
            raise ValueError("決算予定の照合結果が異なります")
    audit, coverage, sha = light_study.inputs(root, day)
    study = light_study.read_saved(root, day, sha)
    if digest(study) != record["study_sha256"]:
        raise ValueError("候補の記号が変わりました")
    market, names = light_study.market(root, day, audit, coverage)
    rows = {}
    for label, parts in light_brief.groups(brief, "single").items():
        code = study["labels"][label]
        series = market[code]
        if series[-1].date != day or any(b.code != code for b in series):
            raise ValueError("日足の対象が違います")
        views = {}
        for part in parts:
            if part["status"] == "prepared":
                views[part["role"]] = dict(facts=team_debate.citations(part))
            else:
                views[part["role"]] = dict(reason=MISSING.get(part["reason"], "資料未確認"))
        facts = rebound_facts(series)
        views["rebound"] = dict(facts=facts) if facts else dict(reason="日足不足")
        rows[label] = dict(name=names[code] or code, schedule=calendar_label(plans.get(code, {})), views=views)
        if budget is not None:
            rows[label]["research"] = team_signals.prepare(label, day, record["reviewed"], parts, series,
                                                           rows[label]["schedule"], budget)
    prepared = {k: sum("facts" in row["views"][k] for row in rows.values()) for k in ROLES}
    n = sum(any("facts" in row["views"][role] for role in team_debate.VIEWS) for row in rows.values())
    return dict(day=day, cutoff=record["reviewed"], stopped=events["prices"]["status"] == "history_shortfall",
                rows=rows, prepared=prepared, max_calls=sum(prepared.values()) + 4 * n + int(n > 0),
                model_calls=0, source=brief["input_sha256"])


def render(data):
    stamp = datetime.fromisoformat(data["cutoff"]).astimezone(JST)
    cards, matrix = [], []
    for label, row in data["rows"].items():
        company = escape(row["name"])
        values = [f'<a href="#{label}">{company}</a>']
        lines = []
        for k, title in ROLES.items():
            part = row["views"][k]
            if "facts" not in part:
                values.append(escape(part["reason"]))
                continue
            values.append("準備済み")
            facts = "".join(f"<li>{escape(v)}</li>" for v in part["facts"].values())
            lines.append(f"<details><summary>{title}の資料</summary><ul>{facts}</ul></details>")
        values.append(escape(row["schedule"]))
        matrix.append(values)
        cards.append(f'<section id="{label}"><h2>{company}　<small>{label}</small></h2>'
                     + "".join(lines) + '<a href="#top">一覧へ戻る</a></section>')
    table = light_review.table(["候補", *ROLES.values(), "次の決算発表"], matrix)
    main = sum(data["prepared"][k] for k in team_debate.VIEWS)
    warning = "<aside>日足の連続率が基準未満のため、通常の候補作成は停止しています。</aside>" if data["stopped"] else ""
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>AUTOVEST｜AIチームの資料点検</title><style>{light_review.CSS}
    main{{max-width:1180px}}section:target{{outline:2px solid #187269}}li{{overflow-wrap:anywhere}}
    summary{{cursor:pointer;padding:6px}}a{{color:#095a55}}</style>
    <main id="top"><header><strong>AUTOVEST</strong><small>研究用　／　個人利用限定</small></header>
    <h1>AIチームの資料点検　{len(matrix)}社</h1>
    <p>対象日 {escape(data["day"])}　照合 {stamp:%Y年%m月%d日 %H:%M}（日本時間）</p>
    {warning}<section><b>資料の準備状況　専門4担当 {main}件　逆張り研究 {data["prepared"]["rebound"]}件</b>
    <p>銘柄名を押すと各担当の資料を確認できます。AIによる評価・送信・発注はありません。</p>
    {table}
    <p>決算関連開示は直近7暦日です。一般記事は対象外です。発表予定は変更されることがあります。</p>
    <details><summary>チーム全体の依頼回数の試算</summary>
    最大{data["max_calls"]}回。準備済み資料に各1回、全対象が推薦された場合に各社の議論3回、
    リスク確認1回、全体の統括1回を見込んだ上限です。実行回数は0回です。</details></section>
    {"".join(cards)}<footer>出典　J-Quants 日足・決算サマリー・決算発表予定　
    資料番号 {escape(data["source"][:12])}　／　この照合時点の記録です。</footer></main></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    root = root_dir()
    run, days = light_review.history(root)
    if not days or not run:
        parser.error("日次の記録がありません")
    data = inspect(root, run, days[0]["day"])
    html = render(data)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(html)
    print(data["day"], data["prepared"], "上限", data["max_calls"], "AI呼び出し 0回")


if __name__ == "__main__":
    main()
