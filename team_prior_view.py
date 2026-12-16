"""自分の初回判定と相手の応答のどちらを見せたか、論点ごとに比較する。"""
from __future__ import annotations

from html import escape as esc

from team_elements import table
import team_exchange as ex
import team_prior

LABELS = {
    "add_prior": ("自分の初回", "強気の応答なし"),
    "add_prior_with_reply": ("自分の初回", "強気の応答あり"),
    "add_reply": ("強気の応答", "自分の初回なし"),
    "add_reply_with_prior": ("強気の応答", "自分の初回あり"),
}


def counts(stats):
    matrix = []
    for pair, (what, fixed) in LABELS.items():
        values = stats[pair]
        matrix.append([what, fixed, *[str(values[key]) for key in team_prior.CATEGORIES]])
    return table(["追加した情報", "そろえた条件", "同じ", "初回に一致", "初回から変化", "別の変化", "順序で相違"], matrix)


def choices(item):
    left, right = item
    if left == right:
        return esc(left)
    return "通常　" + esc(left) + "<br>逆順　" + esc(right)


def details(rows, captions, question):
    matrix = []
    for topic, result in rows.items():
        answer = result[question]
        first = esc(answer["initial"])
        matrix.append([captions[topic], first, *[choices(answer["answers"][k]) for k in team_prior.CONDITIONS]])
    return table(["会社と論点", "初回の判定", "観測だけ", "自分の初回も", "強気の応答も", "両方を追加"], matrix)


def collect(samples):
    results, captions = {}, {}
    days, omitted, calls = 0, 0, 0
    for day, item, origins in samples:
        if item["state"] == "not_applicable":
            omitted += 1
            continue
        if item["state"] != "complete" or not item["rows"] or len(item["logs"]) != len(team_prior.ORDER):
            raise ValueError("弱気役の再検査が未完了です")
        days += 1
        calls += len(item["logs"])
        cases = ex.public_cases(origins, include_flat=True)
        for key, entry in item["rows"].items():
            topic = day + "/" + key
            label, issue = key.split("_")
            if topic in results or label not in origins or issue not in cases[label]["signs"]:
                raise ValueError("再検査の論点と元資料が一致しません")
            results[topic] = entry
            detail = ex.observation(cases[label], issue)
            captions[topic] = (esc(origins[label]["name"]) + "<small>" + esc(day) + "　"
                               + esc(detail) + "</small>")
    return results, captions, days, omitted, calls


def uncertain(rows, captions):
    lines = []
    for topic, row in rows.items():
        tests = row["影響"]["answers"]
        seen = list(dict.fromkeys(x for values in tests.values() for x in values))
        if len(seen) > 1:
            lines.append([captions[topic], " ／ ".join(map(esc, seen))])
    if not lines:
        return '<p>今回、仮説への影響は4条件・両順ですべて同じでした。</p>'
    return ('<h3>条件や順序で仮説への影響が分かれた論点</h3>'
            + table(["会社と論点", "回答に現れた判定"], lines)
            + '<small>「中立」と「影響不明」は別に記録しています。判断が分かれる場合、影響がないとは結論づけられません。</small>')


def block(samples, model, *, historical=False):
    rows, captions, days, omitted, calls = collect(samples)
    if not rows:
        return '<section class="box" id="prior"><h2>弱気役の再検査</h2><p>比較できる論点はありません。</p></section>'
    stats = team_prior.totals(rows)
    label = "初回試験の完了日だけを対象にしています。補助試験は含みません。" if historical else ""
    older = stats["影響"]["add_prior"]
    both = stats["影響"]["add_prior_with_reply"]
    return f"""<section class="box" id="prior"><h2>前の答えを見せると、弱気役の見方は変わるか</h2>
    <p>仮説への影響について、自分の初回判定を見せると初回に一致するようになったのは、
    強気の応答なしで <b>{older["to_initial"]}/{len(rows)}件</b>、
    応答ありで <b>{both["to_initial"]}/{len(rows)}件</b> でした。</p>
    <small>{label}比較したのは{days}日・延べ{len(rows)}論点。対象外または元の回答不足は{omitted}日。
    指定モデル B　{esc(model)}、新しい質問 {calls}回。再表示時の新規依頼は0回です。</small>
    <div class="rail"><h3>仮説への影響</h3>
    <p>左の情報だけを追加し、他の条件をそろえました。各行で同じ論点を比較しています。</p></div>
    {counts(stats["影響"])}
    <small>「同じ」は情報を加える前後で同じ判定。「初回に一致」は加えた後だけ初回と同じ、
    「初回から変化」は加える前だけ初回と同じ、「別の変化」は前後とも初回と異なり、前後でも異なる判定です。
    いずれかの条件内で選択肢の通常順と逆順の答えが違えば「順序で相違」にだけ数えました。</small>
    {uncertain(rows, captions)}
    <details><summary>会社ごとに仮説への影響を確認</summary>{details(rows, captions, "影響")}</details>
    <details><summary>強気の根拠との関連を確認</summary>{counts(stats["関連"])}
    {details(rows, captions, "関連")}</details>
    <p class="muted">強気の応答自体は弱気の初回判定を踏まえています。各条件の判定には生成による揺れもあり、
    初回に一致した件数だけで議論の良し悪しや判断の正しさは決められません。</p></section>"""
