"""事前に固定した実測の判断、追加で残った論点、価格を本人用にまとめる。"""
from __future__ import annotations

import argparse
from datetime import datetime
from html import escape as esc
from pathlib import Path

from swing.forward import digest, JST
import team_budget_review as money
import team_claim_view as numeric
import team_context_view as context_view
import team_calendar_review as calendar
import team_dashboard as dash
import team_deliberation_live_view as live
from team_elements import evidence, priority_text, table
from team_extension import baseline
import team_live_filing_view as filing_view
import team_hypotheses
from team_inputs import load, private_folder
import team_notes
import team_note_scope as note_scope
import team_opening_check as opening
import team_pair_reasons_view as reasons
import team_price_view
import team_question_view as mutual_view
import team_reply_watch as watch
import team_risk_notes as risks
import team_session
import team_support_view as support_view


def screen(case, row, detail, measure=None):
    if case["gate"] == "outside_budget" and measure is not None:
        return "仮条件　" + esc(money.LABELS[measure["reason"]])
    block = dash.exclusion(case, row)
    if block == "リスク担当が要確認":
        return "リスク担当　" + esc(dash.risk_reason(case, row, detail))
    if block:
        return "仮条件　" + esc(block) if case["gate"] != "passed" else esc(block)
    return "制限を通過"


def next_date(horizons):
    for n, item in horizons.items():
        if item["status"] in ("awaiting_data", "partial", "not_due"):
            return f'{item["last"]}　{n}営業日目', live.STATUS[item["status"]]
    return "20営業日目まで確認済み", "日足の照合完了"


def check(bundle, raw, plan, cases, first, facts, later):
    data, reg, record, reply, snapshot = bundle
    base = reg["initial"]
    team_price_view.verify(reg, raw, plan, first)
    if (digest(record) != data["registration"] or record["result"] != digest(reply)
            or record["source"] != digest(snapshot) or reg["date"] != data["date"]
            or reg["date"] != snapshot["date"] or record["registration"] != reg["checksum"]
            or snapshot["report"]["cutoff"] != base["cutoff"]
            or digest({k: v for k, v in data.items() if k != "checksum"}) != data["checksum"]):
        raise ValueError("当初と追加の検査、表示する日付が一致しません")
    initial, extra = raw["report"]["rows"], snapshot["report"]["rows"]
    comp = first["comparison"]
    labels = set(initial)
    if (not labels or any(set(t) != labels for t in
            (cases, base["rows"], facts, comp["rows"], extra, later, reply["rows"]))
            or any(base[k] != comp[k] for k in ("single", "lead"))):
        raise ValueError("登録した優先や銘柄と一致しません")
    for key, row in base["rows"].items():
        code = row["code"]
        if (initial[key]["name"] != extra[key]["name"]
                or facts[key]["ticker"] != (code[:4] if code.endswith("0") else code)):
            raise ValueError("表示する会社が当時の資料と異なります")


def prices(bundle, markets):
    data, reg, *_ = bundle
    base = reg["initial"]
    rows, tests = [], {}
    if set(data["horizons"]) != {str(n) for n in live.follow.forward.HORIZONS}:
        raise ValueError("必要な観測日がありません")
    for h, item in data["horizons"].items():
        n = int(h)
        if item["last"] != reg["scheduled"][n-1] or item["first"] != reg["scheduled"][0]:
            raise ValueError("価格の対象期間が異なります")
        when = f'{h}営業日目' + ("（主比較）" if h == "5" else "") + "<small>"+item["last"]+"</small>"
        if item["status"] in ("not_due", "awaiting_data"):
            if "companies" in item or n in markets:
                raise ValueError("未確定なのに価格があります")
            rows.append([when, live.STATUS[item["status"]], "—", "—", "—"])
            continue
        if (n not in markets or markets[n][0] != digest(reg) or set(item["companies"]) != set(base["rows"])
                or set(markets[n][1]) != {c["code"] for c in base["rows"].values()}):
            raise ValueError("日足の資料が見つからないか、対象会社が異なります")
        for label, row in base["rows"].items():
            code = row["code"]
            value = live.follow.prices.change(markets[n][1][code], code, reg["date"], reg["scheduled"][:n])
            if value != item["companies"][label]:
                raise ValueError("同じ日足から価格の比較を再現できません")
        tests[h] = team_hypotheses.inspect(reg, n, markets[n][1])
        cells = [live.pct(item["groups"][a]) for a in ("single", "registered_lead")]
        note = "日足照合済み" if item["status"] == "no_dialogue" else live.STATUS[item["status"]]
        rows.append([when, note, *cells, f'{item["benchmark"]:+.2f}%'])
    return table(["期限", "状況", "単独の追跡組", "統括の追跡組", "比較ETF 1306"], rows), tests


def monitored(horizons, tests, label):
    rows = []
    for h, checks in tests.items():
        item = horizons[h]
        change = item["companies"][label]
        value = "価格不足" if change is None else f"{change:+.2f}%"
        diff = "—" if change is None else f'{change-item["benchmark"]:+.2f}pt'
        rows.append([h+"営業日目", value, diff, team_price_view.hypothesis_result(checks[label])])
    if not rows:
        return ""
    return table(["期限", "値動き", "比較ETFとの差", "当初の強気の根拠"], rows)


def interpretations(result, key, scene):
    answers = {}
    for order in reasons.base.ORDERS:
        exchange = result["rounds"][order]["exchange"]
        for role, name in reasons.base.ACTORS.items():
            row = exchange[role][key]
            item = row[scene+"の評価"], row[scene+"の確認"]
            answers.setdefault(item, []).append(name+("・通常順" if order == "forward" else "・逆順"))
    lines = []
    for (why, action), who in answers.items():
        title = "両役・両順で一致" if len(answers) == 1 else "、".join(who)
        lines.append(f"<small>{title}</small>{esc(why)}。次は「{esc(action)}」")
    return "".join(lines)


def questions(bundle, markets, args):
    inputs = reasons.study.inspect(args)
    result, n = reasons.study.evaluate(inputs)
    if n:
        raise ValueError("保存した対話以外は使えません")
    timing = reasons.verify(inputs, result, bundle)
    panel = inputs[3]
    details = {}
    for key, item in panel.items():
        label, left, right = item["label"], item["left"], item["right"]
        checks = watch.values(bundle, markets, label, left, right)
        fields = bundle[3]["topics"][label]["根拠資料"]
        rows = [["当初と同じ場合", "両方が続くと仮定", interpretations(result, key, "継続")]]
        for h, value in checks.items():
            if value["status"] in ("not_due", "awaiting_data"):
                continue
            match = reasons.first.match(value)
            view = interpretations(result, key, match) if match else "4通りの仮定に対応させず"
            rows.append([h+"営業日目", watch.state(left, right, value), view])
        section = (f'<h4>{esc(fields[left])}　／　{esc(fields[right])}</h4>'
                   + table(["確認時点", "弱点と支え", "相手の回答を読んだ後の解釈"], rows))
        details[label] = details.get(label, "") + section
    return details, timing


def followup(reply, case, label, detail):
    topic = reply["topics"].get(label)
    if not topic:
        return "<p>この会社は追加の論点なし。</p>"
    votes = reply["turns"]
    cells = [esc(votes[k]["rows"][label]["評価"]) for k in ("original", "timing", "questions", "dialogue")]
    changes = live.debate.changes(reply["rows"][label], "評価")
    count = len(topic["論点"])
    watchlist = ""
    if detail:
        watchlist = f"""<h3>弱点と支えが同時に残る場合</h3>
        <p>以下は追加の仮定への回答です。観測できた日には、同じ組み合わせの仮定だけを対応させます。
        一致は予測の的中を意味しません。</p>{detail}"""
    return f"""<details><summary>追加検査　{count}論点　質問だけで「{cells[2]}」→ 応答を読むと「{cells[3]}」</summary>
    {table(["第4版", "時点に注意", "質問だけ", "応答も読む", "評価の変化"], [[*cells, changes]])}
    <p>候補時点と将来を区別する注意を加え、追加の質問と応答の影響を順に確認。
    最後の2条件では同じ問いの再試行、選択肢を逆にした試行も比べました。</p>
    {live.debate.exchange(case, reply, label)}{watchlist}</details>"""


def overlap(label, decisions, reply):
    stages = []
    current = decisions.get("再応答")
    if decisions["強気"] == "B1" and current and current["追加根拠"] == "T1":
        stages.append("初回の反証への再応答")
    topic = reply["topics"].get(label)
    if topic and topic["強気"] == "B1":
        n = sum(reply["rounds"]["response"][label+"_"+key]["応答"] == support_view.study.DUPLICATE
                for key in topic["論点"])
        if n:
            stages.append(f"全論点の追加検査の{n}件")
    if not stages:
        return ""
    return (f'<aside class="notice"><b>{"、".join(stages)}で根拠が重複</b>　'
            +support_view.study.audit.NOTE+"</aside>")


def dossier(label, title, bundle, case, decisions, fact, later, tests, detail, support, schedule):
    data, _, _, reply, _ = bundle
    risk = decisions["リスク"]["確認"]
    flags = note_scope.panel(case, fact, later if data["revised"] else None)
    return f"""<article id="{label}"><div class="heading"><h2>{title}</h2><a href="#overview">一覧へ</a></div>
    <p>初回のリスク担当　{esc(risk)}　／　{esc(dash.risk_reason(case, decisions, fact))}</p>{flags}
    {schedule}
    {monitored(data["horizons"], tests, label)}{dash.volume_note(case)}{overlap(label, decisions, reply)}
    <details><summary>初回の主張、反証、再応答と専門5役</summary>
    {dash.debate(case, decisions)}{dash.evidence_rows(case, decisions)}</details>
    {followup(reply, later, label, detail)}{support}</article>"""


def render(bundle, raw, plan, cases, first, facts, later, markets, extra=None, support=None,
           schedules=None, amounts=None, independent=None, values=None, filings=None, mutual=None):
    check(bundle, raw, plan, cases, first, facts, later)
    data, reg, record, _, _ = bundle
    base = reg["initial"]
    rows = raw["report"]["rows"]
    explanation = dash.reason(first["comparison"], cases, facts)
    if base["single"] != dash.SKIP and base["single"] != base["lead"]:
        explanation = "単独AIが優先したのは" + rows[base["single"]]["name"] + "です。" + explanation
    agenda, tests = prices(bundle, markets)
    figures = numeric.sections(values, reg, data, tests)
    statements = filing_view.sections(filings, reg)
    target, state = next_date(data["horizons"])
    readings, time = extra or ({}, "")
    differences, when = support or ({}, "")
    if when:
        time = (("二つの観測の比較　"+time+"。") if time else "")+"根拠の重複の点検　"+when
    discussions, ended = mutual or ({}, "")
    if ended:
        time = (time+"。" if time else "") + ended + "。"
    mode = "別枠で事前登録　"+live.time_label(record["frozen_at"]) if not data["supplemental"] else (
        "締め切り後の補足" if data["late"] else "事前登録に含めない補足")
    if data["revised"]:
        mode += "。初回と同じ時点の資料を第4版で再検査"
    status = "通常候補の提示は停止中" if base["stopped"] else "研究用の確認"
    if base["lead"] == dash.SKIP:
        headline = "チームの優先候補はありません"
    else:
        headline = "チームの優先候補　"+esc(rows[base["lead"]]["name"])
    summary, articles = [], []
    if schedules is not None and set(schedules) != set(rows):
        raise ValueError("予定との照合に不足があります")
    if independent is not None and set(independent) != set(rows):
        raise ValueError("対照検査に会社の不足があります")
    if amounts is not None and (schedules is None or set(amounts) != set(rows)):
        raise ValueError("仮資金の照合に不足があります")
    starts = opening.sections(bundle, raw, markets, amounts) if amounts is not None else {}
    for label, row in rows.items():
        schedule = ""
        if schedules is not None:
            item = schedules[label]
            if (item["code"] != base["rows"][label]["code"] or item["day"] != reg["date"]
                    or item["at"] != base["cutoff"] or item["name"] != row["name"]
                    or item["schedule"] != row["schedule"]):
                raise ValueError("当初の銘柄・日時と予定の資料が異なります")
            schedule = calendar.render(item)
        title = esc(row["name"]) + "　" + esc(facts[label]["ticker"])
        case = cases[label]
        answer = first["comparison"]["rows"][label]
        lead = answer["統括"]
        measure = None
        if amounts is not None:
            measure = amounts[label]
            money.verify(measure, base["rows"][label]["code"], reg["date"], row["research"]["screen"])
            schedule += money.render(measure) + starts.get(label, "")
        schedule += discussions.get(label, "") + figures.get(label, "") + statements.get(label, "")
        note = screen(case, answer, facts[label], measure)
        summary.append([f'<a href="#{label}">{title}</a>', esc(answer["単独"]["評価"]),
                        esc(lead["評価"]), evidence(case, lead["根拠"]), note])
        related = differences.get(label, "")
        if independent is not None:
            related += risks.display(independent[label], answer["リスク"])
        articles.append(dossier(label, title, bundle, case, answer, facts[label], later[label],
                                tests, readings.get(label), related, schedule))
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>{reg["date"]}｜AI投資チームの確認</title><style>{css}
    th,td,.tag,nav a{{white-space:normal}}.tag{{display:inline-block}}small{{margin-top:3px}}
    .hero .scores b{{font-size:clamp(17px,2vw,22px)}}#calendar p,article h4,article h3{{margin-top:12px}}
    article summary{{line-height:1.7}}.hero .scores div:last-child{{flex:1.3}}h2+p{{margin-top:6px}}
    @media(max-width:860px){{.scores div:last-child{{grid-column:1/-1}}}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>{reg["date"]}分　／　本人用</small></header>
    <nav><a href="#overview">当初の判断</a><a href="#calendar">日足の確認</a>
    <a href="#discussion">各社の議論</a><a href="#record">記録時刻</a></nav>
    <section class="hero"><div class="kicker">寄り付き前の記録　／　{len(rows)}社　／　{status}</div>
    <h1>{headline}</h1><p>{esc(explanation)} この検証で発注する必要はありません。</p>
    <div class="scores"><div><span>単独AIの優先</span><b>{priority_text(base["single"], rows)}</b></div>
    <div><span>統括AIの優先</span><b>{priority_text(base["lead"], rows)}</b></div>
    <div><span>日足の確認　／　{state}</span><b>{target}</b></div></div></section>
    <section id="overview" class="box"><h2>どの会社を観察するか</h2>
    <p>追跡は値動きを記録する対象です。優先候補を決める際は、仮の予算や決算予定、リスク担当の懸念も確認します。</p>
    {table(["会社", "単独", "統括", "統括の根拠", "優先に関する確認"], summary)}
    <small>試験用の資金 {base["budget"]["capital"]:,}円。会社名から元の議論を確認できます。</small></section>
    <section id="calendar" class="box"><h2>その後の値動き</h2>
    <p>{reg["scheduled"][0]} の始値から各期限の終値までを比較。追跡組は銘柄ごとの騰落率の単純平均です。
    実際の損益とは異なり、売買費用・配当・税金は含みません。</p>{agenda}</section>
    <section id="discussion"><aside class="notice"><b>会社ごとの確認</b>　追加検査は{mode}。
    初回の判断とは分けています。どちらも研究用です。</aside>{"".join(articles)}</section>
    <section class="box" id="record"><h2>資料と記録の時刻（日本時間）</h2>
    <dl><dt>資料の締め</dt><dd>{live.time_label(base["cutoff"])}</dd>
    <dt>初回の登録</dt><dd>{live.time_label(reg["frozen_at"])}</dd>
    <dt>登録の期限</dt><dd>{live.time_label(reg["deadline"])} より前</dd>
    <dt>追加検査の完了</dt><dd>{live.time_label(record["finished"])}　{mode}</dd></dl>
    <small>追加検査の指定　強気A {esc(record["models"][0])}、弱気B {esc(record["models"][1])}。
    指定名は実際に処理したモデルの確認を意味しません。{esc(time)}</small></section>
    <footer><span>初回を保持した研究記録　／　発注なし</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def build(args, clock):
    root, markets = live.follow.guard.root_dir(), {}
    ledger = live.follow.forward.ledger_path()
    benchmarks = {}
    observe = watch.collect(markets)
    detailed = getattr(args, "numbers", False)
    if detailed:
        observe = numeric.collect(observe, benchmarks)
    now = clock()
    bundle = live.follow.evaluate(root, ledger, args, lambda: now, observe=observe)
    values = numeric.evaluate(root, bundle, markets, benchmarks) if detailed else None
    raw = load(args.input)
    plan, cases, first, notes = baseline(args.folder, args.input)
    facts = team_notes.restore(root, raw["report"])
    filings = None
    if getattr(args, "filings", False):
        filings = filing_view.observe(root, raw, bundle[1], now)
    info, later = team_session.source(args.revised or args.input)
    if (info["source_sha256"] != bundle[2]["source"]
            or notes != {k: row["notes"] for k, row in facts.items()}):
        raise ValueError("表示中に比較する資料・注記が変わりました")
    extra = questions(bundle, markets, args) if args.reasons else None
    support = support_view.daily(args, bundle) if args.support or getattr(args, "support_lead", False) else None
    schedules = calendar.inspect(root, raw)
    amounts = money.live(root, raw, schedules)
    independent = None
    if getattr(args, "risk_review", False):
        independent = risks.live(args.folder, ledger, bundle[1], plan, cases, first, notes)
    compare = context_view.display if getattr(args, "context", False) else None
    mutual = mutual_view.display(args, bundle, later, now, compare, markets)
    return render(bundle, raw, plan, cases, first, facts, later, markets, extra, support,
                  schedules, amounts, independent, values, filings, mutual)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    live.follow.arguments(parser)
    parser.add_argument("--numbers", action="store_true")
    parser.add_argument("--filings", action="store_true")
    parser.add_argument("--mutual", action="store_true")
    parser.add_argument("--context", action="store_true")
    parser.add_argument("--risk-review", action="store_true")
    parser.add_argument("--reasons", action="store_true")
    parser.add_argument("--support", action="store_true")
    parser.add_argument("--support-lead", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html" or args.revised and not args.supplement:
        parser.error("新しいHTMLと、版変更時は補足を指定してください")
    page = build(args, lambda: datetime.now(JST))
    with args.out.open("x", encoding="utf-8") as file:
        file.write(page)
    print("当日の判断と確認先を保存。モデルへの新しい依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
