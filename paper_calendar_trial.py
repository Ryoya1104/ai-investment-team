"""決算日の扱いだけを変える銘柄別の前向き比較。AI審査と模擬口座には戻さない。"""
from calendar import monthrange
from datetime import date, datetime, timedelta

from earnings_study import read
import light_dates
import light_links
import light_study
import paper_book as book
import paper_ir
import paper_selection
from swing.forward import digest, JST
from swing.record_store import save_once
import team_calendar_review as calendar
from team_forward import sessions, stamp
import team_inputs
import team_review

RULES = book.RULES
FOLDER = "calendar-trial"
NEXT = {"1Q": "2Q", "2Q": "3Q", "3Q": "FY", "FY": "1Q"}


def plus_months(d, n):
    year, month = divmod(d.year*12+d.month-1+n, 12)
    return date(year, month+1, monthrange(year, month+1)[1])


def period(current):
    if (not current or current.get("CurPerType") not in NEXT
            or not all(current.get(k) for k in ("CurPerEn", "CurFYEn", "DiscDate"))):
        return None
    kind = current["CurPerType"]
    end, fy = (date.fromisoformat(current[k]) for k in ("CurPerEn", "CurFYEn"))
    if (end != plus_months(end, 0) or fy != plus_months(end, {"1Q": 9, "2Q": 6, "3Q": 3, "FY": 0}[kind])):
        return None
    return NEXT[kind], plus_months(end, 3), plus_months(fy, 12) if kind == "FY" else fy


def estimate(rows, next_period, day):
    # 昨年までの同じ区分・同じ決算期の予定日を年ごとに1件。過去の予定は実績扱いしない。
    kind, end, fy = next_period
    history = {}
    for r in sorted(rows, key=lambda r: r["PubDate"]):
        if (r["PubDate"] > day or r["FQName"] != kind or r["FYE"] != light_dates.year_end(fy.isoformat())
                or not r["SchDate"] or r["SchDate"] > day):
            continue
        planned = date.fromisoformat(r["SchDate"])
        for i in range(1, 4):
            offset = (planned-plus_months(end, -12*i)).days
            if 1 <= offset <= 90:
                history[i] = offset
    if len(history) < 2:
        return None
    return dict(start=(end+timedelta(days=min(history.values()))).isoformat(),
                end=(end+timedelta(days=max(history.values()))).isoformat(), samples=len(history))


def evaluate(day, through, plan, current, rows, sources, today):
    def outcome(kind, reason, allowed=False, **extras):
        return dict(kind=kind, reason=reason, allowed=allowed, **extras)

    if plan.get("undecided"):
        return outcome("保留", "発表日未定の公表あり")
    if plan.get("upcoming"):
        when = plan["upcoming"][0]["SchDate"]
        far = (date.fromisoformat(when)-today).days > RULES["earnings_days"]
        return outcome("J-Quants", when+(" 予定" if far else " 決算が近いため除外"), far)
    if plan["status"] not in ("observed", "empty"):
        return outcome("保留", "予定履歴の取得・照合が未完了")
    if any(s["status"] == "変更・未定の記載あり" for s in sources):
        return outcome("保留", "公式IRに変更・延期・未定の記載")
    target = period(current)
    if not target or not current["CurPerEn"] <= current["DiscDate"] <= day:
        return outcome("保留", "決算実績または次の四半期を照合できず")
    kind, end, fy = target
    found = {tuple(d) for s in sources for d in s["dates"]}
    if found:
        if len(found) != 1:
            return outcome("保留", "公表日程の重複・不一致")
        when, year_month, quarter = found.pop()
        scheduled = date.fromisoformat(when)
        if ((year_month, quarter) != (fy.isoformat()[:7], kind) or not 0 < (scheduled-end).days <= 120):
            return outcome("保留", "対象決算期と公表日程の不一致")
        far = (scheduled-today).days > RULES["earnings_days"]
        return outcome("公表予定", when+(" 予定" if far else " 決算が近いため除外"), far)
    if not sources or any(s["status"] == "取得・照合失敗" for s in sources):
        return outcome("保留", "外部照合が未完了")
    if not plan.get("match") or (today-date.fromisoformat(current["DiscDate"])).days > 60:
        return outcome("保留", "直近60日以内の決算実績と公表履歴の一致を確認できず")
    forecast = estimate(rows, target, day)
    if not forecast:
        return outcome("保留", "同じ決算期の過去の予定が2年分未満")
    buffer = through+timedelta(days=RULES["earnings_days"])
    reason = f'{current["DiscDate"]} 発表済み。次の期末 {end.isoformat()}'
    if buffer >= end:
        return outcome("保留", reason+" が保有期間＋3暦日以内", forecast=forecast)
    return outcome("条件付き", reason, True, forecast=forecast)


def checked(path):
    value = read(path)
    if value.pop("checksum") != digest(value) or value["date"] != path.stem:
        raise ValueError("比較用記録が一致しません")
    return value


def save(folder, body):
    return save_once(folder, body["date"], dict(body, checksum=digest(body)), indent=2)


def register(root, home, row, market, sha, clock):
    day = row["date"]
    source = team_inputs.load(home/"sessions"/day/"inputs"/(day+".json"))
    if digest(source) != row["source"]:
        raise ValueError("元帳と判定資料が異なります")
    run = calendar.saved_run(root, source)
    link, = [e for e in run["events"] if e["kind"] == "links" and e["date"] == day]
    if link["status"] != "checked" or link["reviewed"] != source["report"]["cutoff"]:
        raise ValueError("照合時点が異なります")
    record = light_links.read(root, day, link["reviewed"], link["sha256"])
    study = light_study.read_saved(root, day, sha)
    entries = {e["code"]: e for e in record["entries"]}
    if (record["study_sha256"] != digest(study) or len(entries) != len(record["entries"])
            or sorted(entries) != sorted(c["code"] for c in study["candidates"])):
        raise ValueError("一次候補が一致しません")
    plans = light_dates.attach(root, record)
    if not link.get("dates") or "dates_error" in link or light_dates.counts(plans) != link["dates"]:
        raise ValueError("予定の照合不一致")
    trading = sessions(day, checked(home/"calendar"/(day+".json"))["sessions"])
    if trading[0] != row["next"]:
        raise ValueError("取引日が異なります")
    start = clock()
    deadline = book.moment(row["next"], 9)
    if not stamp(row["recorded"]) <= start < deadline:
        raise ValueError("比較の事前登録期限外")
    missing = [c for c, p in plans.items() if not p.get("upcoming") and not p.get("undecided")]
    sources = paper_ir.collect(missing, start.date())
    through = date.fromisoformat(trading[RULES["days"]-1])
    budget = team_review.Budget(**source["budget"])
    result = []
    for candidate in study["candidates"]:
        code, name = candidate["code"], candidate["name"]
        plan, evidence = plans[code], sources.get(code, [])
        rows = []
        if code in sources and plan["status"] == "observed":
            data = light_dates.as_of(root, day, code, stamp(link["reviewed"]))
            if not data or digest(data) != plan["sha256"]:
                raise ValueError("予定の履歴が変わりました")
            rows = data["rows"]
        result_day = evaluate(day, through, plan, entries[code].get("current"), rows, evidence, start.date())
        series = market[code]
        check = team_review.price_screen(series, budget)
        problem = paper_selection.exclude(check, row["account"], series, budget, "")
        order = None
        if not problem and result_day["allowed"]:
            order = book.simulated_order(day, row["account"], code, name, check, series[-1])
        result.append(dict(code=code, name=name, sources=evidence, calendar=result_day, problem=problem,
                           strict=bool(order and result_day["kind"] == "J-Quants"), order=order))
    now = clock()
    if (not start <= now < deadline or start.date() != now.date()
            or any(not start <= stamp(s["received"]) <= now for items in sources.values() for s in items)):
        raise ValueError("取得・登録時刻が期限外です")
    body = dict(date=day, original=row["checksum"], recorded=now.isoformat(), trading=trading,
                through=through.isoformat(), items=result, version=1)
    save(home/FOLDER/"plans", body)
    return body


def outcomes(plan, market, through):
    results = {}
    dates = [d for d in plan["trading"] if d <= through]
    for item in plan["items"]:
        order = item["order"]
        if not order:
            continue
        code = item["code"]
        state = dict(order=order, account=book.balance(order["capital"]))
        try:
            for day in dates:
                account = book.settle(dict(state, next=day), day, market.get(code, []))
                if not account["active"]:
                    break
                state = dict(account=account, order=None)
            if not dates or (account["active"] and dates[-1] < through):
                raise ValueError("期間を超えた持ち越し")
            results[code] = dict(event=account["event"], bought="buy" in account,
                                 closed=account["active"] is None, pnl=account.get("pnl"),
                                 asof=day, change=round(account["equity"]-order["capital"], 5))
        except ValueError:
            results[code] = dict(event="欠測・価格調整等で評価保留", held=True, closed=False)
    return results


def load(home, row):
    folder = home/FOLDER
    day = row["date"]
    path = folder/"plans"/(day+".json")
    if not path.exists():
        return None
    plan = checked(path)
    if (plan["version"] != 1 or plan["original"] != row["checksum"] or plan["trading"][0] != row["next"]
            or not stamp(row["recorded"]) <= stamp(plan["recorded"]) < book.moment(row["next"], 9)):
        raise ValueError("元の模擬記録と比較対象が一致しません")
    latest = max((folder/"marks"/day).glob("*.json"), default=None)
    if not latest:
        return plan
    mark = checked(latest)
    if mark["plan"] != digest(plan) or mark["date"] < row["next"]:
        raise ValueError("追跡結果の対象が異なります")
    return dict(plan, mark=mark)


def update(root, home, ledger, pending, clock):
    if not ledger:
        return
    last = ledger[-1]
    through = pending[0] if pending else last["date"]
    todo = []
    for row in ledger:
        plan = load(home, row)
        if not plan or through < row["next"] or not any(x["order"] for x in plan["items"]):
            continue
        mark = plan.pop("mark", None)
        if mark and (mark["date"] >= through or all(v["closed"] for v in mark["results"].values())):
            continue
        todo.append(plan)
    new = (not pending and last.get("source") and not load(home, last)
           and clock() < book.moment(last["next"], 9))
    if not todo and not new:
        return
    audit, coverage, sha = light_study.inputs(root, through)
    market, _ = light_study.market(root, through, audit, coverage)
    for plan in todo:
        result = outcomes(plan, market, through)
        save(home/FOLDER/"marks"/plan["date"], dict(date=through, plan=digest(plan), results=result))
    if new:
        register(root, home, last, market, sha, clock)
