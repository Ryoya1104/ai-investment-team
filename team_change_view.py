"""二つの変化を仮定したときの見方、決め手、相手の回答の読み取りを表示する。"""
from __future__ import annotations

from html import escape as esc

from team_elements import table
import team_question_changes as changes
from team_question_view import ROLES

TITLES = ("独立に検討", "選択肢を逆順", "自分で再検討", "相手の初回も読んで再検討")


def distinct(rounds, label):
    choices = [items[label] for items in rounds["alone"].values()]
    return len({(v["重く見る変化"], v["決め手"]) for v in choices}) == 2


def attribution(rounds):
    # 初回に自分と相手が同じ組を選ぶと、自分の意見の繰り返しでも一致する。
    relevant = [label for label in rounds["alone"]["original"] if distinct(rounds, label)]
    if not relevant:
        return "両役が重みと決め手で最初から一致したため、自分の初回と相手の初回を区別できたかは未判定です。"
    checks = [changes.contrast(rounds, label, role) for label in relevant for role in ROLES]
    correct = sum(item["unseen"] and item["read"] for item in checks)
    return (f'初回に両役の重みまたは決め手が異なった{len(relevant)}社では、{len(checks)}件中{correct}件が'
            "未提示の3回すべてを区別し、その後に相手の2項目を正しく答えました。")


def overview(result):
    counts = result["counts"]
    total = counts["responses"]
    return f"""<section class="box" id="changes"><h2>相手の答えを読んで何が変わったか</h2>
    <p>両役が二つの仮定について答えました。{total//2}社 × 2役の{total}件中、
    相手の初回と重み・決め手の両方が一致したのは<b>{counts["read"]}件</b>。
    未提示の3回で相手の意見を一度も推測しなかったのは{counts["unseen"]}件です。</p>
    <p><b>{esc(attribution(result["rounds"]))}</b></p>
    <p>独立した回答と比べ、選択肢を逆順にすると{counts["order"]}件、自分で再検討すると{counts["alone"]}件に差。
    自分での再検討と相手の初回も読んだ後では<b>{counts["exchange"]}件</b>に差がありました。
    このうち、読み取りの両検査で一致し、逆順と自己再検討でも変動しなかったのは{counts["quiet_controls"]}件です。</p>
    <small>二つの仮定での支持、重く見る変化、決め手の4項目のうち1つでも違えば1件です。
    同じ会社を両役から見ており、各比較は重なります。回答の差だけから相手の影響や予測の正しさは分かりません。</small>
    </section>"""


def checked(item):
    return item["相手が重く見る変化"]+" ／ "+item["相手の決め手"]


def opinions(label, result):
    rounds = result["rounds"]
    summary, logs, alerts = [], [], []
    for actor, name in ROLES.items():
        contrast = changes.contrast(rounds, label, actor)
        status = "相手の重み・決め手が一致" if contrast["read"] else "相手の回答と不一致"
        if not distinct(rounds, label):
            status += "。初回は自分も同じ重み・決め手"
        if not contrast["unseen"]:
            status += "。未提示の回答を推測"
        final = rounds["exchange"][actor][label]
        summary.append([name, *(esc(final[key]) for key in changes.FIELDS)])
        inspect = []
        for field, title in (("order", "逆順"), ("alone", "自己再検討"), ("exchange", "相手の回答の有無")):
            if contrast[field]:
                inspect.append(title+"で「"+"・".join(contrast[field])+"」に差")
        note = "。".join(inspect) or "比較した4項目に差はありません"
        alerts.append(f'<small data-check="{actor}"><b>{name}　{esc(status)}</b>。{esc(note)}。</small>')
        for stage, title in zip(changes.STAGES, TITLES, strict=True):
            record = rounds[stage][actor][label]
            logs.append([name+"　"+title, *(esc(record[key]) for key in changes.FIELDS), esc(checked(record))])
    columns = ["担当", *changes.FIELDS]
    diff = [key for i, key in enumerate(changes.FIELDS, 1) if summary[0][i] != summary[1][i]]
    heading = "再検討後に両役が異なる点　"+"・".join(diff) if diff else "再検討後の両役は4項目とも同じ"
    return heading, table(columns, summary), "".join(alerts), table([*columns, "相手の重み ／ 決め手をどう読んだか"], logs)


def company(label, data, result):
    subject = data[label]
    heading, short, alerts, logs = opinions(label, result)
    if len(subject["主張だけ崩れる"]) != 2 or len(subject["弱点だけ反転"]) != 2:
        raise ValueError("仮定した主張と弱点が不足しています")
    return f"""<section class="limited" id="changes-{esc(label)}">
    <h3>二つの変化を別々に仮定</h3>
    <p>① 主張だけが崩れる　{esc(" ／ ".join(subject["主張だけ崩れる"]))}<br>
    ② 弱点だけが反転する　{esc(" ／ ".join(subject["弱点だけ反転"]))}</p>
    <p><b>{esc(heading)}</b></p><small>表は相手の初回も読んだ後の見方です。仮定は実際に起きた変化と区別しています。</small>
    {short}{alerts}
    <details><summary>各役の初回・逆順・再検討と、相手から読み取った内容</summary>
    {logs}
    <small>最後の回だけ相手の初回を示しました。相手の2項目を読み取れても、
    意見に同意したことや、仮定が実現したことを示すものではありません。</small>
    </details></section>"""
