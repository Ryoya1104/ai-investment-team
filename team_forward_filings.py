"""登録した翌営業日以降の開示で、初回の議論が参照した決算項目を再確認する。"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from pathlib import Path

import light_finance as finance
import light_fins
import light_history
import light_results as statements
from light_windows import root_dir
from swing.forward import JST, digest
import team_filing_origins as origins
import team_forward as forward
import team_monthly_followup as follow
from team_signals import direction as sign_of


def received(root, day, at):
    """この版を使えるかを先に判定する。前の版、別の日の版で穴埋めしない。"""
    close = follow.closed(day)
    status = dict(day=day, slot=None, received=None)
    if at < close:
        return dict(status, status="future"), []
    if at < close+timedelta(hours=2, minutes=30):
        return dict(status, status="not_due"), []
    item = light_fins.as_of(root, day, at)
    if not item:
        failure = light_fins.latest_failure(root, day, at)
        return dict(status, status=failure["reason"] if failure else "waiting"), []
    state = dict(day=day, status=item["status"], slot=item["slot"],
                 received=item["received"], sha256=digest(item))
    return state, item["rows"] if state["status"] == "observed" else []


def numbers(key, info, rows, result):
    """同じ公表日時までの数値から比較方向を独立に確かめる。"""
    when = forward.stamp(result["published"])
    visible = [r for r in rows if origins.published(r) <= when]
    doc = result["document"]
    row, = [r for r in visible if statements.document(r) == doc]
    if key == "F3":
        value = statements.yen(row.get("CFO"))
        item = dict(current=value)
        direction = str(value)
    elif key == "F4":
        scope = finance.basis(info["summary"]["current"])
        value = finance.forecast_source(row, scope)["op"]
        previous = info["values"]["F4"]["current"]
        item = dict(current=value, prior=previous)
        direction = str(value-previous)
    else:
        field = {"F1": "Sales", "F2": "OP"}[key]
        summary = statements.summarize(visible)
        previous, value = summary["previous"][field], summary["current"][field]
        direction = statements.change(value, previous)["pct"]
        item = dict(prior=previous, current=value, pct=direction)
    if sign_of(direction) != result["sign"]:
        raise ValueError("開示で確認した数値と比較方向が異なります")
    return item


def assess(info, past, rows, receipts, last):
    later = [r for r in rows if origins.published(r) <= follow.closed(last)]
    entries = list(past or []) + later
    docs = [r["DiscNo"] for r in entries]
    subject = dict(code=info["code"], count=len(later), after_close=len(rows)-len(later), items={})
    if len(docs) != len(set(docs)):
        return dict(subject, status="conflict")
    if info["state"] != "prepared":
        return dict(subject, status="held", reason=info["reason"])
    if not info["used"]:
        return dict(subject, status="unused")
    for key in dict.fromkeys(info["used"].values()):
        result = follow.first_release(key, info, later, entries)
        if "published" in result:
            when = forward.stamp(result["published"])
            result["received"] = receipts[when.date().isoformat()]
            if when <= forward.stamp(info["reviewed"]) or when > forward.stamp(result["received"]):
                raise ValueError("初回・開示・受信の時刻に相違があります")
        if result["status"] == "observed":
            result.update(numbers(key, info, entries, result))
            result["changed"] = result["sign"] != info["values"][key]["sign"]
            if info["used"].get(origins.ROLES[0]) == key:
                result["review"] = result["sign"] < 0 if key == "F4" else result["sign"] <= 0
        subject["items"][key] = result
    return dict(subject, status="published" if later else "none")


def follow_up(root, reg, info, past, at):
    """会社を途中で入れ替えず、未受信の日があればその日を含む期間の判定を保留。"""
    at = light_fins.local(at)
    initial, firms = reg["initial"], info["companies"]
    if (forward.stamp(reg["frozen_at"]) > at or info["date"] != reg["date"]
            or info["registration"] != reg["checksum"] or info["cutoff"] != initial["cutoff"]
            or initial["rows"].keys() != firms.keys() or firms.keys() != past.keys()):
        raise ValueError("登録前の点検または決算の対象に相違があります")
    codes = {}
    for label, company in firms.items():
        code = company["code"]
        if (code in codes or initial["rows"][label]["code"] != code or company["raw"] != digest(past[label])
                or company["reviewed"] != info["cutoff"]):
            raise ValueError("当初の会社・決算の版が異なります")
        codes[code] = label
    days, calendar = reg["scheduled"], {}
    receipts, added = {}, {label: [] for label in firms}
    horizons = {}
    for index, day in enumerate(days, 1):
        state, rows = received(root, day, at)
        calendar[day] = state
        if state["status"] == "observed":
            receipts[day] = state["received"]
            grouped = {}
            for row in rows:
                if row["Code"] in codes:
                    grouped.setdefault(row["Code"], []).append(row)
            for code, matches in grouped.items():
                light_history.validate(matches, code, forward.stamp(state["received"]))
                if any(origins.published(r) <= forward.stamp(info["cutoff"]) for r in matches):
                    raise ValueError("後日の確認に当初以前の開示が含まれています")
                added[codes[code]].extend(matches)
        if index not in forward.HORIZONS:
            continue
        row = dict(last=day, status="observed")
        missing = [s for s in calendar.values() if s["status"] != "observed"]
        if missing:
            first = missing[0]
            row.update(status="future" if state["status"] == "future" else first["status"],
                       incomplete=first["day"])
        else:
            row["companies"] = {k: assess(v, past[k], added[k], receipts, day) for k, v in firms.items()}
        horizons[str(index)] = row
    return dict(origin=info, daily=calendar, horizons=horizons, calls=0, orders=False)


def evaluate(root, ledger, path, folder, clock, cutoff=None):
    info, reg, past = origins.evaluate(root, ledger, path, folder)
    now = light_fins.local(clock())
    at = forward.stamp(cutoff) if cutoff is not None else now
    if at > now:
        raise ValueError("未到来の時刻を受信の締切にはできません")
    return follow_up(root, reg, info, past, at)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--as-of", help="受信の締切時刻。時差を含むISO形式")
    args = parser.parse_args(argv)
    stamp = datetime.now(JST)
    data = evaluate(root_dir(), forward.ledger_path(), args.input, args.folder, lambda: stamp, args.as_of)
    print(data["origin"]["date"], "決算の点検　受信の締切", args.as_of or stamp.isoformat())
    for n, state in data["horizons"].items():
        print(n, "営業日", state["last"], state["status"], state.get("incomplete", ""))
        for k, v in state.get("companies", {}).items():
            print(k, v["status"], "公表", v["count"], "最終日引け後", v["after_close"],
                  {q: r["status"] for q, r in v["items"].items()})
    print("登録営業日別の開示のみ。価格の採点・新しい取得・AIへの依頼・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
