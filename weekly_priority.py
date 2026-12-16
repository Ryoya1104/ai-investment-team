"""枠や余力で見送った1社だけを当日の先頭に移し、期末までの模擬損益を点検する。"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import replace

from signal_outcomes import references, settlements
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS
from swing.loss_study import market_gate
from weekly_review import command, prepare, week
from weekly_trials import CAPACITY


def contributions(key, before, after, delta):
    # 同日分・後続分は約定日でなくシグナル日で分ける。保有中の時価損益も含む。
    other = later = 0.0
    for k, original in before.items():
        if k == key:
            continue
        if k[0] < key[0]:
            if original != after[k]:
                raise ValueError("変更前の取引が変わりました")
            continue
        change = after[k].get("net", 0) - original.get("net", 0)
        if k[0] == key[0]:
            other += change
        else:
            later += change
    target = after[key].get("net", 0)
    if not math.isclose(target + other + later, delta, abs_tol=1e-6):
        raise ValueError("対象・同日・後続の差額と口座損益差が一致しません")
    return dict(target_yen=target, other_same_day_yen=other, later_yen=later, delta_yen=delta)


def summary(events):
    measured = [e for e in events if e["reference_5"] is not None]
    winners = [e for e in measured if e["reference_5"]["excess"] > 0]
    filled = [e for e in winners if e["outcome"] == "filled"]
    return dict(skipped=len(events), reasons=dict(Counter(e["reason"] for e in events)),
                outcomes=dict(Counter(e["outcome"] for e in events)), measured=len(measured),
                beat_etf=len(winners), beat_etf_filled=len(filled),
                beat_etf_filled_improved=sum(e["delta_yen"] > 1e-6 for e in filled))


def simulate(data, days, records, order):
    refs = references(data, days, records)
    available = {c: set(days) for c in data}

    def replay(rows):
        return checked_account(data, rows, order, days, available, None)

    base = replay(records)
    before, ledger = settlements(refs, base)
    accepted = {t.signal_date for t in base.trades}
    indices = {d: i for i, d in enumerate(days)}
    events = []
    groups = defaultdict(list)
    for day, code, reason in base.skipped:
        if reason not in CAPACITY:
            continue
        key = day, code
        after, balance = before, ledger
        # 当日の注文がゼロなら、先頭にしても同じ保有枠・現金で見送る。
        if day in accepted:
            i = indices[day]
            record = records[i]
            picks = sorted(record.picks, key=lambda p: p.code != code)
            if picks != record.picks:
                variant = records.copy()
                variant[i] = replace(record, picks=picks)
                after, balance = settlements(refs, replay(variant))
        status = after[key]["status"]
        event = dict(signal=day, code=code, reason=reason, reference_5=refs[key]["windows"].get("5"),
                     outcome=status, outcome_reason=after[key]["reason"], delta_yen=None)
        if status not in ("pending", "split"):
            event.update(contributions(key, before, after, balance.net - ledger.net))
        events.append(event)
        groups[week(day)].append(event)
    return dict(net=ledger.net, events=events, summary=summary(events),
                weeks={k: summary(v) for k, v in groups.items()})


def overlap(low, high):
    """同じシグナル日の同じ銘柄を突き合わせ、片方だけの見送りを除く。"""
    a, b = ({(r["signal"], r["code"]): r for r in rows} for rows in (low, high))
    common = a.keys() & b.keys()
    filled = [k for k in common if a[k]["outcome"] == b[k]["outcome"] == "filled"]
    winners = [k for k in filled if a[k]["reference_5"] and a[k]["reference_5"]["excess"] > 0]
    improved = [k for k in winners if min(a[k]["delta_yen"], b[k]["delta_yen"]) > 1e-6]
    return dict(common=len(common), low_only=len(a)-len(common), high_only=len(b)-len(common),
                filled_both=len(filled), beat_etf_filled_both=len(winners),
                improved_both=[dict(signal=d, code=c) for d, c in sorted(improved)])


def experiment(market, start, end):
    data, days, stamp = prepare(market, start, end)
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    paths = {order: simulate(data, days, records, order) for order in ("low_first", "high_first")}
    matched = overlap(paths["low_first"]["events"], paths["high_first"]["events"])
    return dict(date=end, start=start, data=stamp, stage="retrospective", model_calls=0,
                bps=COSTS.slippage_bps, paths=paths, overlap=matched)


def main(argv=None):
    report = command(experiment, __doc__, argv)
    for order, result in report["paths"].items():
        row = result["summary"]
        print(order, "見送り", row["skipped"], "5日到達", row["measured"],
              "ETF超過", row["beat_etf"], "うち優先で約定", row["beat_etf_filled"],
              "さらに期末損益も改善", row["beat_etf_filled_improved"])
    print("両経路共通で見送り・ETF超過・優先で約定・改善", len(report["overlap"]["improved_both"]))


if __name__ == "__main__":
    main()
