"""完了した架空のチーム試験を再照合し、端末内だけで読めるHTMLにする。"""
from __future__ import annotations

import argparse
import tempfile
from datetime import datetime
from html import escape
from pathlib import Path

import light_brief
import team_debate
import team_review
import team_trial
from earnings_study import read
from swing.forward import JST


def replay(folder):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        _, brief = light_brief.demo(root)
        name = brief["packet"]["date"] + ".json"
        plan = read(folder / "plan" / name)
        budget = read(folder / "risk-plan" / name)["budget"]
        session = team_trial.Session(folder, brief, plan["model"], plan["settings"], None, 0)
        report, _ = team_review.assemble(root, session, team_review.Budget(**budget))
        return report


STYLE = """
*{box-sizing:border-box}body{margin:0;color:#193546;background:#f1f5f6;font:16px/1.65 system-ui,sans-serif}
main{max-width:1010px;margin:auto;padding:26px 20px}header,section{border-radius:16px;margin-bottom:20px;padding:24px}
header{background:#14364a;color:white}h1,h2,h3,p{margin:0 0 10px}h1{font-size:clamp(24px,4vw,34px)}
h2{font-size:22px}h3{font-size:17px;margin-top:20px}section{background:white;border:1px solid #dce7eb}
a{color:#075d59}nav a,nav span{display:inline-block;padding:5px 14px;border:1px solid #628390;
border-radius:24px;color:white;margin:6px 6px 0 0}header small{color:#93e7d4}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.grid div{background:#eef5f6;padding:12px;border-radius:10px}.grid b{display:block;font-size:18px}
.grid small,footer{color:#4f6877}table{border-collapse:collapse;width:100%;font-size:15px}
td,th{border-bottom:1px solid #dce7eb;text-align:left;padding:10px 5px;vertical-align:top}
th{width:145px}td:nth-child(2){width:122px}td:last-child{overflow-wrap:anywhere}
.tag{display:inline-block;padding:1px 8px;background:#e8eff3;border-radius:5px;font-weight:600}
.plus{background:#dcf4ea;color:#166354}.minus{background:#fff0dd;color:#784014}
aside{border-left:4px solid #cd8a35;padding:12px;background:#fff6e8;margin:12px 0}
details{margin:14px 0}summary{cursor:pointer;font-weight:600;color:#115954}
footer{font-size:14px;overflow-wrap:anywhere}section:target{border:2px solid #14756e}
@media(max-width:680px){main{padding:12px}section,header{padding:15px}.grid{grid-template-columns:1fr}
tr{display:block;border-bottom:1px solid #dce7eb;padding:10px 0}th,td,td:nth-child(2){display:inline-block;
padding:2px;width:auto;border:0}td:last-child{display:block}th{margin-right:12px}}
@media print{section{break-inside:avoid}nav{display:none}}
"""

STATES = {"reviewed": "統括に提出", "no_recommendation": "推薦なし", "excluded": "資金・日程の条件外"}
BLOCKS = {"no_slot": "保有枠なし", "unknown_schedule": "決算予定を未確認", "near_earnings": "決算予定が近い",
          "outside_budget": "資金・損失枠を満たす単元なし", "no_exit": "損切り幅の算出不可"}
HELD = {"no_period": "前年同期の資料不足", "no_recent": "直近の決算関連開示なし"}


def line(title, item):
    if item["status"] == "held":
        return (f'<tr><th>{escape(title)}</th><td>保留</td>'
                f'<td>{HELD.get(item["reason"], "資料を照合できません")}</td></tr>')
    verdict = item["verdict"]
    tint = "plus" if verdict in ("推薦", "支持") else "minus" if verdict in ("非推薦", "反論") else ""
    topic = escape(item.get("issue", ""))
    text = escape(item["evidence"])
    return (f'<tr><th>{escape(title)}</th><td><span class="tag {tint}">{escape(verdict)}</span></td>'
            f'<td>{f"<b>{topic}</b>　" if topic else ""}{text}</td></tr>')


def card(label, row):
    views = "".join(line(title, row["views"][role]) for role, (title, _) in team_debate.VIEWS.items())
    views += line("逆張り（研究）", row["rebound"])
    parts = [f'<section id="{escape(label)}"><h2>架空企業 {escape(label)}　{STATES[row["status"]]}</h2>',
             f'<h3>各担当が選んだ根拠</h3><table>{views}</table>']
    if row["debate"]:
        parts.append('<h3>議論と再応答</h3>')
        if row["shared_source"]:
            parts.append("<aside>強気と弱気が同じ資料を引用しました。独立した反証は確認できません。</aside>")
        parts.append("<table>" + "".join(line(title, row["debate"][role])
                                         for role, (title, _) in team_debate.TURNS.items()) + "</table>")
    screen = row.get("screen")
    if screen and screen["status"] == "passed":
        risk = row["risk"]
        parts.append(f"""<h3>リスク担当　{escape(risk["verdict"])}</h3>
        <p><b>{escape(risk["source"])}</b>　{escape(risk["evidence"])}</p>
        <div class="grid"><div><small>仮の投資額</small><b>{screen["cost"]:,}円</b></div>
        <div><small>想定損失</small><b>{screen["loss"]:,}円</b></div>
        <div><small>仮の株数</small><b>{screen["shares"]:,}株</b></div></div>
        <details><summary>仮の試算条件を見る</summary>
        買値上限 {screen["limit"]:,}円、初期損切り {screen["stop"]:,}円、追従幅 {screen["width"]:,}円。
        売買費用や急落時の価格差で実際の損失が上回る可能性があります。</details>""")
    elif screen:
        parts.append(f'<p>{BLOCKS[screen["status"]]}</p>')
    parts.append('<a href="#top">比較に戻る</a></section>')
    return "".join(parts)


def render(report):
    stamp = datetime.fromisoformat(report["cutoff"]).astimezone(JST)
    rows, budget, lead = report["candidates"], report["budget"], report["lead"]
    nav = "".join(f'<a href="#{escape(k)}">{escape(k)}　{STATES[r["status"]]}</a>' for k, r in rows.items())
    cards = "".join(card(k, r) for k, r in rows.items())
    priority = lead.get("priority", "統括の対象なし")
    if priority in rows:
        priority = "優先して確認　" + priority
    focus = "重視した点　" + escape(lead["focus"]) if "focus" in lead else "条件を満たした候補はありません。"
    model = escape(report["model"].partition("@")[0])
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>AUTOVEST｜架空2社のチーム試験</title><style>{STYLE}</style><main id="top">
    <header><small>AUTOVEST　／　架空2社による動作試験</small>
    <h1>統括判断　{escape(priority)}</h1><p>{focus}</p>
    <p>架空の資料を使った調査の優先順位です。実在する銘柄の売買判断には使えません。</p>
    <nav>{nav}</nav></header>
    <section><h2>確認した条件</h2><p>資料の時点　{stamp:%Y年%m月%d日 %H:%M}（日本時間）</p>
    <div class="grid"><div><small>仮の資金</small><b>{budget["capital"]:,}円</b></div>
    <div><small>1回の想定損失枠</small><b>{budget["risk_pct"]:g}%</b></div>
    <div><small>保存済みのモデル回答</small><b>{len(report["calls"])}件</b></div></div>
    <p>同じモデルが担当ごとに資料を読み、根拠の項目と判定を選びました。表示文は選んだ元資料から作成しています。
    逆張りは研究用で、候補の選別には加えていません。</p></section>
    {cards}<footer>端末内の試験モデル　{model}　／　保存回答の再照合時の新規呼び出し 0回<br>
    資料の識別子　{escape(report["input_sha256"][:16])}　／　実口座接続・発注なし</footer>
    </main></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    html = render(replay(args.folder))
    with args.out.open("x", encoding="utf8") as stream:
        stream.write(html)
    print(args.out)


if __name__ == "__main__":
    main()
