"""実測の議論で、反論が引用した観測と元の弱点を同じ営業日で確認する。"""
from __future__ import annotations

from html import escape as esc

from swing.forward import digest
from team_elements import evidence, table, tag
import team_reply_pairs as pairs
from team_signals import describe


def collect(markets):
    def observe(reg, horizon, market):
        if horizon in markets:
            raise ValueError("同じ営業日の照合が重複しています")
        chosen = {v["code"] for v in reg["initial"]["rows"].values()}
        markets[horizon] = (digest(reg), {k: market.get(k) for k in chosen})

    return observe


def values(bundle, markets, label, left, right):
    report, reg, *_ = bundle
    code = reg["initial"]["rows"][label]["code"]
    rows = {}
    for period, current in report["horizons"].items():
        n = int(period)
        days = reg["scheduled"][:n]
        if len(days) != n or current["last"] != days[-1]:
            raise ValueError("日付と価格の対象期間が一致しません")
        if current["status"] in ("not_due", "awaiting_data"):
            if n in markets:
                raise ValueError("未確定の時点に日足があります")
            rows[period] = dict(status=current["status"])
            continue
        if (n not in markets or markets[n][0] != digest(reg) or code not in markets[n][1]
                or label not in current["companies"]):
            raise ValueError("元の会社・対象日と観測した市場が異なります")
        if left.startswith("F"):
            rows[period] = dict(status="filing")
        else:
            bars = markets[n][1][code]
            if bars is None and current["companies"][label] is not None:
                raise ValueError("日足の欠測と価格の計測状態が矛盾します")
            original = pairs.path.trace(bars, code, reg["date"], days, [left])[left]
            rows[period] = pairs.price_pair(bars, code, reg["date"], days, left, right, original)
    return rows


def state(left, right, row):
    if row["status"] != "observed":
        return dict(not_due="期間未到来", awaiting_data="日足の未受信", missing="日足不足",
                    incomplete="比較できない日あり", filing="対象開示で確認が必要")[row["status"]]
    weak, extra = row["weak"][-1], row["support"][-1]
    title = ("元の弱点が残る", "元の比較は同水準", "元の関係が反転")[weak+1]
    if row["together"]:
        title = "弱点と支えが両方残る"
    annotations = ""
    for k, name in (("crossed", "弱点の関係が初めて反転"), ("lost", "支えが初めて途切れる")):
        if row[k]:
            annotations += f'<small>{name}　{esc(row[k])}</small>'
    if row["original_high"] is not None:
        ref = ("下回る", "同水準", "上回る")[row["original_high"][-1]+1]
        annotations += f"<small>当初の高値との比較　{ref}</small>"
    items = [esc(describe(k, v, include_flat=True)) for k, v in [(left, weak), (right, extra)]]
    return (tag(title, "hold" if weak == -1 else "soft") + "<small>指摘　" + items[0] +
            "</small><small>支え　" + items[1] + "</small>" + annotations)


def timeline(bundle, cases, markets):
    data, reg, _, result, snapshot = bundle
    if set(reg["initial"]["rows"]) != set(cases) or not result["topics"].keys() <= cases.keys():
        raise ValueError("当時の会社と異なります")
    rows = []
    for lab, topic in result["topics"].items():
        for key in topic["論点"]:
            item = lab+"_"+key
            turns = result["rounds"]
            answer = turns["response"][item]["応答"]
            if not answer.startswith(pairs.team_dialogue.REPLY):
                continue
            other = pairs.support(key, answer, topic["強気"], cases[lab])
            left, right = [evidence(cases[lab], k) for k in (key, other)]
            title = esc(snapshot["report"]["rows"][lab]["name"])
            step = values(bundle, markets, lab, key, other)
            cells = [state(key, other, step[h]) for h in data["horizons"]]
            before, after = [esc(turns[k][item]["影響"]) for k in ("opponent", "after")]
            rows.append([f'<a href="#{lab}">{title}</a><small>指摘　{left}</small>',
                         f"{right}<small>弱気側　{before} → {after}</small>", *cells])
    if not rows:
        return "<p>別の指標が支えになるとした再応答はありません。</p>"
    head = ["当初の弱点", "別の支え", *[h+"営業日目" for h in data["horizons"]]]
    return (f"<p>別の指標を支えに、影響は限定的と答えた論点が{len(rows)}件あります。"
            "応答の時点では両方が成り立っています。指摘の解消や株価の上昇とは別に確認します。"
            "決算の材料は日足では判断しません。</p>" + table(head, rows))
