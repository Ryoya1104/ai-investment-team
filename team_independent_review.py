"""月初の独立確認で追加した問いと、当初の主張に対する両者の見方を照合する。"""
from __future__ import annotations

from html import escape as esc

from swing.forward import digest
from team_elements import table
import team_independent_dialogue as trial
from team_history_view import anchor

TITLES = dict(own="当初側の点検", opponent="反証側の点検", control="反証側・同文の反復",
              answer="当初側の応答", after="反証側の再検討")
TOPICS = dict(R1="前日の25日線", R2="5日前との比較", fundamental="業績の比較", news="対象の開示")


def review(bundle, decisions, notes):
    batch = trial.from_priority(bundle, decisions, notes)
    results, n = trial.conduct(batch)
    if n:
        raise ValueError("再生以外の処理が行われました")
    return batch, results


def change(values):
    if not values["stable"]:
        return "同じ質問でも反証側の回答に揺れあり"
    return "反復は同じで応答後に変化" if values["moved"] else "反証側の3回答は一致"


def display(item, name, result):
    note = trial.materials({name: item})[name]
    chart = []
    for stage, title in TITLES.items():
        reply = result["rounds"][stage][name]
        value = reply["応答" if stage == "answer" else "見方"]
        if value.startswith(trial.SUPPORT):
            key = value.removeprefix(trial.SUPPORT)
            value = "同じ日足の関連材料　"+item["observations"][key]
        chart.append([title, esc(value), esc(reply["次の確認"])])
    claim = item["observations"][item["claim"]]
    changes = result["rows"][name]
    return f"""<section class="rail"><h4>{TOPICS[item["topic"]]}　{esc(item["fact"])}</h4>
    <p>当初の主張　{esc(claim)}<br>問い　{esc(note["問い"])}</p>
    {table(["段階", "見方と応答", "次の確認"], chart)}
    <p>見方は{change(changes["見方"])}。次の確認は{change(changes["次の確認"])}。</p>
    <small>元の主張を見直す条件　{esc(note["元の主張を見直す条件"])}<br>
    指摘した点の確認　{esc(note["指摘した点の確認"])}</small></section>"""


def links(totals):
    counts, values = totals["counts"], []
    for key, row in totals["fields"].items():
        values.append([key, str(row.get("agree", 0)), str(counts.get("questions", 0)-row.get("stable", 0)),
                       str(row.get("stable", 0)), str(row.get("moved_on_stable", 0))])
    return table(["比較", "最初の両者が一致", "反復で揺れ", "反復で一致", "反復で一致し応答後に変化"], values)


def overview(totals, locations):
    counts = totals["counts"]
    skipped = counts.get("主張なし", 0)
    outside = counts.get("対象外", 0)
    return f"""<section class="box" id="independent"><h2>発言を伏せた時だけ挙がった材料</h2>
    <p>元の追加対話で扱っていなかった材料のうち、強気の主張と対応する{counts.get("raw", 0)}件を再点検。
    主張がないため応答を作らなかった材料は{skipped}件。今回の対象外は{outside}件です。</p>
    <p>資料不足は業績と開示を分け、計{counts.get("questions", 0)}問を作りました。
    不足が複数のとき、元の担当がどちらを意図したかは分かりません。</p>
    {links(totals)}
    <small>両者は最初に同じ問いへ独立に答えました。反証側が同じ問いにもう一度答えた後で、
    当初側の応答を読み再検討しました。選択式の比較であり、1回の反復だけで応答の効果を判断できません。
    元の判断と仮配分は変えていません。</small><p>{"　".join(locations)}</p></section>"""


def sections(replay, bundle, decisions, reviews):
    if replay is None:
        return "", {}
    expected = trial.from_priority(bundle, decisions, reviews)
    batch, results = replay
    if expected != batch:
        raise ValueError("当初の判断と再点検対象が一致しません")
    totals = trial.summarize(batch, results)
    _, packets, _, omitted = batch
    positions, per_day = [], {}
    for day, (plan, subjects) in packets.items():
        if digest(reviews[day]) != plan["reviews"]:
            raise ValueError("リスク担当の記録が異なります")
        result, cards = results[day], []
        for label, row in sorted(reviews[day].items()):
            items = [display(item, name, result) for name, item in subjects.items() if item["company"] == label]
            for name, reason in omitted[day].items():
                k, key = name.split("_", 1)
                if k == label:
                    text = ("強気の主張がないため応答なし" if reason == "主張なし" else "今回の補足の対象外")
                    items.append(f'<p>{esc(row["notes"][key]["title"])}　{esc(text)}</p>')
            if not items:
                continue
            company = esc(bundle[3]["daily"][day][label]["name"])
            location = anchor(day)+"-"+label
            positions.append(f'<a href="#{location}">{day[:7]}　{company}</a>')
            cards.append(f"""<details id="{location}" class="independent-check">
            <summary>{company}　独立確認で追加した点</summary>{"".join(items)}</details>""")
        per_day[day] = "".join(cards)
    return overview(totals, positions), per_day
