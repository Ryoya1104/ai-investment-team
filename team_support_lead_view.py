"""反論を訂正した会社別に統括の答えと判断材料を比較する。新規依頼なし。"""
from __future__ import annotations

from html import escape as esc

from swing.forward import digest
import team_deliberation_live_view as live
from team_elements import evidence, table, tag
import team_support_lead as lead

ARMS = dict(zip(lead.ARMS, ("通常順", "同文で再試行", "選択肢を逆順"), strict=True))
MEANING = dict(before_varies="変更前から回答に差", after_varies="修正後の3回で差",
               edits_differ="修正の内容で差", same="全て同じ", changed="修正前後で一貫して変化")


def priority_scope(group):
    """当時の回答欄を復元し、選択できなかった場合を区別する。"""
    choices = []

    def observe(job):
        choices.extend(job["schema"]["properties"]["優先"]["enum"])
        return "{}"

    proof = lead.debate.materials(group["team"], group["topics"], group["rounds"], lead.ARMS[0])
    lead.ex.appraisal(group["cases"], observe, proof, guidance=lead.debate.TIMING)
    if not choices or choices[-1] != lead.ex.SKIP:
        raise ValueError("優先の選択肢を確認できません")
    if len(choices) == 1:
        if all(case["gate"] == "unknown_schedule" for case in group["cases"].values()):
            return "当時の決算予定が全社未確認のため、優先で選べたのは留保だけです。"
        return "仮条件やリスク確認で対象が残らず、優先で選べたのは留保だけです。"
    return f"優先は{len(choices)-1}社と留保から選択できます。"


def readings(group, edits, names, who):
    rows = []
    for stage, answers in [("before", group["baseline"]), *edits.items()]:
        if stage == "before":
            change = "元の全論点"
        elif len(edits) == 1:
            change = "修正後（両順共通）"
        else:
            change = "修正後（" + ("通常順" if stage == "filtered" else "逆順") + "の反論）"
        for key, title in ARMS.items():
            result = answers[key]
            row = result["rows"][who]
            priority = result["priority"]
            target = "優先なし" if priority == lead.ex.SKIP else esc(names[priority]["name"])
            rows.append([change, title, esc(row["評価"]), evidence(group["cases"][who], row["根拠"]), target])
    return table(["統括に見せた議論", "統括の試行", "見方", "根拠", "全社からの優先"], rows)


def panel(group, record, names, label):
    if set(group["cases"]) != set(names):
        raise ValueError("比較に含む会社が異なります")
    edits = record["changes"][label]
    issues = next(iter(group["variants"][label].values()))
    n = len(issues)
    rows, priority = lead.fields(group, edits)
    case = rows[label]
    same = ("強気と弱気の修正内容は両順で同じだったため、1組だけを提示しました。"
            if len(edits) == 1 else "強気と弱気の修正内容に違いがあり、2組とも提示しました。")
    others = []
    for other, facts in rows.items():
        if other == label:
            continue
        head = (esc(names[other]["name"])+"　見方は"+MEANING[facts["評価"]]
                +"、根拠は"+MEANING[facts["根拠"]])
        others.append(f"<details><summary>{head}</summary>{readings(group, edits, names, other)}</details>")
    also = ("<h4>議論を修正しなかった会社</h4><p>資料が同じ会社の回答にも揺れが出る可能性があります。</p>"
            +"".join(others)) if others else ""
    keys = [k for k in record["logs"] if k["name"].startswith(label+"_")]
    if len(keys) != len(edits)*len(ARMS) or any(k["actor"] != "original" for k in keys):
        raise ValueError("統括の依頼と候補が一致しません")
    stamp = live.time_label(keys[0]["started"])+" 〜 "+live.time_label(keys[-1]["finished"])
    return f"""<h3>反論を直すと統括は判断を変えたか</h3>
    <p>{tag("見方　"+MEANING[case["評価"]])} {tag("根拠　"+MEANING[case["根拠"]])}
    {tag("優先　"+MEANING[priority])}</p>
    <p>この会社の重複した{n}論点の強気の応答と、それを読んだ弱気の再判定だけを修正。{same}
    上の「同文で再試行」は強気・弱気の回答の比較です。下は統括への質問を繰り返した結果です。</p>
    <p>{priority_scope(group)}</p>
    {readings(group, edits, names, label)}
    <small>統括は変更前の3回を再利用。追加{len(keys)}回、指定 {esc(lead.debate.MODELS[0])}、
    {stamp}（日本時間）。優先は全社の比較で、当初の登録は維持します。</small>{also}"""


def compare(bundle, tested):
    _, _, samples, prior, excluded = bundle
    results, n = lead.conduct(bundle)
    if n or set(tested) != set(samples):
        raise ValueError("保存済みの日別の結果が必要です")
    totals = lead.summarize(samples, results)
    notes = {}
    for day, (plan, group) in samples.items():
        if plan["checked"] != digest(tested[day]) or plan["date"] != day:
            raise ValueError("根拠の再検査と統括の入力が一致しません")
        for key in excluded.get(day, []):
            label = key.split("_")[0]
            notes[day, label] = ("<h3>修正した反論の統括への提示は保留</h3>"
                                 "<p>当日の弱気の応答を確認できず、統括に見せる内容がそろいませんでした。</p>")
        if group:
            for label in group["variants"]:
                if (day, label) in notes:
                    raise ValueError("保留と検査済みの会社が重なっています")
                notes[day, label] = panel(group, results[day], prior["daily"][day]["companies"], label)
    count = totals.get("companies", 0)
    held = len(notes)-count
    changed = totals.get("target_評価_changed", 0)
    same = totals.get("target_評価_same", 0)
    summary = f"""<h3>反論の修正後に統括が比較できた延べ{count}社　／　保留{held}社</h3>
    <p>全論点を見た統括の評価が、修正前後の全試行で同じだったのは{same}社、
    修正後に一貫して変わったのは{changed}社。残る{count-changed-same}社は、同文の再試行や順序、
    修正内容によって回答に差が出ました。少数の事後検査で、将来の利益を検証した数ではありません。</p>"""
    return notes, summary
