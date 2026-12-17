"""初回と後日の決算を、当時の比較対象と公表・受信時刻に分けて表示する。"""
from __future__ import annotations

from html import escape as esc

from team_deliberation_live_view import time_label
from team_elements import table
import team_forward_filings as filings
from team_filing_origins import origins, usage
from team_notes import FLAGS
from team_signals import GAPS

NAMES = {"F1": "売上高", "F2": "営業損益", "F3": "営業キャッシュフロー",
         "F4": "通期営業利益の会社予想", "F5": "比較上の注記"}
WAIT = dict(future="期日未到来", not_due="日別の開示を確認する時刻前", pending="夜間版の受信待ち",
            waiting="未受信", empty="全体の受信結果が空のため保留", error="受信失敗", invalid="データ不備")
HOLD = dict(unpublished="この指標の対象開示は未確認", notes="注記の影響を要確認",
            read_notes="注記の実際の影響は別途確認", different_year="会社予想の対象年度が異なる",
            missing="金額の記載なし", growth_unavailable="増減率を比較できない",
            same_period="同じ決算期の公表", invalid="開示の項目に不備", no_period="前年同期の資料不足",
            basis_changed="連結・単体または会計基準が異なる", ambiguous="同時に複数の公表")


def observe(root, raw, reg, stamp):
    initial, history = origins(root, raw, reg)
    return filings.follow_up(root, reg, initial, history, stamp)


def amount(key, value):
    if key == "F5":
        return "・".join(esc(FLAGS[k]) for k in value["flags"])
    current = f'{value["current"]:,}円'
    if key == "F3":
        return current
    pair = f'{value["prior"]:,}円 → {current}'
    if key == "F4":
        return pair+f'<small>{esc(value["end"])} 期末の予想、前回公表から</small>'
    return pair+f'<small>前年同期比 {float(value["pct"]):+.2f}%</small>'


def baseline(info):
    if not info["values"]:
        reason = GAPS.get(info["reason"], "比較に必要な資料の不足")
        return f"<p>{esc(reason)}のため、当初の業績の比較は保留です。</p>"
    rows = []
    for key, value in info["values"].items():
        roles = "、".join(r for r, k in info["used"].items() if k == key)
        if roles and key == "F5" and not info["sent"]:
            roles += "（有無のみ）"
        dates = ""
        if key == "F4":
            dates = f'<small>公表　{time_label(value["prior_published"])} → {time_label(value["published"])}</small>'
        rows.append([NAMES[key], amount(key, value)+dates, esc(roles or "この4か所では参照なし")])
    text = ""
    if "F2" in info["values"]:
        text = f'<p><b>営業損益</b>　{amount("F2", info["values"]["F2"])}</p>'
    caution = set(info["summary"]["previous"]["flags"]) | set(info["summary"]["current"]["flags"])
    if caution:
        text += '<small>当期または前年同期に注記あり。増減への寄与は確認できていません。</small>'
    return text+f"""<details><summary>当初の金額と、主な根拠に選んだ役</summary>
    <p>参照欄は強気の主張、単独、統括、リスクの注目です。金額は端末での照合用で、AIは比較の方向などを受け取りました。</p>
    {table(["項目", "元資料での比較", "初回の参照"], rows)}
    <small>前年同期の発表　{time_label(info["previous"])}　／　当期の発表　{time_label(info["current"])}</small></details>"""


def later(key, item):
    if item["status"] == "observed":
        message = amount(key, item)
        if "review" in item:
            message += "　主張を見直す条件に該当" if item["review"] else "　主張の見直し条件には該当せず"
        else:
            message += "　初回と比較の方向が異なる" if item["changed"] else "　初回と同じ方向"
    else:
        message = HOLD.get(item["status"], "対象の公表はあるが比較できず")
    if "published" in item:
        message += f'<small>公表　{time_label(item["published"])}　／　受信　{time_label(item["received"])}</small>'
    return NAMES[key]+"　"+message


def status(label, period, daily):
    if period["status"] != "observed":
        issue = WAIT[period["status"]]
        if period["status"] != "future":
            issue += "（"+period["incomplete"]+"）"
        return issue
    data = period["companies"][label]
    when = daily[period["last"]]
    slot = {"evening": "夕方版", "overnight": "夜間版"}[when["slot"]]
    text = f'期間内の公表 {data["count"]}件' if data["count"] else "この会社の公表なし"
    if data["after_close"]:
        text += f'。最終日引け後の{data["after_close"]}件は別枠'
    text += f'<small>最終日の{slot}を {time_label(when["received"])} に受信</small>'
    reasons = dict(held="初回の業績の比較が保留", unused="主な根拠としての参照なし",
                   conflict="同じ開示番号の重複のため保留")
    if data["status"] in reasons:
        return text+reasons[data["status"]]
    return text+"<br>".join(later(k, v) for k, v in data["items"].items())


def company(view, label):
    before = view["origin"]
    info = before["companies"][label]
    received = time_label(info["received"]) if info["received"] else "受信記録なし"
    start = baseline(dict(info, sent=label in before["included"]))
    rows = [[n+"営業日目まで", state["last"], status(label, state, view["daily"])]
            for n, state in view["horizons"].items()]
    return f"""<section class="filings"><h3>決算で確認できること</h3>{start}
    <small>初回の銘柄別資料　{received}　／　照合　{time_label(before["cutoff"])}</small>
    <details><summary>その後の決算関連の開示　1営業日目は {rows[0][1]}</summary>
    {table(["期間", "最終日", "確認できたこと"], rows)}
    <small>登録した翌営業日から各最終日の15時30分まで。対象は登録営業日分の決算関連の開示です。
    最初の対象開示で点検します。続報がなければ、増益の継続や懸念の解消は判断できません。
    同日の終値で取引できたことは示しません。</small></details></section>"""


def sections(view, reg):
    if view is None:
        return {}
    start = view["origin"]
    labels = reg["initial"]["rows"]
    if (start["registration"] != reg["checksum"] or start["date"] != reg["date"]
            or start["cutoff"] != reg["initial"]["cutoff"] or start["companies"].keys() != labels.keys()
            or list(view["daily"]) != reg["scheduled"]
            or list(view["horizons"]) != [str(n) for n in filings.forward.HORIZONS]):
        raise ValueError("初回の会社または点検の対象日が異なります")
    for n, state in view["horizons"].items():
        if state["last"] != reg["scheduled"][int(n)-1] or (
                (state["status"] == "observed") != ("companies" in state)):
            raise ValueError("決算の点検対象と受信状態を確認してください")
        if "companies" in state and state["companies"].keys() != labels.keys():
            raise ValueError("開示の対象が異なります")
        for label, first in labels.items():
            info = start["companies"][label]
            item = state.get("companies", {}).get(label, info)
            if (info["code"] != first["code"] or item["code"] != first["code"]
                    or info["used"] != usage(first, {k: v["sign"] for k, v in info["values"].items()})):
                raise ValueError("初回と後日の銘柄・決算の根拠が異なります")
    return {k: company(view, k) for k in labels}
