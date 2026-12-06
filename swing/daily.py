"""1日分の流れ（段階1〜3の部分）：日足 → 一次絞り込み → AIに渡す資料と指示文 → AIの答えの確認 → 記録。

AIを呼ぶ部分はここに入れない（定期タスクの中で部下のAIを呼ぶ形か、手で答えを入れる形かは未決）。
plan_day で「誰に何を聞くか」を作り、AIの答えを apply_answers に渡すと、paper.DayRecord ができる。
数値の既定値（1日の上限など）はすべて研究用の仮条件。
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from . import indicators as ind
from .analyst import build_prompt, check_answer, parse_answer
from .backtest import find_signals
from .bars import Bar
from .materials import MATERIALS, Material, MaterialParams, render_materials
from .paper import Candidate, DayRecord, Verdict
from .screen import ScreenParams
from .select import cap_by_viewpoint, day_seed

VIEWPOINT_ORDER = ["trend", "breakout"]


@dataclass
class AiTask:
    code: str
    ai: str
    label: str  # その日だけの番号（S01 など）
    materials: list[Material]
    prompt: str


@dataclass
class DayPlan:
    date: str
    record: DayRecord
    tasks: list[AiTask] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)  # 番号 → 銘柄コード


def plan_day(by_code: dict[str, list[Bar]], date: str, p: ScreenParams = ScreenParams(),
             mp: MaterialParams = MaterialParams(), cap: int | None = 10, ais=("trend", "breakout"),
             decision_time: str | None = None) -> DayPlan:
    """その日の候補と、AIに聞くこと（指示文）を作る。資料が作れない組は、AIを呼ばずに「判断できない」と記録する。"""
    decision_time = decision_time or f"{date} 取引終了後（その日の日足の取り込み後）"
    signals = find_signals(by_code, p, date, date)
    keep, _cut = cap_by_viewpoint(date, signals, lambda s: s.viewpoints, cap, VIEWPOINT_ORDER)
    kept = {s.code for s in keep}
    rec = DayRecord(date)
    for s in signals:
        series = by_code[s.code]
        sma = ind.sma(series, s.i, p.short_ma)
        dev = series[s.i].ac / sma - 1 if sma else None
        rec.candidates.append(Candidate(s.code, list(s.viewpoints), dev, sent_to_ai=s.code in kept))
    order = sorted(kept)
    random.Random(day_seed(date, "autovest-labels")).shuffle(order)  # 番号から銘柄を推し量れないように並べ替える
    plan = DayPlan(date, rec, labels={f"S{k + 1:02d}": c for k, c in enumerate(order)})
    label_of = {c: lab for lab, c in plan.labels.items()}
    for code in sorted(kept):
        series = by_code[code]
        i = next(k for k, b in enumerate(series) if b.date == date)
        for ai in ais:
            ms = MATERIALS[ai](series, i, mp)
            if ms is None:
                rec.verdicts.append(Verdict(code, ai, "insufficient"))
                continue
            text = build_prompt(ai, label_of[code], decision_time, render_materials(ms, decision_time))
            plan.tasks.append(AiTask(code, ai, label_of[code], ms, text))
    return plan


def apply_answers(plan: DayPlan, answers: dict[tuple[str, str], str]) -> list[str]:
    """AIの答え（(銘柄コード, AI) → 答えの文）を確かめて記録に入れる。形の不備の一覧を返す。

    形や引用が合わない答えは counted=False（段階3で数えない）。読めない答えは「判断できない」として記録する。
    答えがない組は記録しない（呼べなかった）。
    """
    problems = []
    for t in plan.tasks:
        text = answers.get((t.code, t.ai))
        if text is None:
            continue
        ans = parse_answer(text)
        if ans is None:
            plan.record.verdicts.append(Verdict(t.code, t.ai, "insufficient", counted=False))
            problems.append(f"{t.label} {t.ai}：JSONとして読めない")
            continue
        errs = check_answer(ans, t.materials, t.ai)
        v = ans.get("verdict")
        if v not in ("recommend", "not_recommend", "insufficient"):
            v = "insufficient"
        plan.record.verdicts.append(Verdict(t.code, t.ai, v, counted=not errs))
        problems += [f"{t.label} {t.ai}：{e}" for e in errs]
    if problems:
        plan.record.note = "形の不備：" + "／".join(problems)
    return problems
