"""バックテストの計算（A：一次絞り込み、B：出口のパターン、C：株数、D：ルールだけの売買）。

AIは呼ばない。期間は「条件を作る期間」と「確かめる期間」に分け、確かめる期間は最後に1回だけ使う。
"""

from __future__ import annotations

import bisect
import math
import random
import statistics
from dataclasses import dataclass, field

from .bars import Bar
from .exits import StopRule, Trade, simulate_trailing
from .screen import ScreenParams, common_exclusion, overheated, screen_day
from .sizing import SizingParams, shares

BENCHMARK_CODE = "13060"  # TOPIX連動ETF（1306）。無料版ではTOPIXそのものが取れないため代わりに使う


@dataclass(frozen=True)
class Signal:
    code: str
    i: int  # その銘柄の日足リストの中の位置（判断する日）
    date: str
    viewpoints: tuple[str, ...]


def split_dates(dates: list[str], design_fraction: float) -> tuple[list[str], list[str]]:
    cut = int(len(dates) * design_fraction)
    return dates[:cut], dates[cut:]


def split_dates_at(dates: list[str], design_end: str) -> tuple[list[str], list[str]]:
    """design_end までを条件を作る期間、その翌日からを確かめる期間にする。"""
    return [d for d in dates if d <= design_end], [d for d in dates if d > design_end]


def find_signals(
    by_code: dict[str, list[Bar]], p: ScreenParams, date_from: str, date_to: str, first_only: bool = True
) -> list[Signal]:
    """条件に当てはまった銘柄と日。first_only なら、連続して当てはまった日の最初の日だけ数える。

    トレンドの条件は毎日続けて当てはまるので、全部数えると同じ取引を何度も数えてしまい、
    回数が水増しされてぶれ幅が狭く見えるため。
    """
    out: list[Signal] = []
    for code, series in by_code.items():
        if code == BENCHMARK_CODE:
            continue
        prev: bool | None = None
        for i, b in enumerate(series):
            if not (date_from <= b.date <= date_to):
                continue
            if prev is None:  # 期間の最初の日は、前日に当てはまっていたかを確かめる
                prev = i > 0 and bool(screen_day(series, i - 1, p))
            vps = screen_day(series, i, p)
            if vps and not (first_only and prev) and not overheated(series, i, p):
                out.append(Signal(code, i, b.date, tuple(vps)))
            prev = bool(vps)
    out.sort(key=lambda s: (s.date, s.code))
    return out


def eligible_on(by_code, p: ScreenParams, date_from: str, date_to: str) -> dict[str, list[tuple[str, int]]]:
    """日付ごとに、共通の除外に当たらない銘柄の一覧（無作為の比較に使う）。"""
    out: dict[str, list[tuple[str, int]]] = {}
    for code, series in by_code.items():
        if code == BENCHMARK_CODE:
            continue
        for i, b in enumerate(series):
            if date_from <= b.date <= date_to and common_exclusion(series, i, p) is None and not overheated(series, i, p):
                out.setdefault(b.date, []).append((code, i))
    return out


def forward_return(series: list[Bar], i: int, days: int, data_end: str | None = None) -> tuple[float, int] | None:
    """翌日の始値で買い、days営業日後の終値までの上昇率と、その終わりの位置。

    データの最後より前に日足が途切れた銘柄（上場廃止など）は、最後の終値で手じまったとみなす
    （外すと、上場廃止で下がった銘柄が抜けて成績が良く見えるため）。
    """
    e = i + 1
    if e >= len(series):
        return None
    x = i + days
    if x >= len(series):
        if data_end is not None and series[-1].date < data_end:
            x = len(series) - 1
        else:
            return None
    return series[x].ac / series[e].ao - 1, x


_BENCH_CACHE: dict[int, tuple[list[str], list[Bar]]] = {}


def bench_return(bench: list[Bar] | None, start: str, end: str) -> float | None:
    """start の日の始値（なければその後の最初の日）から、end の日の終値（なければその前の最後の日）までの上昇率。"""
    if not bench:
        return None
    key = id(bench)
    if key not in _BENCH_CACHE or _BENCH_CACHE[key][1] is not bench:
        _BENCH_CACHE[key] = ([b.date for b in bench], bench)
    dates, _ = _BENCH_CACHE[key]
    i = bisect.bisect_left(dates, start)
    j = bisect.bisect_right(dates, end) - 1
    if i >= len(bench) or j < 0 or j < i:
        return None
    return bench[j].ac / bench[i].ao - 1


@dataclass
class Summary:
    n: int
    mean: float
    median: float
    win_rate: float
    ci95: float  # 平均の95%のぶれ幅（±）

    @staticmethod
    def of(values: list[float]) -> "Summary":
        if not values:
            return Summary(0, 0.0, 0.0, 0.0, 0.0)
        mean = statistics.fmean(values)
        sd = statistics.stdev(values) if len(values) > 1 else 0.0
        return Summary(
            n=len(values),
            mean=mean,
            median=statistics.median(values),
            win_rate=sum(v > 0 for v in values) / len(values),
            ci95=1.96 * sd / math.sqrt(len(values)) if values else 0.0,
        )


def study_screen(by_code, signals: list[Signal], bench, horizons=(10, 20)) -> dict:
    """A：残った銘柄の、その後の上昇率（TOPIX連動ETFとの差）。観点ごとと全体。"""
    per_day: dict[str, int] = {}
    for s in signals:
        per_day[s.date] = per_day.get(s.date, 0) + 1
    counts = sorted(per_day.values())
    result = {
        "signals": len(signals),
        "days": len(per_day),
        "per_day_median": statistics.median(counts) if counts else 0,
        "per_day_max": max(counts) if counts else 0,
        "by_horizon": {},
    }
    data_end = max((ser[-1].date for ser in by_code.values() if ser), default=None)
    for h in horizons:
        groups: dict[str, list[float]] = {"all": []}
        for s in signals:
            series = by_code[s.code]
            fr = forward_return(series, s.i, h, data_end)
            if fr is None:
                continue
            r, end_i = fr
            br = bench_return(bench, series[s.i + 1].date, series[end_i].date)
            if br is None:
                continue  # 比べる相手がない行は混ぜない
            ex = r - br
            groups["all"].append(ex)
            for v in s.viewpoints:
                groups.setdefault(v, []).append(ex)
        result["by_horizon"][h] = {k: Summary.of(v) for k, v in groups.items()}
    return result


def baseline_random(by_code, eligible, signals: list[Signal], bench, h: int, seed: int = 7) -> Summary:
    """比較用：シグナルが出た日に、共通の除外を通った銘柄から無作為に選んだ場合の上昇率（ETFとの差）。"""
    rng = random.Random(seed)
    data_end = max((ser[-1].date for ser in by_code.values() if ser), default=None)
    vals = []
    for s in signals:
        pool = eligible.get(s.date)
        if not pool:
            continue
        code, i = rng.choice(pool)
        series = by_code[code]
        fr = forward_return(series, i, h, data_end)
        if fr is None:
            continue
        r, end_i = fr
        br = bench_return(bench, series[i + 1].date, series[end_i].date)
        if br is None:
            continue
        vals.append(r - br)
    return Summary.of(vals)


def random_exit_baseline(by_code, eligible, signals: list[Signal], stop_rule: StopRule, trail: float,
                         order: str = "low_first", seed: int = 7, max_days: int = 40,
                         bench: list[Bar] | None = None) -> Summary:
    """比較用：同じ売り方で、買う銘柄だけを無作為に選んだ場合（銘柄の選び方の効果を分けて見る）。

    bench を渡すと、同じ日数だけETFを持った場合との差で数える。
    """
    rng = random.Random(seed)
    vals = []
    for s in signals:
        pool = eligible.get(s.date)
        if not pool:
            continue
        code, i = rng.choice(pool)
        t = simulate_trailing(by_code[code], i, stop_rule, trail, order=order, max_days=max_days)
        if t is None:
            continue
        if bench is None:
            vals.append(t.ret)
        else:
            br = bench_return(bench, t.entry_date, t.exit_date)
            if br is not None:
                vals.append(t.ret - br)
    return Summary.of(vals)


@dataclass
class GridCell:
    stop: str
    trail: float
    order: str
    trades: list[Trade] = field(default_factory=list)
    excess: list[float] = field(default_factory=list)  # 同じ日数だけETFを持った場合との差

    def summary(self) -> dict:
        rets = [t.ret for t in self.trades]
        rs = [t.risk_r for t in self.trades]
        s = Summary.of(rets)
        return {
            "stop": self.stop,
            "trail": self.trail,
            "order": self.order,
            "n": s.n,
            "mean_ret": s.mean,
            "ci95": s.ci95,
            "win_rate": s.win_rate,
            "mean_R": statistics.fmean(rs) if rs else 0.0,
            "avg_days": statistics.fmean(t.days for t in self.trades) if self.trades else 0.0,
            "mean_excess": statistics.fmean(self.excess) if self.excess else None,
        }


def study_exits(
    by_code, signals: list[Signal], stop_rules: list[StopRule], trails: list[float], max_days: int = 40,
    bench: list[Bar] | None = None,
) -> list[GridCell]:
    """B：損切りの置き方×トレイル幅の組み合わせごとに、全シグナルで売買した結果。2通りの順番で計算する。"""
    cells = []
    for sr in stop_rules:
        for tr in trails:
            for order in ("low_first", "high_first"):
                cell = GridCell(sr.label(), tr, order)
                for s in signals:
                    t = simulate_trailing(by_code[s.code], s.i, sr, tr, order=order, max_days=max_days)
                    if t is None:
                        continue
                    cell.trades.append(t)
                    br = bench_return(bench, t.entry_date, t.exit_date)
                    if br is not None:
                        cell.excess.append(t.ret - br)
                cells.append(cell)
    return cells


def study_sizing(by_code, signals: list[Signal], stop_rules: list[StopRule], sp: SizingParams) -> list[dict]:
    """C：損切りの置き方ごとに、資金と損失の条件で100株以上買えるシグナルの割合。"""
    out = []
    for sr in stop_rules:
        ok = total = 0
        for s in signals:
            series = by_code[s.code]
            if s.i + 1 >= len(series):
                continue
            b = series[s.i]
            entry_adj = b.ac  # 判断時点の値段で見積もる
            stop_adj = sr.initial_stop(series, s.i, entry_adj)
            if stop_adj is None or stop_adj >= entry_adj:
                continue
            ratio = b.c / b.ac if b.ac else 1.0  # 調整後→当時の値段
            total += 1
            if shares(b.c, stop_adj * ratio, sp.capital_yen, sp) >= sp.lot:
                ok += 1
        out.append({"stop": sr.label(), "signals": total, "affordable": ok, "rate": ok / total if total else 0.0})
    return out


def simulate_portfolio(
    by_code,
    signals: list[Signal],
    stop_rule: StopRule,
    trail: float,
    sp: SizingParams,
    max_positions: int = 2,
    seed: int = 7,
    order: str = "low_first",
    max_days: int = 40,
) -> dict:
    """D：資金30万円・同時に2銘柄まで・1日1件まで、で売買した場合の参考の結果（取引回数が少ないので参考）。

    - 株数は判断する日（シグナルの日）の終値と、そこから置いた損切りで決める（翌日の始値はまだ分からないため。Cと同じ）。
      翌日の始値が上に飛んで代金が足りなければ、買える分だけに減らす。
    - 同じ銘柄は、持っている間・買う予定の間は重ねて買わない。
    - 資産は毎日の終値で評価する（含み損も最大の下落に入れる）。その日に値段がない銘柄は直近の終値で評価する。
    """
    rng = random.Random(seed)
    by_date: dict[str, list[Signal]] = {}
    for s in signals:
        by_date.setdefault(s.date, []).append(s)
    empty = {"trades": 0, "final_yen": sp.capital_yen, "return": 0.0, "win_rate": 0.0,
             "max_drawdown": 0.0, "overlaps": 0}
    if not by_date:
        return empty
    first, last = min(by_date), max(by_date)
    all_dates = sorted({b.date for c, ser in by_code.items() for b in ser if first <= b.date})
    close_idx = {c: {b.date: b.ac for b in ser} for c, ser in by_code.items()}
    cash = sp.capital_yen
    open_pos: list[tuple[Trade, int, float]] = []  # (trade, 株数, 当時の買値)
    pending: list[tuple[Trade, int, float]] = []  # 翌日に買う予定
    last_ac: dict[str, float] = {}
    closed: list[float] = []
    overlaps = 0
    peak = sp.capital_yen
    max_dd = 0.0
    for date in all_dates:
        for t, n, raw_entry in pending:
            if t.entry_date == date:
                open_pos.append((t, n, raw_entry))
        pending = [x for x in pending if x[0].entry_date != date]
        still = []
        for t, n, raw_entry in open_pos:
            if t.exit_date <= date:
                pnl = n * raw_entry * t.ret
                cash += n * raw_entry + pnl
                closed.append(pnl)
                last_ac.pop(t.code, None)
            else:
                still.append((t, n, raw_entry))
        open_pos = still
        held = [t.code for t, _, _ in open_pos + pending]
        overlaps += len(held) - len(set(held))
        value = sum(n * raw_entry for _, n, raw_entry in pending)  # 買う予定の分は代金のまま
        for t, n, raw_entry in open_pos:
            ac = close_idx[t.code].get(date)
            if ac:
                last_ac[t.code] = ac
            ac = last_ac.get(t.code, t.entry)
            value += n * raw_entry * (ac / t.entry)
        equity = cash + value
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak if peak else 0.0)
        if date > last and not open_pos and not pending:
            break
        if date not in by_date or len(open_pos) + len(pending) >= max_positions:
            continue
        cands = [s for s in by_date[date] if s.code not in held]
        rng.shuffle(cands)
        for s in cands:
            series = by_code[s.code]
            sig_bar = series[s.i]
            stop_adj = stop_rule.initial_stop(series, s.i, sig_bar.ac)
            if stop_adj is None or stop_adj >= sig_bar.ac:
                continue
            ratio = sig_bar.c / sig_bar.ac if sig_bar.ac else 1.0  # 調整後→当時の値段
            n = shares(sig_bar.c, stop_adj * ratio, cash, sp)
            if n < sp.lot:
                continue
            t = simulate_trailing(series, s.i, stop_rule, trail, order=order, max_days=max_days)
            if t is None:
                continue
            e_bar = series[s.i + 1]
            raw_entry = t.entry * (e_bar.o / e_bar.ao if e_bar.ao else 1.0)
            n = min(n, int(cash // raw_entry) // sp.lot * sp.lot)
            if n < sp.lot:
                continue
            cash -= n * raw_entry
            pending.append((t, n, raw_entry))
            break  # 1日1件まで
    for t, n, raw_entry in open_pos + pending:
        pnl = n * raw_entry * t.ret
        cash += n * raw_entry + pnl
        closed.append(pnl)
    return {
        "trades": len(closed),
        "final_yen": cash,
        "return": cash / sp.capital_yen - 1,
        "win_rate": sum(p > 0 for p in closed) / len(closed) if closed else 0.0,
        "max_drawdown": max_dd,
        "overlaps": overlaps,
    }


def bucket_study(by_code, signals: list[Signal], bench, key_fn, edges: list[float], h: int = 20) -> list[dict]:
    """シグナルを key_fn(series, i) の値で区切り、区切りごとの h 営業日後のETFとの差（説明用、条件を選ぶためではない）。

    edges は区切りの境目（小さい順）。区切りは「edges[0]以下」「edges[0]〜edges[1]」…「edges[-1]より上」。
    """
    data_end = max((ser[-1].date for ser in by_code.values() if ser), default=None)
    groups: list[list[float]] = [[] for _ in range(len(edges) + 1)]
    for s in signals:
        series = by_code[s.code]
        k = key_fn(series, s.i)
        if k is None:
            continue
        fr = forward_return(series, s.i, h, data_end)
        if fr is None:
            continue
        r, end_i = fr
        br = bench_return(bench, series[s.i + 1].date, series[end_i].date)
        if br is None:
            continue
        g = next((j for j, e in enumerate(edges) if k <= e), len(edges))
        groups[g].append(r - br)
    out = []
    for j, vals in enumerate(groups):
        lo = None if j == 0 else edges[j - 1]
        hi = edges[j] if j < len(edges) else None
        out.append({"lo": lo, "hi": hi, "summary": Summary.of(vals)})
    return out


def dev_from_sma(n: int):
    """終値が n 日移動平均から何割上か。"""
    from . import indicators as ind

    def f(series, i):
        s = ind.sma(series, i, n)
        return series[i].ac / s - 1 if s else None

    return f


def run_up(days: int):
    """直前 days 日の上昇率。"""

    def f(series, i):
        return series[i].ac / series[i - days].ac - 1 if i >= days and series[i - days].ac else None

    return f
