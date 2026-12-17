"""相手に直接答えた見直し条件を、その後の日足の点検と対応づける。"""
from __future__ import annotations

from html import escape as esc

from team_forward import stamp
import team_reply_questions as trial
from team_signals import ITEMS

QUESTION = "主張と指摘のどちらの変化で見方を改めるか。"
ROLE = {"original": "強気役", "peer": "弱気役"}
CLAIM, ISSUE, BOTH, NEITHER = trial.QUESTIONS[QUESTION]


def answers(label, reg, result):
    if result["date"] != reg["date"] or result["state"] != "complete":
        raise ValueError("同じ候補日の完了した記録が必要です")
    rounds = result["rounds"]
    records = []
    for asker, actor in (("original", "peer"), ("peer", "original")):
        question = rounds["alone"][asker][label]["相手への問い"]
        reply = rounds["answer"][actor][label]["問いへの回答"]
        if reply not in trial.QUESTIONS.get(question, ()):
            raise ValueError("相手への問いと回答が異なります")
        if question != QUESTION:
            continue
        logs = [log for log in result["logs"] if (log["name"], log["actor"]) == ("answer", actor)]
        if len(logs) != 1 or logs[0]["status"] != "completed":
            raise ValueError("回答した役と時刻を確認できません")
        finished = stamp(logs[0]["finished"])
        if not stamp(reg["frozen_at"]) <= finished <= stamp(result["logs"][-1]["finished"]):
            raise ValueError("回答と記録の時刻が一致しません")
        records.append((asker, actor, reply, finished))
    return records


def fact(side, comparisons):
    # 後の期間が未受信・欠損なら、日足を照合できた期間だけを明示する。
    for n in sorted(comparisons, reverse=True):
        row = comparisons[n]
        if side not in row:
            continue
        item = row[side]["summary"] if side == "claim" else row[side]
        if item["status"] == "needs_filing":
            return "次の比較可能な決算で確認"
        if item["status"] == "missing":
            continue
        last, first = row["last"], item["first"]
        if side == "claim":
            if not first:
                return last+" まで条件を維持"
            note = "、"+last+" には回復" if item["status"] == "recovered" else ""
            return first+" に初めて条件を外れた"+note
        seen = (first+" に反転を観測" if first else last+" まで反転を確認できず")
        if item["missing"]:
            seen += f'（比較不能 {item["missing"]}日）'
        return seen
    return "日足は未判定"


def note(response, subject, comparisons):
    if response == NEITHER:
        return "主張と弱点だけでは判断を保留。"
    facts = []
    if response in (CLAIM, BOTH):
        facts.append("主張の見直し条件「"+subject["見直す条件"]+"」　"+fact("claim", comparisons))
    if response in (ISSUE, BOTH):
        focus, = subject["指摘"]
        facts.append("弱点「"+ITEMS[focus][1]+"」の比較方向　"+fact("issue", comparisons))
    if response == BOTH:
        facts.append("二つの変化の順序や同時性は指定されていません")
    return "。".join(facts)+"。"


def display(label, reg, subject, comparisons, initial, extra):
    items = []
    for title, source in (("相互質問", initial), ("当日の動きを補足", extra)):
        if source is None:
            continue
        for asker, actor, reply, at in answers(label, reg, source):
            when = "寄り付き前" if at < stamp(reg["deadline"]) else "寄り付き以降"
            text = note(reply, subject, comparisons)
            items.append(f'<li data-respondent="{actor}"><b>{title}　{ROLE[asker]}からの問いに'
                         f'{ROLE[actor]}が「{esc(reply)}」と回答</b>'
                         f'<small>{at:%m/%d %H時%M分%S秒}（{when}）</small>{esc(text)}</li>')
    if not items:
        return ""
    return f"""<div class="reconsider"><h4>{esc(QUESTION)}</h4><ul>{"".join(items)}</ul>
    <small>「次の確認」とは別に、相手に答えた条件です。弱点の反転は比較の向きだけを点検します。
    意見が実際に変わったかは未確認です。寄り付き以降の回答は事前の予測に含めません。</small></div>"""
