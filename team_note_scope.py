"""初回のAIに示した決算注記の粒度と、元資料で確かめた種類を区別する。"""
from html import escape as esc

import team_notes


def verify(case, details):
    flags = details["notes"]
    if (not isinstance(flags, list) or any(k not in team_notes.FLAGS for k in flags)
            or len(set(flags)) != len(flags)
            or "signs" in case and bool(flags) != ("F5" in case["signs"])
            or "notes" in case and (not flags or case["notes"] != flags)):
        raise ValueError("初回の資料で確認できる注記が一致しません")
    return "notes" in case


def selection(case, details):
    shown = verify(case, details)
    if not details["notes"]:
        raise ValueError("当初の資料で注記が確認できません")
    if not shown:
        return "決算の比較に注意（注記の存在のみ）"
    return "決算の比較に注意（"+"・".join(team_notes.FLAGS[k] for k in case["notes"])+"）"


def extra(case, row, details):
    if row["リスク"]["注目"] != "F5" or verify(case, details):
        return ""
    terms = "・".join(team_notes.FLAGS[k] for k in details["notes"])
    return f"元資料で別に確認した注記は「{terms}」です。"


def panel(case, details, revised=None):
    shown = verify(case, details)
    if revised is not None and not verify(revised, details) and details["notes"]:
        raise ValueError("補足の第4版で注記の内容を確認できません")
    if not details["notes"]:
        return ""
    items = "".join(f'<li><b>{esc(team_notes.FLAGS[k])}</b>　{esc(team_notes.QUESTIONS[k])}</li>'
                    for k in details["notes"])
    first = ("初回の比較資料に、注記の種類も含めました。" if shown
             else "初回のAIには、比較上の注意があることだけを伝えました。種類は同じ時点の元資料を端末で確認しました。")
    second = "補足の第4版では、注記の種類も伝えました。" if revised is not None and not shown else ""
    return f"""<div class="notice note-scope"><b>元資料で確かめた決算上の注意</b>
    <p>{first}{second}増減への寄与額は未確認です。</p><ul>{items}</ul></div>"""
