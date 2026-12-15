"""候補順ごとの約定を固定し、確定配当を含む損益と価格だけの損益を照合する。"""
from __future__ import annotations

from dataclasses import asdict
from datetime import date
from functools import partial
import math
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

from candidate_order import all_orders, bounds
from swing import dividends
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import breakdown, market_gate
from weekly_review import execute, prepare, source_parser
from weekly_trials import SEED, intraday_path, metrics


def source_url(text):
    if not isinstance(text, str) or any(c.isspace() for c in text):
        return False
    link = urlsplit(text)
    return link.scheme == "https" and bool(link.hostname) and link.username is None


def day(text):
    if not isinstance(text, str):
        raise ValueError("配当資料の日付がありません")
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text:
        raise ValueError("日付の形式を確認してください")
    return parsed


def verified(cash, days, symbols):
    payments = dividends.validate(cash, days)
    cutoff = day(cash.get("as_of"))
    if cash.get("basis") != "unadjusted_cash" or cutoff < day(days[-1]):
        raise ValueError("配当調整の有無または確認の基準日を確認してください")
    coverage = cash.get("coverage")
    if not isinstance(coverage, dict) or coverage.keys() != payments.keys() or not payments.keys() <= symbols:
        raise ValueError("配当の対象か確認記録に不足があります")
    for code, entries in cash["payments"].items():
        row = coverage[code]
        status = "confirmed" if entries else "none"
        if (not isinstance(row, dict) or row.get("state") != status or not source_url(row.get("url"))
                or not isinstance(row.get("note"), str) or not row["note"].strip()):
            raise ValueError(f"{code} の確定額または該当なしの根拠を確認してください")
        for item in entries:
            if (not source_url(item.get("calendar"))
                    or not day(item["ex_date"]) <= day(item.get("record_date")) <= cutoff
                    or day(item.get("confirmed_on")) > cutoff):
                raise ValueError(f"{code} の権利落ち・基準日・確定日を確認してください")
    return payments


def benchmark_income(bench, payments, cash):
    """期間初日の終値で1口を取得。分配金はその時点の口数で受け取り、再投資しない。"""
    if len(bench) < 2:
        raise ValueError("ETFの比較には2営業日以上が必要です")
    actual = {b.date: b.factor for b in bench[1:] if b.factor != 1}
    splits = {}
    if not isinstance(cash.get("benchmark_splits", []), list):
        raise ValueError("ETFの分割資料は一覧が必要です")
    for row in cash.get("benchmark_splits", []):
        ex_date, ratio = row["ex_date"], row["ratio"]
        if (ex_date not in actual or ex_date in splits or type(ratio) is not int or ratio < 2
                or not source_url(row.get("source"))
                or not math.isclose(1 / ratio, actual[ex_date], rel_tol=1e-12)):
            raise ValueError("ETFの分割日・分割比率・出典が日足と対応していません")
        splits[ex_date] = ratio
    if splits.keys() != actual.keys():
        raise ValueError("ETFの分割資料が不足しています")
    if not splits:
        return dividends.benchmark_return(bench, payments), None
    for row in cash["payments"][BENCHMARK_CODE]:
        amount, units = row.get("amount"), row.get("units")
        if (not source_url(row.get("source")) or type(units) is not int or units < 1
                or type(amount) not in (float, int) or not math.isfinite(amount) or amount <= 0
                or not math.isclose(amount / units, row["yen"], rel_tol=1e-12)):
            raise ValueError("ETFの当時の分配金額と口数を照合してください")
    per_unit = payments[BENCHMARK_CODE]
    if splits.keys() & per_unit.keys():
        raise ValueError("同日のETF分割と分配金には対応していません")
    holding, income = 1, []
    for bar in bench[1:]:
        holding *= splits.get(bar.date, 1)
        if bar.date in per_unit:
            income.append(dict(ex_date=bar.date, units=holding, per_unit=per_unit[bar.date],
                               cash=holding * per_unit[bar.date]))
    price = holding * bench[-1].c / bench[0].c
    if not math.isclose(price, bench[-1].ac / bench[0].ac, rel_tol=1e-12):
        raise ValueError("ETFの分割後の口数と調整済み価格が一致しません")
    total = sum(row["cash"] for row in income)
    return price - 1 + total / bench[0].c, dict(final_units=holding, price_return=price - 1,
                                              income=total, payments=income)


def paired_account(account, payments):
    """権利落ち日の評価から配当を加算し、注文を再生成しない。"""
    corrected = dividends.credit(account, payments)
    ledger = breakdown(corrected, COSTS, payments)
    price = metrics(account, 0)
    total = metrics(corrected, 0)
    if not math.isclose(total["profit"] - price["profit"], ledger.income, abs_tol=1e-6):
        raise ValueError("配当額と口座の差額が一致しません")
    return dict(price=price, total=total, income=ledger.income)


def summary(rows):
    if not all(row["price"]["fills"] for row in rows):
        return dict(status="no_fills")
    result = dict(status="complete")
    for name in ("price", "total"):
        result[name] = dict(profit=median(x[name]["profit"] for x in rows),
                            drawdown=median(x[name]["drawdown"] for x in rows),
                            losses=sum(x[name]["profit"] < 0 for x in rows))
    result["income"] = median(row["income"] for row in rows)
    return result


def simulate(data, days, records, payments, paths):
    if type(paths) is not int or paths < 1 or [r.date for r in records] != days:
        raise ValueError("日中経路数または候補日を確認してください")
    for rec in records:
        codes = [p.code for p in rec.picks]
        if codes != sorted(set(codes)):
            raise ValueError("対照には一意のコード昇順の候補が必要です")
    multi = [i for i, r in enumerate(records) if len(r.picks) > 1]
    variants = all_orders(records, multi)
    available = {c: set(days) for c in data}
    held, paid = set(), set()
    ex_day_exits, affected = set(), 0
    baseline, profits = [], {"price": [], "total": []}
    for trial in range(paths):
        order = intraday_path(trial)
        for i, rows in enumerate(variants or [records]):
            account = checked_account(data, rows, order, days, available, None)
            paired = paired_account(account, payments)
            flagged = False
            for trade in account.trades:
                r = trade.result
                if r.filled:
                    held.add(trade.code)
                    if any(r.fill_date < d <= r.exit_date for d in payments[trade.code]):
                        paid.add(trade.code)
                    if (r.reason != "open" and r.fill_date < r.exit_date
                            and r.exit_date in payments[trade.code]):
                        flagged = True
                        ex_day_exits.add((r.exit_date, trade.code, r.reason))
            affected += flagged
            if i == 0:  # 昇順の対照は全順列の先頭。上限を超えた場合にも残す。
                baseline.append(paired)
            if variants:
                for name, sample in profits.items():
                    value = paired[name]
                    sample.append(value["profit"] if value["fills"] else None)
    exhaustive = {k: bounds(variants, v) for k, v in profits.items()}
    review = dict(affected=affected, tested=paths * (len(variants) or 1),
                  exits=[dict(date=d, code=c, reason=r) for d, c, r in sorted(ex_day_exits)])
    return dict(base=summary(baseline), exhaustive=exhaustive, held=sorted(held), received=sorted(paid),
                ex_day_review=review, samples_digest=digest([baseline, profits]))


def experiment(market, start, end, *, cash, paths=PATHS):
    data, days, stamp = prepare(market, start, end)
    payments = verified(cash, days, set(data))
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    bench = [b for b in data[BENCHMARK_CODE] if b.date >= start]
    benchmark, evidence = benchmark_income(bench, payments, cash)
    return dict(date=end, start=start, stage="retrospective", data=stamp, seed=SEED, paths=paths,
                path_method="sha256-code-day-v1", costs=asdict(COSTS), model_calls=0,
                payouts=digest(cash), confirmed_as_of=cash["as_of"], checked=sorted(payments),
                benchmark=benchmark, **({"benchmark_units": evidence} if evidence else {}),
                **simulate(data, days, records, payments, paths))


def main(argv=None):
    parser = source_parser(__doc__)
    parser.add_argument("--dividends", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        cash = dividends.load_payments(args.dividends)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    result = execute(partial(experiment, cash=cash), parser, args)
    print("税引前・再投資なし", result["start"], result["date"], "約定", len(result["held"]),
          "銘柄、受取あり", len(result["received"]), "銘柄")
    print(f'比較ETFの分配金込み騰落率 {result["benchmark"]:+.2%}')
    base = result["base"]
    for name, label in (("price", "価格のみ"), ("total", "配当込み")):
        value = "保留" if base["status"] != "complete" else f'{base[name]["profit"]:+,.0f}円'
        print(label, "対照の損益中央値", value)
        full = result["exhaustive"][name]
        if full["status"] == "complete":
            lo, hi = full["profit_range"]
            print(f"候補順の総当たり　赤字{full['losses']}/{full['cases']}、{lo:+,.0f}円〜{hi:+,.0f}円")
        else:
            print("候補順の総当たりは保留", full["status"])
    review = result["ex_day_review"]
    if review["affected"]:
        print(f"権利落ち日に決済を仮定した組み合わせ {review['affected']}/{review['tested']}。"
              "注文期限・繰越の可否は別途照合が必要です。")


if __name__ == "__main__":
    main()
