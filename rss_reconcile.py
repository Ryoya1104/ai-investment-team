"""架空の現物取引の照合。RSSの生データは受け付けず、発注可否を返さない。"""
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal

from swing.forward import JST


@dataclass(frozen=True)
class Order:
    number: str
    side: str
    quantity: int
    filled: int
    state: str
    received: datetime
    until: date
    stop_state: str = ""


@dataclass(frozen=True)
class Fill:
    # 国内株式約定一覧の取得項目に注文番号はない。個々の約定の帰属を断定しない。
    time: datetime
    side: str
    quantity: int
    price: Decimal


@dataclass(frozen=True)
class Position:
    held: int
    reserved: int


@dataclass(frozen=True)
class View:
    """同一営業日の一回の取得。key は現物口座区分と銘柄。未取得は空リストと区別。"""
    key: tuple[str, str]
    captured: datetime
    rows: tuple | None


@dataclass(frozen=True)
class Snapshot:
    key: tuple[str, str]
    opening: int
    expected_numbers: tuple[str, ...]
    orders: View
    fills: View
    holdings: View


def shares(n):
    return type(n) is int and n >= 0


def inspect(data, now):
    """100株1枠の架空試験。取得時差2秒、鮮度30秒は試験値。"""
    views = (data.orders, data.fills, data.holdings)
    today = now.astimezone(JST).date()
    if any(v.rows is None for v in views):
        return "取得未完了"
    if any(v.key != data.key for v in views):
        return "口座・銘柄不一致"
    stamps = [v.captured for v in views]
    if (not now.tzinfo or any(not t.tzinfo or t.astimezone(JST).date() != today for t in stamps)
            or max(stamps) > now or now-min(stamps) > timedelta(seconds=30)
            or max(stamps)-min(stamps) > timedelta(seconds=2)):
        return "時点不一致"
    orders, fills, positions = (v.rows for v in views)
    if not shares(data.opening) or data.opening > 100 or len(positions) > 1:
        return "保有記録不正"
    pos = positions[0] if positions else Position(0, 0)
    if not shares(pos.held) or not shares(pos.reserved) or pos.reserved > pos.held:
        return "保有記録不正"
    numbers = {o.number for o in orders}
    if (len(numbers) != len(orders) or any(not n for n in numbers)
            or len(set(data.expected_numbers)) != len(data.expected_numbers)):
        return "注文番号重複・不明"
    if numbers != set(data.expected_numbers):
        return "注文の過不足"
    sides = {"買付": 1, "売付": -1}
    by_side = {o.side: o for o in orders}
    if len(orders) != len(by_side):
        return "約定の帰属不明"
    for o in orders:
        if (o.side not in sides or not shares(o.quantity) or not shares(o.filled)
                or not 0 <= o.filled <= o.quantity <= 100 or not o.quantity
                or not o.received.tzinfo or o.received > data.orders.captured):
            return "注文記録不正"
        if o.state.startswith("取消中"):
            return "取消確認待ち"
        if o.state in ("執行中", "執行待ち", "-"):
            ok = o.filled == 0
        elif o.state == "約定":
            ok = o.filled == o.quantity
        elif o.state in ("出来有", "取消済（出来有）", "出来ず（出来有）"):
            ok = 0 < o.filled < o.quantity
        elif o.state in ("取消済（出来無）", "出来ず（出来無）"):
            ok = o.filled == 0
        else:
            return "注文状態不明"
        if not ok:
            return "注文状態・数量不一致"
    if len(set(fills)) != len(fills):
        return "同一約定の重複疑い"
    qty = dict.fromkeys(sides, 0)
    balance = data.opening
    for f in sorted(fills, key=lambda x: x.time):
        if (f.side not in by_side or not shares(f.quantity) or not f.quantity
                or not f.price.is_finite() or f.price <= 0):
            return "約定記録不正"
        if (not f.time.tzinfo or f.time.astimezone(JST).date() != today
                or not by_side[f.side].received <= f.time <= data.fills.captured):
            return "約定時刻不一致"
        qty[f.side] += f.quantity
        balance += sides[f.side]*f.quantity
        if not 0 <= balance <= 100:
            return "保有枠外"
    if any(qty[o.side] != o.filled for o in orders):
        return "約定数量不一致"
    if pos.held != balance:
        return "保有数量不一致"
    buy, sell = by_side.get("買付"), by_side.get("売付")
    if any(0 < o.filled < o.quantity for o in orders):
        return "一部約定・残数要照合"
    if buy and buy.state in ("執行中", "執行待ち", "-"):
        return "買い手続き要照合"
    if balance:
        if not sell:
            return "保有・売り条件なし"
        if sell.until < today or sell.state.startswith(("取消済", "出来ず")) or sell.stop_state == "取消済":
            return "保有・売り失効"
        if (sell.quantity-sell.filled != balance or pos.reserved != balance
                or sell.stop_state != "待機中" or sell.state != "-"):
            return "保有・売り条件要照合"
        return "保有・売り待機の数量整合"
    if sell and not sell.filled:
        return "売り残存要照合"
    if buy and not buy.filled:
        return "買い未成立"
    return "決済数量整合" if sell else "照会範囲に記録なし"


def reconcile(data, now):
    try:
        return inspect(data, now)
    except (ValueError, TypeError, ArithmeticError, AttributeError, LookupError):
        return "照合不能"


def examples():
    now = datetime(2026, 1, 5, 10, tzinfo=JST)
    start = now-timedelta(minutes=5)
    key = ("架空口座", "0000")
    empty = View(key, now, ())
    buy = Order("B", "買付", 100, 100, "約定", start, now.date())
    sell = Order("S", "売付", 100, 0, "-", now, now.date(), "待機中")
    fill = Fill(start, "買付", 100, Decimal("500"))
    held = Snapshot(key, 0, ("B",), replace(empty, rows=(buy,)), replace(empty, rows=(fill,)),
                    replace(empty, rows=(Position(100, 0),)))
    covered = replace(held, expected_numbers=("B", "S"), orders=replace(empty, rows=(buy, sell)),
                      holdings=replace(empty, rows=(Position(100, 100),)))
    closed = replace(covered, orders=replace(empty, rows=(buy, replace(sell, filled=100, state="約定",
                                                                        stop_state="市場執行中"))),
                     fills=replace(empty, rows=(fill, Fill(now, "売付", 100, Decimal("515")))), holdings=empty)
    return now, empty, held, covered, closed


if __name__ == "__main__":
    time, _, opened, waiting, settled = examples()
    for test in (opened, waiting, settled):
        print("架空の現物記録", reconcile(test, time))
