"""Light の日足と決算を分離して取得。保存済みの決算を過去へ遡って補わない。"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import light_day
import light_dates
import light_fins
import light_history
import light_links
import light_news
import light_packet
import light_roster
import light_study
import light_review
from light_windows import load_client, root_dir
from swing.forward import digest
from swing.jquants import business_days
from swing.local_day import JST
from swing.record_store import save_once

WINDOW = 45


def now():
    return datetime.now(JST)


def due_dates(client, moment, first):
    # 休日や朝のログオンでも、更新予定を過ぎた日だけを対象にする。
    end = moment.date()
    if (moment.hour, moment.minute) < (16, 45):
        end -= timedelta(days=1)
    if end < first:
        return [], []
    start = end - timedelta(days=light_day.LOOKBACK + WINDOW - 1)
    calendar = client._get("/markets/calendar", {"from": start.isoformat(), "to": end.isoformat()})
    expected = {(start + timedelta(days=i)).isoformat() for i in range(light_day.LOOKBACK + WINDOW)}
    if (len(calendar) != len(expected) or {r["Date"] for r in calendar} != expected
            or any(str(r["HolDiv"]) not in {"0", "1", "2", "3"} for r in calendar)):
        raise ValueError("営業日表が不完全です")
    eligible = [d for d in business_days(calendar) if d >= first.isoformat()]
    return eligible[-20:], calendar


def filings(client, root, day, clock):
    at = clock().astimezone(JST)
    elapsed = at - datetime.combine(date.fromisoformat(day), datetime.min.time(), JST)
    if elapsed < timedelta(hours=18, minutes=15):
        return "pending"
    saved = light_fins.as_of(root, day, at)
    if saved and saved["status"] == "observed":
        return "saved"
    # 開示のない日を何週間も再取得し続けない。翌朝までは再試行する。
    if elapsed >= timedelta(days=1, hours=16):
        attempt = light_fins.latest_failure(root, day, at)
        if (attempt and attempt["reason"] == "empty"
                and datetime.fromisoformat(attempt["received"]).date() > date.fromisoformat(day)
                and light_fins.phase(day, datetime.fromisoformat(attempt["received"])) == "overnight"):
            return "empty"
    if timedelta(hours=24, minutes=30) <= elapsed < timedelta(hours=24, minutes=45):
        return "pending"
    try:
        light_fins.capture(client, root, day, clock=clock)
    except ValueError:
        attempt = light_fins.latest_failure(root, day, clock())
        if attempt and attempt["reason"] == "empty" and datetime.fromisoformat(attempt["received"]) >= at:
            return "empty"
        raise
    return "received"


def prices(client, root, day, calendar, clock, min_stocks):
    path = root / "research" / f"{day}.json"
    summary = root / "coverage" / path.name
    if summary.exists():
        coverage = json.loads(summary.read_text(encoding="utf-8"))
        master = root / "master" / path.name
        if (coverage["date"] != day or coverage["expected"] <= min_stocks
                or coverage["master_sha256"] != hashlib.sha256(master.read_bytes()).hexdigest()
                or not (root / "bars" / path.name).is_file()):
            raise ValueError("対象日の一覧・日足を確認してください")
        if coverage["usable"] < 0.9 * coverage["expected"] and not path.exists():
            return "history_shortfall"
    if path.exists():
        if not summary.exists():
            raise ValueError("対象日の履歴検査がありません")
        saved = json.loads(path.read_text(encoding="utf-8"))
        if (saved["date"] != day or saved["stage"] != "research_only"
                or saved["sessions"] != light_day.HISTORY
                or saved["usable"] < 0.9 * saved["expected"]
                or any(saved[k] != coverage[k] for k in
                       ("date", "expected", "usable", "master_sha256", "prices_sha256"))):
            raise ValueError("既存の研究記録と対象日が一致しません")
        return "saved"
    result = light_day.collect(client, root, clock=clock, min_stocks=min_stocks,
                               target_date=date.fromisoformat(day), calendar=calendar)
    if result is None:
        raise ValueError("取得対象日を確認してください")
    return "received"


def run(client, root: Path, first: date, *, clock=now, min_stocks=1000, target_days=None):
    start = clock().astimezone(JST)
    dates, calendar = due_dates(client, start, first)
    if target_days is not None:
        target_days.extend(dates)
    events = []
    # 当日を優先。前営業日の夜間更新がPC停止等で抜けた場合も次回取得する。
    for day in reversed(dates):
        for kind in ("fins", "prices"):
            event = {"date": day, "kind": kind}
            try:
                if kind == "fins":
                    state = filings(client, root, day, clock)
                else:
                    state = prices(client, root, day, calendar, clock, min_stocks)
            except light_day.HistoryShortfall:
                state = "history_shortfall"
                event["first_collection"] = True
            except Exception as exc:
                # 生の応答・リクエスト・キーを記録しない。もう片方の取得は継続する。
                state = "error"
                event["error"] = type(exc).__name__
            stamp = clock().astimezone(JST)
            event.update(status=state, checked=stamp.isoformat())
            if state == "received" or event.get("first_collection"):
                event["later_day"] = day < stamp.date().isoformat()
                if kind == "fins":
                    event["slot"] = light_fins.phase(day, stamp)
            events.append(event)
            if kind == "prices" and state != "error":
                check = {"date": day, "kind": "roster"}
                try:
                    check["status"] = light_roster.ensure(client, root, day, calendar, clock, min_stocks)
                    if check["status"] == "checked":
                        comparison = light_study.prepare(root, day, clock)
                        check["study"] = dict(candidates=len(comparison["candidates"]),
                                              selected=len(comparison["labels"]),
                                              tasks=len(comparison["tasks"]),
                                              created=comparison["created"])
                except Exception as exc:
                    check.update(status="error", error=type(exc).__name__)
                check["checked"] = clock().astimezone(JST).isoformat()
                events.append(check)
    return events


def earnings(client, root, events, clock, elapsed):
    """銘柄別の照会は最新日だけ。過去の未実行日を当時の確認済みにしない。"""
    if not events:
        return
    day = max(e["date"] for e in events)
    current = {e["kind"]: e for e in events if e["date"] == day}
    check = current.get("roster", {})
    if (check.get("status") != "checked" or "study" not in check
            or current.get("prices", {}).get("status") not in ("saved", "received", "history_shortfall")):
        return
    event = dict(date=day, kind="links")
    try:
        # 既存タスクの上限60分より早く新規通信を止め、取得済みの分と未確認を記録する。
        def can_request():
            return time.monotonic() - elapsed < 50 * 60

        light_history.refresh(client, root, day, clock=clock, can_request=can_request)
        try:
            light_dates.refresh(client, root, day, clock=clock, can_request=can_request)
        except Exception as exc:
            event["dates_error"] = type(exc).__name__
        record = light_links.freeze(root, day, clock)
        rows = record["entries"]
        if record["created"] != check["study"]["created"] or len(rows) != check["study"]["candidates"]:
            raise ValueError("当日の候補と決算資料が一致しません")
        states = {r["status"] for r in rows}
        status = "partial" if states - {"linked"} else "checked"
        if states & {"error", "invalid", "pending"}:
            status = "error"
        event.update(status=status, reviewed=record["reviewed"], sha256=digest(record),
                     linked=sum(r["status"] == "linked" for r in rows),
                     matched=sum(r.get("comparison") == "matched" for r in rows))
        packet = light_packet.freeze(root, day, record["reviewed"], event["sha256"])
        event["packet"] = dict(sha256=digest(packet), counts=light_packet.counts(packet),
                               targets=len(packet["inputs"]["candidates"]))
        try:
            event["disclosures"] = light_news.summary(light_news.build(root, record))
        except Exception as exc:
            event["disclosures_error"] = type(exc).__name__
        if "dates_error" not in event:
            try:
                event["dates"] = light_dates.counts(light_dates.attach(root, record))
            except Exception as exc:
                event["dates_error"] = type(exc).__name__
    except Exception as exc:
        event.update(status="error", error=type(exc).__name__)
    event["checked"] = clock().astimezone(JST).isoformat()
    events.append(event)


def job(root, *, factory=load_client, clock=now, first=None, min_stocks=1000):
    start = clock().astimezone(JST)
    elapsed = time.monotonic()
    rec = dict(date=start.date().isoformat(), started=start.isoformat(), status="error")
    folder = root / "runs" / light_fins.stamp_id(start)
    save_once(folder / "start", rec["date"], {"date": rec["date"], "started": rec["started"]}, indent=2)
    client = None
    try:
        if first is None:
            first = date.fromisoformat((root / "start-date.txt").read_text(encoding="ascii").strip())
        client = factory()
        rec["target_days"] = []
        events = run(client, root, first, clock=clock, min_stocks=min_stocks,
                     target_days=rec["target_days"])
        rec["events"] = events
        earnings(client, root, events, clock, elapsed)
        if any(e["status"] == "error" for e in events):
            rec["status"] = "error"
        elif any(e["status"] == "review" for e in events):
            rec["status"] = "review"
        elif any(e["status"] == "history_shortfall" for e in events):
            rec["status"] = "history_shortfall"
        elif any(e["status"] == "empty" for e in events):
            rec["status"] = "empty_unconfirmed"
        elif any(e["status"] == "partial" for e in events):
            rec["status"] = "review"
        else:
            rec["status"] = "ok" if events else "not_due"
    except Exception as exc:
        rec["error"] = type(exc).__name__
    rec.update(finished=clock().astimezone(JST).isoformat(), calls=getattr(client, "calls", 0),
               seconds=round(time.monotonic() - elapsed, 2))
    save_once(folder, rec["date"], rec, indent=2)
    return rec


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", required=True)
    parser.parse_args()
    result = job(root_dir())
    light_review.publish(root_dir())
    return int(result["status"] == "error")


if __name__ == "__main__":
    raise SystemExit(main())
