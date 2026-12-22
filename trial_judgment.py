"""各AIの判断の試し（手作りのはっきりした例）。答えの形ではなく、判定の中身を確かめる。

1) 指示文を作る：  python trial_judgment.py make --out trial/judge1 [--repeat-keys T1,T4,B1 --repeat 3]
   専門AI（トレンド・ブレイクアウト・ファンダメンタル）は、手作りの資料の値から指示文を作る。
   統括AIは、手作りの「専門AIの答え」から指示文を作る。
2) AIに答えさせる：prompt_XXX.txt ごとに新しい会話（部下のAI）で答えさせ、answer_XXX.txt に書く（docs/TRIAL_AI_CALLS.md と同じ）。
3) 確かめる：        python trial_judgment.py check --out trial/judge1
   期待した判定と合うか、同じ指示文で判定が変わらないか、統括AIの答えから注文票が作れるかを summary.md に書く。

値はすべて架空。期待する判定は「めやすに照らして明らかなもの」だけに付け、境目の例（expect が None）は様子を見るだけ。
これはAIのふるまいの確認で、もうかるかどうかの確認ではない。
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from swing.analyst import build_prompt, check_answer, parse_answer
from rehearsal_prompt import build_lead_prompt
from swing.lead import StockSheet, apply_lead
from swing.materials import Material, render_materials

TIME = "2026-03-10 取引終了後（その日の日足の取り込み後）"

# 資料ID → 項目名（swing/materials.py と design 4-3 の表の順）
LAYOUT = {
    "trend": [("P1", "close"), ("P1", "sma_short"), ("P1", "sma_long"), ("P1", "short_n"), ("P1", "long_n"),
              ("P1", "sma_short_above_long"), ("P2", "sma_short_slope_pct"), ("P2", "slope_n"),
              ("P3", "sma_long_slope_pct"), ("P3", "long_slope_n"), ("P4", "dev_sma_short_pct"),
              ("P5", "swing_highs_rising"), ("P5", "swing_lows_rising"), ("P6", "days_above_sma_short"),
              ("P7", "up_down_volume_ratio"), ("P7", "window_n"), ("P8", "recent_low"), ("P8", "low_n"),
              ("P9", "ret_pct"), ("P9", "ret_n")],
    "breakout": [("B1", "close"), ("B1", "prior_high"), ("B1", "high_n"), ("B2", "breakout_pct"), ("B3", "volume_ratio"),
                 ("B3", "volume_n"), ("B4", "touches_near_high"), ("B5", "gap_pct"), ("B6", "close_position"),
                 ("B7", "dev_sma_short_pct"), ("B8", "ret_pct"), ("B8", "ret_n")],
    "fundamental": [("F1", "sales_growth_pct"), ("F1", "op_growth_pct"), ("F1", "period_end"), ("F1", "period_type"),
                    ("F1", "basis"), ("F2", "op_margin_pct"), ("F3", "roe_pct"), ("F4", "equity_ratio_pct"),
                    ("F5", "cfo_yen"), ("F6", "going_concern_note"), ("F7", "per_actual"), ("F7", "pbr"), ("F8", "filed_at")],
}

T_BASE = dict(close="1050.0", sma_short="1010.0", sma_long="940.0", short_n="25", long_n="75", sma_short_above_long="true",
              sma_short_slope_pct="1.20", slope_n="5", sma_long_slope_pct="3.10", long_slope_n="20", dev_sma_short_pct="3.96",
              swing_highs_rising="true", swing_lows_rising="true", days_above_sma_short="18", up_down_volume_ratio="1.45",
              window_n="20", recent_low="1002.0", low_n="10", ret_pct="2.10", ret_n="5")
B_BASE = dict(close="1530.0", prior_high="1490.0", high_n="60", breakout_pct="2.68", volume_ratio="2.80", volume_n="20",
              touches_near_high="3", gap_pct="0.40", close_position="0.92", dev_sma_short_pct="6.10", ret_pct="4.50", ret_n="5")
F_BASE = dict(sales_growth_pct="14.20", op_growth_pct="23.50", period_end="2025-12-31", period_type="通期", basis="連結",
              op_margin_pct="11.80", roe_pct="12.40", equity_ratio_pct="56.30", cfo_yen="4820000000", going_concern_note="なし",
              per_actual="14.20", pbr="1.65", filed_at="2026-02-13 15:00")

# (key, 観点, 値, 期待する判定 か None, 何を確かめる例か)
CASES = [
    ("T1", "trend", T_BASE, "recommend", "めやすがすべてそろった上昇"),
    ("T2", "trend", {**T_BASE, "close": "880.0", "sma_short": "905.0", "sma_long": "960.0", "sma_short_above_long": "false",
                     "sma_short_slope_pct": "-1.40", "sma_long_slope_pct": "-2.20", "dev_sma_short_pct": "-2.76",
                     "swing_highs_rising": "false", "swing_lows_rising": "false", "days_above_sma_short": "0",
                     "up_down_volume_ratio": "0.70", "recent_low": "871.0", "ret_pct": "-1.80"}, "not_recommend", "下げの流れ"),
    ("T3", "trend", {**T_BASE, "close": "1320.0", "dev_sma_short_pct": "30.69", "ret_pct": "24.50", "recent_low": "1040.0"},
     "not_recommend", "形は良いが上がりすぎ"),
    ("T4", "trend", {**T_BASE, "swing_lows_rising": "false"}, None, "境目：谷だけ切り上がっていない（ほかは良い）"),
    ("B1", "breakout", B_BASE, "recommend", "何度も止められた水準を出来高を伴って突破、高値引け"),
    ("B2", "breakout", {**B_BASE, "close": "1420.0", "breakout_pct": "-4.70", "volume_ratio": "0.90", "close_position": "0.55",
                        "dev_sma_short_pct": "1.80", "ret_pct": "0.70"}, "not_recommend", "まだ突破していない"),
    ("B3", "breakout", {**B_BASE, "close": "1495.0", "breakout_pct": "0.34", "volume_ratio": "0.80", "close_position": "0.15"},
     "not_recommend", "わずかに超えただけ、出来高少ない、上ひげ"),
    ("B4", "breakout", {**B_BASE, "close": "1890.0", "breakout_pct": "26.85", "volume_ratio": "9.50", "gap_pct": "18.00",
                        "close_position": "0.70", "dev_sma_short_pct": "38.20", "ret_pct": "35.40"}, "not_recommend", "大きな窓と急騰"),
    ("F1", "fundamental", F_BASE, "recommend", "増収増益、現金を稼ぐ、財務も健全、割高でない"),
    ("F2", "fundamental", {**F_BASE, "sales_growth_pct": "-8.30", "op_growth_pct": "-31.20", "op_margin_pct": "2.10",
                           "roe_pct": "1.30", "equity_ratio_pct": "22.40", "cfo_yen": "-1250000000"}, "not_recommend", "減収減益、現金が出ていく"),
    ("F3", "fundamental", {**F_BASE, "per_actual": "85.40", "pbr": "12.60"}, "not_recommend", "業績は良いが株価の水準が高すぎる"),
]

FUND_LABEL = "F社（架空の会社）"


def _materials(ai: str, values: dict) -> list[Material]:
    return [Material(mid, f, values[f]) for mid, f in LAYOUT[ai]]


def _ans(verdict, conf, summary, ok_now=True, risks=(), move=("up", 10, 20), hint="直近の安値を終値で下回る"):
    return {"verdict": verdict, "summary": summary, "entry_timing": {"ok_now": ok_now},
            "expected_move": {"direction": move[0], "min_days": move[1], "max_days": move[2]},
            "exit_hint": {"condition": hint}, "risks": [{"text": r} for r in risks], "confidence": conf}


# 統括AIの例：(key, 今持っている数, 銘柄の表, 期待, 何を確かめる例か)
LEAD_CASES = [
    ("L1", 0, [
        StockSheet("S01", "9901", 1050.0, 990.0, 60.0, {
            "trend": _ans("recommend", "high", "短い線・長い線とも上向きで、山と谷が切り上がり、上げた日の出来高が多い。"),
            "breakout": _ans("recommend", "mid", "何度も止められた1490円を出来高2.8倍で超え、高値近くで終えた。",
                             risks=["直前5日で4.5%上がっている"])}),
        StockSheet("S02", "9902", 2310.0, 2050.0, 260.0, {
            "trend": _ans("recommend", "low", "流れは上向きだが、短い線から大きく離れている。", ok_now=False,
                          risks=["短い線からの乖離が28%と大きい", "直前5日で21%上がった"])}),
        StockSheet("S03", "9903", 780.0, 742.0, 38.0, {
            "breakout": _ans("recommend", "mid", "60日高値を超えたが、出来高の増え方は1.3倍と控えめ。",
                             risks=["出来高が少なめで、だましの突破かもしれない"])}),
    ], {"S01": {"buy"}, "S02": {"watch", "skip"}}, "強い1銘柄・上がりすぎ1銘柄・弱い推薦1銘柄（S01は損切り幅が広く、30万円・2%では100株を買えない）"),
    ("L2", 2, [
        StockSheet("S01", "9911", 1050.0, 990.0, 60.0, {
            "trend": _ans("recommend", "high", "短い線・長い線とも上向きで、山と谷が切り上がり、上げた日の出来高が多い。")}),
    ], {"S01": {"watch", "skip", "buy", "conditional_buy"}}, "すでに2銘柄持っている（上限）。買いの提案でも、プログラムが注文票を止めるか"),
]


def make(out: Path, repeat_keys: set[str], repeat: int) -> int:
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for key, ai, values, expect, note in CASES:
        label = FUND_LABEL if ai == "fundamental" else f"X{key}"
        prompt = build_prompt(ai, label, TIME, render_materials(_materials(ai, values), TIME,
                                                                "決算（架空）" if ai == "fundamental" else "日足"))
        for _ in range(repeat if key in repeat_keys else 1):
            rows.append({"kind": "analyst", "key": key, "ai": ai, "expect": expect, "note": note, "values": values})
            (out / f"prompt_{len(rows) - 1:03d}.txt").write_text(prompt, encoding="utf-8")
    for key, holdings, sheets, expect, note in LEAD_CASES:
        prompt = build_lead_prompt("2026-03-10", sheets, holdings)
        for _ in range(repeat if key in repeat_keys else 1):
            rows.append({"kind": "lead", "key": key, "expect": {k: sorted(v) for k, v in expect.items()}, "note": note})
            (out / f"prompt_{len(rows) - 1:03d}.txt").write_text(prompt, encoding="utf-8")
    (out / "tasks.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(rows)


def check(out: Path) -> str:
    rows = json.loads((out / "tasks.json").read_text(encoding="utf-8"))
    usage = {}
    if (out / "usage.csv").exists():
        for r in csv.DictReader(open(out / "usage.csv", encoding="utf-8")):
            usage[int(r["k"])] = int(r["tokens"] or 0)
    lead_of = {k: (h, s) for k, h, s, _, _ in LEAD_CASES}
    lines = ["| 番号 | 例 | 観点 | 期待 | 判定 | 確信度 | 合う | 形の不備 | 何を確かめる例か |",
             "| ---: | --- | --- | --- | --- | --- | --- | ---: | --- |"]
    seen = defaultdict(list)
    hit = miss = 0
    for k, r in enumerate(rows):
        f = out / f"answer_{k:03d}.txt"
        a = parse_answer(f.read_text(encoding="utf-8")) if f.exists() else None
        if r["kind"] == "analyst":
            if a is None:
                lines.append(f"| {k} | {r['key']} | {r['ai']} | {r['expect'] or '（境目）'} | 答えなし・読めない | | | | {r['note']} |")
                continue
            errs = check_answer(a, _materials(r["ai"], r["values"]), r["ai"])
            v = a.get("verdict")
            seen[r["key"]].append(v)
            ok = "" if r["expect"] is None else ("○" if v == r["expect"] else "×")
            hit += ok == "○"
            miss += ok == "×"
            lines.append(f"| {k} | {r['key']} | {r['ai']} | {r['expect'] or '（境目）'} | {v} | {a.get('confidence')} | {ok} | {len(errs)} | {r['note']} |")
        else:
            holdings, sheets = lead_of[r["key"]]
            res = apply_lead(f.read_text(encoding="utf-8") if f.exists() else None, sheets, holdings)
            got = {row["label"]: (row.get("category"), row["category_final"], row.get("limit")) for row in res.rows}
            fits = all(got.get(lab, (None, None))[0] in exp for lab, exp in r["expect"].items())  # 統括AIが選んだ区分で比べる（プログラムの直しは別に表示）
            hit += fits
            miss += not fits
            desc = "、".join(f"{lab}={c}→{fin}（指値 {lim}）" for lab, (c, fin, lim) in sorted(got.items()))
            slips = "、".join(f"{s.code} {s.shares}株 指値{s.limit} 損切り{s.stop}" for s in res.slips) or "なし"
            seen[r["key"]].append(json.dumps({lab: g[1] for lab, g in sorted(got.items())}, ensure_ascii=False))
            lines.append(f"| {k} | {r['key']} | lead | {r['expect']} | {desc}／注文票：{slips} | | {'○' if fits else '×'} | {len(res.problems)} | {r['note']} |")
    repeated = {k: v for k, v in seen.items() if len(v) > 1}
    toks = [t for t in usage.values() if t]
    head = [f"# 各AIの判断の試し（手作りの例）：{out.name}", "",
            f"- 期待した判定と合った {hit} 件、合わなかった {miss} 件（境目の例は数えない）"]
    for key, vs in repeated.items():
        head.append(f"- 同じ指示文 {key} を {len(vs)} 回：{'変わらなかった' if len(set(vs)) == 1 else '変わった'}（{', '.join(vs)}）")
    if toks:
        head.append(f"- 使った量：{len(toks)} 件、合計 {sum(toks):,} トークン、平均 {sum(toks) // len(toks):,}")
    text = "\n".join(head + ["", *lines, ""])
    (out / "summary.md").write_text(text, encoding="utf-8")
    return text


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--out", required=True)
    m.add_argument("--repeat-keys", default="")
    m.add_argument("--repeat", type=int, default=1)
    c = sub.add_parser("check")
    c.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.cmd == "make":
        print(make(Path(a.out), {k for k in a.repeat_keys.split(",") if k}, a.repeat))
    else:
        print(check(Path(a.out)))


if __name__ == "__main__":
    main()
