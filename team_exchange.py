"""出所別の反証と再応答。論点の選択と売買の可否を分離した研究用の比較。"""
from __future__ import annotations

import json
import re

from swing.dividends import unique
from team_signals import FLAGS, GAPS, ITEMS, describe, family

SKIP = "留保"
SCREENS = {"passed": "仮条件内", "outside_budget": "仮の予算外", "no_slot": "仮の空きなし",
           "no_exit": "仮の出口計算不可", "unknown_schedule": "決算予定未確認", "near_earnings": "決算が近い"}
ROLES = {
    "trend": "トレンド。終値・短期と長期の傾向・商いを照合する。",
    "breakout": "高値突破。高値の更新を終値で確認し、商いと引けの位置で裏付けを点検する。",
    "fundamental": "業績。増減と現金収支、予想と実績、比較可能性を区別する。",
    "news": "開示。発表の存在だけで方向を決めず、追加確認が必要な発表を選ぶ。",
    "rebound": "逆張り研究。平均線への接触と回復を区別。独立の推薦票にはしない。",
}
AGREE = ("支持材料", "懸念材料", "判断保留")
APPRAISE = ("追跡", "慎重", "判断保留")
FOCUS = "主な反証"
PRIMARY = ("T1", "T2", "T3", "T4", "B1", "F1", "F2", "F3", "F4")
# 弱点に答え得る別の観測。事実が相殺されるわけではない。
ANSWERS = {
    "T1": ("T3", "T4", "B1"), "T2": ("T1", "T3"), "T3": ("T1", "T4"),
    "T4": ("T2", "T3"), "T5": ("B2",), "B1": ("B2", "B3"),
    "B2": ("T5",), "B3": ("B1",), "F1": ("F2",), "F2": ("F1", "F3", "F4"),
    "F3": ("F2",), "F4": ("F2",),
}
CHECKS = {
    "T1": "終値が25日線以下に戻る", "T2": "25日線が75日線以下になる",
    "T3": "25日線の5日変化がプラスでなくなる", "T4": "75日線の20日変化がプラスでなくなる",
    "B1": "終値が今回突破した高値以下に戻る", "F1": "次の比較可能な実績で増収が続かない",
    "F2": "次の比較可能な実績で営業増益が続かない", "F3": "次の開示で営業CFが正でなくなる",
    "F4": "次の同じ通期予想で営業利益が下方修正される",
}


def must_defer_rebound(signs):
    # 接触はなく、懸念に使えるマイナスの観測もない。既存の検査で通る見方は保留だけ。
    return signs.get("R1") == 0 and signs.get("R2") in (0, 1)


def public_cases(rows, *, include_flat=False, defer_rebound=False):
    """手元の表示名・日付・数値・自由文を依頼へコピーしない。"""
    result = {}
    for label, row in sorted(rows.items()):
        if not re.fullmatch("S[0-9]{2}", label):
            raise ValueError("候補の記号が不正です")
        record = row["research"]
        signs, missing = record["signals"], record["missing"]
        for key, sign in signs.items():
            describe(key, sign)
        prepared = {ITEMS[k][0] for k in signs}
        if (set(missing) & prepared or set(missing) | prepared != set(ROLES)
                or not set(missing.values()) <= GAPS.keys() or not signs
                or record["screen"]["status"] not in SCREENS):
            raise ValueError("担当または仮条件の記録が不正です")
        result[label] = dict(signs={k: signs[k] for k in ITEMS if k in signs}, missing=dict(missing),
                             gate=record["screen"]["status"])
        if include_flat and "T5" in signs:
            result[label]["include_flat"] = True
        if defer_rebound and must_defer_rebound(signs):
            result[label]["defer_rebound"] = True
    return result


def financial_cases(cases, notes):
    """明示できる指標と当初の注記だけを追加する。会社名や資料の自由記述は使用しない。"""
    if set(notes) != {k for k, v in cases.items() if "F5" in v["signs"]}:
        raise ValueError("注記の対象が一致しません")
    result = {}
    for label, case in cases.items():
        row = result[label] = case.copy()
        if "F4" in case["signs"]:
            row["forecast"] = True
        if label in notes:
            flags = notes[label]
            if (not isinstance(flags, list) or not flags or any(k not in FLAGS for k in flags)
                    or len(flags) != len(set(flags))):
                raise ValueError("照合された決算注記が必要です")
            row["notes"] = list(flags)
    return result


def observation(case, k):
    word = describe(k, case["signs"][k], include_flat=case.get("include_flat", False),
                    forecast=case.get("forecast", False))
    if k == "F5" and case.get("notes"):
        return "比較上の注意　" + "・".join(FLAGS[key] for key in case["notes"]) + "。増減への寄与は不明"
    return word


def observations(case, role=None):
    return {k: observation(case, k) for k in case["signs"] if role is None or ITEMS[k][0] == role}


def positives(case):
    return [k for k in PRIMARY if case["signs"].get(k) == 1]


def objections(case):
    return [k for k, v in case["signs"].items() if k in ANSWERS and v < 0]


def decision_basis(case, side):
    return {APPRAISE[0]: positives(case), APPRAISE[1]: objections(case),
            APPRAISE[2]: [*observations(case), SKIP]}[side]


# 後日取得した決算を公表時刻で絞る試験だけで使用する。要約を自由記述で渡さない。
COMPARISON_GAPS = {
    "basis_changed": "前年と連結・単体の区分または会計基準が異なり比較不可",
    "restated": "遡及修正があり前年との比較を保留",
    "ambiguous": "同時刻の発表が複数あり比較を保留",
    "no_statement": "比較する決算短信を確認できない",
    "missing_amounts": "実績の金額を確認できない",
    "invalid_prior": "前年の比較資料に不備",
    "invalid_statement": "当期の決算資料を照合できない",
}


def pack(case):
    gaps = {k: GAPS[v] for k, v in case["missing"].items()}
    if case.get("comparison_gap"):
        if "fundamental" not in gaps:
            raise ValueError("比較できない業績と比較値が混在しています")
        gaps["fundamental"] = COMPARISON_GAPS[case["comparison_gap"]]
    return dict(比較=observations(case), 不足=gaps, 仮条件=SCREENS[case["gate"]])


def fields(options):
    return dict(type="object", properties=options, required=list(options), additionalProperties=False)


def job(name, instruction, records, choices, priorities=None, reverse=False):
    schema = {}
    for label, options in choices.items():
        schema[label] = fields({field: dict(type="string", enum=list(reversed(seq)) if reverse else list(seq))
                                for field, seq in options.items()})
    if priorities is not None:
        schema["優先"] = dict(type="string", enum=[*priorities, SKIP])
    data = json.dumps(records, ensure_ascii=False, separators=(",", ":"))
    options = {label: {k: v["enum"] for k, v in item["properties"].items()}
               for label, item in schema.items() if label != "優先"}
    if priorities is not None:
        options["優先"] = schema["優先"]["enum"]
    prompt = ("日本株の数週間の上昇仮説を検討する研究用の分類問題。資料の範囲だけで各社を個別に扱う。"
              "外部知識、検索、ツール利用、ファイル操作、売買指示は禁止。"
              "T・B・Rは同じ日足、F・Nは同じ決算群。項目数や担当の多数決で決めない。"
              "Rは研究用。出来高、開示の存在、未確認や不足だけでは上昇・下落を断定できない。"
              "F5は比較への注意。意見の一致にこだわらず、裏付けが弱ければ保留できる。"
              + instruction + "\n資料 " + data + "\n選択肢から各1つを選びJSONのみで返す。"
              + json.dumps(options, ensure_ascii=False, separators=(",", ":")))
    return dict(name=name, prompt=prompt, schema=fields(schema))


def parsed(request, text):
    schema = request["schema"]["properties"]
    try:
        raw = json.loads(text, object_pairs_hook=unique)
        if not isinstance(raw, dict) or not raw.keys() <= schema.keys():
            return {}
    except (ValueError, TypeError, RecursionError):
        return {}
    valid = {}
    for key, spec in schema.items():
        item = raw.get(key)
        if key == "優先":
            if item in spec["enum"]:
                valid[key] = item
        elif (isinstance(item, dict) and item.keys() == spec["properties"].keys()
              and all(v in spec["properties"][k]["enum"] for k, v in item.items())):
            valid[key] = item
    return valid


def batch(call, name, instruction, records, choices, priorities=None, reverse=False):
    if not records:
        return {}
    req = job(name, instruction, records, choices, priorities, reverse)
    return parsed(req, call(req))


def specialists(cases, call):
    views = {label: {} for label in cases}
    for role, guide in ROLES.items():
        if role == "rebound":
            for label, case in cases.items():
                if case.get("defer_rebound"):
                    if not must_defer_rebound(case["signs"]) or role in case["missing"]:
                        raise ValueError("接触なしの機械保留が資料と一致しません")
                    views[label][role] = {"根拠": "R1", "見方": AGREE[-1]}
        inputs = {label: observations(case, role) for label, case in cases.items()
                  if role not in case["missing"] and role not in views[label]}
        opts = {}
        for label, values in inputs.items():
            if role == "news":
                opts[label] = {"根拠": list(values), "見方": ["本文要確認"]}
            else:
                opts[label] = {"根拠": list(values), "見方": AGREE}
        answers = batch(call, role, guide + " 最重要項目を一つ選び、比較の方向と矛盾する見方は避ける。"
                        "高値未更新なら突破支持としない。平均線への接触なしなら反発支持としない。", inputs, opts)
        for label, answer in answers.items():
            sign = cases[label]["signs"][answer["根拠"]]
            view = answer["見方"]
            if ((view == AGREE[0] and (sign <= 0 or role == "breakout" and cases[label]["signs"].get("B1") != 1
                                       or role == "rebound" and cases[label]["signs"].get("R1") != 1))
                    or view == AGREE[1] and sign >= 0):
                continue
            views[label][role] = answer
    return views


def challenge(cases, prior, call, *, split=True, reverse=False):
    """同じ強気発言を固定して、出所別の検討と選択順を比較できる。"""
    options, data = {}, {}
    for label, before in prior.items():
        case = cases[label]
        if before["強気"] == SKIP:
            continue
        keys = objections(case)
        options[label] = {FOCUS: [*keys, SKIP]}
        if split:
            options[label] = {group: [*(k for k in keys if family(k) == group), SKIP]
                              for group in ("日足", "決算")} | options[label]
        data[label] = dict(**pack(case), **before)
    instruction = ("弱気。直前の強気仮説が続かないと考える最も有力な弱点を選ぶ。更新未達は突破の裏付け不足であり、"
                   "下落の確証ではない。反証が弱ければ留保。")
    if split:
        instruction += "日足と決算を別々に検討し、各1件または留保。主な反証は、その2つから最も重要な1つ。両方留保なら留保。"
    name = ("bear" if split else "flat") + ("_reversed" if reverse else "")
    answers = batch(call, name, instruction, data, options, reverse=reverse)
    if not split:
        return answers
    return {label: a for label, a in answers.items()
            if a[FOCUS] in ({a["日足"], a["決算"]} - {SKIP} or {SKIP})}

def reply(cases, prior, bears, call):
    options, data = {}, {}
    for label, bear in bears.items():
        key = bear[FOCUS]
        if key == SKIP:
            continue
        case, claim = cases[label], prior[label]["強気"]
        reasons = [k for k in ANSWERS[key] if k != claim and case["signs"].get(k) == 1]
        options[label] = {"応答": ["反証を受容", "未解決", *(["仮説維持"] if reasons else [])],
                          "追加根拠": [*reasons, SKIP]}
        data[label] = dict(**pack(case), **prior[label], 弱気=bear, 応答対象=key)
    answers = batch(call, "reply", "強気の再応答。主な反証に直接答える。他の事実が反証の重みを下げるときに限り"
                    "仮説維持とし、提示された別の根拠を必ず選ぶ。反証を受容または未解決の場合は追加根拠を留保。",
                    data, options)
    return {label: {**a, "応答対象": bears[label][FOCUS]} for label, a in answers.items()
            if (a["応答"] == "仮説維持") == (a["追加根拠"] != SKIP)}


def risk_review(cases, debate, call, *, reverse=False):
    data = {label: dict(**pack(cases[label]), **row) for label, row in debate.items()}
    choices = {label: {"確認": ["要確認", "追跡可"] if cases[label]["gate"] == "passed" else ["要確認"],
                       "注目": [*observations(cases[label]), "仮条件",
                              *(["資料不足"] if cases[label]["missing"] else [])]}
               for label in data}
    return batch(call, "risk", "リスク担当。仮条件が未確認か条件外なら要確認。最も重要なリスクの確認先を"
                 "注目に選ぶ。仮条件と資料に懸念が残らず研究上観察できる場合のみ追跡可。", data, choices, reverse=reverse)


def appraisal(cases, call, team=None, *, reverse=False, guidance=""):
    options, data, priorities = {}, {}, []
    for label, case in cases.items():
        if team is not None and label not in team:
            continue
        row = data[label] = pack(case)
        eligible = case["gate"] == "passed"
        if team is not None:
            row.update(team[label])
            eligible &= (row["リスク"]["確認"] == "追跡可" and row["強気"] != SKIP
                         and row.get("再応答", {}).get("応答") != "反証を受容")
        if eligible and positives(case):
            priorities.append(label)
        options[label] = {"評価": APPRAISE, "根拠": [*observations(case), SKIP]}
        row.update(追跡の根拠候補=positives(case), 慎重の根拠候補=objections(case))
    title = "単独で評価。" if team is None else "統括。各仮説と反証、再応答、未解決点、リスクを比較する。"
    answers = batch(call, "single" if team is None else "lead", title +
                    "仮条件と別に各社の見方を記録。追跡・慎重の各評価なら対応する根拠候補から一つ、"
                    "判断保留なら任意の根拠か留保。優先は候補中で評価が追跡の1社、または留保。"
                    "条件外の会社を優先に選ばない。" + guidance, data, options, priorities, reverse=reverse)
    choice = answers.pop("優先", None)
    valid = {label: a for label, a in answers.items() if a["根拠"] in decision_basis(cases[label], a["評価"])}
    if len(valid) != len(cases) or (choice != SKIP and valid.get(choice, {}).get("評価") != APPRAISE[0]):
        choice = None
    return dict(rows=valid, priority=choice)


def review(cases, call, *, probe=False):
    single = appraisal(cases, call)
    views = specialists(cases, call)
    ready = {label: case for label, case in cases.items()
             if set(views[label]) | set(case["missing"]) == set(ROLES)}
    inputs = {label: dict(**pack(c), 専門=views[label]) for label, c in ready.items()}
    choices = {label: {"強気": [*positives(c), SKIP]} for label, c in ready.items()}
    bulls = batch(call, "bull", "強気。数週間の上昇を支え得る最も強い観測を一つ選ぶ。"
                  "根拠が不十分な場合は留保。仮条件に関係なく仮説を検討する。", inputs, choices)
    prior = {label: dict(専門=views[label], 強気=a["強気"], 見直す条件=CHECKS.get(a["強気"], SKIP))
             for label, a in bulls.items()}
    bears = challenge(cases, prior, call)
    probes = {}
    if probe:
        for split, rev in ((True, True), (False, False), (False, True)):
            key = ("bear" if split else "flat") + ("_reversed" if rev else "")
            probes[key] = challenge(cases, prior, call, split=split, reverse=rev)
    replies = reply(cases, prior, bears, call)
    debate = {}
    for label, before in prior.items():
        row = dict(before)
        if before["強気"] != SKIP:
            if label not in bears:
                continue
            row["弱気"] = bears[label]
            if bears[label][FOCUS] != SKIP:
                if label not in replies:
                    continue
                row["再応答"] = replies[label]
        debate[label] = row
    risk = risk_review(cases, debate, call)
    team = {label: dict(**debate[label], リスク=a) for label, a in risk.items()}
    lead = appraisal(cases, call, team)
    result = {}
    for label in cases:
        result[label] = {"専門": views[label], "強気": bulls.get(label, {}).get("強気"),
                         "弱気": bears.get(label), "再応答": replies.get(label), "リスク": risk.get(label),
                         "単独": single["rows"].get(label), "統括": lead["rows"].get(label)}
    return dict(rows=result, single=single["priority"], lead=lead["priority"], probes=probes,
                complete=bool(cases) and None not in (single["priority"], lead["priority"]))


def stability(cases, result):
    """反証の選択肢がない例、回答不備と実質的に比較できる例を分ける。"""
    base = {label: row["弱気"] for label, row in result["rows"].items() if row["強気"] not in (None, SKIP)}
    probes = result["probes"]
    if not probes:
        return {}
    summary = {}
    for name, normal in (("bear", base), ("flat", probes["flat"])):
        changed, details, held, incomplete = [], [], [], []
        compared, forced = [], []
        other = probes[name + "_reversed"]
        for label in base:
            first, second = normal.get(label), other.get(label)
            if not first or not second:
                incomplete.append(label)
                continue
            if not objections(cases[label]):
                forced.append(label)
                continue
            compared.append(label)
            if first[FOCUS] != second[FOCUS]:
                changed.append(label)
            if first != second:
                details.append(label)
            if SKIP in (first[FOCUS], second[FOCUS]):
                held.append(label)
        summary[name] = dict(compared=compared, focus_changed=changed, any_changed=details, held=held,
                             incomplete=incomplete, no_alternative=forced)
    return summary
