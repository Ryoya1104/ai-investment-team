"""既存の通算2口座の注文を再生し、持ち越した逆指値と寄り付き決済の差を照合する。"""
import argparse
import json
from math import isclose
from pathlib import Path

import paper_book as book
import session_accounts as accounts
from session_entry import metrics
from session_prices import checked
from session_switch import POLICY
from swing.bars import Bar
from swing.exits import trail_day
from swing.forward import digest
from swing.indicators import locked_limit
from team_inputs import private_folder


def load(work):
    prices = checked(work/"prices.json")
    pool = checked(work/"pool.json")
    base = checked(work/"all-sessions.json")
    days = pool["calendar"]
    if (not days or pool["prices"] != digest(prices) or base["pool"] != digest(pool)
            or base["rules"] != book.RULES or base["sessions"] != len(days)
            or (base["first"], base["last"]) != (days[0], days[-1])):
        raise ValueError("当初の期間・日足・候補・口座条件が一致しません")
    prior = base
    for name in ("entry-study", "entry-detail", "joint-market", "switch"):
        current = checked(work/(name+".json"))
        if current["source"] != digest(prior):
            raise ValueError("比較元の記録が一致しません")
        if name == "switch":
            results = current["results"]["full"]["accounts"]
            if (results["value"] != prior["results"]["full"]["accounts"]["value"]
                    or current["policy"] != POLICY or current["rules"] != book.RULES
                    or (current["first"], current["last"]) != (days[0], days[-1])):
                raise ValueError("固定方式・切替方式の記録が一致しません")
        prior = current
    return pool, prices, results, digest(current)


def closing_gap(order, bars, width):
    """売却日の始値・高値を取り込む前の水準を求める。"""
    stop = order["stop"]
    locked = []
    for i, bar in enumerate(bars[1:-1], 1):
        if locked_limit(bar) and bar.c < bars[i-1].c:
            locked.append(bar.date)
            continue
        if i > 1 and bar.o <= stop:
            raise ValueError("寄り付きで既に決済する取引です")
        if i == 1 and bar.o > order["limit"]:
            # 日中指値では買付より前の高値を使わない。
            opening = order["buy"]
            stop, hit = trail_day(stop, width, opening, max(opening, bar.c), bar.l, bar.c, "low_first")
        else:
            stop, hit = trail_day(stop, width, bar.o, bar.h, bar.l, bar.c, book.RULES["path"])
        if hit:
            raise ValueError("決済前に逆指値に到達しています")
    last = bars[-1]
    if len(bars) < 3 or last.o > stop or last.o != order["sell"]:
        raise ValueError("持ち越し水準と寄り付き決済が整合しません")
    amount, fee = book.cost(order["buy"])
    target, target_fee = book.cost(stop)
    at_stop = round(target - target_fee - amount - fee, 5)
    return dict(carried_stop=stop, locked_down=locked, at_stop_yen=at_stop,
                shortfall_yen=round(at_stop - order["pnl"], 5))


def audit(pool, quotes, saved):
    days = pool["calendar"]
    indices = {day: i for i, day in enumerate(days)}
    periods = {day: [] for day in days}
    for order in saved["orders"]:
        day = order["signal"]
        matches = [r for r in pool["periods"][day] if r["code"] == order["code"]]
        if len(matches) != 1 or periods[day]:
            raise ValueError("注文と当初の候補が一対一に対応しません")
        periods[day] = matches
    # 採否は固定済み。選ばれた注文だけを同じ現金・保有・日足で再生する。
    states = accounts.simulate("rule", dict(calendar=days, periods=periods), quotes, {})
    replay = accounts.report(states)
    if replay["orders"] != saved["orders"] or any(saved[k] != v for k, v in metrics(replay).items()):
        raise ValueError("既存の注文、模擬約定または成績と一致しません")
    rows = []
    for order in replay["orders"]:
        day = order["signal"]
        gate = periods[day][0]["screen"]
        if "sold" in order:
            status = "closed"
        elif "fill" in order:
            status = "open"
        elif order["due"] is None:
            status = "pending"
        else:
            status = "gap_cancelled" if order["state"] == "寄り付きが損切り水準以下・新規なし" else "unfilled"
        capital = states[indices[day]]["order"]["capital"]
        budget = capital * book.RULES["risk_pct"] / 100
        row = dict(order, outcome=status, shortfall_yen=None, risk_budget_yen=round(budget, 5),
                   over_budget=order["pnl"] < -budget if status == "closed" else None)
        if order["state"] == "寄り付きで模擬売り":
            dates = days[indices[day]:indices[order["sold"]]+1]
            bars = [Bar(**quotes[d][order["code"]]) for d in dates]
            row.update(closing_gap(order, bars, gate["width"]))
        rows.append(row)
    gaps = [r for r in rows if r["shortfall_yen"] is not None]
    shortfall = round(sum(r["shortfall_yen"] for r in gaps), 5)
    at_stop = sum(r.get("at_stop_yen", r.get("pnl", 0)) for r in rows)
    if not isclose(at_stop - shortfall + replay["unrealized"], replay["net"], abs_tol=1e-5):
        raise ValueError("逆指値との差額と口座損益が一致しません")
    return dict(net=replay["net"], realized=replay["realized"], unrealized=replay["unrealized"],
                submitted=len(rows), closed=replay["trades"], unfilled=replay["unfilled"],
                pending=sum(r["outcome"] == "pending" for r in rows), gaps=len(gaps),
                shortfall_yen=shortfall, over_budget=sum(r["over_budget"] is True for r in rows),
                orders=rows)


def run(work):
    pool, prices, saved, stamp = load(work)
    return dict(stage="retrospective", source=stamp, model_calls=0,
                **{name: audit(pool, prices["prices"], saved[name]) for name in ("value", "switch")})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="既存の全営業日試算の保存先")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(private_folder(args.out)), ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, KeyError, OSError, TypeError, IndexError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
