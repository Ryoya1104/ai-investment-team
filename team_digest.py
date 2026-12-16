"""本人が初めに見る実測の要点。会社名と価格は端末で結び付ける。"""
from __future__ import annotations

from collections import Counter
from html import escape as esc

import team_exchange as ex
import team_notes
from team_signals import ITEMS


def names(labels, origins):
    return "、".join(f'<a href="#{k}">{esc(origins[k]["name"])}</a>' for k in labels)


def constraints(cases, first):
    forced = Counter(ex.SCREENS[row["gate"]] for row in cases.values() if row["gate"] != "passed")
    reviewed = sum(row["gate"] == "passed" and first["rows"][k]["リスク"]["確認"] == "要確認"
                   for k, row in cases.items())
    text = "、".join(f"{k}{n}社" for k, n in forced.items())
    program = f"仮条件で優先対象から外れたのは{sum(forced.values())}社（{text}）。" if forced else "全社が仮条件内です。"
    return program + f"仮条件内でリスク担当が確認を求めたのは{reviewed}社です。"


def comparison(first, visibility, origins):
    before = {k for k, row in first["rows"].items() if row["単独"]["評価"] == "追跡"}
    after = {k for k, row in first["rows"].items() if row["統括"]["評価"] == "追跡"}
    if before == after:
        text = (f"初回に追跡を選んだのは単独・統括とも同じ{len(before)}社。" if before else
                "単独・統括とも追跡対象を選びませんでした。")
    else:
        text = (f"追跡はどちらも{len(before)}社で、内訳が異なります。" if len(before) == len(after) else
                f"初回の追跡は、単独の{len(before)}社から統括の{len(after)}社に変わりました。")
        for heading, keys in (("加わった会社", after-before), ("外れた会社", before-after)):
            if keys:
                text += heading + "は" + names(sorted(keys), origins) + "。"
    if visibility:
        varied = []
        for label, row in visibility["rows"].items():
            votes = row["評価"]
            if votes["varied_after"] or votes["varied_before"]:
                choices = "・".join(map(esc, dict.fromkeys(votes["values"])))
                varied.append(names([label], origins) + "（" + choices + "）")
        if varied:
            text += "追加検査で選択肢の順序によって統括の評価が分かれたのは" + "、".join(varied) + "です。"
        else:
            text += "追加検査で選択肢の順序を替えても、各条件での統括の評価は同じでした。"
    return text


def checks(concerns, origins, details):
    faded = []
    filings = set()
    for k, group in concerns.items():
        for key, item in group.items():
            if item["before"] and not item["after"]:
                faded.append(names([k], origins) + "の" + esc(ITEMS[key][1]))
            if key.startswith("F"):
                filings.add(k)
    text = ("対話後に最も重い懸念として選ばれなくなった" + "、".join(faded) + "も引き続き確認します。") if faded else ""
    for k, record in details.items():
        if record["notes"]:
            content = "、".join(team_notes.FLAGS[key] for key in record["notes"])
            text += names([k], origins) + "は" + esc(content) + "があり、利益への影響は未確認です。"
            filings.discard(k)
    if filings:
        text += names(sorted(filings), origins) + "の業績について開示資料での確認が残っています。"
    return text or "会社別の強気の根拠と見直す条件を確認できます。"


def calendar(timeline):
    if not timeline:
        return ""
    complete = [(n, v) for n, v in timeline.items() if v["status"] == "measured"]
    problems = [f'{n}営業日目（{esc(v["last"])}）' + ("の日足待ち" if v["status"] == "awaiting_data" else "に価格不足")
                for n, v in timeline.items() if v["status"] in ("awaiting_data", "partial")]
    pending = [(n, r["last"]) for n, r in timeline.items() if r["status"] == "not_due"]
    text = "、".join(problems) + "。" if problems else ""
    if complete:
        n, record = complete[-1]
        group = record["groups"]
        text += (f'{n}営業日目の全候補は平均{group["all"]["pct"]:+.2f}%、'
                 f'同じ期間の1306は{record["benchmark_pct"]:+.2f}%です。')
        a, b = (group[k + "_追跡"] for k in ("single", "lead"))
        if a["status"] == b["status"] == "measured":
            if set(a["members"]) == set(b["members"]):
                text += "追跡対象が同じため、選択の差は測れません。"
            else:
                text += f'追跡対象は単独{a["pct"]:+.2f}%、統括{b["pct"]:+.2f}%です。'
        text += "翌営業日の始値からの価格比較で、費用・配当を含みません。"
    if pending:
        n, day = pending[0]
        text += f"次は{esc(day)}（{n}営業日目）です。日足が届いたら終値を確認します。"
        if n < 5:
            text += f'主な比較は{esc(timeline[5]["last"])}（5営業日目）です。'
    return text


def block(cases, first, visibility, concerns, origins, details, timeline):
    parts = [("会社の絞り込み", constraints(cases, first)), ("議論で変わったこと", comparison(first, visibility, origins)),
             ("残る確認", checks(concerns, origins, details))]
    if timeline:
        parts.append(('<a href="#prices">値動きの確認</a>', calendar(timeline)))
    rows = "".join(f"<dt>{title}</dt><dd>{text}</dd>" for title, text in parts)
    return f'<section id="brief" class="box"><h2>今回の要点</h2><dl>{rows}</dl></section>'
