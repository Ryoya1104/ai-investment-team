"""両役の相互質問に当日の変動を伝えた場合の検討を重ねる。"""
from __future__ import annotations

from html import escape as esc

from swing.forward import digest
import team_context_questions as extra
from team_elements import table
import team_question_view as initial

VARIATION = {"varied": "同文または逆順で揺れあり", "changed": "各3回で一致し補足前後に差",
             "same": "前後とも3回すべて同じ"}


def figure(value):
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def average(number):
    return "比較不可" if number is None else f"約{number:,.0f}株"


def ratio(value):
    return value+"倍" if value is not None else "比較不可"


def measurements(subject, row):
    keys = set(subject["指摘"]) | set(subject["主張"]) | set(subject["反論候補"])
    flow, short = row["window"], row["short"]
    lines = [f'{row["day"]} の終値　前日 {figure(row["previous"])}円 → 当日 {figure(row["close"])}円']
    if "B2" in keys or "T5" in keys:
        lines.append(f'当日の出来高 {figure(row["today"])}株。前日までの20日平均は{average(row["prior_mean"])}'
                     f'（当日は{ratio(row["relative"])}）。')
    if "T5" in keys:
        lines.append(f'当日までの20日で、上昇{flow["up"]}日の平均は{average(flow["mean_up"])}、'
                     f'下落・変わらず{flow["other"]}日（うち変わらず{row["flat"]}日）の平均は'
                     f'{average(flow["mean_other"])}。上昇日の平均はそれ以外の日の{ratio(flow["ratio"])}。'
                     f'当日を外した残り19日では{ratio(row["other19"]["ratio"])}。')
        if "B2" in keys and row["move"] <= 0:
            lines.append("当日は上昇日の集計には入りません。商いの多さだけで上昇時の強さを裏付けることはできません。")
    if "T3" in keys:
        lines.append(f'25日線は5営業日前 {figure(row["old"])}円 → 当日 {figure(short)}円'
                     f'（{float(row["slope"]):+.2f}%）。75日線は{figure(row["long"])}円。')
        lines.append(f'仮に当日の終値だけを前日と同じにすると、同じ期間の25日線は{figure(row["substitute"])}円'
                     f'（5営業日前比 {float(row["revised"]):+.2f}%）。'
                     + ("この仮定では上向きが消えます。" if row["would_lose"] else ""))
    return "".join(f"<p>{esc(s)}</p>" for s in lines)


def value(field, answer, subject):
    return initial.stance(answer, subject) if field == "見方" else esc(answer[field])


def section(label, subject, facts, before, after, comparison):
    renders, rows = [], []
    marked = subject["当日についての補足"]
    if marked != extra.notes(subject, facts):
        raise ValueError("当日の追加資料の違いがあります")
    for actor, title in initial.ROLES.items():
        old = before["rounds"]["alone"][actor][label]
        new = after["rounds"]["alone"][actor][label]
        for field in extra.FIELDS:
            state = comparison[actor]["independent"][field]
            rows.append([title, field, value(field, old, subject), value(field, new, subject), VARIATION[state]])
        other, = [k for k in initial.ROLES if k != actor]
        pane, _ = initial.pair(actor, other, label, subject, after["rounds"])
        renders.append(pane)
    details = "。".join(esc(key+"　"+v) for key, v in marked.items())
    outcomes = [r["independent"]["見方"] for r in comparison.values()]
    note = "両役とも、見方は補足前後の各3回で同じです。"
    if "varied" in outcomes:
        note = "同文や選択順だけで見方が変わった役があります。"
    if "changed" in outcomes:
        note = ("各3回で見方がそろい、補足前後で異なった役があります。" if "varied" not in outcomes
                else "補足前後で見方が変わった役と、同文や選択順で揺れた役があります。")
    return f"""<section id="context-{label}" class="supplement">
    <h3>当日の動きまで伝えるとどう変わるか</h3>
    <p><b>{note}</b></p>
    <div class="rail">{measurements(subject, facts)}</div>
    <small>以上は端末で算出した調整済みの値です。両役に伝えた補足は次の内容です。</small>
    <p>{details}。</p>
    <details><summary>補足前後の最初の判断と、補足後に交換した答え</summary>
    {table(["担当", "確認点", "補足前", "補足後", "同文・逆順も含む比較"], rows)}
    <small>最初は両役が独立に回答。表には通常順の初回を示し、同じ問いの反復と選択肢を逆にした結果も照合しています。
    初回の見方が同じでも、残る懸念や問いが異なる場合があります。</small>
    <div class="grid">{"".join(renders)}</div>
    <small>伝えた情報から相手が選ぶ問いが変わる場合もあります。最初の登録・優先は変更していません。</small>
    </details></section>"""


def display(args, source, before, now):
    bundle = extra.prepare(args, prior=source)
    _, _, packets, reference, old, prices = bundle
    if digest(before) != digest(old):
        raise ValueError("相互質問の元の検査が異なります")
    day = reference["date"]
    spec, subjects = packets[day]
    result, fresh, comparisons = extra.conduct(bundle)
    if fresh or set(spec["affected"]) != set(comparisons):
        raise ValueError("補足を含む相互質問の検査が未完了です")
    if not comparisons:
        return {}, "当日の動きの補足は対象なし", None
    last = initial.stamp(old["logs"][-1]["finished"])
    when = initial.steps_for(spec, subjects, result, last, now)
    sections = {}
    for label, pair in comparisons.items():
        facts = prices["daily"][day][label]
        if facts["day"] != day or facts["code"] != reference["daily"][day]["rows"][label]["code"]:
            raise ValueError("当日と異なる資料です")
        sections[label] = section(label, subjects[label], facts, before, result, pair)
    return sections, "当日の動きを伝えた"+when, result
