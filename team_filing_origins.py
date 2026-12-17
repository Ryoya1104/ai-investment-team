"""初回に参照できた決算の比較を、当時の公表・受信・照合記録から復元する。"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import light_changes
import light_finance
import light_links
import light_packet
import light_results
from light_windows import root_dir
from swing.forward import digest
import team_calendar_review as calendar
import team_forward as forward
import team_inputs
from team_monthly_filings import published
import team_signals as signals

ROLES = ("強気の主張", "単独", "統括", "リスクの注目")
FIELDS = ("F1", "F2", "F3", "F4", "F5")


def usage(initial, signs):
    keys = (initial["claim"], initial["single"]["根拠"], initial["lead"]["根拠"], initial["risk"]["注目"])
    used = {}
    for role, key in zip(ROLES, keys, strict=True):
        if key not in FIELDS:
            if key.startswith("F"):
                raise ValueError("未対応の決算項目があります")
            continue
        if key not in signs or role == ROLES[0] and signs[key] != 1:
            raise ValueError("初回が参照した項目または強気の根拠に不一致があります")
        used[role] = key
    return used


def comparisons(entry, facts):
    result = {}
    now, prior = entry["current"], entry["previous"]
    for key, field in (("F1", "Sales"), ("F2", "OP")):
        a, b = prior[field], now[field]
        pct = entry["changes"][field]["pct"]
        if a is None or b is None or pct is None or light_results.change(b, a) != entry["changes"][field]:
            raise ValueError("前年同期の変化を確認できません")
        result[key] = dict(prior=a, current=b, pct=pct, sign=signals.direction(pct))
    cash = facts["cash_flow"]
    if cash["status"] == "reported":
        value = cash["value"]
        result["F3"] = dict(current=value, sign=signals.direction(str(value)))
    outlook = facts["outlook"]
    if "delta" in outlook:
        a, b = outlook["previous"]["op"], outlook["op"]
        if b-a != outlook["delta"]:
            raise ValueError("通期の会社予想の前回差が異なります")
        result["F4"] = dict(prior=a, current=b, end=outlook["end"], sign=signals.direction(str(b-a)),
                            prior_published=published(outlook["previous"]["source"]).isoformat(),
                            published=published(outlook["source"]).isoformat())
    if now["flags"]:
        result["F5"] = dict(flags=now["flags"], sign=0)
    return result


def evidence(day, at, daily, entry, rows, stored, code):
    if entry["code"] != code or at.tzinfo is None:
        raise ValueError("当時の銘柄・時点に一致しません")
    received = datetime.fromisoformat(entry["received"]) if entry.get("received") else None
    if received and (not received.tzinfo or received > at):
        raise ValueError("照合後の決算を参照できません")
    if rows is not None:
        if not received or any(r["Code"] != code or r["DiscDate"] > day or published(r) > received for r in rows):
            raise ValueError("当初の対象外の決算があります")
        summary = light_results.summarize(rows)
        if any(entry.get(k) != v for k, v in summary.items()):
            raise ValueError("当時の銘柄別の履歴を復元できません")
    facts = light_finance.facts(rows, entry) if entry["status"] == "linked" and rows else None
    if entry["status"] == "linked" and not facts:
        raise ValueError("対象の決算が確認できません")
    material = light_packet.fundamental(entry, facts, daily)
    if stored != material:
        raise ValueError("当時の業績の資料と一致しません")
    return material, facts


def company(day, at, daily, entry, rows, stored, raw, initial):
    code = initial["code"]
    material, facts = evidence(day, at, daily, entry, rows, stored, code)
    values = {}
    current = entry.get("current")
    prior = entry.get("previous")
    if material["status"] == "prepared":
        values = comparisons(entry, facts)
        fields = signals.financials(material["materials"], at)
        if {k: row["sign"] for k, row in values.items()} != fields or "fundamental" in raw["missing"]:
            raise ValueError("初回の決算の比較と数値に相違があります")
    else:
        fields = {}
        reason = material["reason"] if material["reason"] in signals.GAPS else "insufficient"
        if reason != raw["missing"].get("fundamental"):
            raise ValueError("業績資料を使えない理由を確認してください")
    if {k: v for k, v in raw["signals"].items() if k.startswith("F")} != fields:
        raise ValueError("当初の比較方向に相違があります")
    used = usage(initial, fields)
    return dict(code=code, reviewed=at.isoformat(), received=entry.get("received"), state=material["status"],
                reason=material.get("reason"), values=values, used=used, summary=entry, facts=facts,
                current=published(current).isoformat() if current else None,
                previous=published(prior).isoformat() if prior else None, raw=digest(rows))


def origins(root, source, reg):
    day, report = source["date"], source["report"]
    base = reg["initial"]
    if (day != reg["date"] or base["source"] != digest(source) or base["cutoff"] != report["cutoff"]
            or report["rows"].keys() != base["rows"].keys()):
        raise ValueError("初回の事前登録と照合時刻・銘柄・入力が一致しません")
    run = calendar.saved_run(root, source)
    event, = [e for e in run["events"] if e["kind"] == "links" and e["date"] == day]
    at = datetime.fromisoformat(event["reviewed"])
    if at.isoformat() != report["cutoff"]:
        raise ValueError("起動と決算の照合時刻が異なります")
    record = light_links.read(root, day, event["reviewed"], event["sha256"])
    packet = light_packet.read(root, day, event["reviewed"], event["sha256"], event["packet"]["sha256"])
    if packet["study_sha256"] != base["study"] or packet["study_sha256"] != record["study_sha256"]:
        raise ValueError("初回の対象会社が一致しません")
    company_codes = calendar.inspect(root, source)
    entries = {v["code"]: v for v in record["entries"]}
    if len(entries) != len(record["entries"]) or set(company_codes) != set(base["rows"]):
        raise ValueError("会社と記号が対応していません")
    verified = {}
    history = {}
    for label, item in report["rows"].items():
        code = company_codes[label]["code"]
        old = entries[code]
        history[label] = light_changes.received_rows(root, day, record, old)
        stored = packet["inputs"]["candidates"][label]["fundamental"]
        verified[label] = company(day, at, record["daily"]["status"], old, history[label], stored,
                                  item["research"], base["rows"][label])
    flags = {k: v["values"]["F5"]["flags"] for k, v in verified.items() if "F5" in v["values"]}
    included = flags if source["version"] >= 4 else {}
    if included != report.get("filing_notes", {}):
        raise ValueError("初回の比較で使える決算注記の種類が異なります")
    return dict(date=day, registration=reg["checksum"], cutoff=event["reviewed"], daily=record["daily"],
                version=source["version"], included=included,
                companies=verified, calls=0, orders=False), history


def evaluate(root, ledger, path, folder):
    initial = forward.initial(root, folder, path)
    reg = forward.load(ledger/(initial["date"]+".json"))
    if digest(initial) != digest(reg["initial"]):
        raise ValueError("初回の議論の登録と対象が一致しません")
    info, past = origins(root, team_inputs.load(path), reg)
    return info, reg, past


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    args = parser.parse_args(argv)
    result, _, _ = evaluate(root_dir(), forward.ledger_path(), args.input, args.folder)
    print(result["date"], "初回の決算の照合", result["cutoff"])
    for k, v in result["companies"].items():
        print(k, v["state"], v["reason"] or "", "公表", v["current"], "受信", v["received"],
              "決算の参照", v["used"] or "なし")
    print("当初の根拠の点検のみ。追加の取得・依頼・登録・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
