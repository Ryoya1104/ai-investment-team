"""予行演習と架空の判断例だけに、条件付き買いの補足を付ける。"""
from swing import lead


CONDITION_NOTE = (
    "資料の値ですでに満たしていない条件（今の値で成り立たないこと）は、"
    "翌朝までに満たされることはほぼないので、conditional_buy ではなく watch にしてください。"
)


def build_lead_prompt(date, sheets, holdings=0, lp=lead.LeadParams()):
    original = lead.build_lead_prompt(date, sheets, holdings, lp)
    # 固定版の指示本体や銘柄ごとの資料には書き込まない。
    rules, divider, rest = original.partition("\n7. ")
    if not divider or not rules.splitlines()[-1].startswith("6. condition "):
        raise ValueError("統括の指示と予行演習の補足箇所が一致しません")
    return rules + CONDITION_NOTE + divider + rest
