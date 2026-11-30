"""Render a saved review as a readable Japanese Markdown report without model calls."""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

from investment_team import SPECIALISTS, validate_input


ROUTES = {
    "price_volume": "株価・出来高の条件",
    "earnings_growth": "業績の条件",
    "news": "重要開示の条件",
    "reversal": "下落後の反発条件",
}
ROLES = {
    "trend": "チャート分析・トレンド",
    "breakout": "チャート分析・高値突破",
    "reversal": "チャート分析・反発の持続性",
    "fundamentals": "業績・財務分析",
    "news": "開示・ニュース分析",
}
STATUSES = {"pass": "この条件を通過", "excluded": "この条件で除外", "insufficient_data": "情報不足"}
CHECKS = {
    "order_amount_checks": ("注文額", "amount_yen"),
    "earnings_window_checks": ("決算前後", None),
    "estimated_loss_checks": ("想定損失", "estimated_loss_yen"),
}
MODES = {
    "scripted_demo": "定型応答による試走",
    "openai_api": "OpenAI APIによる実モデル実行",
    "codex_historical_replay": "Codex経由の実モデル実行",
    "post_debate_risk_replay": "保存済み分析・議論を使ったリスクと統括の再実行",
    "order_risk_replay_with_reused_analyses": "一部の専門分析を再利用した実モデル実行",
    "price_volume_with_reused_specialists": "保存済み専門分析を使った議論と統括の再実行",
}


def paragraph(value):
    """Keep source text in one paragraph so it cannot introduce document structure."""
    return " ".join(str(value).splitlines()).replace("<", "&lt;").replace(">", "&gt;")


def findings(lines, title, result, body_key, unresolved_key):
    lines.extend(["", f"### {title}", ""])
    if result is None:
        lines.append("実行記録なし。")
        return
    lines.append(paragraph(result[body_key]))
    for item in result[unresolved_key]:
        lines.extend(["", f"- 確認が必要な点　{paragraph(item)}"])
    if result.get("evidence_ids"):
        lines.extend(["", "参照資料　" + "、".join(paragraph(item) for item in result["evidence_ids"])])


def render(report):
    data = report["source_data"]
    validate_input(data)
    summary = report["supervisor"]
    known = {candidate["code"] for candidate in data["candidates"]}
    selected = summary["selected_codes"]
    if not isinstance(selected, list) or any(code not in known for code in selected):
        raise ValueError("統括判断の銘柄が入力と一致しません。")
    rows = report["specialist_reviews"]
    if not isinstance(rows, list) or len({row["code"] for row in rows}) != len(rows):
        raise ValueError("専門分析の銘柄が重複しています。")
    analyses = {row["code"]: row["findings"] for row in rows}
    if set(analyses) != known or any(set(row) != set(SPECIALISTS) for row in analyses.values()):
        raise ValueError("候補と5担当の分析結果がそろっていません。")

    lines = [
        "# AI投資チームの比較レポート", "",
        f"判断時刻　{paragraph(data['as_of'])}",
        f"資料　{'架空データ' if data['synthetic'] else '実在銘柄の入力資料'}",
        f"実行　{MODES.get(report.get('mode'), '実行方法の記録なし')}",
        f"モデル　{paragraph(report.get('model') or '記録なし')}", "",
        "## 統括AIの提案", "", paragraph(summary["summary"]), "",
        "提案された銘柄　" + ("、".join(map(paragraph, selected)) if selected else "今回の提案はゼロ件"), "",
        "主な反対理由　" + paragraph(summary["strongest_objection"]),
    ]
    for item in summary["unresolved"]:
        lines.extend(["", "- 残る確認点　" + paragraph(item)])

    for candidate in data["candidates"]:
        code = candidate["code"]
        lines.extend(["", f"## {paragraph(candidate.get('name', code))}（{paragraph(code)}）", ""])
        routes = candidate.get("discovery_routes")
        if routes:
            lines.append("調査対象に入った入口　" + "、".join(ROUTES.get(route, paragraph(route)) for route in routes))
        else:
            lines.append("調査対象に入った入口　手動選定または経路の記録なし。")
        for role, title in ROLES.items():
            findings(lines, title, analyses[code][role], "conclusion", "uncertainties")
        lines.extend(["", "### 入力資料", ""])
        for evidence in candidate["evidence"]:
            source = evidence["source"]
            label = paragraph(evidence["id"]).replace("[", "").replace("]", "")
            if urlparse(source).scheme in ("https", "http"):
                source = f"[{label}]({source.replace('(', '%28').replace(')', '%29')})"
            else:
                source = f"{label}　{paragraph(source)}"
            lines.extend([f"- {source}　利用可能時刻 {paragraph(evidence['available_at'])}", ""])

    lines.extend(["", "## 強気・弱気の議論"])
    for role, title in (
        ("bull", "強気側の主張"), ("bear", "弱気側の反論"), ("rebuttal", "反論を受けた再応答"),
    ):
        findings(lines, title, report.get("debate", {}).get(role), "argument", "unresolved")

    lines.extend(["", "## リスク確認", "", paragraph(report.get("limit_status", "確認範囲の記録なし。"))])
    for key, (label, amount_field) in CHECKS.items():
        result = report.get(key)
        lines.extend(["", f"### {label}", ""])
        if result is None:
            lines.append("この実行では判定の記録なし。")
            continue
        for record in result["checks"]:
            status = STATUSES.get(record["status"], paragraph(record["status"]))
            amount = f"　{record[amount_field]}円" if amount_field and amount_field in record else ""
            lines.extend([f"- {paragraph(record['code'])}　{status}{amount}", ""])
    findings(lines, "リスク担当AI", report.get("risk_review"), "assessment", "missing_checks")
    lines.extend(["", "本人の売買判断と注文実行は、このレポートを確認した後の段階です。", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        result = render(json.loads(args.input.read_text(encoding="utf-8-sig")))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(result, encoding="utf-8")
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"レポート生成エラー　{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
