"""月初の議論、強気の根拠と懸念、期限までに確認した資料を一緒に表示する。"""
from __future__ import annotations

import argparse
from datetime import date, datetime
from html import escape as esc
from pathlib import Path

from swing.forward import digest
import team_dialogue as dialogue
from team_elements import table, tag
import team_exchange as ex
import team_history as history
from team_inputs import private_folder
import team_issue_path
import team_monthly_claims as claims
import team_monthly_filing_trial as trials
import team_monthly_filings as filings
import team_monthly_followup as followup
import team_monthly_trial as monthly
from team_monthly_view import SCOPE
from team_price_view import hypothesis_result
from team_signals import describe

REASONS = dict(read_notes="注記の本文が必要", notes="会計上の注記あり。比較を保留",
               unpublished="期間内の対象開示なし", ambiguous="同時刻に複数の候補",
               invalid="開示内容を確認できず", no_period="前年の対応期なし", same_period="同一期間の開示",
               basis_changed="連結・単体または会計基準が異なる", inconsistent="次の期の実績を特定できず",
               invalid_prior="前年の開示を確認できず", restated="遡及修正あり", missing="開示に数値なし",
               different_year="通期予想の対象年が異なる", growth_unavailable="増減率を比較できず")
TESTS = dict(review="見直し条件に該当", maintained="見直し条件に該当せず",
             above="比較対象を上回る", not_above="比較対象を上回らず")


def financial(key, row):
    stamp = row.get("published")
    when = ("<small>" + esc(datetime.fromisoformat(stamp).strftime("%Y-%m-%d %H:%M:%S"))
            + " 公表</small>") if stamp else ""
    if row["status"] != "observed":
        return REASONS[row["status"]] + when
    message = esc(describe(key, row["sign"], forecast=True))
    return message + f'<small>{esc(row["end"])} までの期　{TESTS[row["test"]]}</small>' + when


def outcome(d, label, key, is_claim, company, period, releases):
    if d in period["not_due"]:
        return "未到来"
    row = period["daily"][d][label]
    if row["code"] != company["code"] or (is_claim and row["key"] != key):
        raise ValueError("照合結果と会社・論点が一致しません")
    item = row["claim"] if is_claim else row["concerns"][key]
    if item["status"] == "needs_filing":
        if not releases:
            raise ValueError("決算確認の日付が不足しています")
        extra = releases["daily"][d][label][key]
        if extra["role"] != ("claim" if is_claim else "concern"):
            raise ValueError("決算の確認先が一致しません")
        return financial(key, extra)
    return hypothesis_result(item) if is_claim else team_issue_path.observation(key, item)


def reply(issue, company):
    phases = { (False, False): "両方で選択なし", (True, True): "対話前後で重視",
               (False, True): "対話後に重視", (True, False): "対話後に優先から外れた" }
    text = issue["response"]
    if text.startswith(dialogue.REPLY):
        key = text.removeprefix(dialogue.REPLY)
        text = "影響は限定的と応答。別の材料は" + describe(
            key, company["research"]["signals"][key], include_flat=True, forecast=True)
    return (f'{tag(phases[issue["before"], issue["after"]])}<small>初回の弱気　{esc(issue["entry"])}</small>'
            f'強気の応答　{esc(text)}<small>弱気の再判定　{esc(issue["effect"])}</small>')


def company_block(day, label, row, concerns, paths, extra):
    company = esc(row["name"])
    first = paths["1"]["daily"][day][label]
    if set(first["concerns"]) != set(concerns):
        raise ValueError("論点が一致しません")
    keys = [first["key"], *concerns]
    data = []
    for i, key in enumerate(keys):
        if i:
            issue = concerns[key]
            reason = esc(issue["observation"]) + "<small>再確認　" + esc(issue["check"]) + "</small>"
            comment = reply(issue, row)
        elif key == ex.SKIP:
            reason, comment = "強気の主張を留保", "対話の対象外"
        else:
            sign = row["research"]["signals"][key]
            if sign != 1:
                raise ValueError("強気の根拠が当初の資料と異なります")
            reason = "強気　" + esc(describe(key, sign, include_flat=True, forecast=True))
            comment = "見直す条件　" + esc(ex.CHECKS[key])
        checks = [outcome(day, label, key, not i, row, paths[str(h)],
                          extra["horizons"][str(h)] if extra else None) for h in history.PERIODS]
        data.append([reason, comment, *checks])
    n = sum(a["before"] and not a["after"] for a in concerns.values())
    return (f'<details><summary>{company}　懸念 {len(concerns)}件　優先から外れたもの {n}件</summary>'
            + table(["当初の観測", "応答と確認条件", "1日目", "5日目", "20日目"], data) + "</details>")


def overview(data):
    groups, issues = [], []
    for h, period in data["horizons"].items():
        for scope, summary in period["summary"].items():
            title = h+"日目　"+SCOPE[scope]
            v = summary["claims"]
            groups.append([title, str(summary["companies"]),
                           *[str(v.get(k, 0)) for k in ("maintained", "recovered", "review")],
                           f'主張なし {v.get("no_claim", 0)}<br>日足不足 {v.get("missing", 0)}'
                           f'<br>決算材料 {v.get("needs_filing", 0)}'])
            for key, name in (("all", "全て"), ("unselected", "初回に未選択"),
                              ("faded", "優先から外れた"), ("remaining", "対話後に重視")):
                a = summary[key]
                states = a["states"]
                issues.append([title, name, str(states.get("observed", 0)),
                               str(a["ever_above"]), str(a["last_above"]), str(a["last_unknown"]),
                               f'日足不足 {states.get("missing", 0)}<br>決算材料 {states.get("needs_filing", 0)}'])
    return ('<section class="box"><h2>日足で見た強気の根拠</h2>'
            + table(["対象", "延べ件数", "全日維持", "見直し後に回復", "期限時点で見直し", "対象外"], groups)
            + '<details><summary>弱気の指摘とその後の比較を全期間で見る</summary>'
            + table(["対象", "懸念", "日足あり", "一度でも上回る", "期限時点で上回る", "期限時点は比較不能", "対象外"], issues)
            + '</details><small>初回未選択と優先から外れた懸念は重なる場合があります。'
            '高値は強気の根拠では当初の高値、弱気では各日の直前60日間の高値です。'
            '出来高は下落日と変わらずの日を合わせた平均を上昇日の平均と比較します。</small></section>')


def release_counts(extra):
    if not extra:
        return ""
    rows = []
    for h, period in extra["horizons"].items():
        for scope, counts in period["counts"].items():
            cells = []
            for side in ("claim", "concern"):
                parts = []
                for k, count in counts[side].items():
                    parts.append((TESTS[k] if k in TESTS else REASONS[k]) + f" {count}件")
                cells.append("<br>".join(parts) or "対象なし")
            rows.append([h+"日目　"+SCOPE[scope], *cells])
    return ('<section class="box"><h2>決算の開示で確認した内容</h2>'
            + table(["対象", "強気", "懸念"], rows)
            + '<small>当日15時30分の後から期限の15時30分まで。最初の対象開示だけを確認。'
            '営業利益予想は同じ対象年の金額と比べ、据え置きは下方修正にも上方修正にも含めません。'
            '履歴は後日の取得で、訂正や当時の受信状況を正確に再現できない場合があります。</small></section>')


def render(source, report, data, extra=None):
    paths = data["horizons"]
    if (digest(source) != report["source"] or digest(report) != data["quality"] or
            (extra is None) != ("archive" not in source) or
            extra and (digest(data) != extra["source"] or digest(source) != extra["input"])):
        raise ValueError("試験日と元の対話または決算が異なります")
    links, sections = [], []
    for d, packet in sorted(source["packets"].items()):
        ident = "month-"+esc(d)
        links.append(f'<a href="#{ident}">{esc(d[:7])}</a>')
        rows = paths["1"]["daily"].get(d, {})
        if rows and set(rows) != set(packet["rows"]):
            raise ValueError("対象会社が異なります")
        cards = "".join(company_block(d, label, packet["rows"][label],
                                      report["daily"][d].get(label, {}).get("issues", {}), paths, extra)
                        for label in rows)
        if not cards:
            cards = ("1日目が未到来" if d in paths["1"]["not_due"]
                     else "試験未成立" if packet["rows"] else "候補なし")
        dates = source["calendar"]
        start = dates.index(d)
        targets = [f'{n}日目　{esc(dates[start+n])}' if start+n < len(dates) else f"{n}日目　未到来"
                   for n in history.PERIODS]
        marker = "　先行試験と同じ日" if d in source["overlap"] else ""
        sections.append(f'<article id="{ident}"><div class="heading"><h2>{esc(d)}{marker}</h2>'
                        '<a href="#months">月を選ぶ</a></div><small>'+"　／　".join(targets)+"</small>"+cards+"</article>")
    main = paths[str(history.PRIMARY)]["summary"]["full"]
    faded = main["faded"]
    cards = "".join(f'<div><span>{k}</span><b>{v}件</b></div>' for k, v in (
        ("優先から外れた懸念", faded["total"]), ("日足で確認", faded["states"].get("observed", 0)),
        ("一度でも上回る", faded["ever_above"]), ("5日目に上回る", faded["last_above"])))
    mode = "日足と決算関連開示" if extra else "日足のみ"
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    css += "th,.tag{white-space:normal}td small{margin-top:4px}summary{cursor:pointer}article>small{margin:12px 0}"
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜月初の反証とその後</title><style>{css}</style></head><body>
    <main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>{mode}　／　{esc(min(source["packets"])[:7])} 〜 {esc(source["date"])}　個人用</small></header>
    <section class="hero"><div class="kicker">5営業日後　／　先行試験と重なる日を含む　／　{mode}</div>
    <h1>対話で優先から外れた懸念は、その後どうなったか</h1><div class="scores">{cards}</div>
    <p>2モデルと選択肢の両順で、対話前に一度でも最優先に選ばれ、対話後に誰も選ばなかった懸念を追います。
    各指標が比較対象を上回った件数は、株価の上昇や懸念の解消、議論の正しさを示しません。</p>
    <a href="#months">会社別に読む</a></section>{overview(data)}{release_counts(extra)}
    <section class="box" id="months"><h2>当初の主張と確認結果</h2><nav>{"".join(links)}</nav>
    <p>会社名を開くと、初めの強気の根拠と個々の懸念、当時の返答、期限までに確認できた事実を順に読めます。
    期限が来ていない期間は集計しません。時刻は日本時間です。</p>
    <small>指定モデル　{esc(" ／ ".join(history.MODELS))}　研究の記録です。発注・運用成績の検証は行いません。</small></section>
    {"".join(sections)}<footer><span>J-Quants　{mode}</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    monthly.add_options(parser)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--snapshot", type=date.fromisoformat)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("保存先に新しいHTMLファイルを指定してください")
    if bool(args.snapshot) != bool(args.archive):
        parser.error("決算追加は保存先と取得日を併記してください")
    if args.archive:
        folder, archive = filings.locations(args)
        ref, inputs = trials.load(args)
        data, report = claims.evaluate(folder, inputs, ref)
        extra = followup.evaluate(ref, inputs, archive, args.snapshot.isoformat(), data)
        source = ref.enriched
    else:
        folder = private_folder(args.folder)
        inputs = monthly.load(folder, args.from_month, args.as_of, args.prior)
        data, report = claims.evaluate(folder, inputs)
        extra, source = None, inputs[0]
    html = render(source, report, data, extra)
    with args.out.open("x", encoding="utf-8") as out:
        out.write(html)
    print("月初の論点と確認結果の画面を保存しました。追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
