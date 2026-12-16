"""比較研究の夕方版と夜間版を、保存した二つの受信記録で照合する。"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta

import light_fins
import light_history
import light_links
from light_fins import local, stamp_id
from light_roster import read_snapshot
from light_windows import root_dir
from swing.forward import JST, digest


def difference(before, after):
    """開示の差。番号の入れ替わりを自動的に同じ訂正とみなさない。"""
    old = {(r["Code"], r["DiscNo"]): r for r in before}
    new = {(r["Code"], r["DiscNo"]): r for r in after}
    if len(old) != len(before) or len(new) != len(after):
        raise ValueError("同じ開示番号の重複があります")
    added = sorted(new.keys() - old.keys())
    removed = sorted(old.keys() - new.keys())
    modified = sorted(k for k in new.keys() & old.keys() if old[k] != new[k])
    return dict(added=added, removed=removed, modified=modified)


def prior_evening(root, day):
    evening = datetime.combine(date.fromisoformat(day), time(18), JST)
    start = stamp_id(evening)
    stop = stamp_id(evening + timedelta(hours=6, minutes=30))
    folder = root / "links" / day
    path = max((p for p in folder.glob(f"*/{day}.json") if start <= p.parent.name < stop), default=None)
    if path is None:
        return None
    data, _ = read_snapshot(path, day)
    if stamp_id(datetime.fromisoformat(data["reviewed"])) != path.parent.name:
        raise ValueError("夕方の資料の確認時刻が一致しません")
    return light_links.read(root, day, data["reviewed"], data["checksum"])


def received_rows(root, day, record, entry):
    if entry["status"] in {"conflict", "invalid", "error", "empty", "pending"}:
        return None
    history = light_history.as_of(root, day, entry["code"], datetime.fromisoformat(record["reviewed"]))
    if not history or history["status"] != "observed" or digest(history) != entry["sha256"]:
        raise ValueError("照合対象の決算履歴に差異があります")
    return [r for r in history["rows"] if r["DiscDate"] <= day]


def daily_rows(root, record):
    if record["daily"]["status"] != "observed":
        return None
    saved = light_fins.as_of(root, record["date"], datetime.fromisoformat(record["reviewed"]))
    if not saved or record["daily"]["sha256"] != digest(saved):
        raise ValueError("日付別の開示に差異があります")
    return saved["rows"]


def comparison(root, current):
    day = current["date"]
    if current["slot"] != "overnight":
        return {"status": "waiting"}
    base = prior_evening(root, day)
    if not base:
        return {"status": "no_evening"}
    if (base["slot"] != "evening" or current["study_sha256"] != base["study_sha256"]
            or [r["code"] for r in current["entries"]] != [r["code"] for r in base["entries"]]):
        raise ValueError("異なる候補を比較できません")
    first = local(datetime.fromisoformat(base["reviewed"]))
    last = local(datetime.fromisoformat(current["reviewed"]))
    if last <= first:
        raise ValueError("確認時刻が逆転しています")
    daily_before = daily_rows(root, base)
    daily_after = daily_rows(root, current)
    daily = None if daily_before is None or daily_after is None else difference(daily_before, daily_after)
    items = {}
    for previous, now in zip(base["entries"], current["entries"]):
        before = received_rows(root, day, base, previous)
        after = received_rows(root, day, current, now)
        if before is None or after is None:
            items[now["code"]] = None
            continue
        # 過年度の訂正と直近資料の変化を分ける。受信時刻や行の並び替えは内容変更に含めない。
        fields = ("status", "current", "previous", "comparison", "changes")
        impact = any(previous.get(k) != now.get(k) for k in fields)
        items[now["code"]] = dict(difference(before, after), impact=impact)
    return dict(status="compared", evening=base["reviewed"], overnight=current["reviewed"],
                daily=daily, entries=items)


def describe(delta):
    if delta is None:
        return "片方または両方の開示が未確認"
    if not any(delta[k] for k in ("added", "removed", "modified")):
        return "記録上の変更なし"
    return (f'追加 {len(delta["added"])}件、一覧から消えた行 {len(delta["removed"])}件、'
            f'同じ番号で内容変更 {len(delta["modified"])}件')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    args = parser.parse_args(argv)
    root, day = root_dir(), args.date.isoformat()
    path = max((root / "links" / day).glob(f"*/{day}.json"), default=None)
    if not path:
        print("候補と決算の照合記録がありません。")
        return 1
    data, _ = read_snapshot(path, day)
    if stamp_id(datetime.fromisoformat(data["reviewed"])) != path.parent.name:
        raise ValueError("照合時刻と保存先が一致しません")
    report = light_links.read(root, day, data["reviewed"], data["checksum"])
    comparison_data = comparison(root, report)
    print(light_links.describe(report))
    if comparison_data["status"] != "compared":
        print("夜間の照合待ち" if comparison_data["status"] == "waiting" else "夕方の照合記録なし")
        return 0
    print("日付別の開示　" + describe(comparison_data["daily"]))
    items = comparison_data["entries"]
    checked = [v for v in items.values() if v is not None]
    print(f"履歴の比較 {len(checked)} / {len(items)}社　"
          f"直近実績・前年比較に変化 {sum(v['impact'] for v in checked)}社")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
