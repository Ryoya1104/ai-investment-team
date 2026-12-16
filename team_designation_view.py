"""東証の監理・整理指定を当初の追跡対象と照合し、該当日への依存を別に点検する。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path
from statistics import fmean

from earnings_study import read
from swing.forward import digest
import team_designations as direct
from team_elements import table, tag
import team_forward
import team_history_score as chart
from team_history_view import number, points
import team_monthly_comparison as filing
import team_monthly_score as monthly
import team_prices

TITLES = dict(monthly="月初", history="過去の補助検査", live="実測の当初資料")
PAIR = ("single", "lead")
GROUPS = dict(single="単独", lead="統括", chart_single="日足・単独", chart_lead="日足・統括",
              filing_single="決算・単独", filing_lead="決算・統括")


def checked(path):
    data = read(path)
    if (data["date"] != path.stem
            or data["checksum"] != digest({k: v for k, v in data.items() if k != "checksum"})):
        raise ValueError("保存した試験の記録が異なります")
    return data


def flagged(row):
    return row["status"] in (*direct.ALERTS, "same_day")


def verify_period(record, period, keys):
    quoted = period["daily"]
    pending = period.get("not_due", {})
    if set(quoted) & set(pending) or set(quoted) | set(pending) != set(record["days"]):
        raise ValueError("比較対象の日が異なります")
    for d, row in quoted.items():
        companies = row["companies"]
        if row["date"] != d or set(companies) != set(record["days"][d]):
            raise ValueError("当初の銘柄と照合できません")
        for k in ("all", *keys):
            group = row["groups"][k]
            members = group["members"]
            if (len(set(members)) != len(members) or not set(members) <= set(companies)
                    or k == "all" and set(members) != set(companies)):
                raise ValueError("比較対象の会社が異なります")
            expected = team_prices.aggregate(members, companies, row["benchmark_pct"])
            if not members and group["status"] in ("no_candidates", "unanswered"):
                if group["status"] == "no_candidates" and companies:
                    raise ValueError("候補数と対象外理由が異なります")
                expected["status"] = group["status"]
            if expected != group:
                raise ValueError("保存した追跡先と価格に差があります")


def compare(record, period, overlap, keys):
    verify_period(record, period, keys)
    days = record["days"]
    tagged = {d for d, rows in days.items() if any(map(flagged, rows.values()))}
    scopes = {"full": set(days)}
    if overlap:
        if not set(overlap) <= set(days):
            raise ValueError("既出日が対象外になっています")
        scopes["new_dates"] = set(days) - set(overlap)
    summary = {}
    for name, selected in scopes.items():
        for cut in (False, True):
            targets = sorted(selected-tagged if cut else selected)
            rows = {d: period["daily"][d] for d in targets if d in period["daily"]}
            if keys == PAIR:
                if record["mode"] == "history":
                    origin = period["comparisons"]["initial"]
                    stats = chart.paired(rows, *keys)
                else:
                    origin = period["comparisons"][name]["initial"]
                    stats = monthly.compare(rows, *keys)
                eligible = list(stats["paired"])
            else:
                origin = period["comparisons"][name]
                stats = filing.compare(rows, targets)
                eligible = stats["dates"]
            if not cut and stats != origin:
                raise ValueError("当初の5営業日の集計と照合できません")
            valid = [rows[d] for d in eligible]
            for row in rows.values():
                complete = all(row["groups"][k]["status"] == "measured" for k in ("all", *keys))
                if complete != (row["date"] in eligible):
                    raise ValueError("欠測と比較対象が一致しません")
            means = {}
            if valid:
                means = {k: fmean(v["groups"][k]["pct"] for v in valid) for k in ("all", *keys)}
                means["etf"] = fmean(v["benchmark_pct"] for v in valid)
                wanted = ({"single": "before", "lead": "after", "all": "all_pct", "etf": "etf"}
                          if keys == PAIR else {k: k for k in means})
                if any(means[k] != stats["means"][q] for k, q in wanted.items()):
                    raise ValueError("価格の平均が一致しません")
            summary[name, cut] = dict(means=means, dates=eligible, skipped=sorted(set(targets)-set(eligible)),
                                      omitted=sorted(selected-set(targets)))
    return summary


def load(args):
    record = direct.evaluate(args)
    mode = record["mode"]
    if args.with_filings and mode != "monthly":
        raise ValueError("決算の追加比較は月初が対象です")
    if mode == "live":
        reg = team_forward.load(team_forward.ledger_path() / args.input.name)
        if digest(reg) != record["source"]:
            raise ValueError("事前登録が異なります")
        day = reg["date"]
        groups = {k: {r: row[r]["評価"] for r in PAIR} for k, row in reg["initial"]["rows"].items()}
        return record, PAIR, {day: groups}, {}, {}
    folder, file = args.history.parent.parent, args.history.name
    raw = checked(folder / "scores" / file)
    scores = raw["runs"]["guarded"] if mode == "history" else raw
    if scores["source"] != record["source"]:
        raise ValueError("元の試験に指定履歴を対応付けられません")
    keys = PAIR
    overlap = scores.get("overlap", [])
    if args.with_filings:
        data = checked(folder / "publications" / "inputs" / file)
        result = checked(folder / "publications" / "comparisons" / file)
        if (data["history"] != record["source"] or result["chart"] != digest(raw)
                or result["source"] != digest(data) or result["overlap"] != overlap):
            raise ValueError("決算追加と元の銘柄の記録が異なります")
        scores, keys = result, filing.FOUR
    period = scores["horizons"]["5"]
    summary = compare(record, period, overlap, keys)
    decisions, quotes = {}, {}
    for d, rows in record["days"].items():
        groups = decisions[d] = {}
        if d in period["daily"]:
            row = period["daily"][d]
            quotes[d] = row["companies"]
            for k in rows:
                groups[k] = {}
                for name in keys:
                    g = row["groups"][name]
                    groups[k][name] = ("未回答" if g["status"] == "unanswered" else
                                       "追跡" if k in g["members"] else "対象外")
    return record, keys, decisions, summary, quotes


def overall(summary, keys):
    if not summary:
        return ""
    lines, excluded = [], []
    for (name, cut), values in summary.items():
        title = "全期間" if name == "full" else "既出日を除く"
        scope = title+("<small>指定のある日を除く</small>" if cut else "<small>当初の集計</small>")
        stats = values["means"]
        gaps = []
        for a, b in zip(keys[::2], keys[1::2], strict=True):
            gaps.append(points(stats[b]-stats[a]) if stats else "未測定")
        lines.append([scope, len(values["dates"]), *[number(stats.get(k)) for k in (*keys, "all", "etf")], *gaps])
        removed = "、".join(esc(d) for d in values["omitted"]) or "なし"
        missing = "、".join(esc(d) for d in values["skipped"]) or "なし"
        excluded.append([scope, removed, missing])
    gaps = ["統括−単独"] if keys == PAIR else ["日足の差", "決算の差"]
    return f"""<section class="box"><h2>指定のあった日を外した場合</h2>
    <p>翌営業日の始値から5営業日目の終値まで。各群で銘柄の騰落率を等しく平均し、各日を同じ重みで比べています。
    全群で追跡があり、比較できる日が対象です。差は統括から単独を引いた値です。</p>
    {table(["範囲", "比較日数", *[GROUPS[k] for k in keys], "全候補", "比較ETF", *gaps], lines)}
    <small>候補に1社でも監理・整理の指定の記録か当日の指定・解除があれば、その日を全群から外しました。
    代替の銘柄や損益は計算していません。後から見つかった条件での集計で、除外の効果を示すものではありません。</small>
    <details><summary>集計から外れた日</summary>
    {table(["範囲", "指定に該当したため除外", "追跡なし・日足未確認など"], excluded)}</details></section>"""


def render(record, keys, decisions, summary, quotes):
    mode = record["mode"]
    dates = record["days"]
    touched, number_of_alerts = set(), 0
    lines, alerts = [], []
    for d, entries in dates.items():
        for label, row in entries.items():
            key = esc(d+"-"+label)
            tag_name = direct.LABELS[row["status"]]
            name = esc(row["name"])
            issue = flagged(row)
            if issue:
                touched.add(d)
                number_of_alerts += 1
                alerts.append(f'<a href="#{key}">{name}　{esc(d)}</a>')
            events = []
            for item in row["history"]:
                kind = direct.LABELS[item["kind"]]
                when = "　解除 "+esc(item["release"]) if item.get("release") else ""
                events.append(f'<small>{esc(item["day"])}　{kind}{when}</small>')
            ref = f'<span id="{key}">{name}</span><small>{esc(row["code"][:-1])}　{esc(d)}</small>'
            state = tag(tag_name, "hold" if issue else "soft")+"".join(events)
            group = decisions[d].get(label, {})
            selected = [esc(group.get(k, "未集計")) for k in keys]
            price = [number(quotes.get(d, {}).get(label))] if summary else []
            lines.append((not issue, [ref, state, *selected, *price]))
    headers = ["会社と候補日", "東証履歴", *[GROUPS[k] for k in keys]]
    if summary:
        headers.append("5日間")
    scope = record["archive"]
    title = TITLES[mode]+("　日足と決算" if len(keys) > 2 else "")
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    source = [str(p["year"])+"年　"+str(p["entries"])+"件" for p in scope["pages"]]
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜指定履歴と当初の追跡</title><style>{css}
    th,td,.tag{{white-space:normal}}tr:has(:target){{background:var(--cream)}}td span:target{{scroll-margin:6rem}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>確認用　／　後日の資料</small></header>
    <nav><a href="#rows">全対象</a><a href="#records">確認範囲</a></nav>
    <section class="hero"><div class="kicker">{title}　／　{esc(record["date"])}</div>
    <h1>候補日に監理・整理の指定があったか</h1>
    <p>当初の追跡判断と、後から取得した東証の指定履歴を照合しました。</p>
    <div class="scores"><div><b>{len(lines)}件</b><span>延べ候補数</span></div>
    <div><b>{number_of_alerts}件</b><span>指定の記録・同日の変更</span></div>
    <div><b>{len(touched)}日</b><span>該当する候補日</span></div></div></section>
    <aside class="notice">指定の記録が見当たらなくても取引可能とは判断できません。後から得た情報は当初の議論に加えていません。
    「追跡」は研究用の観察先です。売買や資金配分の指示はありません。</aside>
    <nav>{" ".join(alerts) or "該当なし"}</nav>{overall(summary, keys)}
    <section class="box" id="rows"><h2>当初の追跡と指定の記録</h2>
    <p>指定の記録か当日の変更がある会社を先頭に表示します。指定日・解除日が当日の場合は時刻不明としています。</p>
    {table(headers, [v for _, v in sorted(lines, key=lambda item: item[0])])}</section>
    <section class="box" id="records"><h2>確認範囲</h2>
    <p>東京証券取引所　監理・整理銘柄一覧の指定履歴。候補日の照合範囲は{esc(scope["first"])}から{esc(scope["through"])}まで。
    各社の履歴は候補日までの指定・解除に限ります。範囲外の指定や後日の訂正、コードの再利用は検出できないことがあります。</p>
    <small>保存日　{esc(scope["pages"][0]["time"][:10])}　日本時間　／　{"、".join(source)}</small>
    <small>{direct.HOME}01.html　ほか過去4年の履歴</small></section>
    <footer><span>個人用の研究記録</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    direct.options(parser)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--with-filings", action="store_true")
    args = parser.parse_args(argv)
    direct.team_inputs.private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    html = render(*load(args))
    with args.out.open("x", encoding="utf-8") as dst:
        dst.write(html)
    print("指定の記録と追跡判断の照合画面を保存。データ取得や新規依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
