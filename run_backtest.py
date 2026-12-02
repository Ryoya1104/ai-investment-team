"""プログラム部分のバックテストを実行し、結果をMarkdownで出す。

使い方:
  python run_backtest.py --demo                     # 架空のデータで動作確認（APIキー不要）
  python run_backtest.py --from 2024-09-01 --to 2026-09-01   # J-Quants無料版から取り込んで試す
  python run_backtest.py ... --final                # 確かめる期間（後半）も使う。最後に1回だけ

数値の既定値はすべて研究用の仮条件。AIは呼ばない。
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path

from swing import backtest as bt
from swing.bars import bar_from_jquants, group_by_code, trading_dates
from swing.entry import EntryRule, entry_profile, study_entries
from swing.exits import StopRule
from swing.screen import ScreenParams
from swing.sizing import SizingParams
from swing.synthetic import make_market
from swing.universe import stock_codes

STOP_RULES = [StopRule("pct", 0.05), StopRule("pct", 0.08), StopRule("low", 10)]  # 仮
TRAILS = [0.05, 0.08, 0.12]  # 仮
MAX_DEVS = [None, 0.20, 0.15, 0.10]  # 仮。上がりすぎの除外の線引き（25日線から何割上まで残すか）
ENTRY_RULES = [  # 仮。買うタイミングの違いを見るため
    EntryRule("open"),
    EntryRule("no_gap", 0.02),
    EntryRule("pullback", 0.02, 5),
    EntryRule("pullback", 0.04, 5),
]
# 初回の実データ（2024-12-02〜2026-09-01）で使った区切り。確かめる期間は 2025-11-18 から。
# データの終わりが変わっても確かめる期間が混ざらないよう、日付で固定する。
DESIGN_END = "2025-11-17"


def load_jquants(date_from: str, date_to: str) -> dict:
    from swing.jquants import JQuantsClient, business_days

    client = JQuantsClient()
    days = business_days(client.calendar(date_from, date_to))
    bars = []
    stocks: set[str] = set()
    months_seen = set()
    for i, d in enumerate(days, 1):
        if d[:7] not in months_seen:  # 銘柄一覧は月に1回取る
            months_seen.add(d[:7])
            stocks |= stock_codes(client.master(d))
        for row in client.daily_bars(d):
            b = bar_from_jquants(row)
            if b is not None:
                bars.append(b)
        print(f"\r取り込み {i}/{len(days)} {d}", end="", file=sys.stderr)
    print(file=sys.stderr)
    by_code = group_by_code(bars)
    keep = stocks | {bt.BENCHMARK_CODE}
    return {c: s for c, s in by_code.items() if c in keep}


def pct(x: float) -> str:
    return f"{x * 100:+.2f}%"


def render(by_code: dict, final: bool, design_fraction: float, title: str, design_end: str | None = None,
           max_dev_sma: float | None = None) -> str:
    dates = trading_dates(by_code)
    if design_end:
        design, check = bt.split_dates_at(dates, design_end)
    else:
        design, check = bt.split_dates(dates, design_fraction)
    if not design or not check:
        raise SystemExit("条件を作る期間か確かめる期間が空です（--design-end を確認してください）")
    use = check if final else design
    period = (use[0], use[-1])
    if not final:
        # 条件を作る期間では、確かめる期間の値段を一切見ない（持ち越した取引も期間の最後で手じまったとする）
        by_code = {c: [b for b in s if b.date <= period[1]] for c, s in by_code.items()}
        by_code = {c: s for c, s in by_code.items() if s}
    bench = by_code.get(bt.BENCHMARK_CODE)
    p = ScreenParams(max_dev_sma=max_dev_sma)
    sp = SizingParams()
    signals = bt.find_signals(by_code, p, *period)
    lines = [f"# {title}", ""]
    lines.append(f"- 期間：{period[0]} 〜 {period[1]}（{'確かめる期間' if final else '条件を作る期間'}）")
    lines.append(f"- 銘柄数：{len(by_code) - (1 if bench else 0)}、比べる相手：TOPIX連動ETF（1306）" + ("" if bench else "（データなし）"))
    if p.screen_stop_pct is not None:
        lines.append(f"- 共通の除外に「損切りを{p.screen_stop_pct:.0%}下に置いたとき、100株で損失が資金の{p.risk_fraction:.0%}に収まらない銘柄」を含む（仮）")
    if p.max_dev_sma is not None:
        lines.append(f"- 上がりすぎの除外：終値が25日線より{p.max_dev_sma:.0%}以上高い銘柄を外す（仮。F2の表は線引きごとに別に計算）")
    lines.append("- 数値はすべて研究用の仮条件。良い結果でも本番でもうかるとは限らない。")
    lines.append("")

    a = bt.study_screen(by_code, signals, bench)
    lines += ["## A（一次絞り込み）", ""]
    lines.append(f"- 当てはまった回数：{a['signals']}（{a['days']}日、1日あたり中央値 {a['per_day_median']}、最大 {a['per_day_max']}）")
    eligible = bt.eligible_on(by_code, p, *period)
    for h, groups in a["by_horizon"].items():
        rnd = bt.baseline_random(by_code, eligible, signals, bench, h)
        lines += ["", f"### {h}営業日後の上昇率（ETFとの差）", "", "| 観点 | 回数 | 平均 | ぶれ幅(95%) | 中央値 | 上がった割合 |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for name, s in groups.items():
            lines.append(f"| {name} | {s.n} | {pct(s.mean)} | ±{s.ci95 * 100:.2f}% | {pct(s.median)} | {s.win_rate:.0%} |")
        lines.append(f"| 無作為に選んだ場合 | {rnd.n} | {pct(rnd.mean)} | ±{rnd.ci95 * 100:.2f}% | {pct(rnd.median)} | {rnd.win_rate:.0%} |")

    lines += ["", "## F（上がりすぎ）", "",
              "F1は、今の条件のシグナルを、買う時点の様子で分けた20営業日後のETFとの差（説明用。条件を選ぶためではない）。",
              "F2は、25日線から離れすぎた銘柄を外した場合。無作為の銘柄も、同じく離れすぎた銘柄を外した中から選ぶ。", ""]

    def rng_label(lo, hi):
        if lo is None:
            return f"{hi:+.0%}以下"
        if hi is None:
            return f"{lo:+.0%}より上"
        return f"{lo:+.0%}〜{hi:+.0%}"

    for title, fn, edges in (("25日線からの離れ具合", bt.dev_from_sma(p.short_ma), [0.05, 0.10, 0.15, 0.20]),
                             ("直前5日の上昇率", bt.run_up(5), [0.0, 0.05, 0.10, 0.20])):
        lines += [f"### F1：{title}", "", "| 区切り | 回数 | ETFとの差の平均 | ぶれ幅(95%) | 中央値 | ETFより上 |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for row in bt.bucket_study(by_code, signals, bench, fn, edges):
            sm = row["summary"]
            lines.append(f"| {rng_label(row['lo'], row['hi'])} | {sm.n} | {pct(sm.mean)} | ±{sm.ci95 * 100:.2f}% | {pct(sm.median)} | {sm.win_rate:.0%} |")
        lines.append("")
    lines += ["### F2：25日線から離れすぎた銘柄を外した場合（20営業日後のETFとの差の平均）", "",
              "| 外す線引き | シグナル | 1日の中央値 | 全体 | トレンド | ブレイクアウト | 無作為（全体の日） | 無作為（ブレイクアウトの日） |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for md in MAX_DEVS:
        pv = dataclasses.replace(p, max_dev_sma=md)
        sg = bt.find_signals(by_code, pv, *period)
        el = bt.eligible_on(by_code, pv, *period)
        av = bt.study_screen(by_code, sg, bench, horizons=(20,))
        g = av["by_horizon"][20]
        rnd = bt.baseline_random(by_code, el, sg, bench, 20)
        rnd_b = bt.baseline_random(by_code, el, [x for x in sg if "breakout" in x.viewpoints], bench, 20)

        def cell(k):
            return f"{pct(g[k].mean)}（{g[k].n}）" if k in g and g[k].n else "—"

        name = "外さない（今）" if md is None else f"{md:.0%}より上を外す"
        lines.append(f"| {name} | {av['signals']} | {av['per_day_median']} | {cell('all')} | {cell('trend')} | {cell('breakout')} | {pct(rnd.mean)} | {pct(rnd_b.mean) if rnd_b.n else '—'} |")
    lines.append("")

    lines += ["", "## E（買うタイミング）", "",
              "シグナルの銘柄と、同じ日に無作為に選んだ銘柄を、同じ買い方で比べる。買った日を1日目に20営業日目の終値まで持ち、同じ日数のTOPIX連動ETFとの差を見る（売り方の影響は混ぜない）。",
              "指値は、その日の安値が届けば買えたとする（実際には届いても買えないことがある）。", ""]
    for vp in (None, "trend", "breakout"):
        prof = entry_profile(by_code, signals, eligible, viewpoint=vp)
        name = {None: "シグナルすべて", "trend": "トレンドの条件", "breakout": "ブレイクアウトの条件"}[vp]
        lines += [f"### {name}", "",
                  f"買う時点の様子：直前5日の上昇率 シグナル{pct(prof['sig_run5'])}／無作為{pct(prof['rnd_run5'])}、"
                  f"翌日の寄り付きの窓 シグナル{pct(prof['sig_gap'])}／無作為{pct(prof['rnd_gap'])}", "",
                  "| 買い方 | 買えた割合 | 回数 | ETFとの差の平均 | 中央値 | ETFより上 | 無作為：買えた割合 | 無作為：ETFとの差の平均 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for r in study_entries(by_code, signals, eligible, bench, ENTRY_RULES, h=20, viewpoint=vp):
            d = r.row()
            m = "—" if d["mean"] is None else pct(d["mean"])
            md = "—" if d["median"] is None else pct(d["median"])
            rm = "—" if d["rnd_mean"] is None else pct(d["rnd_mean"])
            lines.append(f"| {d['rule']} | {d['fill_rate']:.0%} | {d['n']} | {m} | {md} | {d['win']:.0%} | {d['rnd_fill_rate']:.0%} | {rm} |")
        lines.append("")

    lines += ["", "## B（損切りとトレイル幅）", "", "「ETFとの差」は、同じ日数だけTOPIX連動ETFを持った場合との差。「無作為」は、同じ売り方で銘柄だけを無作為に選んだ場合のETFとの差（選び方の効果を分けて見るため）。",
              "日足の順番：「安値が先」は売られにくい有利寄り、「高値が先」は不利寄りの計算。", "",
              "| 最初の損切り | トレイル幅 | 日足の順番 | 回数 | 1回の平均 | ぶれ幅(95%) | 勝率 | 平均R | 平均日数 | ETFとの差 | 無作為（ETFとの差） |",
              "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    rules = {sr.label(): sr for sr in STOP_RULES}
    for cell in bt.study_exits(by_code, signals, STOP_RULES, TRAILS, bench=bench):
        s = cell.summary()
        order = "安値が先" if s["order"] == "low_first" else "高値が先"
        rnd = bt.random_exit_baseline(by_code, eligible, signals, rules[s["stop"]], s["trail"], order=s["order"], bench=bench)
        ex = "—" if s["mean_excess"] is None else pct(s["mean_excess"])
        rex = pct(rnd.mean) if bench and rnd.n else "—"
        lines.append(f"| {s['stop']} | {s['trail']:.0%} | {order} | {s['n']} | {pct(s['mean_ret'])} | ±{s['ci95'] * 100:.2f}% | {s['win_rate']:.0%} | {s['mean_R']:+.2f} | {s['avg_days']:.1f} | {ex} | {rex} |")

    lines += ["", "## C（株数の計算：資金30万円・損失2%・100株単位）", "", "| 最初の損切り | シグナル | 100株以上買える | 割合 |", "| --- | ---: | ---: | ---: |"]
    for r in bt.study_sizing(by_code, signals, STOP_RULES, sp):
        lines.append(f"| {r['stop']} | {r['signals']} | {r['affordable']} | {r['rate']:.0%} |")

    lines += ["", "## D（ルールだけの売買、参考）", "", "取引回数が少ないので、運と実力は区別できない。参考として示す。", "", "| 最初の損切り | トレイル幅 | 取引 | 最終資金 | 損益 | 勝率 | 最大の下落 |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for sr in STOP_RULES:
        for tr in TRAILS:
            d = bt.simulate_portfolio(by_code, signals, sr, tr, sp)
            lines.append(f"| {sr.label()} | {tr:.0%} | {d['trades']} | {d['final_yen']:,.0f}円 | {pct(d['return'])} | {d['win_rate']:.0%} | {d['max_drawdown']:.1%} |")
    if bench:
        br = bt.bench_return(bench, period[0], period[1])
        if br is not None:
            lines += ["", f"同じ期間にTOPIX連動ETFを持っていた場合：{pct(br)}（配当は含まない）"]
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--demo", action="store_true", help="架空のデータで動かす")
    ap.add_argument("--from", dest="date_from")
    ap.add_argument("--to", dest="date_to")
    ap.add_argument("--final", action="store_true", help="確かめる期間を使う（最後に1回だけ）")
    ap.add_argument("--design-fraction", type=float, default=0.55, help="--design-end がないときだけ使う")
    ap.add_argument("--max-dev-sma", type=float, default=None,
                    help="上がりすぎの除外（終値が25日線より何割以上高ければ外すか。例 0.15）。F2の表以外のすべてに使う。既定は外さない")
    ap.add_argument("--design-end", default=None,
                    help=f"条件を作る期間の最後の日。実データでは既定で {DESIGN_END}（確かめる期間がずれないよう日付で固定）")
    ap.add_argument("--out", default="output/backtest.md")
    args = ap.parse_args(argv)
    if args.demo:
        by_code = make_market()
        title = "バックテスト（架空のデータでの動作確認）"
    else:
        if not (args.date_from and args.date_to):
            ap.error("--from と --to を指定するか、--demo を使ってください")
        by_code = load_jquants(args.date_from, args.date_to)
        title = "バックテスト（J-Quants無料版の過去データ）"
    design_end = args.design_end or (None if args.demo else DESIGN_END)
    text = render(by_code, args.final, args.design_fraction, title, design_end, args.max_dev_sma)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
