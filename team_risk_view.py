"""リスクへの議論の開示と統括への注目点の開示の影響を分ける。"""
from __future__ import annotations

from html import escape as esc

from team_elements import table
import team_exchange as ex
from team_prior_view import choices
import team_risk_probe as probe
from team_signals import ITEMS


def item_name(value):
    return ITEMS[value][1] if value in ITEMS else value


def company_rows(data, captions, fields):
    lines = []
    for k, row in data.items():
        label = captions[k]
        if fields[0] == "注目":
            label += "<small>主な反証　" + esc(item_name(row["focus"])) + "</small>"
            if row["constrained"]:
                label += "<small>要確認のみ選択可</small>"
        row_cells = [label]
        for field in fields:
            values = [item_name(v) for v in row[field]["values"]]
            row_cells += [choices(values[:2]), choices(values[2:])]
        lines.append(row_cells)
    hidden = "議論なし" if fields[0] == "注目" else "注目点なし"
    return table(["会社", *[f"{field}（{name}）" for field in fields for name in (hidden, "表示あり")]], lines)


def collect(samples):
    rows, captions = {}, {}
    days = omitted = 0
    for day, item, origins in samples:
        if item["state"] == "not_applicable":
            omitted += 1
            continue
        if (item["state"] != "complete" or not item["rows"] or len(item["logs"]) != probe.LIMIT
                or set(item["rows"]) != set(origins)):
            raise ValueError("リスクと統括の検査が未完了か、会社が異なります")
        days += 1
        for label, row in item["rows"].items():
            key = day + "/" + label
            if key in rows or any(len(row[k]["values"]) != 4 for k in probe.FIELDS):
                raise ValueError("リスクと統括の表示に必要な日付・回答が不正です")
            rows[key] = row
            captions[key] = esc(origins[label]["name"]) + "<small>" + esc(day) + "</small>"
    return rows, captions, days, omitted


def block(samples, lead_model, risk_model, *, historical=False):
    rows, captions, days, omitted = collect(samples)
    if not rows:
        return '<section class="box" id="visibility"><h2>リスクと統括の検査</h2><p>比較対象はありません。</p></section>'
    totals = probe.counts(rows)
    fields = totals["fields"]
    text = (f'主な反証があった{totals["focus"]}件のうち、議論を見せるとリスクの注目点が'
            f'主な反証に変わったのは<b>{totals["to_focus"]}件</b>。'
            if totals["focus"] else "主な反証がなかったため、一致の変化は対象外です。")
    label = "過去の初回試験だけを対象にしています。" if historical else ""
    matrix = []
    for field in probe.FIELDS:
        person = "リスク" if field in ("注目", "確認") else "統括"
        matrix.append([person, field, *[str(fields[field][k]) for k in ("same", "changed", "varied")]])
    grid = table(["担当", "比較した項目", "同じ", "両順で変化", "順序で相違"], matrix)
    return f"""<section class="box" id="visibility"><h2>先にほかの役の意見を読むと変わるか</h2>
    <p>{text}リスクの注目点を統括に見せると、両順で評価が変わったのは
    <b>{fields["評価"]["changed"]}/{len(rows)}件</b>です。</p>
    <small>{label}比較は{days}日、対象外は{omitted}日。延べ{len(rows)}件のうち、仮条件によって「要確認」しか
    選べなかったのは{totals["forced"]}件です。</small>
    {grid}
    <p>表示の有無と選択肢の順序を変えても同じ答えなら「同じ」、どちらも通常順と逆順が一致し、表示の有無で答えが違えば「両順で変化」です。
    片方でも通常順と逆順が異なれば「順序で相違」にだけ数えました。変化には生成ごとの揺れも含まれます。</p>
    <details><summary>リスク担当に議論を見せた場合</summary>
    <p>観測と仮条件は同じまま、他の担当の見方と議論をすべて隠した場合と、表示した場合を比較。</p>
    {company_rows(rows, captions, ("注目", "確認"))}</details>
    <details><summary>統括にリスクの注目点を見せた場合</summary>
    <p>他の担当の発言とリスクの確認結果を残し、リスクが選んだ注目点だけを隠した場合と、表示した場合を比較。</p>
    {company_rows(rows, captions, ("評価", "根拠"))}</details>
    <small>初回の依頼{days*2}回を再利用し、新しい質問 {days*probe.LIMIT}回。指定モデルはリスク {esc(risk_model)}、
    統括 {esc(lead_model)}。初回の評価は変更していません。再表示時の新規依頼は0回です。</small></section>"""
