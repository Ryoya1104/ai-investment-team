"""初日の始値までの変化と、始値から比較する日足の結果を分けて表示する。"""
from __future__ import annotations

from decimal import Decimal

from swing.forward import digest
import team_budget_review as budget
from team_claim_numbers import movement
from team_claim_view import money


def comparison(series, code, day, first, value, screen, item):
    budget.verify(item, code, day, screen)
    observed = movement(series, code, day, [first], value)
    if observed is None:
        return '<p class="opening">日足不足のため始値と仮条件の比較は未判定です。</p>'
    if [bar.date for bar in series[-2:]] != [day, first]:
        raise ValueError("最初の営業日を超えた価格があります")
    prior, today = series[-2:]
    if item and (prior.c != item["close"] or item["reason"] == "passed" and
                 (item["stop"] != screen["stop"] or item["limit"] != screen["limit"])):
        raise ValueError("候補日の価格と仮条件が一致しません")
    adjusted = Decimal(str(prior.c))*Decimal(str(today.factor))
    gap = (Decimal(str(today.o))/adjusted-1)*100
    previous = money(prior.c)
    if today.factor != 1:
        previous += "（調整後 "+money(adjusted)+"）"
        note = "価格の調整があるため、当初の仮の価格との比較は保留です。"
    elif not item or item["reason"] != "passed":
        note = "仮条件の対象外のため、始値と損切り位置の比較はありません。"
    else:
        stop, limit = screen["stop"], screen["limit"]
        if today.o <= stop:
            note = ("始値は既に仮の損切り位置 "+money(stop)+" 以下でした。"
                    "この位置で売れたとは扱いません。")
        elif today.o > limit:
            note = "始値は仮の購入上限 "+money(limit)+" を超えました。"
        else:
            note = "始値は仮の損切り位置 "+money(stop)+" を上回り、仮の購入上限 "+money(limit)+" 以下でした。"
    return (f'<p class="opening"><b>候補日終値 {previous} → 翌始値 {money(today.o)}（{gap:+.2f}%）</b>'
            f'　始値から終値 {money(today.c)} までは {observed["pct"]:+.2f}%。'
            f'<small>{note} 売買の成立は仮定していません。</small></p>')


def sections(bundle, raw, markets, amounts):
    data, reg, *_ = bundle
    first = reg["scheduled"][0]
    status = data["horizons"]["1"]
    if status["first"] != first or status["last"] != first or first <= reg["date"]:
        raise ValueError("登録時の翌営業日が異なります")
    if status["status"] in ("not_due", "awaiting_data"):
        if 1 in markets or "companies" in status:
            raise ValueError("照合前に始値の情報があります")
        return {}
    rows, source = reg["initial"]["rows"], raw["report"]["rows"]
    if (status["status"] not in ("measured", "partial", "no_dialogue")
            or 1 not in markets or markets[1][0] != digest(reg)
            or any(set(rows) != set(t) for t in (status["companies"], amounts, source))
            or set(markets[1][1]) != {v["code"] for v in rows.values()}):
        raise ValueError("始値の記録が登録時の会社と一致しません")
    return {label: comparison(markets[1][1][row["code"]], row["code"], reg["date"], first,
                              status["companies"][label], source[label]["research"]["screen"], amounts[label])
            for label, row in rows.items()}
