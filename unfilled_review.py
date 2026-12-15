"""未成立の指値について翌営業日始値と1単元の想定損失を事後照合する。"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from decimal import Decimal

from signal_outcomes import averages, reconcile, references
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS
from swing.indicators import locked_limit
from swing.loss_study import market_gate
from swing.sizing import SizingParams
from weekly_review import command, prepare


def inspect_one(pick, prior, entry, params):
    if (prior.code != pick.code or entry.code != pick.code or entry.date <= prior.date or entry.factor != 1
            or pick.limit is None or pick.stop is None or not 0 < pick.stop < pick.limit
            or not 0 < entry.l <= min(entry.o, entry.c) <= max(entry.o, entry.c) <= entry.h):
        raise ValueError("未成立注文と翌営業日の価格を確認してください")
    if locked_limit(entry) and entry.c > prior.c:
        return dict(cause="locked_up", status="not_assessed")
    if entry.l <= pick.limit:
        raise ValueError("未成立の記録に指値以下の安値があります")
    # 固定した元本と比べるだけで、実際の余力は使わない。売買の再現や注文の差し替えは行わない。
    price, stop = Decimal(str(entry.o)), Decimal(str(pick.stop))
    cash = price * params.lot
    risk = (price - stop) * params.lot
    capital = Decimal(str(params.capital_yen))
    cash_over = cash > capital
    risk_over = risk > capital * Decimal(str(params.risk_fraction))
    status = "outside" if cash_over or risk_over else "within"
    return dict(cause="above_limit", status=status, open_gap=entry.o / pick.limit - 1,
                low_gap=entry.l / pick.limit - 1, lot_cash=float(cash), lot_risk=float(risk),
                over_cash=cash_over, over_risk=risk_over)


def summarize(items):
    matured = [r["windows"]["5"] for r in items if "5" in r["windows"]]
    return dict(averages(items)["5"], beat_etf=sum(v["excess"] > 0 for v in matured),
                positive_and_beat=sum(v["stock"] > 0 and v["excess"] > 0 for v in matured))


def diagnose(data, days, records, account, refs, params):
    original = reconcile(refs, account)
    picks = {(rec.date, p.code): p for rec in records for p in rec.picks}
    positions = {day: i for i, day in enumerate(days)}
    index = {c: {b.date: b for b in series} for c, series in data.items()}
    rows = []
    for trade in account.trades:
        if trade.result.filled or trade.result.reason != "not_filled":
            continue
        day, code = trade.signal_date, trade.code
        pos = positions[day] + 1
        if pos == len(days) or (day, code) not in picks or days[pos] not in index[code]:
            raise ValueError("指値または判定日の価格がありません")
        result = inspect_one(picks[day, code], index[code][day], index[code][days[pos]], params)
        rows.append(dict(refs[day, code], evaluated=days[pos], **result))
    if len(rows) != original["counts"].get("not_filled", 0):
        raise ValueError("未成立件数が口座と一致しません")
    groups = {name: summarize([r for r in rows if r["status"] == name])
              for name in ("outside", "within", "not_assessed")}
    return dict(counts=original["counts"], net=original["net"], causes=dict(Counter(r["cause"] for r in rows)),
                all=summarize(rows), groups=groups, rows=rows)


def experiment(market, start, end):
    data, days, stamp = prepare(market, start, end)
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    refs = references(data, days, records)
    available = {c: set(days) for c in data}
    params = SizingParams()
    results = {}
    for order in ("low_first", "high_first"):
        account = checked_account(data, records, order, days, available, None)
        results[order] = diagnose(data, days, records, account, refs, params)
    return dict(date=end, start=start, data=stamp, stage="retrospective", model_calls=0,
                bps=COSTS.slippage_bps, sizing=asdict(params), paths=results)


def main(argv=None):
    report = command(experiment, __doc__, argv)
    for order, result in report["paths"].items():
        print(order, "指値未成立", len(result["rows"]), "件、5日後の未評価", result["all"]["pending"], "件")
        for key, group in result["groups"].items():
            print(key, "評価済み", group["n"], "件、プラスかつETF超え", group["positive_and_beat"], "件")


if __name__ == "__main__":
    main()
