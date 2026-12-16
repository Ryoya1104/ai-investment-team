"""月初の候補を当時の上場一覧とその日までの日足で再構成する。個人の探索専用。"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
import hashlib
from pathlib import Path

from earnings_study import read
import light_day
import light_roster
import light_windows
from swing.forward import JST, digest
from swing.jquants import business_days
from swing.record_store import save_once
import team_history as history
from team_inputs import private_folder


def schedule(start, end, calendar, prior):
    if start.day != 1 or end < start:
        raise ValueError("調査する最初の月の1日と検査済みの最終日を指定してください")
    begin = start - timedelta(days=200)
    expected = [(begin + timedelta(days=i)).isoformat() for i in range((end-begin).days + 1)]
    if ([r["Date"] for r in calendar] != expected
            or any(str(r["HolDiv"]) not in ("0", "1", "2", "3") for r in calendar)):
        raise ValueError("カレンダーの欠落、重複または休場区分を確認してください")
    days = business_days(calendar)
    first = {}
    for d in days:
        if d >= start.isoformat():
            first.setdefault(d[:7], d)
    months = (end.year-start.year)*12 + end.month-start.month + 1
    if len(first) != months or days[-1] != end.isoformat():
        raise ValueError("対象の月または最終営業日が不足しています")
    selected = list(first.values())
    offset = days.index(selected[0])+1-history.WINDOW
    if offset < 0:
        raise ValueError("初月の指標用の日足が不足しています")
    market = days[offset:]
    rules = history.protocol()
    rules.pop("step")
    rules.update(study="retrospective_monthly_prices_only", history=len(market),
                 selection="first_session", rebound_guard=True, short_horizon="not_due")
    return dict(date=end.isoformat(), first=start.isoformat(), version=1, settings=rules,
                dates=selected, calendar=market, overlap=sorted(set(prior) & set(selected)))


def past_days(path):
    if path is None:
        return []
    saved = read(path)
    if saved.pop("checksum") != digest(saved) or saved["settings"] != history.protocol():
        raise ValueError("先の過去試験が一致しません")
    days = history.origins(saved["calendar"])
    if set(days) != set(saved["packets"]):
        raise ValueError("先の試験日が一致しません")
    return days


def plan(folder, start, end, prior, client=None):
    path = folder / "plan" / (end.isoformat() + ".json")
    if path.exists():
        old = read(path)
        calendar = old["exchange_calendar"]
    else:
        if not client or start.day != 1 or start > end:
            raise ValueError("初めに月初の日付と範囲を指定して計画を保存してください")
        begin, records = start - timedelta(days=200), []
        while begin <= end:
            last = min(begin + timedelta(days=349), end)
            rows = client._get("/markets/calendar", {"from": begin.isoformat(), "to": last.isoformat()})
            records.extend(dict(Date=r["Date"], HolDiv=str(r["HolDiv"])) for r in rows)
            begin = last + timedelta(days=1)
        calendar = sorted(records, key=lambda x: x["Date"])
    earlier = past_days(prior)
    spec = schedule(start, end, calendar, earlier)
    spec.update(exchange_calendar=calendar, prior=earlier)
    packet = dict(spec, checksum=digest(spec))
    if not path.exists():
        save_once(path.parent, spec["date"], packet, indent=2)
    if digest(read(path)) != digest(packet):
        raise ValueError("月ごとの対象と比較条件が変わりました")
    return packet


def reuse(source, target, day):
    if not target.exists() and source.exists():
        old, sha = light_roster.read_snapshot(source, day)
        copy = save_once(target.parent, day, old, indent=None)
        if hashlib.sha256(copy.read_bytes()).digest() != sha:
            raise ValueError("元の保存形式が一致しません")
        return True
    return False


def acquire(client, daily, folder, spec, clock, *, min_stocks=1000, progress=None):
    cache = folder / "cache"
    if folder.resolve().is_relative_to(daily.resolve()) or daily.resolve().is_relative_to(folder.resolve()):
        raise ValueError("日次保存先と月初の研究資料を分けてください")
    counts = 0
    hashes = {}
    for i, day in enumerate(spec["calendar"], 1):
        master, prices = history.files(daily, day)
        counts += reuse(master, cache / "roster" / master.name, day)
        counts += reuse(prices, cache / "bars" / prices.name, day)
        _, stocks, sha = light_roster.roster(client, cache, day, clock, min_stocks)
        check = hashlib.sha256()
        light_day.daily_slice(client, cache, day, day, stocks | {light_day.BENCHMARK_CODE}, check)
        price = hashlib.sha256((cache / "bars" / prices.name).read_bytes()).digest()
        if hashlib.sha256(price).hexdigest() != check.hexdigest():
            raise ValueError("日足の照合中に記録が変わりました")
        hashes[day] = [sha.hex(), price.hex()]
        if progress:
            progress(i, day, counts)
    day = spec["date"]
    record = dict(date=day, plan=digest(spec), days=hashes)
    save_once(folder / "audit", day, dict(record, checksum=digest(record)), indent=2)
    return counts


def verified(folder, spec):
    audit = read(folder / "audit" / (spec["date"] + ".json"))
    if (audit.pop("checksum") != digest(audit) or audit["plan"] != digest(spec)
            or audit["date"] != spec["date"] or list(audit["days"]) != spec["calendar"]):
        raise ValueError("取引日と検査結果が一致しません")
    hashes = {}
    for day, check in audit["days"].items():
        files = history.files(folder / "cache", day)
        master, prices = (hashlib.sha256(f.read_bytes()).digest() for f in files)
        if [master.hex(), prices.hex()] != check:
            raise ValueError("照合済みの日足または上場一覧が変わりました")
        hashes[day] = (master, prices)
    return digest(audit), hashes


def restore(folder, spec):
    sha, hashes = verified(folder, spec)
    rolling = defaultdict(lambda: deque(maxlen=history.WINDOW))
    packets = {}
    last = spec["dates"][-1]
    for i, d in enumerate(spec["calendar"]):
        listing, stocks, prices = history.one_day(folder / "cache", d, hashes[d])
        for code in stocks:
            bar = light_day.checked_bar(prices[code])
            if bar is not None:
                rolling[code].append(bar)
        if d in spec["dates"]:
            window = spec["calendar"][i+1-history.WINDOW:i+1]
            market = history.history_series(rolling, stocks, window)
            packets[d] = history.candidate_rows(market, listing, d, window[0])
            del market
        if d == last:
            break
    return dict(date=spec["date"], settings=spec["settings"], calendar=spec["calendar"],
                audit_sha=sha, plan=digest(spec), overlap=spec["overlap"], packets=packets)


def freeze(folder, spec, *, save=False):
    source = restore(folder, spec)
    packet = dict(source, checksum=digest(source))
    path = folder / "history" / (spec["date"] + ".json")
    if save:
        save_once(path.parent, spec["date"], packet, indent=2)
    if digest(read(path)) != digest(packet):
        raise ValueError("月初の候補と復元した入力が一致しません")
    return packet


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-month", type=date.fromisoformat, required=True, help="最初の月の1日")
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--prior", type=Path, help="先に調べた日付との重なりを確認する履歴")
    mode = parser.add_mutually_exclusive_group(required=True)
    for item in ("plan", "fetch", "freeze", "check"):
        mode.add_argument("--" + item, action="store_true")
    args = parser.parse_args(argv)
    folder = private_folder(args.folder)
    if args.as_of >= datetime.now(JST).date():
        parser.error("前営業日までの確定分を使います")
    client = light_windows.load_client() if args.plan or args.fetch else None
    spec = plan(folder, args.from_month, args.as_of, args.prior, client if args.plan else None)
    n = len(spec["calendar"])
    print("全", n, "営業日　先の検査と重なる月初", spec["overlap"] or "なし", flush=True)
    if args.plan:
        print("月初", spec["dates"], "カレンダー依頼", client.calls)
    elif args.fetch:
        def progress(index, d, count):
            if index == 1 or index % 25 == 0 or index == n:
                print(index, "/", n, d, "依頼", client.calls, "既存資料からの複製", count, flush=True)
        acquire(client, light_windows.root_dir(), folder, spec, lambda: datetime.now(JST), progress=progress)
        verified(folder, spec)
        print("一覧と日足を全日照合。取得完了", datetime.now(JST).isoformat())
    else:
        packet = freeze(folder, spec, save=args.freeze)
        print("研究対象", len(packet["packets"]), "日、延べ",
              sum(len(r["rows"]) for r in packet["packets"].values()), "件")
    print("モデルの依頼、発注、日次資料の更新なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
