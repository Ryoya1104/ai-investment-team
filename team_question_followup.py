"""相互質問で両役が確認したかったことを、元の価格点検で使った同じ日足で比べる。"""
from __future__ import annotations

from html import escape as esc

from swing.bars import readjust
from swing.forward import digest
from swing.materials import MATERIALS
import team_answer_review as review
import team_claim_numbers as numeric
from team_elements import table
import team_exchange as ex
from team_forward import HORIZONS, stamp
import team_issue_path as path
import team_reply_questions as trial
from team_signals import ITEMS, describe, price_signs

WAIT = {"not_due": "期間未到来", "awaiting_data": "日足未受信"}
OTHER = {"needs_filing": "別途、決算で確認", "missing": "日足不足"}
HELD = {"maintained": "主張の条件を維持", "review": "見直す条件に該当", "recovered": "一度外れて回復"}
WEAK = {-1: "弱点は残る", 0: "同水準・反転は未確認", 1: "比較の向きが反転", None: "比較不能"}


def detail(series, index, key, sign):
    role = ITEMS[key][0]
    fields = MATERIALS[role](readjust(series[:index+1]), index)
    if (price_signs(role, fields).get(key) if fields else None) != sign:
        raise ValueError("弱点の再確認と数値が一致しません")
    if sign is None:
        return None
    v = {m.field: m.value for m in fields}
    if role == "trend":
        return {
            "T1": f'終値 {v["close"]}円　25日線 {v["sma_short"]}円',
            "T2": f'25日線 {v["sma_short"]}円　75日線 {v["sma_long"]}円',
            "T3": f'25日線の5日前比 {v["sma_short_slope_pct"]}%',
            "T4": f'75日線の20日前比 {v["sma_long_slope_pct"]}%',
            "T5": f'上昇日と下落・変わらずの日の平均出来高の比 {v["up_down_volume_ratio"]}倍',
        }[key]
    return {
        "B1": f'終値 {v["close"]}円　この日の直前60日高値 {v["prior_high"]}円',
        "B2": f'前日までの20日平均に対する出来高 {v["volume_ratio"]}倍',
        "B3": f'当日安値を0、高値を1とした終値位置 {v["close_position"]}（値幅なしは0.5）',
    }[key]


def point(reg, label, n, current, market, claim, focus):
    code = reg["initial"]["rows"][label]["code"]
    day = reg["date"]
    days = reg["scheduled"][:n]
    if (not days or len(days) != n or days != sorted(set(days)) or day >= days[0]
            or days[-1] != current["last"] or days[0] != current["first"]):
        raise ValueError("事前登録の比較期間が異なります")
    status = current["status"]
    if status in WAIT:
        if market is not None or "companies" in current:
            raise ValueError("未確定の期間に価格があります")
        return dict(status=status, last=days[-1])
    if (status not in ("measured", "partial", "no_dialogue") or market is None
            or market[0] != digest(reg) or code not in market[1] or label not in current["companies"]):
        raise ValueError("価格を点検した市場と登録が異なります")
    series = market[1][code]
    change = numeric.movement(series, code, day, days, current["companies"][label])
    origin = None
    if series is not None and not claim.startswith("F"):
        origin = numeric.origin_value(series[:-n], code, claim, day)
    first = numeric.daily_values(series, code, claim, day, days, origin)
    second = path.trace(series, code, day, days, [focus])[focus]
    if second["status"] == "observed":
        last = second["values"][-1]
        second["detail"] = detail(series, len(series)-1, focus, last)
    return dict(status=status, last=days[-1], move=change, claim=first, issue=second)


def inspect(bundle, markets, label, entry, subject):
    data, reg = bundle[:2]
    company = reg["initial"]["rows"][label]
    claim, focus = entry["claim"], entry["focus"]
    if (company["code"] != entry["code"] or entry["status"] != "compared"
            or claim not in ex.CHECKS or focus not in ex.ANSWERS or claim == focus
            or list(subject["主張"]) != [claim] or list(subject["指摘"]) != [focus]
            or subject["見直す条件"] != ex.CHECKS[claim] or data["date"] != reg["date"]
            or set(data["horizons"]) != set(map(str, HORIZONS)) or not markets.keys() <= set(HORIZONS)):
        raise ValueError("相互質問の主張、指摘、会社と照合期間が一致しません")
    rows = {}
    for n in HORIZONS:
        row = point(reg, label, n, data["horizons"][str(n)], markets.get(n), claim, focus)
        for old in rows.values():
            if not row.get("move") or not old.get("move"):
                continue
            for k, field in (("claim", "rows"), ("issue", "values")):
                earlier = old[k].get(field, [])
                if earlier != row[k].get(field, [])[:len(earlier)]:
                    raise ValueError("短い期間の確認結果が変わりました")
        rows[n] = row
    return rows


def priority(label, reg, answers):
    if answers["date"] != reg["date"] or answers["state"] != "complete":
        raise ValueError("別の日または未完了の回答です")
    when = stamp(answers["logs"][-1]["finished"])
    timing = "寄り付き前" if when < stamp(reg["deadline"]) else "寄り付き以降"
    chosen = [answers["rounds"]["exchange"][actor][label]["次の確認"] for actor in trial.ACTORS]
    if not all(v in trial.NEXT for v in chosen):
        raise ValueError("両役が挙げた次の確認が不正です")
    return f'強気役「{chosen[0]}」　弱気役「{chosen[1]}」　{when:%m/%d %H時%M分}終了（{timing}）'


def claim_cell(key, item):
    summary = item["summary"]
    state = summary["status"]
    if state in OTHER:
        return OTHER[state]
    note = HELD[state]
    detail = numeric.sentence(key, item["rows"][-1])
    start = "初めて見直しの条件に該当　"+summary["first"] if summary["first"] else ""
    return f"<b>{note}</b><small>{esc(detail)}</small><small>{esc(start)}</small>"


def issue_cell(key, item):
    if item["status"] in OTHER:
        return OTHER[item["status"]]
    last = item["values"][-1]
    note = WEAK[last]
    text = describe(key, last, include_flat=True) if last is not None else "この日の比較に必要な資料が不足"
    extra = [item["detail"]] if item["detail"] else []
    if item["first"]:
        extra.append("最初に反転を観測　"+item["first"])
    if item["missing"]:
        extra.append(f'比較不能 {item["missing"]}日')
    return f"<b>{note}</b><small>{esc(text)}</small>"+"".join(f"<small>{esc(s)}</small>" for s in extra)


def display(bundle, markets, label, entry, subject, result, later):
    reg = bundle[1]
    comparisons = inspect(bundle, markets, label, entry, subject)
    claim, focus = entry["claim"], entry["focus"]
    different = reg["initial"]["rows"][label]["claim"] != claim
    note = "登録時とは異なる主張を点検しています。" if different else ""
    items = ["相互質問　"+priority(label, reg, result)]
    if later is not None:
        items.append("当日の動きを補足　"+priority(label, reg, later))
    lines = "".join(f"<p>{esc(s)}</p>" for s in items)
    rows = []
    for n, check in comparisons.items():
        caption = f'{n}営業日目<small>{esc(check["last"])}</small>'
        if check["status"] in WAIT:
            rows.append([caption + "<small>" + WAIT[check["status"]] + "</small>", "未判定", "未判定", "未計測"])
            continue
        price = f'{check["move"]["pct"]:+.2f}%' if check["move"] else "価格不足"
        rows.append([caption, claim_cell(claim, check["claim"]), issue_cell(focus, check["issue"]), price])
    conditions = review.display(label, reg, subject, comparisons, result, later)
    head = ["点検日", "主張　"+ITEMS[claim][1], "弱点　"+ITEMS[focus][1], "株価変化"]
    return f"""<section class="follow" id="follow-{label}">
    <h3>両役が次に確かめたかったこと</h3>{lines}
    <small>両役の回答交換後に選んだ確認先です。第4版での追加検査で、事前登録には含みません。{note}
    選んだ確認先にかかわらず、主張と弱点を同じ日に点検します。決算の材料は日足から判定しません。</small>
    {conditions}{table(head, rows)}
    <small>株価は翌営業日の始値から各日の終値までの分割調整後の変化です。費用と配当を含みません。
    弱点の反転は指標の比較が逆になったことだけを示します。業績や株価の改善は別に確認します。</small></section>"""
