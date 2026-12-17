"""主な反証について、誰が何を聞き、相手がどう答えたかを本人用に表示する。"""
from __future__ import annotations

from html import escape as esc

from swing.forward import digest
from team_deliberation_live_view import time_label
from team_elements import table
import team_exchange as ex
from team_forward import stamp
import team_question_followup as follow
import team_reply_questions as trial

ROLES = dict(original="強気役", peer="弱気役")
STEPS = ("独立に検討", "同じ依頼を反復", "選択肢を逆順に", "相手の問いに回答",
         "自分の回答を再検討", "相手からの答えも確認")


def stance(entry, subject):
    text = entry["見方"]
    if not text.startswith(trial.DEFEND):
        return esc(text)
    support = text.removeprefix(trial.DEFEND)
    return "懸念の重みを下げる　"+esc(subject["反論候補"][support])


def pair(actor, other, label, subject, records):
    def answers(who):
        return [records[s][who][label] for s in trial.STAGES]

    mine, theirs = answers(actor), answers(other)
    initial, repeated, reverse, _, rechecked, final = mine
    ask, response = initial["相手への問い"], theirs[3]["問いへの回答"]
    if response not in trial.QUESTIONS[ask]:
        raise ValueError("相手の回答と自分の問いが一致しません")
    stability = []
    for field in ("見方", "相手への問い"):
        if initial[field] != repeated[field]:
            stability.append("同文で"+field+"に差")
        if initial[field] != reverse[field]:
            stability.append("逆順で"+field+"に差")
    note = "、".join(stability) or "当初・同文・逆順で見方と問いが一致"
    if initial["見方"] != repeated["見方"]:
        note += "。同じ質問でも見方が安定していません"
    different = [k for k in ("見方", "残る問題", "次の確認") if rechecked[k] != final[k]]
    comparison = ("・".join(different)+"に差") if different else "3項目とも同じ"
    rows = [[name, stance(step, subject), esc(step["残る問題"]), esc(step["次の確認"])]
            for name, step in zip(STEPS, mine, strict=True)]
    return f"""<div class="pane" data-role="{actor}">
    <small>{ROLES[actor]}から{ROLES[other]}への問い</small>
    <p><b>{esc(ask)}</b></p><p>{ROLES[other]}の答え　{esc(response)}</p>
    <h4>{ROLES[actor]}が答えを読んだ後</h4>
    <p>{stance(final, subject)}</p>
    <p>残る問題　{esc(final["残る問題"])}<br>次の確認　{esc(final["次の確認"])}</p>
    <small>自分の回答だけで再検討した場合と比べて{comparison}。{note}。</small>
    </div>""", rows


def discussion(label, entry, case, subject, records):
    left, right = entry["claim"], entry["focus"]
    if (subject["主張"] != {left: ex.observation(case, left)} or
            subject["指摘"] != {right: ex.observation(case, right)}):
        raise ValueError("第4版の主張や弱点が一致しません")
    panes, detail = [], []
    for actor, other in (("original", "peer"), ("peer", "original")):
        pane, rows = pair(actor, other, label, subject, records)
        panes.append(pane)
        detail.append("<h4>"+ROLES[actor]+"</h4>"+table(["段階", "見方", "残る問題", "次の確認"], rows))
    support = "、".join(esc(v) for v in subject["反論候補"].values()) or "該当なし"
    exclude = ("高値突破から分かる「終値が25日線を上回る」は反論候補に含めていません。"
               if entry["eligible"] else "")
    original = esc(entry["initial"])
    if entry["support"] != ex.SKIP:
        original += "（"+esc(ex.observation(case, entry["support"]))+"）"
    earlier = entry["reply"]
    if entry["alternative"] != ex.SKIP:
        earlier = "影響は限定的（"+ex.observation(case, entry["alternative"])+"）"
    return f"""<section id="questions-{label}" class="mutual">
    <h3>両役が互いに確かめたこと</h3><small>第4版での別の検査。記載は選択式の問いと答えです。</small>
    <p><b>主張</b>　{esc(subject["主張"][left])}<br><b>弱点</b>　{esc(subject["指摘"][right])}</p>
    <p>反論に使える材料　{support}</p><small>{exclude}</small><div class="grid">{"".join(panes)}</div>
    <p>主張を見直す条件　{esc(subject["見直す条件"])}<br>弱点を確かめるには　{esc(subject["弱点の再確認"])}</p>
    <details><summary>元の応答と、両役の見方の変化を確認する</summary>
    <p>同じ第4版での元の再応答は「{original}」、全論点を検討したときは「{esc(earlier)}」。
    相互質問ではどちらも先に見せていません。</p>{"".join(detail)}
    <small>同文・逆順の回答は相手に渡しません。最後に加えたのは、最初の自分の問いへの相手の回答だけです。
    差があっても、対話の効果やその後の利益はこの比較だけでは決まりません。</small></details></section>"""


def verify(spec, subjects, result, reference, reg, record, now):
    day = reg["date"]
    expected = "live" if "frozen_at" in record else "supplement"
    if (spec["mode"] != reference["mode"] or spec["mode"] != expected or spec["date"] != day
            or reference["date"] != day or spec["source"] != record["source"]
            or spec["models"] != record["models"] or spec["subjects"] != digest(subjects)
            or spec["baseline"] != digest(reference) or reg["checksum"] != record["registration"]):
        raise ValueError("資料の版・登録と相互質問が一致しません")
    before = reg["initial"]["rows"]
    rows = reference["daily"][day]["rows"]
    if (rows.keys() != before.keys()
            or any(v["code"] != before[k]["code"] for k, v in rows.items())
            or subjects.keys() != {k for k, v in rows.items() if v["status"] == "compared"}):
        raise ValueError("相互質問の対象会社が一致しません")
    if not subjects:
        if result["state"] != "not_applicable":
            raise ValueError("対象外の相互質問が実行されています")
        return "相互質問は対象なし"
    return steps_for(spec, subjects, result, stamp(record.get("frozen_at", record["finished"])), now)


def steps_for(spec, subjects, result, last, now):
    if (result["state"] != "complete" or result["protocol"] != digest(spec)
            or result["date"] != spec["date"] or len(result["logs"]) != trial.LIMIT):
        raise ValueError("相互質問が完了していません")
    steps = [(s, a) for s in trial.STAGES for a in trial.ACTORS]
    records = result["rounds"]
    for (stage, actor), log in zip(steps, result["logs"], strict=True):
        start, end = stamp(log["started"]), stamp(log["finished"])
        if ((stage, actor) != (log["name"], log["actor"]) or log["status"] != "completed"
                or not last <= start <= end <= now or set(records[stage][actor]) != set(subjects)
                or log["request"] != digest(trial.job(subjects, stage, actor, records))):
            raise ValueError("相互質問の発言・担当・時系列が一致しません")
        last = end
    return ("相互質問　"+time_label(result["logs"][0]["started"])+" 〜 "+
            time_label(result["logs"][-1]["finished"])+f"　計{len(steps)}回。事前登録には含みません")


def display(args, bundle, cases, now, compare=None, markets=None):
    if not getattr(args, "mutual", False) and compare is None:
        return {}, ""
    _, reg, record, _, _ = bundle
    source = trial.prepare(args)
    _, _, packets, reference = source
    spec, subjects = packets[reg["date"]]
    result, fresh = trial.conduct(source)
    if fresh or set(cases) != set(reg["initial"]["rows"]):
        raise ValueError("保存済みの全社の回答が必要です")
    when = verify(spec, subjects, result, reference, reg, record, now)
    sections = {}
    for k, entry in reference["daily"][reg["date"]]["rows"].items():
        if k in subjects:
            sections[k] = discussion(k, entry, cases[k], subjects[k], result["rounds"])
        else:
            why = "強気の主張なし" if entry["status"] == "no_claim" else "主な反証を留保"
            sections[k] = f'<p class="muted">第4版で{why}のため、相互質問は対象外です。</p>'
    extra, supplemented = {}, None
    if compare is not None:
        extra, ended, supplemented = compare(args, source, result, now)
        for k, body in extra.items():
            sections[k] += body
        when += "。" + ended
    if markets is not None:
        for k, topic in subjects.items():
            rows = reference["daily"][reg["date"]]["rows"]
            later = supplemented if k in extra else None
            sections[k] += follow.display(bundle, markets, k, rows[k], topic, result, later)
    return sections, when
