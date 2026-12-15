"""独立した模擬口座の比較。実注文・API呼び出しなし。"""
from __future__ import annotations

import argparse
import math
import random
from statistics import median
from collections import Counter
from dataclasses import dataclass, replace

from pathlib import Path

from . import dividends, loss_study as study
from .chart_units import restore
from .account import simulate_account
from .backtest import BENCHMARK_CODE
from .lead import exit_values
from .order_slip import make_slip
from .paper import DayRecord, Pick, load_records
from .rss import load_store
from .screen import ScreenParams, common_exclusion, screen_day
from .sizing import SizingParams
from .synthetic import make_market

FIXED = "現行の予備判定＋注文票"
WIDTH = "注文票の値幅で判定"
TREND = "トレンド単独"
BREAK = "高値突破単独"
SHOWN = "AI提示分の対照"
AI = "同じ提示分の専門AI推薦"


def portfolios(market, days, records=None, sp=SizingParams()):
    """各口座の候補を当日までの値だけで作る。AI用の日次記録は変更しない。"""
    if not days or sorted(set(days)) != days:
        raise ValueError("比較する営業日を昇順で指定してください")
    fixed = ScreenParams(capital_yen=sp.capital_yen, lot=sp.lot, risk_fraction=sp.risk_fraction)
    wide = replace(fixed, screen_stop_pct=None)
    names = [FIXED, WIDTH, TREND, BREAK]
    shown, recommended = {}, {}
    if records is not None:
        if sorted(r.date for r in records) != days or any(r.validate() for r in records):
            raise ValueError("AI記録が対象営業日と一致しないか、不正です")
        for r in records:
            shown[r.date] = {c.code for c in r.candidates if c.sent_to_ai}
            if {v.code for v in r.verdicts if v.counted} != shown[r.date]:
                raise ValueError("提示した候補の判定が不足しています")
            recommended[r.date] = r.recommended_codes()
        names += [SHOWN, AI]
    result = {name: {d: DayRecord(d) for d in days} for name in names}
    for code in sorted(market):
        if code == BENCHMARK_CODE:
            continue
        series = market[code]
        prev = set()
        for i, b in enumerate(series):
            if b.date > days[-1]:
                break
            if b.date < days[0] and i + 1 < len(series) and series[i + 1].date < days[0]:
                continue
            views = set(screen_day(series, i, wide))
            eligible = set()
            slip = None
            if views:
                if common_exclusion(series, i, fixed) is None:
                    eligible.add(FIXED)
                exits = exit_values(series, i)
                slip = make_slip(code, "", b.c, *exits, sp.capital_yen, sp) if exits else None
                if slip:
                    eligible.add(WIDTH)
                    if "trend" in views:
                        eligible.add(TREND)
                    if "breakout" in views:
                        eligible.add(BREAK)
            fresh, prev = eligible - prev, eligible
            if not views or not slip or b.date not in result[WIDTH]:
                continue
            if WIDTH in fresh and code in shown.get(b.date, ()):
                fresh.add(SHOWN)
                if code in recommended[b.date]:
                    fresh.add(AI)
            for name in fresh:
                result[name][b.date].picks.append(
                    Pick(code, "buy", slip.limit, slip.stop, slip.trail_width, slip.shares))
    return {name: list(daily.values()) for name, daily in result.items()}


@dataclass(frozen=True)
class Costs:
    fee_yen: float = 0
    slippage_bps: float = 0
    ai_yen: float = 0

    def __post_init__(self):
        if any(not math.isfinite(x) or x < 0 for x in (self.fee_yen, self.slippage_bps, self.ai_yen)):
            raise ValueError("費用は0以上の有限値で指定してください")

    def executions(self, account):
        for trade in account.trades:
            r = trade.result
            if not r.filled:
                continue
            legs = [(r.fill_date, r.fill_price)]
            if r.exit_price is not None and r.reason not in ("open", "split"):
                legs.append((r.exit_date, r.exit_price))
            for day, price in legs:
                yield day, self.fee_yen + price * trade.shares * self.slippage_bps / 10000

    def estimate(self, account, *, ai=False):
        return sum(v for _, v in self.executions(account)) + (self.ai_yen if ai else 0)

    def break_even(self, account, *, ai=False):
        if any(t.result.filled and t.result.reason == "split" for t in account.trades):
            return None
        per_bp = Costs(slippage_bps=1).estimate(account)
        if not per_bp:
            return None
        fixed = replace(self, slippage_bps=0).estimate(account, ai=ai)
        return (account.last - account.start_yen - fixed) / per_bp

    def net_account(self, account, *, ai=False):
        daily = dict.fromkeys((d for d, _ in account.equity), 0.0)
        for day, cost in self.executions(account):
            if day not in daily:
                raise ValueError("費用の計上日が比較期間にありません")
            daily[day] += cost
        cumulative = self.ai_yen if ai else 0.0
        equity = []
        for day, gross in account.equity:
            cumulative += daily[day]
            equity.append((day, gross - cumulative))
        return replace(account, equity=equity)


def validate_prices(account, days, available):
    for trade in account.trades:
        r = trade.result
        if not r.filled:
            continue
        last = days[-1] if r.reason == "open" else r.exit_date
        if any(r.fill_date <= d <= last and d not in available[trade.code] for d in days):
            raise ValueError("保有期間の日足が不足しています")


def screen_counts(data, start, end):
    params = ScreenParams()
    counts = Counter(common_exclusion(series, i, params) or "通過"
                     for code, series in data.items() if code != BENCHMARK_CODE
                     for i, bar in enumerate(series) if start <= bar.date <= end)
    return "、".join(f"{reason} {n}件" for reason, n in counts.most_common()) or "株式の日足なし"


def explain(name, account, costs, n):
    reasons = Counter(t.result.reason for t in account.trades if not t.result.filled)
    fills = Counter(t.code for t in account.trades if t.result.filled)
    skipped = len(account.skipped)
    count = sum(fills.values())
    if n != skipped + sum(reasons.values()) + count or set(reasons) - {"not_filled", "pending", "split"}:
        raise ValueError("候補件数と注文の内訳を照合できません")
    point = costs.break_even(account, ai=name == AI)
    margin = "評価保留" if point is None else ("0bpでも赤字" if point < 0 else f"{point:.3f}bp")
    concentration = f"（{len(fills)}銘柄、最多{max(fills.values())}件）" if fills else ""
    return (f"- {name}　候補{n}件 → 見送り{skipped}件、未約定{reasons['not_filled']}件、"
            f"未判定{reasons['pending']}件、分割除外{reasons['split']}件、約定{count}件{concentration}。"
            f"損益分岐の片道価格ずれ {margin}")


def checked_account(data, recs, order, days, available, payments, *, single=False):
    acct = simulate_account(data, recs, order=order, single_per_code=single)
    if any(t.result.reason == "missing_session" for t in acct.trades):
        raise ValueError("注文の翌営業日のデータ不足")
    validate_prices(acct, days, available)
    return dividends.credit(acct, payments) if payments is not None else acct


def mixed_paths(data, groups, days, available, costs, payments, paths, *, single=(), parents=None):
    codes = sorted(k for k, dates in available.items() if dates and k != BENCHMARK_CODE)
    indices = {day: i for i, day in enumerate(days)}
    samples = {name: [] for name in groups}
    draws = {name: [] for name in groups}
    for trial in range(paths):
        rng = random.Random(1215000 + trial)
        flags = {code: bytes(rng.getrandbits(1) for _ in days) for code in codes}

        def order(code, day):
            return "high_first" if flags[code][indices[day]] else "low_first"

        for name, recs in groups.items():
            acct = checked_account(data, recs, order, days, available, payments, single=name in single)
            if any(t.result.filled for t in acct.trades):
                adj = costs.net_account(acct, ai=name == AI)
                samples[name].append(adj.last - acct.start_yen)
                draws[name].append(adj.max_drawdown)
    lines = [f"\n高安の順序を変えた{paths}試行（赤字件数は将来の確率を示さない）"]
    for name, values in samples.items():
        if len(values) != paths:
            lines.append(f"- {name}　評価保留（約定なし{paths - len(values)}件）")
        else:
            lines.append(f"- {name}　控除後中央値{median(values):+,.0f}円、赤字{sum(v < 0 for v in values)}/{paths}")
            if parents:
                lines[-1] += f"、最大下落率の中央値{median(draws[name]):.2%}"
                if name in parents:
                    base = samples[parents[name]]
                    delta = median(v - b for v, b in zip(values, base)) if len(base) == paths else None
                    lines[-1] += f"、同一試行の損益差の中央値{delta:+,.0f}円" if delta is not None else "、差額保留"
    return lines


def compare(market, start, end, records=None, costs=Costs(), distributions=None, *, order="low_first", paths=0,
            loss_study=False):
    if type(paths) is not int or paths < 0:
        raise ValueError("追加試行数は0以上の整数で指定してください")
    if order not in ("low_first", "high_first"):
        raise ValueError("日中の高安の順序が不正です")
    if costs.ai_yen and records is None:
        raise ValueError("AI費の指定には比較用のAI記録が必要です")
    bench = [b for b in market.get(BENCHMARK_CODE, []) if start <= b.date <= end]
    if len(bench) < 2 or bench[0].date != start or bench[-1].date != end:
        raise ValueError("比較期間の両端を含む1306の日足が必要です")
    days = [b.date for b in bench]
    data = {c: [b for b in bars if b.date <= end] for c, bars in market.items()}
    available = {c: {b.date for b in rows if b.date >= start} for c, rows in data.items()}
    ref_days = set(days)
    if any(not dates <= ref_days for dates in available.values()):
        raise ValueError("株式の日付に対応する1306の日足がありません")
    if any(not math.isfinite(b.ac) or b.ac <= 0 for b in bench):
        raise ValueError("1306の価格が不正です")
    benchmark = bench[-1].ac / bench[0].ac - 1
    groups = portfolios(data, days, records)
    single, parents = set(), {}
    if loss_study:
        groups, single, parents = study.variants(groups, data[BENCHMARK_CODE], (FIXED, WIDTH))
    results = {}
    payments = None
    basis = "配当なし"
    if distributions is not None:
        payments = dividends.validate(distributions, days)
        benchmark = dividends.benchmark_return(bench, payments)
        basis = "配当・分配金込み（再投資なし）"
    heading = f"{start} 〜 {end}　1306の騰落率 {benchmark:+.2%}"
    lines = [heading, f"研究用・税引前、{basis}。未決済は終値評価。費用は事後試算。",
             f"片道手数料 {costs.fee_yen:g}円、価格ずれ {costs.slippage_bps:g}bp、期間の追加AI費 {costs.ai_yen:g}円",
             "| 模擬口座 | 候補 | 約定 | 決済 | 控除前 | 試算費用 | 控除後 | 控除後の最大下落 | 1306との差 (pt) |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    assumption = "安値先" if order == "low_first" else "高値先"
    details = [f"\n日中の仮定 {assumption}。現行の共通条件（銘柄・日別、ETF除外）",
               screen_counts(data, start, end), ""]
    for name, recs in groups.items():
        acct = checked_account(data, recs, order, days, available, payments, single=name in single)
        n = sum(len(r.picks) for r in recs)
        filled = sum(t.result.filled for t in acct.trades)
        done = sum(t.pnl is not None and t.result.reason != "split" for t in acct.trades)
        details.append(explain(name, acct, costs, n))
        if loss_study and filled:
            details.append("  - " + study.breakdown(acct, costs, payments, ai=name == AI).describe())
        adjusted = costs.net_account(acct, ai=name == AI)
        expense = acct.last - adjusted.last
        gross = acct.last - acct.start_yen
        pnl = f"{gross:+,.0f}円" if filled else "評価保留"
        profit = adjusted.last - acct.start_yen
        if filled:
            results[name] = profit
        net = f"{profit:+,.0f}円" if filled else "評価保留"
        loss = f"{adjusted.max_drawdown:.2%}" if filled else "評価保留"
        gap = f"{100 * (profit / acct.start_yen - benchmark):+.2f}" if filled else "評価保留"
        lines.append(f"| {name} | {n} | {filled} | {done} | {pnl} | {expense:,.0f}円 | {net} | "
                     f"{loss} | {gap} |")
    if records is not None:
        delta = (f"{results[AI] - results[SHOWN]:+,.0f}円"
                 if AI in results and SHOWN in results else "評価保留")
        lines.append(f"\nAI推薦の控除後差額 {delta}（同じ提示分の対照比）")
    if paths:
        details.extend(mixed_paths(data, groups, days, available, costs, payments, paths,
                                   single=single, parents=parents))
    return "\n".join(lines + details)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--rss")
    ap.add_argument("--from", dest="start")
    ap.add_argument("--to", dest="end")
    ap.add_argument("--records")
    ap.add_argument("--value-scale", type=int, choices=(1, 1000))
    ap.add_argument("--chart-splits", type=Path, help="分割調整済みRSSチャート専用の分割明細")
    ap.add_argument("--dividends", help="対象期間の確定配当・分配金のJSON")
    ap.add_argument("--order", choices=("low_first", "high_first"), default="low_first")
    ap.add_argument("--loss-study", action="store_true", help="損益分解と研究用の防止策を追加")
    ap.add_argument("--paths", type=int, default=0, help="高安の順序を変える追加試行数")
    ap.add_argument("--fee-yen", type=float, default=0)
    ap.add_argument("--slippage-bps", type=float, default=0)
    ap.add_argument("--ai-yen", type=float, default=0)
    args = ap.parse_args(argv)
    if args.demo:
        if args.records:
            ap.error("架空データに実記録は付けられません")
        market = make_market()
        print("架空データの動作確認")
    else:
        if not args.start or not args.end:
            ap.error("実データは比較期間を明示してください")
        if args.value_scale is None:
            ap.error("売買代金の単位は千円なら --value-scale 1000、円なら 1 を指定してください")
        market, rep = load_store(args.rss, value_scale=args.value_scale)
        if rep.errors or rep.refetch:
            ap.error("RSSデータの点検・再取得が必要です")
    bench = market.get(BENCHMARK_CODE)
    if not bench:
        ap.error("基準ETF 1306 がありません")
    start, end = args.start or bench[0].date, args.end or bench[-1].date
    if args.demo and args.loss_study and not args.start and len(bench) >= 25:
        start = bench[24].date
    records = None if not args.records else [r for r in load_records(args.records) if start <= r.date <= end]
    try:
        if args.chart_splits is not None:
            if args.demo or any((Path(args.rss) / "daily").glob("*.csv")):
                ap.error("分割の復元は過去チャートだけのRSSフォルダで指定してください")
            market = restore(market, args.chart_splits)
            print("分割明細から当時の価格を復元。出来高は当時の単位と仮定。")
        payouts = dividends.load_payments(args.dividends) if args.dividends else None
        print(compare(market, start, end, records, Costs(args.fee_yen, args.slippage_bps, args.ai_yen),
                      payouts, order=args.order, paths=args.paths, loss_study=args.loss_study))
    except (ValueError, OSError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
