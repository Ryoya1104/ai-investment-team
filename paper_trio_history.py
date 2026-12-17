"""保存済みの月初標本による探索。回答と順位を固定してから過去の損益を求める。"""
import argparse
from datetime import date
from pathlib import Path

from earnings_study import read
import paper_book as book
import paper_selection as selection
import paper_trio as trio
from swing.forward import digest
import team_exchange as ex
import team_inputs
import team_monthly_dates as dates
import team_session

SPEC = dict(version=1, shares=100, days=5, capital=300000, slots=1, fee_bps=5, risk_pct=2,
            trailing="low_first", entry="next_day_limit", historical=True, orders=False)


def frozen(folder, day):
    data = read(folder/(day+".json"))
    if data["date"] != day or data["checksum"] != digest({k:v for k,v in data.items() if k!="checksum"}):
        raise ValueError("保存資料に差があります")
    return data


def prepare(folder, day):
    source = frozen(folder/"history", day)
    signals = frozen(folder/"publications"/"inputs", day)
    checks = frozen(folder/"calendar-review"/"inputs", day)
    spec = read(folder/"calendar-review"/"plan"/(day+".json"))
    if (spec != dates.plan(source, signals, spec["snapshot"]) or checks["spec"] != digest(spec)
            or checks["daily"].keys() != signals["packets"].keys()
            or any(book.RULES[k] != SPEC[k] for k in ("capital", "slots", "shares", "fee_bps", "days", "risk_pct"))):
        raise ValueError("価格・決算・予定の照合元または比較条件が異なります")
    periods, pool = {}, {}
    for d, packet in sorted(signals["packets"].items()):
        if d != packet["date"] or packet["rows"].keys() != checks["daily"][d].keys():
            raise ValueError("候補日・銘柄の対応が異なります")
        trials = []
        for label, row in packet["rows"].items():
            check = checks["daily"][d][label]
            gate = check["screen"]
            if row["code"] != check["code"]:
                raise ValueError("会社の対応が異なります")
            if gate["status"] != "passed":
                continue
            if check["calendar"]["status"] != "known" or check["calendar"]["next"]["PubDate"] >= d:
                raise ValueError("候補日以降の予定が混入しました")
            points, _ = selection.score(row["research"]["signals"])
            trials.append(dict(code=row["code"], name=row["name"], original=label, screen=gate,
                               score=points, loss=round((gate["limit"]-gate["stop"])*SPEC["shares"], 4)))
        periods[d] = [r for r in selection.rank(trials) if r.get("label")]
        for r in periods[d]:
            orig = r["original"]
            row = packet["rows"][orig]
            key = digest(["trio-v1", d, orig])
            pool[key] = (r, dict(research=dict(row["research"], screen=r["screen"])), packet["notes"].get(orig))
    anon, notes = {}, {}
    for i, key in enumerate(sorted(pool), 1):
        item, row, flags = pool[key]
        lab = item["id"] = f"S{i:02d}"
        anon[lab] = row
        if flags:
            notes[lab] = flags
    cases = ex.financial_cases(ex.public_cases(anon, include_flat=True, defer_rebound=True), notes)
    meta = dict(kind="monthly_trio_v1", cutoff=day, source_sha256=digest(
        [SPEC, digest(source), digest(signals), digest(checks), periods, trio.GUIDE, trio.HEADER]))
    return source, periods, meta, cases


def decide(folder, day, out, limit=0):
    source, periods, meta, cases = prepare(folder, day)
    runner = settings = None
    if limit:
        if (out/"calls").exists() or limit != len(trio.ROLES):
            raise ValueError("新規試行は1回のみ。既存結果は上限0で照合してください")
        from paper_daily import connect
        settings, runner = connect()
    plan = team_session.plan_for(out, meta, cases, book.RULES["model"], settings)
    result, used = trio.evaluate(out, plan, cases, limit, runner)
    if result["state"] != "complete":
        raise ValueError("3役の回答が不足しています "+result["stopped_at"])
    return source, periods, result, used


def simulate(source, periods, response, market):
    if response["state"] != "complete":
        raise ValueError("判定が未完了です")
    rows = response["comparison"]["rows"]
    if sorted(rows) != sorted(r["id"] for vs in periods.values() for r in vs):
        raise ValueError("回答の重複・欠落")
    calendar = source["calendar"]
    results = {}
    for arm in trio.ARMS:
        states, months = [], []
        prev = None
        for day, records in periods.items():
            i = calendar.index(day)
            dates = calendar[i:i+SPEC["days"]+1]
            if len(dates) != SPEC["days"]+1 or prev and prev >= day:
                raise ValueError("期間の重複または評価日の不足")
            prev = dates[-1]
            snapshot = {r["id"]:r for r in records}
            start = book.balance(states[-1]["account"]["cash"] if states else SPEC["capital"])
            today = {r["code"]:[market[day][r["code"]]] for r in records}
            state = trio.allocate(arm, start, day, snapshot, rows, today)
            states.append(state)
            order = state["order"]
            if order:
                code = order["code"]
                bars = []
                for d in dates:
                    bar = market[d][code]
                    if not bar or bar.date != d or bar.code != code:
                        raise ValueError("価格・コードが不一致です")
                    bars.append(bar)
                    if d == day:
                        continue
                    account = trio.advance(dict(state, next=d), d, {code: bars})
                    state = dict(account=account, order=None)
                    states.append(state)
                    if not account["active"]:
                        break
                if account["active"]:
                    raise ValueError("期間末に未決済の保有があります")
            months.append(dict(day=day, code=order["code"] if order else None,
                               name=order["name"] if order else None,
                               pnl=round(state["account"]["equity"]-start["equity"], 5),
                               event=state["account"]["event"] if order else state["reason"]))
        result = trio.metrics(states)
        if abs(sum(m["pnl"] for m in months)-result["net"]) > 0.0001:
            raise ValueError("損益が残高と一致しません")
        results[arm] = dict(result, months=months)
    return results


def cross_check(source, periods, results, market):
    from decimal import Decimal as D
    from team_priority_exits import trade
    for stats in results.values():
        trades, wins, alternative = 0, 0, D(0)
        for month in stats["months"]:
            if not month["code"]:
                continue
            day = month["day"]
            at = source["calendar"].index(day)
            code = month["code"]
            row, = [r for r in periods[day] if r["code"] == code]
            gate = row["screen"]
            bars = [market[d][code] for d in source["calendar"][at:at+6]]
            if bars[1].o <= gate["stop"]:
                if month["pnl"] != 0:
                    raise ValueError("寄り付きで見送りの損益不一致")
                continue
            for method in ("trigger", "close"):
                outcome = trade(bars, gate, D(SPEC["capital"]), D("0.0005"), ("limit", "low_first", method))
                if outcome["state"] == "unresolved":
                    raise ValueError("独立検算で決済を確認できません")
                value = D(outcome.get("net", 0))
                if method == "trigger":
                    trades += int(outcome["state"] == "filled")
                    wins += int(value > 0)
                    if abs(float(value)-month["pnl"]) > 0.0001:
                        raise ValueError("月別損益の検算に差があります")
                else:
                    alternative += value
        if trades != stats["trades"] or wins != stats["wins"]:
            raise ValueError("決済数・勝ち数の検算に差があります")
        stats["close_exit"] = float(alternative)


def run(folder, day, out, limit):
    source, periods, response, used = decide(folder, day, out, limit)
    market = dates.prices.histories(folder, source)
    results = simulate(source, periods, response, market)
    cross_check(source, periods, results, market)
    summary = dict(date=day, spec=SPEC, proof=digest(response), model=book.RULES["model"],
                   calls=len(response["logs"]), months=len(periods), eligible=sum(map(len, periods.values())),
                   results=results)
    team_session.fixed(out/"verified", day, dict(summary, checksum=digest(summary)), True)
    print("過去の月初", day, "新規依頼", used)
    for k, r in results.items():
        print(k, r["submitted"], r["trades"], r["wins"], r["net"], r["drawdown"], r["close_exit"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, choices=[0, 3], default=0)
    args = parser.parse_args()
    run(team_inputs.private_folder(args.folder), args.date.isoformat(), team_inputs.private_folder(args.out), args.limit)
