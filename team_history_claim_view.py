"""当初決めた見直し条件の到達と価格変化を区別して示す。"""
from __future__ import annotations

from html import escape as esc

from team_elements import table
import team_exchange as ex
import team_history as history
import team_history_score as scoring
from team_price_view import hypothesis_result
from team_synthesis import STANCES


def reached(count):
    if not count["measured"]:
        return "対象なし" if not count["total"] else "未測定"
    return f'{count["reached"]}/{count["measured"]}件'


def format_counts(periods):
    rows = []
    for n, item in periods.items():
        record = item["summary"]
        counts = record["all"]
        missing = counts["missing"]
        absent = counts["no_claim"]
        rows.append([n + "日目", reached(counts), str(counts["recovered"]),
                     str(counts["maintained_down"]), str(counts["reached_up"]),
                     f'主張なし {absent}件<br>日足不足 {missing}件'])
    return table(["期間", "見直しに該当", "その後回復", "維持して下落", "該当して上昇", "対象外"], rows)


def matrix(summary, names):
    lines = []
    for label, (before, after) in scoring.PAIRS.items():
        if label == "initial":
            continue
        for key, title in ((before, "観測のみ"), (after, "対話を追加")):
            groups = summary["by_stance"][key]
            lines.append([names[label], title, *[reached(groups[k]) for k in STANCES]])
    return table(["モデルと順序", "条件", *STANCES], lines)


def changes(summary, names):
    return table(["モデルと順序", "見方が変わった件数", "うち見直しに該当"],
                 [[names[k], str(count["total"]), reached(count)] for k, count in summary["changed"].items()])


def summary_box(periods, names):
    main = periods[str(history.PRIMARY)]["summary"]
    count, topics = main["all"], main["has_topic"]
    text = ("検査できる強気の根拠はありません。" if not count["measured"] else
            f'最初の根拠を検査できた延べ{count["measured"]}件のうち、5営業日以内に見直す条件に触れたのは'
            f'<b>{count["reached"]}件</b>。一度も触れずに価格が下がったのは<b>{count["maintained_down"]}件</b>です。')
    return f"""<div class="rail"><h3>強気の根拠はその後も成立していたか</h3>
    <p>{text}</p><small>根拠の維持と株価の上昇を分けて確認しました。結果を見た後に追加した点検です。</small></div>
    <details><summary>1・5・20営業日目までの経過と統括の見方</summary>
    <p>一度でも当初の見直し条件に触れた件数を、検査できた件数で割って表示します。
    回復はそのうち最終日に根拠が再び成立した件数です。価格は翌営業日の始値から測ります。</p>
    {format_counts(periods)}
    <h3>5営業日目までに見直す条件に触れた割合</h3>
    <p>対話の対象は延べ{topics["total"]}件です。各行は対象を見方で分け直したものです。
    「支持を弱める」には、元の根拠が続いても別の懸念がある場合を含みます。</p>
    {matrix(main, names)}
    <h3>対話を加える前後で仮説への見方が変わった会社</h3>{changes(main, names)}
    <small>通常順と逆順を個別に比較しました。順序が変わっても同じ変化があった件数とは異なる場合があります。
    価格の予測や売買の正答率を表すものではありません。</small></details>"""


def per_day(periods, day, origins):
    records = [periods[str(n)]["daily"][day] for n in history.PERIODS]
    if records[0]["state"] != "complete":
        return ""
    lines = []
    for label, row in origins.items():
        entries = [r["rows"][label] for r in records]
        claim = entries[0]["claim"]
        text = ex.CHECKS.get(claim, "強気の主張なし")
        lines.append([esc(row["name"]), esc(text), *[hypothesis_result(x) for x in entries]])
    return ('<details><summary>強気の根拠を見直す条件と、その後の経過</summary>'
            + table(["会社", "当初の見直し条件", *[str(n) + "日目まで" for n in history.PERIODS]], lines)
            + '<small>当日までの日足と終値で検査しました。突破水準は当初の60日高値を分割等に応じて調整しています。</small></details>')
