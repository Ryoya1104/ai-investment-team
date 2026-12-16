"""研究用の確認画面で使う表と根拠の表示。"""
from html import escape as esc

from team_exchange import SKIP
from team_signals import describe


def table(head, rows):
    columns = "".join(f"<th>{label}</th>" for label in head)
    lines = []
    for row in rows:
        cells = "".join(f'<td data-label="{h}">{v}</td>' for h, v in zip(head, row, strict=True))
        lines.append("<tr>" + cells + "</tr>")
    return f'<table class="stack"><thead><tr>{columns}</tr></thead><tbody>{"".join(lines)}</tbody></table>'


def tag(text, style=""):
    return f'<span class="tag {style}">{esc(text)}</span>'


def evidence(case, key):
    if not key or key == SKIP:
        return "留保"
    if key == "F5":
        return "決算を比較する際の注意事項あり"
    return esc(describe(key, case["signs"][key]))


def priority_text(choice, rows):
    if choice == SKIP:
        return "優先なし"
    return f'<a href="#{choice}">{esc(rows[choice]["name"])}</a>'
