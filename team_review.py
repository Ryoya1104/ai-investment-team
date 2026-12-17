"""架空候補の議論、反発の検討、仮の資金検査と統括の比較。発注機能なし。"""
from __future__ import annotations

import math
import tempfile
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import light_study
import team_debate
import team_trial
from swing.forward import JST, digest
from swing.indicators import sma
from swing.lead import LeadParams, exit_values
from swing.order_slip import make_slip
from swing.sizing import SizingParams


@dataclass(frozen=True)
class Budget:
    capital: int
    risk_pct: float
    positions: int
    earnings_days: int

    def __post_init__(self):
        if (type(self.capital) is not int or self.capital < 1 or type(self.positions) is not int
                or self.positions < 0 or type(self.earnings_days) is not int or self.earnings_days < 0
                or isinstance(self.risk_pct, bool) or not math.isfinite(self.risk_pct)
                or not 0 < self.risk_pct < 100):
            raise ValueError("仮の資金条件を確認してください")


def screen(series, review_day, scheduled, budget):
    if not budget.positions:
        return dict(status="no_slot")
    if scheduled is None or scheduled < review_day:
        return dict(status="unknown_schedule")
    if (scheduled - review_day).days <= budget.earnings_days:
        return dict(status="near_earnings")
    return price_screen(series, budget)


def price_screen(series, budget):
    """決算日を仮置きせず、資金・価格の条件だけを共通で確認する。"""
    exits = exit_values(series, len(series) - 1)
    if not exits:
        return dict(status="no_exit")
    sp = SizingParams(capital_yen=budget.capital, risk_fraction=budget.risk_pct / 100)
    last = series[-1]
    slip = make_slip(last.code, "", last.c, *exits, budget.capital, sp)
    if slip is None or slip.stop <= 0:
        return dict(status="outside_budget")
    cost = slip.limit * slip.shares
    if cost > budget.capital or slip.max_loss_yen > budget.capital * sp.risk_fraction + 1e-7:
        raise ValueError("仮の資金検査に失敗しました")
    return dict(status="passed", cost=cost, loss=slip.max_loss_yen, shares=slip.shares,
                limit=slip.limit, stop=slip.stop, width=slip.trail_width)


def rebound_facts(series):
    """逆張り研究枠。新しい候補や推薦票は加えない。"""
    if len(series) < 26:
        return {}
    last = series[-1]
    low = min(b.al for b in series[-10:])
    short = sma(series, len(series) - 2, 25)
    return {
        "recovery": f"直近10日の安値から終値までの戻り {(last.ac/low-1):+.2%}",
        "distance": f"前日の25日平均に対する当日安値の差 {(last.al/short-1):+.2%}、終値の差 {(last.ac/short-1):+.2%}",
        "pressure": f"前日比 {(last.ac/series[-2].ac-1):+.2%}、直近5営業日の騰落率 {(last.ac/series[-6].ac-1):+.2%}",
    }


def rebound(label, cutoff, series, call):
    facts = rebound_facts(series)
    if not facts:
        return dict(status="held", reason="日足不足")
    job = team_debate.question("rebound", label, cutoff, "逆張り研究。押し目からの反発が続く材料と弱さを比較。"
                               "戻りがあっても持続の裏付けが乏しければ判断保留。", facts,
                               team_debate.object_schema(source=facts, verdict=["反発を支持", "反発に懸念", "判断保留"]))
    return team_debate.exchange(call, job, facts)


def risk(label, cutoff, item, call):
    # 懸念の種類を引用先に結び付ける。例えば株価だけから利益の持続性を判断させない。
    concerns = {"trend": "反落の可能性", "breakout": "高値突破の持続性",
                "fundamental": "業績・財務の裏付け", "news": "開示の影響が不明確",
                "rebound": "戻りの持続性"}
    sources = {concerns[key]: value["evidence"] for key, value in item["views"].items() if "evidence" in value}
    sources[concerns["rebound"]] = item["rebound"]["evidence"]
    sources["急落時の想定損失超過"] = (f'仮の損切り価格での試算は{item["screen"]["loss"]:,.0f}円。'
                                '約定のずれと売買費用を含まない。')
    job = team_debate.question("risk", label, cutoff, "リスク担当。直前までの賛否と仮の試算を点検し、"
                               "残る懸念をsourceの一覧から選ぶ。不明なことを解消済みと扱わない。",
                               dict(analysis=item, concerns=sources),
                               team_debate.object_schema(source=sources, verdict=["要再確認", "監視可能"]))
    return team_debate.exchange(call, job, sources)


def supervisor(cutoff, candidates, call):
    if not candidates:
        return dict(status="no_eligible")
    choices = {}
    for label, item in candidates.items():
        choices[label] = dict(support=item["debate"]["bull"], objection=item["debate"]["bear"],
                              response=item["debate"]["reply"], risk=item["risk"], budget=item["screen"],
                              rebound=item["rebound"], repeat=item["shared_source"],
                              views={k: v.get("verdict", "保留") for k, v in item["views"].items()})
    job = team_debate.question("lead", "ALL", cutoff, "統括。賛否・未解決の懸念・資金を比較して、"
                               "本人が調査する優先候補を1社、または全件見送りを選ぶ。"
                               "repeatは賛否が同じ根拠を使ったことを示す。売買の許可ではない。",
                               choices, team_debate.object_schema(priority=["全件見送り", *choices],
                               focus=["上昇の持続性", "反証の強さ", "情報不足", "想定損失", "業績の裏付け"]))
    response = call(job)
    if response is None:
        return dict(status="unanswered")
    try:
        return dict(status="answered", **team_debate.parse(job, response))
    except (TypeError, ValueError, AttributeError):
        return dict(status="invalid")


def review(brief, series, schedules, budget, call):
    cutoff = brief["packet"]["inputs"]["decision_time"]
    stamp = datetime.fromisoformat(cutoff)
    if stamp.utcoffset() is None:
        raise ValueError("確認時刻に時差が必要です")
    review_day = stamp.astimezone(JST).date()
    day = brief["packet"]["date"]
    labels = brief["packet"]["inputs"]["candidates"].keys()
    if labels != series.keys() or labels != schedules.keys() or day > review_day.isoformat():
        raise ValueError("候補・資料の日付を確認してください")
    for bars in series.values():
        dates = [b.date for b in bars]
        if not dates or dates[-1] != day or dates != sorted(set(dates)) or len({b.code for b in bars}) != 1:
            raise ValueError("判断時点の日足と一致しません")
    rows = team_debate.discuss(brief, call)
    eligible = {}
    for label, item in rows.items():
        bars = series[label]
        item["rebound"] = rebound(label, cutoff, bars, call)
        if item["status"] != "debated":
            continue
        debate = item["debate"]
        item["shared_source"] = debate["bull"]["source"] == debate["bear"]["source"]
        item["screen"] = screen(bars, review_day, schedules[label], budget)
        if item["screen"]["status"] != "passed":
            item["status"] = "excluded"
            continue
        if item["rebound"]["status"] != "answered":
            item["status"] = "incomplete"
            continue
        item["risk"] = risk(label, cutoff, item, call)
        if item["risk"]["status"] != "answered":
            item["status"] = "incomplete"
            continue
        item["status"] = "reviewed"
        eligible[label] = item
    return dict(date=day, cutoff=cutoff, stage="synthetic_review", input_sha256=brief["input_sha256"],
                budget=asdict(budget), candidates=rows, lead=supervisor(cutoff, eligible, call))


def run(root, args):
    session = team_trial.local_session(root, args.out, args.engine, args.weights, args.limit)
    budget = Budget(args.capital, args.risk_pct, args.positions, args.earnings_days)
    return assemble(root, session, budget)


def assemble(root, session, budget):
    day = session.day
    audit, coverage, sha = light_study.inputs(root, day)
    market, _ = light_study.market(root, day, audit, coverage)
    study = light_study.read_saved(root, day, sha)
    if digest(study) != session.brief["packet"]["study_sha256"]:
        raise ValueError("候補の入力が変わりました")
    series = {label: market[code] for label, code in study["labels"].items()}
    review_day = datetime.fromisoformat(session.plan["cutoff"]).astimezone(JST).date()
    schedules = {label: review_day + timedelta(days=14) for label in series}
    settings = dict(date=day, session=digest(session.plan), labels=study["labels"], budget=asdict(budget),
                    lead=asdict(LeadParams()), lot=SizingParams().lot,
                    fictional_dates={k: v.isoformat() for k, v in schedules.items()})
    session.pin(session.out / "risk-plan", settings)
    result = review(session.brief, series, schedules, budget, session)
    result.update(plan_sha256=digest(settings), model=session.plan["model"],
                  calls=[{k: v for k, v in log.items() if k != "fresh"} for log in session.calls])
    if all(c["status"] == "completed" for c in session.calls) and all(
            r["status"] != "incomplete" and r["rebound"]["status"] == "answered"
            for r in result["candidates"].values()) and result["lead"]["status"] in ("answered", "no_eligible"):
        session.pin(session.out / "review", dict(result, checksum=digest(result)))
    elif session.runner is None:
        raise ValueError("完了していない試験のためレポートは作れません")
    return result, sum(c["fresh"] for c in session.calls)


def main(argv=None):
    args = team_trial.arguments(__doc__, argv, review=True)
    with tempfile.TemporaryDirectory() as folder:
        report, fresh = run(Path(folder), args)
    print("架空2社　新規試行", fresh, "回答記録", sum(c["status"] == "completed" for c in report["calls"]))
    for label, item in report["candidates"].items():
        print(label, item["status"], "逆張り研究", item["rebound"].get("verdict", "保留"),
              "リスク", item.get("risk", {}).get("verdict", "未実施"))
    print("統括の確認優先候補", report["lead"].get("priority", "保留"), "注文なし")


if __name__ == "__main__":
    main()
