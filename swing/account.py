"""模擬運用：30万円の口座の記録と、合格ラインA（赤信号チェック）の判定。

合格ラインA（2026-12-06 本人決定。design/real-money-pass-line-proposal.md の3章）：
  ① 毎日の記録に抜けがない、記録の形の誤りがない
  ② AI推薦全体の成績が、AIなしのルール（候補すべて）より 5ポイント以上悪くない
  ③ 30万円で買える1〜2銘柄の模擬口座が、−10%より深く下がっていない

口座のまね（数値はすべて研究用の仮。sizing・lead の既定値に合わせる）：
- 統括AIの「買い推奨」を記録の順に見て、持っている数（買い待ちを含む）が max_positions 未満のときだけ受ける。
  1日に新しく受けるのは max_new_per_day 件まで（引き継ぎ書の提案「1日1件まで」、未決）。
- 買い・売りは paper.simulate_ifd（翌日だけ有効な指値、トレイリングの損切り）。株数は注文票の株数、
  注文時の指値で余力を予約し、不足時は100株単位で減らす。手数料0円（楽天ゼロコース想定、未確認）、税は引かない。
- 口座の価値は毎日の終値で数える。最大下落は、それまでの一番高い価値からの下がり幅。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .backtest import BENCHMARK_CODE, bench_return
from .bars import Bar
from .paper import DayRecord, IfdResult, IntradayOrder, simulate_ifd
from .sizing import SizingParams

# 合格ラインAの線（2026-12-06 決定。根拠は統計ではなく「明らかにダメ」を止めるためのゆるめの線）
RED_GAP = 0.05  # ② AI推薦全体が AIなしのルールより 5ポイント以上悪い
RED_DRAWDOWN = 0.10  # ③ 模擬口座が −10% より深く下がる


@dataclass
class Trade:
    code: str
    signal_date: str
    shares: int
    result: IfdResult

    @property
    def pnl(self) -> float | None:
        r = self.result
        if not r.filled or r.reason == "open" or r.exit_price is None:
            return None
        return (r.exit_price - r.fill_price) * self.shares


@dataclass
class Account:
    start_yen: float
    equity: list[tuple[str, float]] = field(default_factory=list)  # (日付, 終値で数えた口座の価値)
    trades: list[Trade] = field(default_factory=list)
    skipped: list[tuple[str, str, str]] = field(default_factory=list)  # (日付, 銘柄, 理由)

    @property
    def max_drawdown(self) -> float:
        peak, worst = self.start_yen, 0.0
        for _, v in self.equity:
            peak = max(peak, v)
            worst = max(worst, 1 - v / peak)
        return worst

    @property
    def last(self) -> float:
        return self.equity[-1][1] if self.equity else self.start_yen


def simulate_account(by_code: dict[str, list[Bar]], records: list[DayRecord], sp: SizingParams = SizingParams(),
                     max_positions: int = 2, max_new_per_day: int = 1, order: IntradayOrder = "low_first",
                     *, single_per_code: bool = False, after_fill=None) -> Account:
    bench = by_code.get(BENCHMARK_CODE)
    if not bench:
        raise ValueError(f"日付の基準にするETF（{BENCHMARK_CODE}）の日足がない")
    recs = {r.date: r for r in records}
    if not recs:
        return Account(sp.capital_yen)
    first = min(recs)
    days = [b.date for b in bench if b.date >= first]
    pos = {c: {b.date: k for k, b in enumerate(s)} for c, s in by_code.items()}
    acct = Account(sp.capital_yen)
    cash = sp.capital_yen
    open_: list[Trade] = []  # 買い待ち・持っている
    for j, d in enumerate(days):
        # 売り・買いを、その日の分だけ反映する
        for t in list(open_):
            r = t.result
            if r.filled and r.fill_date == d:
                cash -= r.fill_price * t.shares
            if not r.filled:
                open_.remove(t)  # 翌営業日だけ有効
            elif r.filled and r.reason != "open" and r.exit_date == d:
                cash += r.exit_price * t.shares
                open_.remove(t)
        # 終値で口座の価値を数える
        value = cash
        for t in open_:
            r = t.result
            if r.filled and r.fill_date <= d:
                k = pos[t.code].get(d)
                bar = by_code[t.code][k] if k is not None else _last_before(by_code[t.code], d)
                value += bar.c * t.shares
        acct.equity.append((d, value))
        # その日の買い推奨を受けるか
        rec = recs.get(d)
        if rec is None:
            continue
        available = cash
        new = 0
        for p in rec.picks:
            if p.category != "buy":
                continue
            if (None in (p.limit, p.stop, p.trail_width) or not 0 < p.stop < p.limit
                    or not p.trail_width > 0 or not isinstance(p.shares, int) or p.shares <= 0):
                acct.skipped.append((d, p.code, "注文票の値がない"))
                continue
            if single_per_code and any(t.code == p.code for t in open_):
                acct.skipped.append((d, p.code, "同じ銘柄を保有中"))
                continue
            if len(open_) >= max_positions:
                acct.skipped.append((d, p.code, "持てる数の上限"))
                continue
            if new >= max_new_per_day:
                acct.skipped.append((d, p.code, "1日に新しく買う数の上限"))
                continue
            i = pos.get(p.code, {}).get(d)
            if i is None:
                acct.skipped.append((d, p.code, "日足がない"))
                continue
            # 採否・株数は注文時点で確定。翌日約定しない分も同じ日に再利用しない。
            n = min(p.shares, int(available // p.limit)) // sp.lot * sp.lot
            if n <= 0:
                acct.skipped.append((d, p.code, "現金が足りない"))
                continue
            available -= p.limit * n
            series = by_code[p.code]
            if j + 1 == len(days):
                r = IfdResult(p.code, False, reason="pending")
            elif i + 1 >= len(series) or series[i + 1].date != days[j + 1]:
                r = IfdResult(p.code, False, reason="missing_session")
            else:
                r = simulate_ifd(series, i, p.limit, p.stop, p.trail_width, order)
                if r.filled and after_fill is not None:
                    # 研究用。約定や株数は変えず、決済の差だけを翌日以降の余力に反映する。
                    revised = after_fill(series, i, p, r, order)
                    if (not revised.filled or (revised.code, revised.fill_date, revised.fill_price)
                            != (r.code, r.fill_date, r.fill_price)):
                        raise ValueError("決済の比較で買い約定が変わりました")
                    r = revised
            t = Trade(p.code, d, n, r)
            acct.trades.append(t)
            open_.append(t)
            new += 1
    return acct


def _last_before(series: list[Bar], d: str) -> Bar:
    prev = [b for b in series if b.date <= d]
    return prev[-1] if prev else series[0]


def _partial_excess(series: list[Bar], i: int, h: int, bench: list[Bar]) -> float | None:
    """翌日の寄り付きで買い、h 営業日目（データがそこまでなければ最後の日）の終値まで。同じ日数のETFとの差。

    模擬運用の1か月では20営業日に届かない推薦が多いので、途中の損益で数える（合格ラインの資料1章）。
    """
    e = i + 1
    if e >= len(series):
        return None
    x = min(e + h - 1, len(series) - 1)
    r = series[x].ac / series[e].ao - 1
    br = bench_return(bench, series[e].date, series[x].date)
    return None if br is None else r - br


@dataclass
class RedFlags:
    missing_days: list[str]
    record_errors: list[str]
    ai_mean: float | None  # AI推薦全体のETFとの差の平均
    rule_mean: float | None  # AIなしのルール（候補すべて）
    n_ai: int
    n_rule: int
    drawdown: float
    incomplete: list[str] = field(default_factory=list)

    @property
    def flags(self) -> list[str]:
        out = []
        if self.missing_days or self.record_errors:
            out.append("① 記録の抜け・誤り")
        if self.ai_mean is not None and self.rule_mean is not None and self.ai_mean - self.rule_mean <= -RED_GAP:
            out.append("② AI推薦がAIなしのルールより5ポイント以上悪い")
        if self.drawdown > RED_DRAWDOWN:
            out.append("③ 模擬口座が−10%より深く下がった")
        return out


def red_flags(by_code: dict[str, list[Bar]], records: list[DayRecord], acct: Account, h: int = 20,
              *, expected_days: list[str] | None = None) -> RedFlags:
    bench = by_code[BENCHMARK_CODE]
    have = {r.date for r in records}
    # 期待する営業日は記録の存在と独立したカレンダーから指定する。
    calendar = {b.date for b in bench}
    days = sorted(set(expected_days)) if expected_days is not None else []
    if expected_days is None and have:
        days = sorted(d for d in calendar if min(have) <= d <= max(have))
    errs = [f"{r.date}: {e}" for r in records for e in r.validate()]
    if len(records) != len(have):
        errs.append("同じ営業日の記録が重複")
    if have - set(days):
        errs.append("評価期間外の記録")
    incomplete = []
    if expected_days is None:
        incomplete.append("評価予定の営業日が未指定")
    if set(days) - calendar:
        incomplete.append("基準ETFの日足が不足")
    if not records:
        incomplete.append("記録なし")
    if not any(t.result.filled for t in acct.trades):
        incomplete.append("約定なし")
    if any(t.result.reason == "missing_session" for t in acct.trades) or any(
        reason == "日足がない" for _, _, reason in acct.skipped
    ):
        incomplete.append("注文対象の日足が不足")
    pos = {c: {b.date: k for k, b in enumerate(s)} for c, s in by_code.items()}
    ai, rule = [], []
    for rec in records:
        recd = rec.recommended_codes()
        for c in rec.candidates:
            i = pos.get(c.code, {}).get(rec.date)
            if i is None:
                continue
            ex = _partial_excess(by_code[c.code], i, h, bench)
            if ex is None:
                continue
            rule.append(ex)
            if c.sent_to_ai and c.code in recd:
                ai.append(ex)
    mean = lambda v: sum(v) / len(v) if v else None  # noqa: E731
    if not ai or not rule:
        incomplete.append("推薦と比較対象の成績がそろわない")
    return RedFlags([d for d in days if d not in have], errs, mean(ai), mean(rule), len(ai), len(rule),
                    acct.max_drawdown, incomplete)


def render(acct: Account, rf: RedFlags) -> str:
    done = [t for t in acct.trades if t.pnl is not None]
    held = [t for t in acct.trades if t.result.filled and t.result.reason == "open"]
    pct = lambda x: "—" if x is None else f"{x * 100:+.2f}%"  # noqa: E731
    lines = [
        "## 30万円の模擬口座（研究用の仮の条件）",
        f"- 口座の価値：{acct.last:,.0f}円（始め {acct.start_yen:,.0f}円、{(acct.last / acct.start_yen - 1) * 100:+.2f}%）",
        f"- 最大下落：−{acct.max_drawdown * 100:.2f}%",
        f"- 取引：受けた {len(acct.trades)}件、売り終えた {len(done)}件、持っている {len(held)}件、"
        f"受けなかった {len(acct.skipped)}件",
        "",
        "## 合格ラインA（赤信号チェック）",
        f"- ① 記録の抜け {len(rf.missing_days)}日、形の誤り {len(rf.record_errors)}件",
        f"- ② AI推薦全体 {pct(rf.ai_mean)}（{rf.n_ai}件） / AIなしのルール {pct(rf.rule_mean)}（{rf.n_rule}件）"
        "（ETFとの差、20営業日に届かない分は途中まで）",
        f"- ③ 最大下落 −{rf.drawdown * 100:.2f}%（線は−10%）",
    ]
    if rf.flags:
        lines.append("- 結果：赤信号 " + "、".join(rf.flags))
    elif not rf.incomplete:
        lines.append("- 結果：赤信号なし（稼働点検のみ）")
    if rf.incomplete:
        lines.append("- データ不足で判定保留：" + "、".join(rf.incomplete))
    if rf.ai_mean is None:
        lines.append("- ※ 評価可能なAI推薦がないので、②は判定できない")
    return "\n".join(lines)
