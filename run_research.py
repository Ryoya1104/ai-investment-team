"""Run four-route discovery, review, and reporting in a new output directory."""

import argparse
import json
import os
import sys
from pathlib import Path

from investment_team import OpenAIAnalyst, demo_analyst, review
from render_review import render
from reversal_discovery import discover


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(source, output, mode, model=None, analyst=None):
    """Retain completed stages and a failed manifest when a later stage fails."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"status": "running", "stage": "discovery", "mode": mode, "model": model}
    save_json(output / "manifest.json", manifest)
    try:
        save_json(output / "input.json", source)
        candidates = discover(source)
        save_json(output / "candidates.json", candidates)
        manifest["candidate_codes"] = [row["code"] for row in candidates["candidates"]]
        if not candidates["candidates"]:
            manifest.update(status="no_candidates", stage="completed")
            (output / "report.md").write_text(
                "# 候補探索の結果\n\n今回の仮条件では調査候補がゼロでした。分析と統括判断は未実行。\n",
                encoding="utf-8",
            )
        else:
            manifest["stage"] = "review"
            save_json(output / "manifest.json", manifest)
            if analyst is None:
                if mode == "scripted_demo":
                    analyst = demo_analyst
                elif mode == "openai_api":
                    api_key = os.environ.get("OPENAI_API_KEY")
                    if not api_key:
                        raise ValueError("OPENAI_API_KEY が必要です。")
                    analyst = OpenAIAnalyst(model, api_key)
                elif mode == "codex_historical_replay":
                    from codex_replay import CodexAnalyst
                    analyst = CodexAnalyst(model)
                else:
                    raise ValueError("不明な実行方法です。")
            report = review(candidates, analyst, specialist_workers=3)
            report.update(mode=mode, model=model)
            save_json(output / "review.json", report)
            manifest["stage"] = "report"
            save_json(output / "manifest.json", manifest)
            (output / "report.md").write_text(render(report), encoding="utf-8")
            manifest.update(status="completed", stage="completed")
        save_json(output / "manifest.json", manifest)
        return manifest
    except Exception as error:
        manifest.update(status="failed", error_type=type(error).__name__)
        save_json(output / "manifest.json", manifest)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scripted-check", action="store_true", help="定型応答による実行手順の検証")
    mode.add_argument("--api-model")
    mode.add_argument("--codex-model")
    args = parser.parse_args()
    selected = "scripted_demo" if args.scripted_check else (
        "openai_api" if args.api_model else "codex_historical_replay"
    )
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        manifest = run(data, args.output, selected, args.api_model or args.codex_model)
        print(json.dumps(manifest))
        return 0
    except Exception as error:
        print(f"実行に失敗しました（{type(error).__name__}）。出力先の manifest.json を確認してください。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
