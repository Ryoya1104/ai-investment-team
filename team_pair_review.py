"""説明で強気側が新しく選んだ事実の組と、同じ応答に説明を足したときの差を表示する。"""
from __future__ import annotations

from html import escape as esc

from team_elements import table, tag
from team_history_view import anchor
import team_statement_pairs as pairs

FIELDS = ("仮説全体", "次の確認", "業績面", "主な材料")


def load(study, results, financial):
    batch = pairs.restore(study, results, financial)
    records, n = pairs.conduct(batch)
    if n:
        raise ValueError("既存の記録だけを照合してください")
    return batch, records


def card(row, old):
    why = row["trigger"]
    if not why:
        return ""
    lines = []
    for key in FIELDS:
        v = row["fields"][key]
        if old["after"][key] != v["blind"][0] or v != pairs.repeat.compare(v["blind"], v["shown"]):
            raise ValueError("応答の確認結果と元の回答に相違があります")
        summary = tag("一致", "soft") if v["consistent_same"] else (
            tag("各条件で安定し相違") if v["consistent_change"] else tag("揺れあり", "hold"))
        lines.append([key, summary, *[" ／ ".join(esc(t) for t in v[k]) for k in ("blind", "shown")]])
    statement = old["reply"]
    initial = statement["応答"]+"（"+statement["主な材料"]+"）"
    selected = row["explanation"]
    if selected not in (pairs.HOLD, pairs.UNRESOLVED) and len(selected.split(" ／ ")) != 2:
        raise ValueError("照合する材料の組が異なります")
    return f"""<section class="rail pairs"><h3>強気側が追加で選んだ説明</h3>
    <p>点検の理由　{esc(why)}<br>以前の応答　{esc(initial)}</p>
    <h4>{esc(row["category"])}</h4><p>{esc(selected)}</p>
    <small>当時の回答の意図は確定できません。同じ材料で、後から選び直した説明です。</small>
    <details><summary>反証側が説明を読んだときの違い</summary>
    {table(["項目", "説明による差", "元の応答", "元の応答に説明を追加"], lines)}
    <small>各条件で初回、同文の反復、選択肢の逆順。回答に揺れがあれば、安定した変化には数えません。</small>
    </details></section>"""


def sections(replay, prior, financial, companies):
    if replay is None:
        return "", {}
    batch, records = replay
    if pairs.restore(*prior, financial) != batch:
        raise ValueError("当初の資料と説明が異なります")
    summary = pairs.summarize(batch, records)
    counts = summary["counts"]
    links, cards = [], {}
    for day, (_, group) in batch[1].items():
        if not group:
            continue
        old = group["tests"]
        for label, row in records[day]["rows"].items():
            if row["trigger"]:
                origin = {k: old[k][label] for k in ("reply", "after")}
                cards[day, label] = card(row, origin)
                name = esc(companies[day][label]["name"])
                links.append(f'<a href="#{anchor(day)}-{label}">{day[:7]}　{name}</a>')
    n = counts.get("targets", 0)
    if n != len(cards):
        raise ValueError("表示した説明の件数に相違があります")
    rows = []
    for key in FIELDS:
        item = summary["fields"].get(key, {})
        rows.append([key, *[str(item.get(k, 0)) for k in ("same", "change", "varied")]])
    details = "、".join(esc(k)+str(v)+"件" for k, v in sorted(summary["explanations"].items())) or "該当なし"
    return f"""<section class="box" id="pairs"><h2>応答に二つの事実を添えたら</h2>
    <p>元の業績補足のうち、赤字や数値不足でも補強材料を挙げた例、売上高と営業損益がともに低下しても
    相反する材料があるとした例の延べ{n}社を調べました。</p>
    <p>強気側の説明　{details}。</p>
    {table(["反証側の見方", "一致", "相違", "揺れあり"], rows)}
    <small>両条件とも決算の補足あり。前の応答を保持し、新しい説明の有無だけを変えました。
    元の依頼と同じ会社を含めるために一緒に検査した別の{counts.get("paired", 0)-n}社は集計外です。
    対象の会社はその後の株価を使わずに選びました。</small><p>{"　".join(links)}</p></section>""", cards
