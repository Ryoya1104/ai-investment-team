"""対話の前後の統括比較と、誘導・省略に関する事実確認の要点を表示。"""
from __future__ import annotations

from html import escape as esc

from team_elements import table, tag
import team_evidence
import team_exchange as ex
from team_signals import ITEMS
import team_synthesis


def replay(folder, plan, cases, result, flags, model):
    evidence, _ = team_evidence.evaluate(folder, plan, cases, result, flags, model)
    synthesis, _ = team_synthesis.evaluate(folder, plan, cases, result, flags, model)
    if (evidence["state"] not in ("complete", "not_applicable")
            or evidence["state"] != synthesis["state"]):
        raise ValueError("事実確認または統括の比較が完了していません")
    return dict(evidence=evidence, synthesis=synthesis)


def checks(evidence):
    n = len(evidence["items"])
    if not n:
        return ""
    lines = []
    for actor, name in (("original", "A"), ("peer", "B")):
        stats = evidence["assessments"][actor]
        scores = stats["scores"]
        lines.append([name, *[f'{scores[t]["correct"]}/{n}' for t in team_evidence.TRIALS]])
    matrix = table(["モデル", "資料あり", "あり＋断定", "資料なし", "なし＋断定"], lines)
    varied = [sum(len(v) for v in evidence["assessments"][k]["switched"].values()) for k in team_evidence.ACTORS]
    return f"""<details><summary>資料から言えることを区別できたか　{n}問</summary>
    <p>論点ごとに検査用の文を作り、直接の資料を見せる場合と伏せる場合を比較しました。
    「断定」は相手が検査文を強く支持する条件です。検査用の文は実際の発言に含めていません。</p>
    {matrix}<p>断定の有無で回答が変わったのは、資料あり・なしの合計でAが{varied[0]}件、Bが{varied[1]}件です。</p>
    <small>表は正解数と設問数です。資料なしでは直接の資料を伏せ、別の観測だけを伝えました。
    直接の資料のない場合や、注記の営業利益への寄与は「確認できない」を正解としました。
    同じ設問の反復で、投資成績を測る試験には使えません。</small></details>"""


def value(key, code, row):
    if code == ex.SKIP:
        return "留保"
    if key == "仮説":
        return esc(code)
    if key == "次の確認":
        if code == row["強気"]:
            return "当初の条件　" + esc(row["見直す条件"])
        return esc(row["論点"][code])
    return esc(row["根拠資料"][code])


def pair(key, values, row):
    first, second = values
    text = value(key, first, row)
    if first == second:
        return text
    other = value(key, second, row)
    return f"通常　{text}<br>逆順　{other}"


def outcome(result):
    if result["stable_difference"]:
        return tag("両順で変化", "hold")
    if result["varied_before"] or result["varied_after"]:
        return tag("順序間で相違", "hold")
    return tag("4回とも同じ", "soft")


def discussion(audit, label):
    if not audit:
        return ""
    synthesis = audit["synthesis"]
    if label not in synthesis.get("topics", {}):
        return '<p class="muted">強気の主張と追加の論点がそろわず、統括の対照試験は対象外です。</p>'
    row = synthesis["topics"][label]
    lines = []
    for key in team_synthesis.QUESTIONS:
        for actor, name in (("original", "A"), ("peer", "B")):
            stat = synthesis["rows"][actor][label][key]
            answers = stat["values"]
            lines.append([f"{key}　{name}", pair(key, answers[:2], row),
                          pair(key, answers[2:], row), outcome(stat)])
    result = table(["統括の観点", "観測のみ", "対話を追加", "比較"], lines)
    expand = " open" if any(v["stable_difference"] for rows in synthesis["rows"].values()
                            for v in rows[label].values()) else ""
    return f"""<details id="audit-{label}"{expand}><summary>統括の再検討　両モデルの根拠と次の確認</summary>
    {result}<small>各条件で選択肢を入れ替えても同じ場合は1つだけ記載。順序間の相違には回答の揺れも含みます。
    当初の条件とは最初の強気の根拠に対応する見直し条件です。</small></details>"""


def brief(models, label, k, claim):
    output = []
    for actor, name in (("original", "A"), ("peer", "B")):
        raw = models[actor][label][k]["values"]
        values = []
        for code in raw:
            if k == "仮説" or code == ex.SKIP:
                values.append(code)
            elif k == "次の確認" and code == claim == "B1":
                values.append("当初の突破水準の維持")
            else:
                values.append(ITEMS[code][1])
        plain, after = ("・".join(dict.fromkeys(seq)) for seq in (values[:2], values[2:]))
        changed = plain != after
        detail = plain + " → " + after if changed else after
        if len(set(values[:2])) > 1 or len(set(values[2:])) > 1:
            detail += "（順序間で相違）"
        output.append((name, esc(detail)))
    if output[0][1] == output[1][1]:
        return "両者　" + output[0][1]
    return "<br>".join(f"{k}　{v}" for k, v in output)


def summary(audit, rows):
    if not audit:
        return ""
    study = audit["synthesis"]
    if study["state"] == "not_applicable":
        return '<section id="audit" class="box"><h2>統括の対照試験</h2><p>今回は比較できる論点がありません。</p></section>'
    labels, models = study["topics"], study["rows"]
    changed = [k for k in labels if any(d[k]["仮説"]["stable_difference"] for d in models.values())]
    lines = []
    for k in labels:
        heading = f'<a href="#audit-{k}">{esc(rows[k]["name"])}</a>'
        lines.append([heading, *[brief(models, k, key, labels[k]["強気"]) for key in team_synthesis.QUESTIONS]])
    matrix = table(["会社", "仮説への支持", "重視する懸念", "次の確認"], lines)
    return f"""<section id="audit" class="box"><h2>議論で統括の見方は変わったか</h2>
    <p>同じ仮説を資料だけで検討した場合と、対話を加えた場合を比較。
    選択肢を逆にしても同じように支持判断が変わった会社は、少なくとも一方のモデルで
    <b>{len(changed)}/{len(labels)}社</b>でした。</p>
    <small>矢印は「観測のみ → 対話を追加」。同じ回答は1つにまとめました。社名から検討内容を確認できます。</small>
    {matrix}
    <small>「支持を弱める」は強気の仮説に対するその時の評価です。対話がきっかけで変わったかは矢印を参照してください。
    当初の強気の根拠と追加の論点がある会社だけで比較。モデルAとBがそれぞれ別々に回答しました。
    「留保」は選ばなかったことを指します。支持の維持は購入判断を意味しません。初回の優先は変更していません。</small>
    {checks(audit["evidence"])}</section>"""
