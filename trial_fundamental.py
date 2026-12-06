"""ファンダメンタルAIを、実際の決算（J-Quants無料版の /fins/summary）で試す。

1) python trial_fundamental.py make --out trial/fund1 --date 2026-09-11 --codes 30310,42740,...
   銘柄ごとに決算と終値を取り、資料と指示文（prompt_XXX.txt）を作る。資料が作れない銘柄は理由を残す。
2) prompt ごとに新しい部下のAIで answer_XXX.txt を作る（docs/TRIAL_AI_CALLS.md と同じ頼み方）。
3) python trial_fundamental.py check --out trial/fund1 → summary.md（判定・形の確認・引用の一致）。
これはAIのふるまいの確認で、もうかるかどうかの確認ではない。J-Quantsのデータはリポジトリに入れない。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from swing.analyst import build_prompt, check_answer, parse_answer
from swing.fundamentals import fundamental_materials
from swing.jquants import JQuantsClient
from swing.materials import Material, render_materials


def make(out: Path, date: str, codes: list[str]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    cl = JQuantsClient()
    rows = []
    for code in codes:
        fins = cl._get("/fins/summary", {"code": code})
        bars = cl._get("/equities/bars/daily", {"code": code, "date": date})
        close = float(bars[0]["C"]) if bars and bars[0].get("C") not in (None, "") else None
        mats = fundamental_materials(fins, close, date) if close else None
        if mats is None:
            rows.append({"code": code, "skip": "終値か、比べられる前年の決算がない"})
            continue
        time = f"{date} 取引終了後"
        prompt = build_prompt("fundamental", f"コード{code[:4]}", time, render_materials(mats, time, "決算（J-Quants）"))
        k = sum(1 for r in rows if "skip" not in r)
        (out / f"prompt_{k:03d}.txt").write_text(prompt, encoding="utf-8")
        rows.append({"code": code, "k": k, "materials": [m.__dict__ for m in mats]})
    (out / "tasks.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"指示文 {sum('k' in r for r in rows)} 件、資料なし {sum('skip' in r for r in rows)} 件 → {out}")


def check(out: Path) -> str:
    rows = json.loads((out / "tasks.json").read_text(encoding="utf-8"))
    lines = ["| 銘柄 | 判定 | 確信度 | 形の不備 | 要約 |", "| --- | --- | --- | ---: | --- |"]
    for r in rows:
        if "skip" in r:
            lines.append(f"| {r['code'][:4]} | （AIを呼ばない） | | | {r['skip']} |")
            continue
        f = out / f"answer_{r['k']:03d}.txt"
        a = parse_answer(f.read_text(encoding="utf-8")) if f.exists() else None
        if a is None:
            lines.append(f"| {r['code'][:4]} | 答えなし・読めない | | | |")
            continue
        errs = check_answer(a, [Material(**m) for m in r["materials"]], "fundamental")
        lines.append(f"| {r['code'][:4]} | {a.get('verdict')} | {a.get('confidence')} | {len(errs)} | "
                     f"{str(a.get('summary', '')).replace('|', '／')} |")
        for e in errs:
            lines.append(f"| | | | | 不備：{e} |")
    text = "\n".join(lines) + "\n"
    (out / "summary.md").write_text(text, encoding="utf-8")
    print(text)
    return text


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--out", required=True)
    m.add_argument("--date", required=True)
    m.add_argument("--codes", required=True)
    sub.add_parser("check").add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "make":
        make(Path(a.out), a.date, a.codes.split(","))
    else:
        check(Path(a.out))


if __name__ == "__main__":
    main()
