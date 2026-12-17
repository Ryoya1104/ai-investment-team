"""後で照会した決算履歴から、各月初の15時30分までに公表された材料だけを抽出する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, time, timedelta
from pathlib import Path

from earnings_study import read
import light_finance
import light_history
import light_news
import light_packet
import light_results
import light_windows
from swing.forward import JST, digest
import team_exchange as ex
from team_inputs import private_folder
import team_monthly_trial as trials
import team_notes
from team_session import fixed
import team_signals

CUTOFF = time(15, 30)


def plan(source, snapshot):
    codes = set()
    if (date.fromisoformat(snapshot).isoformat() != snapshot or snapshot < source["date"]
            or snapshot > datetime.now(JST).date().isoformat()):
        raise ValueError("取得版の日付を確認してください")
    for d, pkt in source["packets"].items():
        local = [r["code"] for r in pkt["rows"].values()]
        if pkt["date"] != d or d > source["date"] or len(local) != len(set(local)):
            raise ValueError("候補日・重複を確認してください")
        for code in local:
            light_history.check_key(d, code)
        codes.update(local)
    return dict(date=source["date"], version=1, source=digest(source), codes=sorted(codes),
                snapshot=snapshot, cutoff=CUTOFF.isoformat(), timezone="Asia/Tokyo",
                price_only=False, orders=False, schedule="unknown", retrospective=True,
                releases=light_news.WINDOW, stage="publication_time_only")


def obtain(folder, archive, spec, clock, client=None, *, progress=None, storage=None):
    lookup, acquire = storage or (light_history.as_of, light_history.capture)
    writing = client is not None
    day, ref = spec["date"], spec["snapshot"]
    fixed(folder / "plan", day, spec, writing)
    if writing and (folder / "inputs" / (day+".json")).exists():
        raise ValueError("保存済みです。再照合を指定してください")
    records = {}
    sealed_path = folder / "audit" / (day + ".json")
    stamp = read(sealed_path)["checked"] if sealed_path.exists() else None
    now = clock()
    at = datetime.fromisoformat(stamp) if stamp else now
    if at > now or at.tzinfo is None:
        raise ValueError("履歴の照合時刻が不正です")
    for i, code in enumerate(spec["codes"], 1):
        record = lookup(archive, ref, code, at)
        if record is None or record["status"] not in ("observed", "empty"):
            if not writing or stamp:
                raise ValueError("銘柄別の履歴に不足があります")
            record = acquire(client, archive, ref, code, clock=clock)
            if record["status"] not in ("observed", "empty"):
                raise ValueError("銘柄別の履歴を取得できませんでした")
            if record != lookup(archive, ref, code, clock()):
                raise ValueError("取得内容が一致しません")
        records[code] = record
        if progress:
            progress(i)
    if not stamp:
        stamp = clock().isoformat()
    if any(datetime.fromisoformat(r["received"]) > datetime.fromisoformat(stamp) for r in records.values()):
        raise ValueError("照合後の受信を検出しました")
    data = dict(date=day, plan=digest(spec), checked=stamp, records={k: digest(v) for k, v in records.items()})
    fixed(folder / "audit", day, dict(data, checksum=digest(data)), writing)
    return records, digest(data)


def published(row):
    return datetime.fromisoformat("T".join(light_results.release(row))).replace(tzinfo=JST)


def observations(d, code, record, *, cutoff_time=CUTOFF):
    current_day = date.fromisoformat(d)
    cutoff = datetime.combine(current_day, cutoff_time, JST)
    received = datetime.fromisoformat(record["received"])
    if received < cutoff or record["code"] != code or record["status"] not in ("observed", "empty"):
        raise ValueError("履歴と対象銘柄または取得日時が一致しません")
    if record["status"] == "observed":
        light_history.validate(record["rows"], code, received)
    elif record["rows"]:
        raise ValueError("空の履歴に開示が含まれています")
    eligible = [r for r in record["rows"] if published(r) <= cutoff]
    entry = dict(light_results.summarize(eligible), code=code, received=received.isoformat())
    facts = light_finance.facts(eligible, entry) if entry["status"] == "linked" else None
    material = light_packet.comparable_statement(entry, facts)
    signals, missing = {}, {}
    if material["status"] == "prepared":
        light_packet.check_fields("fundamental", material["materials"])
        signals.update(team_signals.financials(material["materials"], received))
    else:
        reason = material["reason"]
        missing["fundamental"] = reason if reason in team_signals.GAPS else "insufficient"
    notes = team_notes.identify(material, received, signals)
    since = (current_day - timedelta(days=light_news.WINDOW-1)).isoformat()
    recent = sorted([r for r in eligible if r["DiscDate"] >= since], key=light_results.release)
    fragments = []
    if record["status"] == "empty":
        missing["news"] = "insufficient"
    elif not recent:
        missing["news"] = "no_recent"
    elif any(light_news.category(r) == "other" for r in recent):
        missing["news"] = "unknown_type"
    else:
        for i, row in enumerate(recent):
            for field, value in dict(published=published(row).isoformat(), received=received.isoformat(),
                                     headline=light_news.TITLES[light_news.category(row)]).items():
                fragments.append(light_packet.field(f"N{i}", field, value))
        signals.update(team_signals.releases(fragments, received, current_day))
    support = dict(received=received.isoformat(), cutoff=cutoff.isoformat(), available=len(eligible),
                   history=record["status"], summary=entry, facts=facts, reason=material.get("reason"),
                   recent=[light_results.document(r) for r in recent], notes=notes)
    return signals, missing, support


def enrich(source, records, sha):
    if {v["code"] for pkt in source["packets"].values() for v in pkt["rows"].values()} != set(records):
        raise ValueError("対象外の銘柄または資料不足があります")
    packets = {}
    for d, packet in source["packets"].items():
        rows, support, notes = {}, {}, {}
        for label, original in packet["rows"].items():
            base = original["research"]
            if (set(base["missing"]) != {"fundamental", "news"}
                    or base["screen"]["status"] != "unknown_schedule"
                    or any(k[0] not in "TBR" for k in base["signals"])):
                raise ValueError("日足だけの元の候補を確認してください")
            code = original["code"]
            signs, missing, evidence = observations(d, code, records[code])
            support[label] = evidence
            if evidence["notes"]:
                notes[label] = evidence["notes"]
            research = dict(base, signals={**base["signals"], **signs}, missing=missing)
            rows[label] = dict(original, research=research)
        ex.financial_cases(ex.public_cases(rows, include_flat=True, defer_rebound=True), notes)
        packets[d] = dict(packet, rows=rows, notes=notes, evidence=support)
    body = dict(date=source["date"], version=1, history=digest(source), archive=sha,
                packets=packets, stage="publication_time_only", calendar=source["calendar"],
                overlap=source["overlap"])
    return dict(body, checksum=digest(body))


def restore(folder, source, archive, snapshot, *, save=False):
    spec = plan(source, snapshot)
    records, sha = obtain(folder, archive, spec, lambda: datetime.now(JST))
    enriched = enrich(source, records, sha)
    fixed(folder / "inputs", spec["date"], enriched, save)
    return enriched


def add_options(parser):
    trials.add_options(parser)
    parser.add_argument("--snapshot", type=date.fromisoformat, required=True)
    parser.add_argument("--archive", type=Path, required=True)


def locations(args):
    folder = private_folder(args.folder)
    archive = private_folder(args.archive / "monthly-filings")
    daily = light_windows.root_dir().resolve()
    if any(p.is_relative_to(daily) or daily.is_relative_to(p) for p in (folder, archive)):
        raise ValueError("日次の保存先と分けてください")
    return folder, archive


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    mode = parser.add_mutually_exclusive_group(required=True)
    for item in ("fetch", "save", "check"):
        mode.add_argument("--" + item, action="store_true")
    args = parser.parse_args(argv)
    folder, archive = locations(args)
    source, _, _ = trials.load(folder, args.from_month, args.as_of, args.prior)
    out = folder / "publications"
    snapshot = args.snapshot.isoformat()
    spec = plan(source, snapshot)
    n = len(spec["codes"])
    print("対象", len(source["packets"]), "日", n, "社", flush=True)
    if args.fetch:
        client = light_windows.load_client()

        def progress(index):
            if index % 10 == 0 or index == n:
                print(index, "/", n, "照会", client.calls, flush=True)
        obtain(out, archive, spec, lambda: datetime.now(JST), client, progress=progress)
    else:
        data = restore(out, source, archive, snapshot, save=args.save)
        evidence = [r for p in data["packets"].values() for r in p["evidence"].values()]
        print("延べ", len(evidence), "業績", dict(Counter(r["reason"] or "比較可" for r in evidence)),
              "注記", sum(bool(r["notes"]) for r in evidence), "直近開示", sum(bool(r["recent"]) for r in evidence))
    print("後日取得した履歴を使用。モデルの依頼・日次の変更なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
