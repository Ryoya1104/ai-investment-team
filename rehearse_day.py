"""1日分の流れの予行演習（J-Quantsで使える最新の営業日を「今日」として流す。模擬運用ではない）。

J-Quantsで使える最新の営業日を「今日」とみなして（2026年12月16日のLight利用開始後は当日分。無料版なら約12週間遅れ）、
一次絞り込み → 専門AI（トレンド・ブレイクアウト）→ 統括AI → 注文票 → 記録 を通す。
実際の注文はしない。数値の既定値はすべて研究用の仮条件。手順書は docs/REHEARSAL.md。

1) python rehearse_day.py prepare --out output/rehearsal [--date YYYY-MM-DD] [--cap 5]
   output/rehearsal/<日付>/ に prompt_XXX.txt（専門AIへの指示文）と state.pkl ができる。
2) prompt_XXX.txt ごとに新しい部下のAIで答えさせ、answer_XXX.txt に書く。使った量は usage.csv（k,tokens,ms）。
3) python rehearse_day.py lead --out output/rehearsal/<日付>
   答えを確かめ、推薦のある銘柄があれば lead_prompt.txt（統括AIへの指示文）を作る。なければ作らない。
4) lead_prompt.txt があれば、新しい部下のAIで答えさせ、lead_answer.txt に書く（usage.csv の k は lead）。
5) python rehearse_day.py finish --out output/rehearsal/<日付>
   注文票・記録（record/<日付>.json）・本人が読む report.md を作る。
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import pickle
import re
import sys
import urllib.error
from pathlib import Path

from swing import backtest as bt
from swing.bars import bar_from_jquants, group_by_code
from swing.daily import apply_answers, plan_day
from rehearsal_prompt import build_lead_prompt
from swing.lead import LeadParams, apply_lead, build_sheets, dumps
from swing.paper import save_record
from swing.screen import ScreenParams
from swing.universe import stock_codes

HISTORY_DAYS = 150  # 指標と資料に要る日数（75日線・120日の山谷＋余裕）
CATEGORY_JA = {"buy": "買い推奨", "conditional_buy": "条件付き買い", "watch": "保留／監視継続", "skip": "購入見送り"}


def available_days(client, today: str) -> list[str]:
    """使える範囲の営業日。無料版の範囲の外を聞くと、範囲を書いた 400 が返るので、それを読んで聞き直す。"""
    from swing.jquants import business_days

    start = (dt.date.fromisoformat(today) - dt.timedelta(days=400)).isoformat()
    try:
        return business_days(client.calendar(start, today))
    except urllib.error.HTTPError as e:
        m = re.search(r"~ (\d{4}-\d{2}-\d{2})", e.read().decode("utf-8", "replace"))
        if e.code != 400 or not m:
            raise
        return business_days(client.calendar(start, m.group(1)))


def load_day(date: str | None, cache: str) -> tuple[str, dict, dict]:
    from swing.jquants import JQuantsClient

    client = JQuantsClient(cache_dir=cache)
    days = available_days(client, dt.date.today().isoformat())
    if date is None:
        date = days[-1]
    days = [d for d in days if d <= date][-HISTORY_DAYS:]
    if not days or days[-1] != date:
        raise SystemExit(f"{date} は使える範囲の営業日ではない")
    master = client.master(date)
    keep = stock_codes(master) | {bt.BENCHMARK_CODE}
    names = {str(r.get("Code")): str(r.get("CoName", "") or r.get("CompanyName", "")) for r in master}
    bars = []
    for k, d in enumerate(days, 1):
        bars += [b for b in map(bar_from_jquants, client.daily_bars(d)) if b is not None and b.code in keep]
        print(f"\r取り込み {k}/{len(days)} {d}", end="", file=sys.stderr)
    print(file=sys.stderr)
    by_code = group_by_code(bars)  # 分割の調整もここでする
    return date, by_code, names


def prepare(out_root: Path, date: str | None, cap: int, cache: str) -> Path:
    date, by_code, names = load_day(date, cache)
    plan = plan_day(by_code, date, ScreenParams(), cap=cap,
                    decision_time=f"{date} 取引終了後（その日の日足の取り込み後）")
    out = out_root / date
    out.mkdir(parents=True, exist_ok=True)
    for k, t in enumerate(plan.tasks):
        (out / f"prompt_{k:03d}.txt").write_text(t.prompt, encoding="utf-8")
    kept = set(plan.labels.values())
    with open(out / "state.pkl", "wb") as f:
        pickle.dump({"plan": plan, "series": {c: by_code[c] for c in kept},
                     "names": {c: names.get(c, "") for c in kept}}, f)
    print(f"{date}：候補 {len(plan.record.candidates)} 銘柄、AIに見せる {len(kept)} 銘柄、指示文 {len(plan.tasks)} 件 → {out}")
    return out


def _load(out: Path):
    with open(out / "state.pkl", "rb") as f:
        st = pickle.load(f)
    answers = {}
    for k, t in enumerate(st["plan"].tasks):
        f = out / f"answer_{k:03d}.txt"
        if f.exists():
            answers[(t.code, t.ai)] = f.read_text(encoding="utf-8")
    return st, answers


def lead(out: Path) -> str:
    st, answers = _load(out)
    plan = st["plan"]
    problems = apply_answers(plan, answers)
    sheets = build_sheets(plan, answers, st["series"])
    f = out / "lead_prompt.txt"
    if sheets:
        f.write_text(build_lead_prompt(plan.date, sheets), encoding="utf-8")
    elif f.exists():
        f.unlink()
    msg = f"答え {len(answers)}/{len(plan.tasks)} 件、形の不備 {len(problems)} 件、統括AIに渡す銘柄 {len(sheets)}"
    print(msg)
    return msg


def _usage(out: Path) -> dict[str, tuple[int, int]]:
    f = out / "usage.csv"
    if not f.exists():
        return {}
    return {r["k"]: (int(r["tokens"] or 0), int(r["ms"] or 0)) for r in csv.DictReader(open(f, encoding="utf-8"))}


def finish(out: Path) -> str:
    st, answers = _load(out)
    plan = st["plan"]
    problems = apply_answers(plan, answers)
    sheets = build_sheets(plan, answers, st["series"])
    la = out / "lead_answer.txt"
    res = apply_lead(la.read_text(encoding="utf-8") if la.exists() else None, sheets, names=st["names"])
    plan.record.picks = res.picks
    if res.problems:
        plan.record.note = (plan.record.note + "／" if plan.record.note else "") + "統括AI：" + "／".join(res.problems)
    save_record(plan.record, out / "record")
    (out / "lead_result.json").write_text(dumps(res.rows), encoding="utf-8")
    text = render_report(plan, sheets, res, problems, _usage(out), st["names"])
    (out / "report.md").write_text(text, encoding="utf-8")
    (out / "brief.md").write_text(render_brief(plan, res, st["names"]), encoding="utf-8")
    print(text)
    return text


def data_age(date: str, today: str | None = None) -> str:
    """データの日付が、実行した日（日本時間）からどれだけ前か。"""
    today = today or dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()
    days = (dt.date.fromisoformat(today) - dt.date.fromisoformat(date)).days
    if days <= 0:
        return "当日のデータ"
    return f"{days}日前のデータ"


def split_slips(res):
    """注文票を、買い推奨と条件付き買い（条件の文と組）に分ける。"""
    cat = {p.code[:4]: p.category for p in res.picks}  # 注文票は4桁、記録は5桁
    cond = {str(r.get("code", ""))[:4]: r.get("condition") for r in getattr(res, "rows", [])}
    buys = [s for s in res.slips if cat.get(s.code[:4]) == "buy"]
    conds = [(s, cond.get(s.code[:4])) for s in res.slips if cat.get(s.code[:4]) == "conditional_buy"]
    return buys, conds


def render_brief(plan, res, names, label: str = "予行演習（注文しない）") -> str:
    """本人にチャットで届ける短い知らせ。結論と注文票だけ。詳しくは report.md。"""
    lines = [f"AUTOVEST {plan.date}｜{label}"]
    buys = [p for p in res.picks if p.category == "buy"]
    others = [p for p in res.picks if p.category != "buy"]
    if not res.picks:
        lines.append("今日の買い候補：なし（どのAIも推薦しなかった）")
    else:
        lines.append(f"今日の買い候補：{len(buys)}件" + (
            "（ほか " + "、".join(f"{p.code[:4]} {names.get(p.code, '')} {CATEGORY_JA.get(p.category, p.category)}"
                                 for p in others) + "）" if others else ""))
    buy_slips, cond_slips = split_slips(res)
    for s in buy_slips:
        lines += ["```", *s.lines(), "```"]
    for s, cond in cond_slips:
        lines.append(f"条件付き {s.code[:4]}：{cond or '条件が空'}（満たすまで入れない）")
    if res.problems:
        lines.append("注意：" + "／".join(res.problems))
    return "\n".join(lines) + "\n"


def render_report(plan, sheets, res, problems, usage, names) -> str:
    rec = plan.record
    counts = {c: sum(p.category == c for p in res.picks) for c in CATEGORY_JA}
    lines = [
        f"# AUTOVEST 予行演習：{plan.date}（模擬運用ではありません。注文はしません）",
        "",
        f"J-Quantsで使える最新の営業日（{plan.date}、{data_age(plan.date)}）を「今日」とみなして、1日の流れを通した結果です。"
        "数値の条件（絞り込み・損切り・トレイル幅・1日に見る数）はすべて研究用の仮の値です。",
        "",
        "## 今日の結論",
        "",
        "、".join(f"{CATEGORY_JA[c]} {n}件" for c, n in counts.items()) if res.picks else "統括AIに渡す銘柄なし（どのAIも推薦しなかった）",
        "",
        "## 注文票（予行演習なので入れない）",
        "",
    ]
    buy_slips, cond_slips = split_slips(res)
    if buy_slips:
        for s in buy_slips:
            lines += ["```", *s.lines(), "```", ""]
    else:
        lines += ["なし", ""]
    if cond_slips:
        lines += ["## 条件付き買い（条件を満たすまで入れない。模擬口座では買ったことにしない）", ""]
        for s, cond in cond_slips:
            lines += [f"条件：{cond or '（統括AIの条件が空）'}", "```", *s.lines(), "```", ""]
    lines += ["## 統括AIの判断", ""]
    if res.rows:
        lines += ["| 銘柄 | 区分 | 理由 | 想定保有 | 条件 | 確信度 | プログラムの直し |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for r in res.rows:
            name = names.get(r["code"], "")
            lines.append(f"| {r['code'][:4]} {name} | {CATEGORY_JA.get(r['category_final'], r['category_final'])} | "
                         f"{r.get('reason', '')} | {r.get('hold_days', '')} | {r.get('condition') or ''} | "
                         f"{r.get('confidence', '')} | {r.get('note', '')} |")
        lines.append("")
    v = rec.verdicts
    lines += [
        "## 途中の数",
        "",
        f"- 一次絞り込みの候補：{len(rec.candidates)} 銘柄（AIに見せた {sum(c.sent_to_ai for c in rec.candidates)}、1日の上限のくじで外れた {sum(not c.sent_to_ai for c in rec.candidates)}）",
        f"- 専門AIの判定：推薦 {sum(x.verdict == 'recommend' for x in v)}、推薦しない {sum(x.verdict == 'not_recommend' for x in v)}、"
        f"判断できない {sum(x.verdict == 'insufficient' for x in v)}（形の確認を通らず数えない {sum(not x.counted for x in v)}）",
        f"- 統括AIに渡した銘柄：{len(sheets)}",
    ]
    if problems or res.problems:
        lines.append("- 形の不備：" + "／".join(problems + res.problems))
    toks = {k: u[0] for k, u in usage.items() if u[0]}
    if toks:
        n_ai = sum(1 for k in toks if k != "lead")
        lines.append(f"- 使った量：AIの呼び出し {len(toks)} 回、合計 {sum(toks.values()):,} トークン"
                     f"（専門AI {n_ai} 回 {sum(t for k, t in toks.items() if k != 'lead'):,}、統括AI {toks.get('lead', 0):,}）")
    return "\n".join(lines) + "\n"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--out", default="output/rehearsal")
    p.add_argument("--date")
    p.add_argument("--cap", type=int, default=5, help="1日にAIに見せる銘柄の上限（仮）")
    p.add_argument("--cache", default="local-data/jquants")
    for name in ("lead", "finish"):
        sub.add_parser(name).add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "prepare":
        prepare(Path(a.out), a.date, a.cap, a.cache)
    elif a.cmd == "lead":
        lead(Path(a.out))
    else:
        finish(Path(a.out))


if __name__ == "__main__":
    main()
