"""本人が同じ会社の議論と検討の限界を先に読める、実測1日分の短い記録。"""
from __future__ import annotations

import argparse
from datetime import datetime
from html import escape as esc
from pathlib import Path

from swing.forward import digest, JST
import team_change_view as change_view
import team_context_questions as context
import team_context_view as extra
import team_daily_review as daily
from team_elements import evidence, table, tag
from team_forward import stamp
import team_exchange as ex
import team_opening_check as opening
import team_question_changes as changes
import team_question_followup as follow
import team_question_limits as limits
import team_question_view as shared
import team_reply_questions as questions


def report_time(result, reg, now):
    end = stamp(result["logs"][-1]["finished"])
    if end > now or result["date"] != reg["date"]:
        raise ValueError("実測日か終了時刻が違います")
    timing = "寄り付き前" if end < stamp(reg["deadline"]) else "寄り付き以降"
    return f"{end:%m/%d %H時%M分}（{timing}）"


def single_side(label, data, result):
    group = data[label]
    rows, headers, notices = [], [], []
    for key, name in limits.CASES.items():
        item = limits.identity(label, key)
        headers.append(f'<p><b>{name}</b>　{esc(group["仮定"][key])}</p>')
        for role, title in shared.ROLES.items():
            answers = [result["rounds"][step][role][item] for step in limits.STAGES]
            first, reverse, own, both = answers
            changed = own["見方と理由"] != both["見方と理由"]
            if changed:
                notices.append(f'{name}で{title}は自分だけで再検討した「{own["見方と理由"]}」から、'
                               f'相手の答えも読んで「{both["見方と理由"]}」へ変化')
            if first["見方と理由"] != reverse["見方と理由"]:
                notices.append(f'{name}で{title}は通常順「{first["見方と理由"]}」、逆順「{reverse["見方と理由"]}」')
            good = sum(limits.correct(key, row) for row in answers)
            status = tag(f"区別 {good}/4", "soft" if good == 4 else "hold")
            rows.append([f"{name}　{title}<small>{status}</small>",
                         esc(first["見方と理由"]), esc(reverse["見方と理由"]), esc(own["見方と理由"]),
                         esc(both["見方と理由"]), esc(both["次の確認"])])
    summary = "。".join(notices) or "見方・理由は選択順でも相手の回答の有無でも同じ"
    titles = ["仮定と担当", "独立に検討", "選択肢を逆順", "自分で再検討", "相手の答えも読んで再検討", "次の確認"]
    return f"""<section class="limited" id="limits-{label}">
    <small>同じ問いが重なったため、片方の情報だけが届く場合を別々に検査</small>
    <p><b>仮定での結果</b>　{esc(summary)}。</p>
    <details><summary>どちらの指標だけが分かったと仮定したか</summary>
    <p>以下は候補日より後に一つだけ観測が届いたと仮定した例です。実際の結果は下で別に確認します。</p>
    {"".join(headers)}{table(titles, rows)}
    <small>「区別」は直接確認できた指標と、記載のないもう一つの指標をともに区別できた回数です。
    「次の確認」は相手の回答を読んで再検討した後の選択です。見方と理由の正しさには点数を付けていません。</small>
    </details></section>"""


def exchange(label, subject, result):
    rounds = result["rounds"]
    parts = []
    for actor, other in (("original", "peer"), ("peer", "original")):
        pane, _ = shared.pair(actor, other, label, subject, rounds)
        parts.append(pane)
    return '<div class="grid">'+"".join(parts)+"</div>"


def discussion(label, entry, case, subject, old, after, facts, compared):
    claim, issue = entry["claim"], entry["focus"]
    if (subject["主張"] != {claim: ex.observation(case, claim)}
            or subject["指摘"] != {issue: ex.observation(case, issue)}):
        raise ValueError("別の主張か指摘が含まれています")
    header = (f'<div class="rail"><p><strong>主張</strong>　{esc(subject["主張"][claim])}</p>'
              f'<p><strong>弱点</strong>　{esc(subject["指摘"][issue])}</p></div>')
    primary = exchange(label, subject, old)
    if not compared:
        return header + primary
    if subject.get("当日についての補足") != context.notes(subject, facts):
        raise ValueError("当日の補足と比較値が一致しません")
    notes = []
    for actor, title in shared.ROLES.items():
        item = compared[actor]
        state = item["independent"]["見方"]
        notes.append(f"{title}の最初の見方は{extra.VARIATION[state]}")
        if item["end"]:
            notes.append(f'{title}の回答交換後は補足前後で{"・".join(item["end"])}に差')
    detail = "。".join(k+"　"+v for k, v in subject["当日についての補足"].items())
    return f"""{header}{primary}
    <details><summary>当日の動きを補うとどう変わるか</summary>
    <p>{"。".join(esc(s) for s in notes)}。</p>
    {extra.measurements(subject, facts)}
    <small>端末内で調整済みの値を計算。両役への追加資料は以下です。</small>
    <p>{esc(detail)}。</p>{exchange(label, subject, after)}
    <small>選択肢の順序を変えても同じとは限りません。相手の答えを読んで変化があっても、
    再検討によるばらつきの可能性は残ります。</small></details>"""


def verify_limits(reg, spec, data, result, now, method=limits):
    if not data:
        if result["state"] != "not_applicable":
            raise ValueError("対象外の会社で追加の回答があります")
        return ""
    if (result["state"] != "complete" or result["protocol"] != digest(spec)
            or result["date"] != reg["date"] or len(result["logs"]) != method.LIMIT
            or result["counts"] != method.counts(data, result["rounds"])):
        raise ValueError("仮定の検査結果に不足か相違があります")
    stages = [(s, a) for s in method.STAGES for a in questions.ACTORS]
    for (stage, actor), log in zip(stages, result["logs"], strict=True):
        task = method.job(data, stage, actor, result["rounds"])
        if (log["actor"] != actor or log["name"] != stage or log["request"] != digest(task)
                or log["status"] != "completed" or set(result["rounds"][stage][actor]) != set(task["schema"]["properties"])):
            raise ValueError("仮定の検査で問いや回答の取り違えがあります")
    name = "二つの変化を仮定" if method is changes else "片方だけを確認した仮定"
    return name+"　"+report_time(result, reg, now)


def timeline(bundle, label):
    data, reg, *_ = bundle
    rows = []
    for n, row in data["horizons"].items():
        if row["last"] != reg["scheduled"][int(n)-1]:
            raise ValueError("実際の観測の比較日が異なります")
        if row["status"] in follow.WAIT:
            if rows and row["status"] == "awaiting_data":
                rows.append(f'{n}営業日目　{row["last"]}　日足未受信')
            continue
        pct = row["companies"][label]
        if pct is None:
            summary = "価格不足"
        else:
            summary = f'始値から {pct:+.2f}%　比較ETFとの差 {pct-row["benchmark"]:+.2f}pt'
        rows.append(f"{n}営業日目　{row['last']}　{summary}")
    if not rows:
        first = data["horizons"]["1"]
        text = "16時30分の照合開始前" if first["status"] == "not_due" else follow.WAIT[first["status"]]
        rows.append(first["last"]+"　"+text)
    return '<small class="actual">実際の値動き　'+"<br>".join(esc(line) for line in rows)+"</small>"


def cards(bundle, markets, comparison, cases, later, facts, initial, extended, extra_test, final, now, starts, method, checks=None):
    _, reg, record, _, snapshot = bundle
    day = reg["date"]
    _, _, packets, ref = initial
    spec, subjects = packets[day]
    context_spec, added = extended[2][day]
    plan, data = extra_test[2][day]
    original, updated = extra_test[-2:]
    notes = [shared.verify(spec, subjects, original, ref, reg, record, now)]
    if subjects:
        notes.append("初回の相互質問終了　"+report_time(original, reg, now))
    observed = extended[-1]["daily"][day]
    affected = context_spec["affected"]
    if affected:
        last = stamp(original["logs"][-1]["finished"])
        notes.append("当日の動きを補足　"+shared.steps_for(context_spec, added, updated, last, now))
    selected = plan["selection"]
    if method is changes:
        if set(data) != set(subjects) or plan["instructions"] != digest(changes.guide(plan)):
            raise ValueError("見直す条件と当初の資料が異なります")
    if set(selected) != set(subjects):
        raise ValueError("当初の質問の対象が異なります")
    overlap = sum(row["selected"] for row in selected.values())
    notes.append(verify_limits(reg, plan, data, final, now, method))
    contrasts = context.inspect(affected, original, updated)
    articles, links = [], []
    for label, row in snapshot["report"]["rows"].items():
        entry = ref["daily"][day]["rows"][label]
        if row["name"] != entry["name"] or observed[label]["code"] != entry["code"] or observed[label]["day"] != day:
            raise ValueError("銘柄と日足の記録が違います")
        base = comparison["rows"][label]
        title = esc(row["name"]+"　"+facts[label]["ticker"])
        links.append(f'<a href="#{label}">{title}</a>')
        decision = esc(base["統括"]["評価"])
        support = evidence(cases[label], base["統括"]["根拠"])
        if label in subjects:
            related = label in contrasts
            topic = added[label] if related else subjects[label]
            detail = discussion(label, entry, later[label], topic, original, updated, observed[label], contrasts.get(label))
            if label in data:
                show = change_view.company if method is changes else single_side
                detail += show(label, data, final)
                if checks:
                    answers = plan["financial_context"][label]["answers"]
                    detail += change_view.financial(label, data[label], final, answers, checks[label])
            follow_text = follow.display(bundle, markets, label, entry, topic, original, updated if related else None)
            detail += timeline(bundle, label)
            detail += "<details><summary>主張と弱点を実際の日足で照合する</summary>"+follow_text+"</details>"
        else:
            why = "強気の主張がない" if entry["status"] == "no_claim" else "主な反証を留保した"
            detail = f'<p>第4版で{why}ため、相互質問はありません。</p>'+timeline(bundle, label)
        articles.append(f"""<article id="{label}"><div class="heading"><h2>{title}</h2><a href="#top">一覧へ</a></div>
        <small>寄り付き前の統括　{decision}　／　{support}</small>{detail}{starts.get(label, "")}</article>""")
    return links, articles, [t for t in notes if t], len(subjects), overlap


def build(args, clock):
    now = clock()
    markets = {}
    probe = daily.live.follow
    root, ledger = probe.guard.root_dir(), probe.forward.ledger_path()
    bundle = probe.evaluate(root, ledger, args, lambda: now, observe=daily.watch.collect(markets))
    reg = bundle[1]
    raw = daily.load(args.input)
    plan, cases, first, original_notes = daily.baseline(args.folder, args.input)
    facts = daily.team_notes.restore(root, raw["report"])
    info, later = daily.team_session.source(args.revised or args.input)
    if (info["source_sha256"] != bundle[2]["source"]
            or original_notes != {k: row["notes"] for k, row in facts.items()}):
        raise ValueError("照合中に資料が変わりました")
    daily.check(bundle, raw, plan, cases, first, facts, later)
    comparison = first["comparison"]
    initial = questions.prepare(args)
    extended = context.prepare(args, prior=initial)
    method = changes if (initial[0]/reg["date"]/changes.NAME).exists() else limits
    extra_test = method.prepare(args, prior=initial, supplement=extended)
    result, n = method.conduct(extra_test)
    if n:
        raise ValueError("保存した相互質問だけで再現できません")
    schedules = daily.calendar.inspect(root, raw)
    amounts = daily.money.live(root, raw, schedules)
    starts = opening.sections(bundle, raw, markets, amounts)
    checks = None
    extra_plan, data = extra_test[2][reg["date"]]
    if method is changes and "financial_context" in extra_plan:
        checks = change_view.finance.audit(data, extra_plan["financial_context"], result["rounds"])
    links, articles, times, count, overlap = cards(bundle, markets, comparison, cases, later, facts,
                                                   initial, extended, extra_test, result, now, starts, method, checks)
    report = change_view.overview(result) if method is changes and count else ""
    if checks:
        report += change_view.summary(data, checks)
    registered = reg["initial"]
    firms = raw["report"]["rows"]

    def pick(field):
        chosen = registered[field]
        return esc(firms[chosen]["name"]) if chosen in firms else "なし"

    status = "通常候補の提示は停止中" if registered["stopped"] else "研究上の判断"
    lead = pick("lead")
    title = "チームの優先候補はありません" if registered["lead"] == daily.dash.SKIP else "チームの優先候補　"+lead
    explanation = esc(daily.dash.reason(comparison, cases, facts))
    if registered["single"] != daily.dash.SKIP and registered["single"] != registered["lead"]:
        explanation = "単独AIは"+pick("single")+"を優先しました。"+explanation
    extra_word = "同じ時点の資料を第4版で再検査。" if args.revised else ""
    values = [("単独の優先", pick("single")), ("統括の優先", lead),
              ("相互質問", f"{count}社"), ("初回の問いが重複", f"{overlap}社")]
    top = "".join(f"<div><span>{k}</span><b>{v}</b></div>" for k, v in values)
    timing = " ／ ".join(esc(s) for s in times)
    sheet = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>{reg["date"]}｜強気と弱気の議論</title><style>{sheet}
    .scores b{{font-size:clamp(17px,2vw,22px)}}th,td,.tag{{white-space:normal}}
    .limited{{border-radius:10px;background:#fbf3e4;padding:14px 18px;margin:16px 0}}
    .limited small{{color:#755025}}.limited th{{background:#f6ead2}}
    .actual{{font-size:15px;color:var(--ink);background:#eaf5f2;padding:12px 14px;margin-top:14px;border-radius:8px}}
    .pane h4,article h3,article small+p{{margin-top:8px}}td>small{{display:block}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>{reg["date"]}分　／　相互質問の記録</small></header>
    <nav aria-label="会社別">{"".join(links)}</nav>
    <section class="hero"><div class="kicker">寄り付き前の判断　／　{status}</div>
    <h1>{title}</h1><p>{explanation}</p><div class="scores">{top}</div></section>
    <aside class="notice">強気役と弱気役の相互質問は追加検査です。{extra_word}
    観測に基づく選択式の問いと回答です。仮定と実際の値動きを分けています。初回の優先は変更しません。発注はありません。</aside>
    {report}{"".join(articles)}
    <section class="box" id="times"><h2>検査の範囲</h2>
    <p>資料の照合　{daily.live.time_label(registered["cutoff"])}　／　初回の登録　{daily.live.time_label(reg["frozen_at"])}</p>
    <p>{timing}</p><small>日本時間。事前登録の締め切り　{daily.live.time_label(reg["deadline"])}。
    指定モデルは{esc("、".join(bundle[2]["models"]))}。指定名と実行モデルの一致は確認できません。
    株価は翌営業日始値から各日の終値までの価格変化。比較ETFは1306。費用、税金、配当は含みません。
    相互質問を追加した効果や将来の利益はこの比較だけでは分かりません。</small></section>
    <footer>個人用の研究記録<a href="#top">一覧へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    daily.live.follow.arguments(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    daily.private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html" or args.revised and not args.supplement:
        parser.error("新しいHTMLと、版変更時は補足を指定してください")
    page = build(args, lambda: datetime.now(JST))
    with args.out.open("x", encoding="utf-8") as f:
        f.write(page)
    print("会社別の相互質問の要点を保存。モデルへの依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
