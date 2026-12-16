"""固定済みの資料から、方式間で使い回せる日別・担当別の比較入力を作る。通信しない。"""
from __future__ import annotations

import argparse
import re
from dataclasses import asdict
from datetime import date, datetime

import light_changes
import light_finance
import light_history
import light_links
from light_fins import local, phase, stamp_id
from light_results import FLAGS, STATEMENT
from light_roster import read_snapshot
from light_windows import root_dir
from swing.analyst import REQUIRED, build_prompt
from swing.forward import digest
from swing.fundamentals import PERIOD_JA
from swing.materials import Material, render_materials
from swing.record_store import save_once

PRICE = ("trend", "breakout")
ROLES = PRICE + ("fundamental",)
METHODS = ("program", "single", "team")
MISSING = "未確認"


def field(group, key, value):
    return asdict(Material(group, key, MISSING if value is None else str(value)))


def published(doc):
    return doc["DiscDate"] + " " + doc["DiscTime"]


def fundamental(entry, facts, daily):
    if daily != "observed":
        return dict(status="held", reason="day_unconfirmed", materials=[])
    return comparable_statement(entry, facts)


def comparable_statement(entry, facts):
    """銘柄と期間を照合済みの決算。利用できる時点の検査は呼び出し元で行う。"""
    if entry["status"] != "linked":
        return dict(status="held", reason=entry["status"], materials=[])
    if entry["comparison"] != "matched":
        return dict(status="held", reason=entry["comparison"], materials=[])
    sales, profit = (entry["changes"][k]["pct"] for k in ("Sales", "OP"))
    if sales is None or profit is None:
        return dict(status="held", reason="growth_unavailable", materials=[])
    now, prior = entry["current"], entry["previous"]
    _, scope, standard = STATEMENT.fullmatch(now["DocType"]).groups()
    roe, forecast = facts["roe"], facts["outlook"]
    fields = [
        field("F1", "sales_growth_pct", sales), field("F1", "op_growth_pct", profit),
        field("F1", "period_start", now["CurPerSt"]), field("F1", "period_end", now["CurPerEn"]),
        field("F1", "period_type", PERIOD_JA.get(now["CurPerType"], now["CurPerType"])),
        field("F1", "basis", "単体" if scope == "NonConsolidated" else "連結"),
        field("F1", "accounting_standard", standard),
        field("F1", "prior_period_end", prior["CurPerEn"]),
        field("F1", "sales_yen", now["Sales"]), field("F1", "op_yen", now["OP"]),
        field("F1", "net_profit_yen", now["NP"]), field("F1", "prior_net_profit_yen", prior["NP"]),
        field("F2", "op_margin_pct", now["margin_pct"]),
        field("F3", "roe_pct", roe.get("pct")),
        field("F4", "equity_ratio_pct", facts["equity_ratio"].get("value")),
        field("F5", "cfo_yen", facts["cash_flow"].get("value")),
        field("F6", "going_concern_note", "未確認（短信本文の点検が必要）"),
        field("F7", "per_actual", "未計算（株数基準の照合前）"),
        field("F7", "pbr", "未計算（株数基準の照合前）"),
        field("F8", "filed_at", published(now)), field("F8", "prior_filed_at", published(prior)),
        field("F8", "received_at", entry["received"]),
    ]
    if roe["status"] == "reported":
        fields += [field("F3", "roe_start", roe["start"]), field("F3", "roe_end", roe["end"]),
                   field("F3", "roe_filed_at", published(roe["source"]))]
    if forecast["status"] == "reported":
        fields += [field("Forecast", "annual_op_forecast_yen", forecast["op"]),
                   field("Forecast", "forecast_start", forecast["start"]),
                   field("Forecast", "forecast_end", forecast["end"]),
                   field("Forecast", "forecast_filed_at", published(forecast["source"]))]
        if "previous" in forecast:
            fields += [field("Forecast", "forecast_change_yen", forecast["delta"]),
                       field("Forecast", "previous_forecast_at", published(forecast["previous"]["source"]))]
    else:
        fields.append(field("Forecast", "annual_op_forecast_yen", MISSING))
    for key in now["flags"]:
        fields.append(field("F8", key, FLAGS[key]))
    return dict(status="prepared", materials=fields)


def check_fields(role, fields):
    pairs = set()
    for item in fields:
        identity = (item["material_id"], item["field"])
        if (identity in pairs or set(item) != {"material_id", "field", "value"}
                or not all(isinstance(s, str) and s.strip() and not re.search(r"[<>|\r\n]", s)
                           for s in (*identity, item["value"]))):
            raise ValueError("担当資料の項目が重複または不正です")
        pairs.add(identity)
    if not set(REQUIRED[role]) <= {key for _, key in pairs}:
        raise ValueError("担当に必須の項目がありません")


def stock_materials(study):
    result = {}
    for task in study["tasks"]:
        key = (task["label"], task["ai"])
        if (key in result or task["ai"] not in PRICE or task["label"] not in study["labels"]
                or study["labels"][task["label"]] != task["code"]):
            raise ValueError("日足担当・候補の対応に差異があります")
        result[key] = task["materials"]
    return result


def build(root, day, reviewed, sha):
    record = light_links.read(root, day, reviewed, sha)
    study = light_history.candidates(root, day, datetime.fromisoformat(reviewed))
    labels = study["labels"]
    selected = {c["code"] for c in study["candidates"] if c["selected"]}
    if (len(labels) != len(selected) or set(labels.values()) != selected
            or any(not re.fullmatch("S[0-9]{2,}", s) for s in labels)):
        raise ValueError("資料用の記号と選択された候補が一致しません")
    prices = stock_materials(study)
    linked = {r["code"]: r for r in record["entries"]}
    packet = {}
    for label, code in sorted(labels.items()):
        entry = linked[code]
        parts = {}
        for role in PRICE:
            fields = prices.get((label, role))
            parts[role] = (dict(status="prepared", materials=fields) if fields else
                           dict(status="held", reason="price_unavailable", materials=[]))
        parts["fundamental"] = fundamental(
            entry, light_finance.details(root, record, entry), record["daily"]["status"])
        for role, part in parts.items():
            if part["status"] == "prepared":
                check_fields(role, part["materials"])
        packet[label] = parts
    inputs = dict(date=day, decision_time=record["reviewed"], candidates=packet,
                  excluded=len(linked) - len(packet), unavailable_roles=["news"])
    return dict(date=day, stage="comparison_only", schema=1, model_calls=0, inputs=inputs,
                inputs_sha256=digest(inputs), study_sha256=record["study_sha256"], links_sha256=sha)


def groups(packet, method):
    """同じ項目をプログラムは一式、単独評価は銘柄別、複数担当は銘柄・観点別に読む。"""
    inputs = packet["inputs"]
    if method not in METHODS or digest(inputs) != packet["inputs_sha256"]:
        raise ValueError("比較方法または固定済み入力に差異があります")
    rows = {}
    for label, parts in inputs["candidates"].items():
        for role in ROLES:
            key = {"program": "all", "single": label, "team": f"{label}/{role}"}[method]
            row = dict(label=label, role=role, decision_time=inputs["decision_time"], **parts[role])
            rows.setdefault(key, []).append(row)
    return rows


def prompt(row):
    if row["status"] != "prepared":
        raise ValueError("保留中の担当には依頼できません")
    values = [Material(**m) for m in row["materials"]]
    source = "J-Quants 決算サマリー" if row["role"] == "fundamental" else "J-Quants 日足"
    at = row["decision_time"]
    text = render_materials(values, at, source + "（時刻は資料の照合時点）")
    return build_prompt(row["role"], row["label"], at, text)


def verify(packet):
    expected = None
    for method in METHODS:
        data = groups(packet, method)
        rows = [r for bucket in data.values() for r in bucket]
        fingerprint = digest(sorted(rows, key=lambda r: (r["label"], r["role"])))
        if expected and expected != fingerprint:
            raise ValueError("比較方式の間で対象と資料に違いがあります")
        expected = fingerprint
    return expected


def path_for(root, day, reviewed):
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("対象日を確認してください")
    return root / "packets" / day / stamp_id(datetime.fromisoformat(reviewed))


def freeze(root, day, reviewed, links_sha):
    data = build(root, day, reviewed, links_sha)
    data["rows_sha256"] = verify(data)
    save_once(path_for(root, day, reviewed), day, dict(data, checksum=digest(data)), indent=2)
    return data


def read(root, day, reviewed, links_sha, sha):
    path = path_for(root, day, reviewed) / f"{day}.json"
    record, _ = read_snapshot(path, day)
    if record.pop("checksum") != sha or digest(record) != sha or verify(record) != record["rows_sha256"]:
        raise ValueError("比較資料に差異があります")
    expected = build(root, day, reviewed, links_sha)
    if digest(dict(expected, rows_sha256=verify(expected))) != sha:
        raise ValueError("元の決算・価格との照合に失敗しました")
    return record


def material_changes(root, current):
    """業績担当に実際に渡せる項目を比較する。保留を一致に含めない。"""
    inputs = current["inputs"]
    day = current["date"]
    at = local(datetime.fromisoformat(inputs["decision_time"]))
    if phase(day, at) != "overnight":
        return None
    base = light_changes.prior_evening(root, day)
    if not base:
        return None
    path = path_for(root, day, base["reviewed"]) / f"{day}.json"
    saved, _ = read_snapshot(path, day)
    previous = read(root, day, base["reviewed"], digest(base), saved["checksum"])
    old = previous["inputs"]["candidates"]
    new = inputs["candidates"]
    if previous["study_sha256"] != current["study_sha256"] or old.keys() != new.keys():
        raise ValueError("比較資料の候補が異なります")

    def values(task):
        return {(m["material_id"], m["field"]): m["value"] for m in task["materials"]
                if (m["material_id"], m["field"]) != ("F8", "received_at")}

    results = {}
    for label in new:
        before, after = old[label]["fundamental"], new[label]["fundamental"]
        if after["status"] == "held":
            status = "held" if before["status"] == "held" else "lost"
            results[label] = dict(status=status)
        elif before["status"] == "held":
            results[label] = dict(status="ready")
        else:
            left, right = values(before), values(after)
            changed = [(key, left.get(key), right.get(key)) for key in sorted(left.keys() | right.keys())
                       if left.get(key) != right.get(key)]
            results[label] = dict(status="changed" if changed else "same", fields=changed)
    return results


def counts(packet):
    items = packet["inputs"]["candidates"].values()
    return {role: sum(row[role]["status"] == "prepared" for row in items) for role in ROLES}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    args = parser.parse_args(argv)
    root, day = root_dir(), args.date.isoformat()
    path = max((root / "links" / day).glob(f"*/{day}.json"), default=None)
    if not path:
        print("対象日の決算照合記録がありません。")
        return 1
    links, _ = read_snapshot(path, day)
    at = local(datetime.fromisoformat(links["reviewed"]))
    if stamp_id(at) != path.parent.name:
        raise ValueError("決算照合の時刻が一致しません")
    packet = freeze(root, day, links["reviewed"], links["checksum"])
    jobs = counts(packet)
    n = len(packet["inputs"]["candidates"])
    print(f"{day} 照合 {at:%Y-%m-%d %H:%M:%S}　比較対象 {n}社　"
          f"トレンド {jobs['trend']}件　高値突破 {jobs['breakout']}件　"
          f"業績 {jobs['fundamental']}件（保留 {n - jobs['fundamental']}件）")
    print("3方式の入力一致　ニュース未収集　AI送信・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
