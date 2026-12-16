"""議論の前に気付いた点が最終的に重視されなくても、出所と確認先を残す。"""
from __future__ import annotations

from html import escape as esc

from team_elements import table
import team_exchange as ex
import team_dialogue
from team_signals import ITEMS
import team_synthesis


def extract(first, study, dialogue):
    if study["state"] == "not_applicable" and dialogue["state"] == "not_applicable":
        return {}
    if study["state"] != "complete" or dialogue["state"] != "complete":
        raise ValueError("議論前後を比較できません")
    if not first["complete"]:
        raise ValueError("最初の議論が未完了です")
    origin = first["rows"]
    result = {}
    for label, topic in study["topics"].items():
        record = origin[label]
        if topic["強気"] != record["強気"] or record["強気"] == ex.SKIP:
            raise ValueError("元の主張と対象が一致しません")
        bear = record["弱気"]
        selected = {k: {} for k in topic["論点"]}
        for actor in team_synthesis.MODELS:
            choices = study["rows"][actor][label]["重視する懸念"]["values"]
            if len(choices) != 4 or not set(choices) <= set(selected) | {ex.SKIP}:
                raise ValueError("登録した論点にない評価です")
            for key, group in selected.items():
                group[actor] = [k == key for k in choices]
        issues = {}
        for key, actors in selected.items():
            name = label + "_" + key
            before = any(any(choices[:2]) for choices in actors.values())
            after = any(any(choices[2:]) for choices in actors.values())
            response = dialogue["rounds"]["response"][name]["応答"]
            role = ITEMS[key][0]
            expert = record["専門"].get(role)
            if key == bear[ex.FOCUS]:
                entry = "主な反証"
            elif key in bear.values():
                entry = "ほかの指摘"
            else:
                entry = "未選択"
            issues[key] = dict(entry=entry, before=before, after=after, choices=actors,
                               observation=topic["根拠資料"][key], check=topic["論点"][key],
                               specialist=expert["見方"] if expert and expert["根拠"] == key else None,
                               response=response, effect=dialogue["rounds"]["after"][name]["影響"])
        result[label] = issues
    return result


def summary(items):
    data = [list(issues.values()) for issues in items]
    return dict(companies=len(data), issues=sum(len(group) for group in data),
                extra=sum(any(r["before"] and r["entry"] != "主な反証" for r in group) for group in data),
                omitted=sum(any(r["before"] and r["entry"] == "未選択" for r in group) for group in data),
                faded=sum(r["before"] and not r["after"] for group in data for r in group))

def findings(items):
    stats = summary(items)
    if not stats["companies"]:
        return ""
    return f"""<div class="rail"><h3>議論で優先しなくなった懸念</h3>
    <p>対象の延べ{stats["companies"]}件中、弱気が初回に挙げなかった懸念を資料だけの検討で取り上げたのは
    <b>{stats["omitted"]}件</b>です。確認した{stats["issues"]}論点のうち、議論の前に重視され、
    議論の後はどの回答でも最優先に挙がらなかったものは<b>{stats["faded"]}件</b>です。</p>
    <small>同じ強気の主張を固定し、仮条件と他の役の見方を除いた観測から先に確認しました。
    両モデルと両順のいずれかで重視された懸念を残しています。最優先から外れても、解消したとは限りません。</small></div>"""


def selected(actors, start):
    names = []
    for actor, title in zip(team_synthesis.MODELS, ("A", "B"), strict=True):
        one, two = actors[actor][start:start+2]
        if one or two:
            order = "両順" if one and two else ("通常順" if one else "逆順")
            names.append(f"{title} {order}")
    return "<br>".join(names) if names else "選択なし"


def response(item):
    text = item["response"]
    if text.startswith(team_dialogue.REPLY):
        label = ITEMS[text.removeprefix(team_dialogue.REPLY)][1]
        text = f"影響は限定的と反論（{label}）"
    return esc(text) + "<small>弱気の再判定　" + esc(item["effect"]) + "</small>"


def company(issues, *, title="議論前後の懸念と確認先"):
    if not issues:
        return ""
    lines = []
    for row in issues.values():
        standing = "専門担当　" + esc(row["specialist"] or "選択なし")
        reading = standing + " ／ 弱気　" + row["entry"]
        legend = "<small>優先から外れた</small>" if row["before"] and not row["after"] else ""
        lines.append([esc(row["observation"]) + "<small>" + reading + "</small>",
                      selected(row["choices"], 0), selected(row["choices"], 2) + legend,
                      response(row), esc(row["check"])])
    return ('<details><summary>' + esc(title) + '</summary>'
            + table(["観測と初回の指摘", "対話前に重視", "対話後に重視", "強気の再応答", "次の確認"], lines)
            + '<small>重視した懸念は各回答につき1つまたは留保。回数を票として扱いません。'
            '強気と弱気の応答は追加の対話で、確認事項は資料からプログラムが付けました。</small></details>')
