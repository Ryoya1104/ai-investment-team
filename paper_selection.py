"""日次模擬運用専用。全一次候補を当時の資料と余力で検査し、上位のみ匿名化する。"""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime

import light_archive
import light_brief
import light_dates
import light_finance
import light_links
import light_news
import light_packet
import light_study
from light_team_check import calendar_label
from paper_book import RULES, funding_issue
from swing.forward import digest, JST
from swing.lead import exit_values
from swing.materials import MATERIALS
from swing.order_slip import round_down, round_up
from swing.record_store import save_once
from swing.screen import ScreenParams, screen_day
import team_calendar_review as calendar
import team_exchange
import team_financial_detail
import team_input_windows as windows
import team_inputs
import team_notes
import team_review
import team_signals

# 仮採点。欠測、開示の有無だけでは加減しない。AIには点数や順位の根拠文を送らない。
WEIGHTS = {"F1": 1, "F2": 2, "F3": 1, "F4": 2, "T4": 1, "B3": 1, "R1": 1}
CAP = 5


def score(signs):
    terms = []
    for key, weight in WEIGHTS.items():
        sign = signs.get(key)
        if sign:
            terms.append(dict(points=weight*sign, text=team_signals.describe(key, sign, forecast=True)))
    if signs.get("B1") == 1 and signs.get("B2") == 1:
        terms.append(dict(points=1, text="20日平均を超える出来高で60日高値を更新"))
    return sum(t["points"] for t in terms), terms


def exclude(check, account, series, budget, schedule):
    if account["active"]:
        return "保有中のため新規枠なし"
    status = check["status"]
    if status == "unknown_schedule":
        return "次回決算日を確認できず"
    if status == "near_earnings":
        return f'決算まで{budget.earnings_days}暦日以内（{schedule}）'
    if status == "outside_budget":
        exits = exit_values(series, len(series)-1)
        if exits:
            limit, stop = round_down(series[-1].c), round_up(exits[0])
            loss = (limit-stop)*RULES["shares"]
            ceiling = budget.capital*budget.risk_pct/100
            if loss > ceiling:
                return f'100株の想定損失 {loss:,.0f}円が上限 {ceiling:,.0f}円を超過（費用前）'
        return "100株の予算または損切り価格・追随幅が条件外"
    if status != "passed":
        return team_exchange.SCREENS[status]
    return funding_issue(account, check["limit"], check["stop"])


def research(root, record, entry, news, series, schedule, budget):
    # 収集時の比較用標本に含まれない会社にも同じ資料を構成。記号は採点後に振り直す。
    at = record["reviewed"]
    parts = []
    for role, factory in MATERIALS.items():
        items = factory(series, len(series)-1)
        part = dict(status="prepared", materials=[asdict(m) for m in items]) if items else dict(
            status="held", reason="price_unavailable", materials=[])
        parts.append(dict(label="S01", role=role, decision_time=at, **part))
    financial = light_packet.fundamental(entry, light_finance.details(root, record, entry),
                                         record["daily"]["status"])
    team_financial_detail.observe(root, record, entry, financial, entry["code"])
    parts.append(dict(label="S01", role="fundamental", decision_time=at, **financial))
    for part in parts:
        if part["status"] == "prepared":
            light_packet.check_fields(part["role"], part["materials"])
    windows.verify_release(record["date"], datetime.fromisoformat(at), news)
    parts.append(light_brief.news_row("S01", at, news))
    result = team_signals.prepare("S01", record["date"], at, parts, series, schedule, budget)
    notes = team_notes.identify(financial, datetime.fromisoformat(at), result["signals"])
    return result, notes


def rank(items):
    # 同点時は100株の損切りまでの金額、次にコードで固定。上限外も理由を残す。
    passed = sorted((r for r in items if not r.get("reason")),
                    key=lambda x: (-x["score"], x["loss"], x["code"]))
    for i, item in enumerate(passed, 1):
        item["rank"] = i
        if i <= CAP:
            item["label"] = f"S{i:02d}"
        else:
            item["reason"] = f"条件通過・{i}位のため上位{CAP}社の枠外"
    return passed + sorted((r for r in items if "rank" not in r), key=lambda x: x["code"])


def build(root, run, day, study, market, account, budget):
    events = [e for e in run["events"] if e["date"] == day]
    by_kind = {e["kind"]: e for e in events}
    if len(events) != len(by_kind) or not light_archive.reference(root, run, day):
        raise ValueError("夜間照合記録が不正です")
    link = by_kind["links"]
    at = datetime.fromisoformat(link["reviewed"]).astimezone(JST)
    record = light_links.read(root, day, link["reviewed"], link["sha256"])
    if (record["date"] != day or record["reviewed"] != link["reviewed"]
            or link["status"] != "checked" or record["daily"]["status"] != "observed"
            or record["study_sha256"] != digest(study) or study["date"] != day):
        raise ValueError("日足・開示と候補を照合できません")
    news = light_news.build(root, record)
    if light_news.summary(news) != link["disclosures"]:
        raise ValueError("開示の照合結果が変わりました")
    entries = {e["code"]: e for e in record["entries"]}
    inputs = {c["code"]: c for c in study["candidates"]}
    if (len(entries) != len(record["entries"]) or len(inputs) != len(study["candidates"])
            or entries.keys() != inputs.keys() or news["entries"].keys() != inputs.keys()):
        raise ValueError("一次候補と全社の照合対象が異なります")
    plans = {}
    if "dates" in link and "dates_error" not in link:
        plans = light_dates.attach(root, record)
        if plans.keys() != inputs.keys() or light_dates.counts(plans) != link["dates"]:
            raise ValueError("発表予定と照合結果が異なります")
    items, prepared = [], {}
    for code, c in inputs.items():
        series = market[code]
        if (series[-1].date != day or any(b.code != code for b in series)
                or screen_day(series, len(series)-1, ScreenParams(**study["screen"])) != c["viewpoints"]):
            raise ValueError("一次候補の日足または抽出理由が異なります")
        plan = plans.get(code, dict(status="error" if "dates_error" in link else "no_record"))
        schedule = calendar_label(plan)
        detail = calendar.explain(plan, {"schedule": schedule}, day)
        known = date.fromisoformat(schedule) if detail["status"] == "known" else None
        check = team_review.screen(series, at.date(), known, budget)
        reason = exclude(check, account, series, budget, schedule)
        item = dict(code=code, name=c["name"] or code, views=c["viewpoints"],
                    calendar=detail["text"], reason=reason)
        items.append(item)
        if reason:
            continue
        result, notes = research(root, record, entries[code], news["entries"][code], series, schedule, budget)
        if check != result["screen"]:
            raise ValueError("仮条件の再計算に差があります")
        points, terms = score(result["signals"])
        item.update(score=points, terms=terms, loss=round((check["limit"]-check["stop"])*RULES["shares"], 4))
        prepared[code] = (dict(name=item["name"], schedule=schedule, research=result), notes)
    items = rank(items)
    labels = {r["label"]: r["code"] for r in items if "label" in r}
    rows = {k: prepared[v][0] for k, v in labels.items()}
    notes = {k: prepared[v][1] for k, v in labels.items() if prepared[v][1]}
    report = dict(day=day, cutoff=link["reviewed"], model_calls=0, rows=rows,
                  stopped=by_kind["prices"]["status"] == "history_shortfall", filing_notes=notes)
    selection = dict(version=1, cap=CAP, items=items, universe=study["usable"]-1)
    return dict(date=day, stage="light_research", version=4, budget=asdict(budget), report=report,
                run_sha256=digest(run), labels=labels, selection=selection)


def freeze(root, path, run, day, study, market, account, budget):
    if path.exists():
        old = team_inputs.load(path)
        run = calendar.saved_run(root, old)
    snapshot = build(root, run, day, study, market, account, budget)
    if not path.exists():
        save_once(path.parent, day, dict(snapshot, checksum=digest(snapshot)), indent=2)
    if digest(team_inputs.load(path)) != digest(snapshot):
        raise ValueError("復元した選考・資料が初回と異なります")
    return snapshot


def compare(root, home, row):
    """旧方式の確定日を同時点で再集計。帳簿やAI回答に書き戻さない。"""
    day = row["date"]
    old = team_inputs.load(home/"sessions"/day/"inputs"/(day+".json"))
    if digest(old) != row["source"] or "selection" in old:
        raise ValueError("旧方式の確定した資料が必要です")
    run = calendar.saved_run(root, old)
    audit, coverage, sha = light_study.inputs(root, day)
    market, _ = light_study.market(root, day, audit, coverage)
    study = light_study.read_saved(root, day, sha)
    fresh = build(root, run, day, study, market, row["account"], team_review.Budget(**old["budget"]))
    if fresh["report"]["cutoff"] != old["report"]["cutoff"]:
        raise ValueError("比較する資料の時点が異なります")
    body = dict(date=day, original=row["checksum"], selection=fresh["selection"])
    save_once(home/"comparisons", day, dict(body, checksum=digest(body)), indent=2)
    return fresh
