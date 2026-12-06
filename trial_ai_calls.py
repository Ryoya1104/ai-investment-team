"""AIの呼び出しの試し（架空のデータ）。Proの利用枠の試しと、判定のぶれの測定に使う。

1) 指示文を作る：  python trial_ai_calls.py make --out trial/run1 --n 10 [--repeat 1]
   架空の株価（swing/synthetic.py）から、トレンドAIとブレイクアウトAIの指示文を n 件作る。
   repeat を2以上にすると、同じ指示文を繰り返し並べる（判定のぶれを測るため）。
   trial/run1/prompt_000.txt … と、答え合わせ用の trial/run1/tasks.pkl ができる。
2) AIに答えさせる：prompt_XXX.txt ごとに、新しい会話（部下のAI）で答えさせ、answer_XXX.txt に書く。
   使った量は usage.csv（k,tokens,ms）に書く（定期タスクの手順書 docs/TRIAL_AI_CALLS.md）。
3) 確かめる：        python trial_ai_calls.py check --out trial/run1
   答えの形と引用を確かめ、summary.md を書く。

実在の銘柄のデータは使わない（AIが過去を覚えている問題と、データの規約のため）。
"""

from __future__ import annotations

import argparse
import csv
import pickle
from collections import Counter, defaultdict
from pathlib import Path

from swing import backtest as bt
from swing.analyst import check_answer, parse_answer
from swing.daily import plan_day
from swing.screen import ScreenParams
from swing.synthetic import make_market


def make(out: Path, n: int, repeat: int = 1, seed: int = 11) -> int:
    out.mkdir(parents=True, exist_ok=True)
    market = make_market(n_codes=60, n_days=260, seed=seed)
    p = ScreenParams(min_avg_value=1)
    dates = sorted({s.date for s in bt.find_signals(market, p, "0000", "9999")}, reverse=True)
    tasks = []
    for d in dates:
        for t in plan_day(market, d, p, cap=None).tasks:
            tasks.append((f"{d} {t.label}", t.ai, t.materials, t.prompt))
            if len(tasks) >= n:
                break
        if len(tasks) >= n:
            break
    rows = []
    for r in range(repeat):
        for key, ai, ms, prompt in tasks:
            k = len(rows)
            (out / f"prompt_{k:03d}.txt").write_text(prompt, encoding="utf-8")
            rows.append((key, ai, ms))
    with open(out / "tasks.pkl", "wb") as f:
        pickle.dump(rows, f)
    return len(rows)


def check(out: Path) -> str:
    with open(out / "tasks.pkl", "rb") as f:
        rows = pickle.load(f)
    usage = {}
    if (out / "usage.csv").exists():
        for r in csv.DictReader(open(out / "usage.csv", encoding="utf-8")):
            usage[int(r["k"])] = (int(r["tokens"] or 0), int(r["ms"] or 0))
    n_answered = n_ok = 0
    errors: Counter = Counter()
    verdicts = defaultdict(list)
    lines = ["| 番号 | 観点 | 判定 | 確信度 | 不備の数 | 使った量（トークン） | 時間（秒） |", "| ---: | --- | --- | --- | ---: | ---: | ---: |"]
    for k, (key, ai, ms) in enumerate(rows):
        f = out / f"answer_{k:03d}.txt"
        tok, msec = usage.get(k, (0, 0))
        if not f.exists():
            lines.append(f"| {k} | {ai} | （答えなし） | | | {tok or ''} | {msec / 1000 if msec else ''} |")
            continue
        n_answered += 1
        a = parse_answer(f.read_text(encoding="utf-8"))
        if a is None:
            errors["JSONとして読めない"] += 1
            lines.append(f"| {k} | {ai} | 読めない | | 1 | {tok or ''} | {msec / 1000 if msec else ''} |")
            continue
        errs = check_answer(a, ms, ai)
        n_ok += not errs
        for e in errs:
            errors[e.split("：")[0].split("[")[0]] += 1
        verdicts[(key, ai)].append(a.get("verdict"))
        lines.append(f"| {k} | {ai} | {a.get('verdict')} | {a.get('confidence')} | {len(errs)} | {tok or ''} | {msec / 1000 if msec else ''} |")
    repeated = {k: v for k, v in verdicts.items() if len(v) > 1}
    changed = sum(1 for v in repeated.values() if len(set(v)) > 1)
    toks = [u[0] for u in usage.values() if u[0]]
    head = [
        f"# AIの呼び出しの試し（架空のデータ）：{out.name}",
        "",
        f"- 指示文 {len(rows)} 件、答え {n_answered} 件、確認を通った答え {n_ok} 件",
        f"- 使った量：記録 {len(toks)} 件、合計 {sum(toks):,} トークン、1件の平均 {sum(toks) // len(toks):,} トークン" if toks else "- 使った量：記録なし",
    ]
    if repeated:
        head.append(f"- 同じ指示文を2回以上送った {len(repeated)} 件のうち、判定が変わったのは {changed} 件")
    if errors:
        head.append("- 不備の内訳：" + "、".join(f"{k} {v}件" for k, v in errors.most_common()))
    text = "\n".join(head + ["", *lines, ""])
    (out / "summary.md").write_text(text, encoding="utf-8")
    return text


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--out", required=True)
    m.add_argument("--n", type=int, default=10)
    m.add_argument("--repeat", type=int, default=1)
    c = sub.add_parser("check")
    c.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.cmd == "make":
        print(make(Path(a.out), a.n, a.repeat))
    else:
        print(check(Path(a.out)))


if __name__ == "__main__":
    main()
