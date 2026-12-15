"""段階9：模擬運用の記録と採点（研究用。数値の既定値はすべて仮）。

毎日1つの記録（DayRecord）を、日付ごとのJSONファイルに残す。中身：
- 候補（段階1）：その日に新しく条件に当たった銘柄。観点、25日線からの離れ具合（上がりすぎの印）、
  1日の上限のくじで外れたか。
- AIの判定（段階2）：AIごと・銘柄ごとの 推薦する／推薦しない／判断できない。
- 統括AIの提案（段階7）：4区分と注文票の値。

採点は、記録とその後の日足から計算する（design/backtest-round1-review.md の6-3の3）。
- 推薦・不推薦のすべてを、シグナルの単位で採点する：翌日の寄り付きで買い、20営業日目の終値まで持ったとして、
  同じ日数のTOPIX連動ETFとの差を見る（売り方の影響は混ぜない）。
- 比べる組：(a) ETF（差そのもの）、(b) 同じ日に同じ候補の条件を通った銘柄からのくじ引き、
  (c) AIなしのルール（候補すべて）、(d) くじで外れてAIに見せなかった銘柄、(e) AIが推薦しなかった銘柄
  （「判断できない」だけだった銘柄は別の組）。
- 25日線から一定以上離れた銘柄を除いた場合も並べる（backtest/holdout-summary.md の4章。線引きは仮の15%）。
- 統括AIが「買い推奨」にした銘柄は、注文票どおりの IFD（トレイリング）を日足でまねた結果も出す（score_ifd）。
"""

from __future__ import annotations

import json
import random
from typing import Callable, Union
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import indicators as ind
from .backtest import BENCHMARK_CODE, Summary, bench_return
from .bars import Bar
from .entry import hold_return
from .exits import trail_day
from .record_store import save_once

VERDICTS = ("recommend", "not_recommend", "insufficient")
AIS = ("trend", "breakout", "fundamental", "news")
CATEGORIES = ("buy", "conditional_buy", "watch", "skip")  # 買い推奨・条件付き買い・保留／監視継続・購入見送り


@dataclass
class Candidate:
    code: str
    viewpoints: list[str]
    dev_sma: float | None = None  # 25日線からの離れ具合（0.15 なら15%上）。AIには値だけ渡し、印は付けない
    sent_to_ai: bool = True  # False ならくじで外れ、AIに見せなかった


@dataclass
class Verdict:
    code: str
    ai: str  # trend / breakout / fundamental / news
    verdict: str  # VERDICTS のどれか
    counted: bool = True  # 段階3の形の確認を通ったか（通らない推薦は数えない）


@dataclass
class Pick:
    code: str
    category: str  # CATEGORIES のどれか
    limit: float | None = None  # 注文票の値（当時の実際の値段）
    stop: float | None = None
    trail_width: float | None = None
    shares: int | None = None


@dataclass
class DayRecord:
    date: str
    candidates: list[Candidate] = field(default_factory=list)
    verdicts: list[Verdict] = field(default_factory=list)
    picks: list[Pick] = field(default_factory=list)
    note: str = ""

    def recommended_codes(self) -> set[str]:
        return {v.code for v in self.verdicts if v.verdict == "recommend" and v.counted}

    def validate(self) -> list[str]:
        """記録の形の誤り（空なら問題なし）。"""
        errs = []
        codes = [c.code for c in self.candidates]
        for code in sorted({c for c in codes if codes.count(c) > 1}):
            errs.append(f"候補が重複している：{code}")
        shown = {c.code for c in self.candidates if c.sent_to_ai}
        roles = set()
        for v in self.verdicts:
            if (v.code, v.ai) in roles:
                errs.append(f"同じ銘柄と役の判定が重複しています：{v.code} {v.ai}")
            roles.add((v.code, v.ai))
            if v.verdict not in VERDICTS:
                errs.append(f"判定の値が不正：{v.code} {v.ai} {v.verdict}")
            if v.ai not in AIS:
                errs.append(f"AIの名前が不正：{v.code} {v.ai}")
            if v.code not in codes:
                errs.append(f"候補にない銘柄の判定：{v.code}")
            elif v.code not in shown:
                errs.append(f"AIに見せていない銘柄の判定：{v.code} {v.ai}")
        rec = self.recommended_codes()
        picked = set()
        for p in self.picks:
            if p.code in picked:
                errs.append(f"同じ銘柄の提案が重複しています：{p.code}")
            picked.add(p.code)
            if p.category not in CATEGORIES:
                errs.append(f"区分の値が不正：{p.code} {p.category}")
            if p.code not in rec:
                errs.append(f"どのAIも推薦していない銘柄の提案：{p.code}（段階3で外すはず）")
            if p.category == "buy":
                if None in (p.limit, p.stop, p.trail_width):
                    errs.append(f"買い推奨に注文票の値がない：{p.code}")
                elif not (0 < p.stop < p.limit) or p.trail_width <= 0:
                    errs.append(f"注文票の値がおかしい（損切り<指値、幅>0 のはず）：{p.code}")
        return errs


def save_record(rec: DayRecord, folder: str | Path) -> Path:
    errs = rec.validate()
    if errs:
        raise ValueError("; ".join(errs))
    return save_once(Path(folder), rec.date, asdict(rec), indent=1)


def load_records(folder: str | Path) -> list[DayRecord]:
    out = []
    for f in sorted(Path(folder).glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("date") != f.stem:
            raise ValueError(f"ファイル名と日付が合わない：{f.name} {d.get('date')}")
        out.append(DayRecord(
            date=d["date"],
            candidates=[Candidate(**c) for c in d.get("candidates", [])],
            verdicts=[Verdict(**v) for v in d.get("verdicts", [])],
            picks=[Pick(**p) for p in d.get("picks", [])],
            note=d.get("note", ""),
        ))
    return out


@dataclass(frozen=True)
class IfdResult:
    code: str
    filled: bool
    fill_date: str | None = None
    fill_price: float | None = None
    exit_date: str | None = None
    exit_price: float | None = None
    reason: str = ""  # not_filled / stop / gap / open（まだ持っている）

    @property
    def ret(self) -> float | None:
        if self.fill_price is None or self.exit_price is None:
            return None
        return self.exit_price / self.fill_price - 1


IntradayOrder = Union[str, Callable[[str, str], str]]


def simulate_ifd(series: list[Bar], signal_i: int, limit: float, stop: float, width: float,
                 order: IntradayOrder = "low_first") -> IfdResult:
    """注文票どおりの IFD（トレイリング）を、当時の実際の値段の日足でまねる。

    - 買い：翌日だけ有効な指値。安値が指値以下なら、始値と指値の安いほうで買えたとする。
      ストップ高に張り付いた日は買えない。
    - 売り：損切りは max(初期の損切り, 買った後の高値 − 幅)。安値が損切り以下で、その値段で売れたとする。
      始値がすでに損切り以下なら始値で売れたとする（窓開け）。ストップ安に張り付いた日は売れない
      （exits.simulate_trailing と同じ）。
    - 日足では高値と安値のどちらが先か分からないので、order で順番を決める（backtest と同じ考え方）。
      ただし始値が指値より上で、日中に指値で買えた日は、その日の高値が買う前か後か分からないので、
      高値の代わりに終値（買った後の値段）で損切りを上げる。
    - 持っている間に株式分割など（factor が1以外）があれば、注文の値段と比べられなくなるので、
      その前日の終値で区切る（reason "split"）。実際は証券会社が注文を直すか取り消す。
    - iSPEEDのトレイリング注文の有効期限と、トレイリングを始める値段（trail_start）はまねていない。
    """
    if not callable(order) and order not in ("low_first", "high_first"):
        raise ValueError(order)
    code = series[signal_i].code
    e = signal_i + 1
    if e >= len(series):
        return IfdResult(code, False, reason="not_filled")
    b = series[e]
    if b.factor != 1:
        return IfdResult(code, False, reason="split")
    if b.l > limit or (ind.locked_limit(b) and b.c > series[signal_i].c):
        return IfdResult(code, False, reason="not_filled")
    fill = min(b.o, limit)
    filled_intraday = b.o > limit
    cur = stop
    for k in range(e, len(series)):
        d = series[k]
        if k > e and d.factor != 1:
            p = series[k - 1]
            return IfdResult(code, True, b.date, fill, p.date, p.c, "split")
        if ind.locked_limit(d) and d.c < series[k - 1].c:
            continue  # ストップ安に張り付いた日は売れない
        if k == e and fill <= cur:
            return IfdResult(code, True, b.date, fill, d.date, fill, "gap")
        if k > e and d.o <= cur:
            return IfdResult(code, True, b.date, fill, d.date, d.o, "gap")
        if k == e and filled_intraday:
            # 約定前の始値と高値は使わない。指値から安値、終値の順で評価する。
            cur, hit = trail_day(cur, width, fill, max(fill, d.c), d.l, d.c, "low_first")
        else:
            path = order(code, d.date) if callable(order) else order
            cur, hit = trail_day(cur, width, d.o, d.h, d.l, d.c, path)
        if hit:
            return IfdResult(code, True, b.date, fill, d.date, cur, "stop")
    last = series[-1]
    return IfdResult(code, True, b.date, fill, last.date, last.c, "open")


def _excess_from_signal(series: list[Bar], i: int, h: int, bench, data_end: str | None) -> float | None:
    """翌日の寄り付きで買い、買った日を1日目に h 日目の終値まで。同じ日数のETFとの差。"""
    e = i + 1
    if e >= len(series):
        return None
    hr = hold_return(series, e, series[e].ao, h, data_end)
    if hr is None:
        return None
    r, x = hr
    br = bench_return(bench, series[e].date, series[x].date)
    return None if br is None else r - br


def score(by_code: dict[str, list[Bar]], records: list[DayRecord], eligible: dict[str, list[tuple[str, int]]] | None = None,
          h: int = 20, seed: int = 7, max_dev: float = 0.15) -> dict[str, Summary]:
    """組ごとの、h 営業日後のETFとの差。eligible はくじ引き用の候補（日付→[(code, i)]、backtest.eligible_on の形）。

    くじは候補ごとに (seed, 日付, 銘柄) から引く。あとからデータが増えても、ほかの日のくじは変わらない。
    """
    bench = by_code.get(BENCHMARK_CODE)
    if not bench:
        raise ValueError(f"比べるETF（{BENCHMARK_CODE}）の日足がない")
    data_end = max((s[-1].date for s in by_code.values() if s), default=None)
    pos = {c: {b.date: k for k, b in enumerate(s)} for c, s in by_code.items()}
    groups: dict[str, list[float]] = {
        "AIなしのルール（候補すべて）": [], "25日線から離れすぎを除いた候補": [], "AIが推薦し、離れすぎでない": [], "AIに見せなかった（くじで外れ）": [],
        "AIが推薦した": [], "AIが推薦しなかった": [], "AIが判断できなかっただけ": [], "統括AIの買い推奨": [], "くじ引き（同じ日）": [],
    }
    for rec in records:
        rec_codes = rec.recommended_codes()
        buys = {p.code for p in rec.picks if p.category == "buy"}
        seen = {v.code for v in rec.verdicts}
        rejected = {v.code for v in rec.verdicts if v.verdict == "not_recommend" and v.counted}
        for c in rec.candidates:
            series = by_code.get(c.code)
            i = pos.get(c.code, {}).get(rec.date)
            if series is None or i is None:
                continue
            ex = _excess_from_signal(series, i, h, bench, data_end)
            if ex is None:
                continue
            groups["AIなしのルール（候補すべて）"].append(ex)
            hot = c.dev_sma is not None and c.dev_sma >= max_dev
            if not hot:
                groups["25日線から離れすぎを除いた候補"].append(ex)
            if not c.sent_to_ai:
                groups["AIに見せなかった（くじで外れ）"].append(ex)
            elif c.code in rec_codes:
                groups["AIが推薦した"].append(ex)
                if not hot:
                    groups["AIが推薦し、離れすぎでない"].append(ex)
            elif c.code in rejected:
                groups["AIが推薦しなかった"].append(ex)
            elif c.code in seen:
                groups["AIが判断できなかっただけ"].append(ex)
            if c.code in buys:
                groups["統括AIの買い推奨"].append(ex)
            pool = (eligible or {}).get(rec.date)
            if pool:
                code, j = random.Random(f"{seed}-{rec.date}-{c.code}").choice(pool)
                rx = _excess_from_signal(by_code[code], j, h, bench, data_end)
                if rx is not None:
                    groups["くじ引き（同じ日）"].append(rx)
    return {k: Summary.of(v) for k, v in groups.items()}


def score_ifd(by_code: dict[str, list[Bar]], records: list[DayRecord], order: str = "low_first") -> list[IfdResult]:
    """統括AIが「買い推奨」にした銘柄を、注文票どおりの IFD（トレイリング）でまねた結果。"""
    pos = {c: {b.date: k for k, b in enumerate(s)} for c, s in by_code.items()}
    out = []
    for rec in records:
        for p in rec.picks:
            if p.category != "buy" or None in (p.limit, p.stop, p.trail_width):
                continue
            series = by_code.get(p.code)
            i = pos.get(p.code, {}).get(rec.date)
            if series is None or i is None:
                continue
            out.append(simulate_ifd(series, i, p.limit, p.stop, p.trail_width, order))
    return out


def render_ifd(results: list[IfdResult]) -> str:
    done = [r.ret for r in results if r.filled and r.reason != "open" and r.ret is not None]
    held = sum(1 for r in results if r.reason == "open")
    missed = sum(1 for r in results if not r.filled)
    s = Summary.of(done)
    head = f"注文票どおりの売買（統括AIの買い推奨）：{len(results)}件、買えなかった {missed}件、まだ持っている {held}件、売り終えた {s.n}件"
    if not s.n:
        return head
    return head + f"。売り終えた分の損益の平均 {s.mean * 100:+.2f}%（手数料は含まない）、もうかった割合 {s.win_rate:.0%}"


def render_score(scores: dict[str, Summary], h: int = 20) -> str:
    lines = [f"| 組 | 回数 | {h}営業日後のETFとの差の平均 | ぶれ幅(95%) | ETFより上 |", "| --- | ---: | ---: | ---: | ---: |"]
    for name, s in scores.items():
        if s.n:
            lines.append(f"| {name} | {s.n} | {s.mean * 100:+.2f}% | ±{s.ci95 * 100:.2f}% | {s.win_rate:.0%} |")
        else:
            lines.append(f"| {name} | 0 | — | — | — |")
    lines.append("")
    lines.append("回数が少ないうちは、差は偶然で大きく動く。合格かどうかは、本人が決めた基準と期間で判断する。")
    return "\n".join(lines)
