"""実測候補を同じ営業日の受信時点別に検査する。読取専用。"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import light_archive
import light_links
import light_news
import light_packet
import light_review
from light_windows import root_dir
from swing.forward import digest, JST
import team_calendar_review as calendar
import team_exchange
import team_financial_detail as detail_amounts
import team_inputs
from team_review import Budget
import team_signals


def instant(value):
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError("比較時刻には時差が必要です")
    return at.astimezone(JST)


def verify_release(day, at, entry):
    seen = {}
    for item in entry["events"]:
        published = instant(item["published"])
        received = instant(item["received"])
        if (not published <= received <= at or published.date().isoformat() > day
                or item["number"] in seen or item["kind"] not in light_news.TITLES):
            raise ValueError("開示の番号、種類、公表・受信・照合の順を確認してください")
        seen[item["number"]] = {key: item[key] for key in ("kind", "published", "source_sha256")}
    if bool(seen) != (entry["status"] == "observed"):
        raise ValueError("開示の有無を確認できません")
    return seen


def financial(task):
    if task["status"] != "prepared":
        return dict(status="held", reason=task["reason"])
    fields = {m["field"]: m["value"] for m in task["materials"] if m["field"] != "received_at"}
    if len(fields)+1 != len(task["materials"]) or not fields:
        raise ValueError("財務資料の項目が一致しません")
    return dict(status="prepared", fields=fields)


def detail(root, source, run, *, latest=False):
    day, report = source["date"], source["report"]
    at = instant(report["cutoff"])
    slot = light_archive.reference(root, run, day)
    if not slot or slot[0] != at or digest(run) != source["run_sha256"]:
        raise ValueError("起動と照合時点が一致しません")
    link, = [e for e in run["events"] if e["date"] == day and e["kind"] == "links"]
    record = light_links.read(root, day, link["reviewed"], link["sha256"])
    news = light_news.build(root, record)
    if light_news.summary(news) != link["disclosures"]:
        raise ValueError("開示と当時の資料が異なります")
    packet = light_packet.read(root, day, link["reviewed"], link["sha256"], link["packet"]["sha256"])
    identity = calendar.inspect(root, source)
    rows = report["rows"]
    choices = team_exchange.public_cases(rows, include_flat=True, defer_rebound=True)
    cases = team_exchange.financial_cases(choices, report.get("filing_notes", {}))
    if not rows.keys() == identity.keys() == packet["inputs"]["candidates"].keys():
        raise ValueError("比較する会社に違いがあります")
    companies = {}
    linked = {r["code"]: r for r in record["entries"]}
    if len(linked) != len(record["entries"]):
        raise ValueError("業績の照合先が重複しています")
    for label, row in rows.items():
        schedule = identity[label]
        code = schedule["code"]
        entry = news["entries"][code]
        if schedule["received"] and instant(schedule["received"]) > at:
            raise ValueError("照合後の予定を確認しました")
        firm = packet["inputs"]["candidates"][label]
        amounts = detail_amounts.observe(root, record, linked[code], firm["fundamental"], code)
        companies[label] = dict(code=code, name=row["name"], schedule=schedule, amounts=amounts,
                                finance=financial(firm["fundamental"]), releases=entry,
                                disclosed=verify_release(day, at, entry),
                                screen=row["research"]["screen"], case=cases[label])
    return dict(date=day, cutoff=report["cutoff"], stage=slot[1], latest=latest,
                source=digest(source), budget=source["budget"], study=record["study_sha256"],
                daily=record["daily"], stopped=report["stopped"], companies=companies)


def changes(before, after):
    old, new = before["finance"], after["finance"]
    if old["status"] != "prepared":
        finance = "保留継続" if new["status"] == "held" else "比較可能に"
    elif new["status"] == "held":
        finance = "保留に"
    else:
        finance = "一致" if old["fields"] == new["fields"] else "内容に差"
    left, right = before["disclosed"], after["disclosed"]
    x, y = before["releases"]["status"], after["releases"]["status"]
    if x == "held" or y == "held":
        releases = "保留を含む"
    else:
        releases = "一致" if left == right else "内容に差"
    view = {}
    for key in ("signs", "missing"):
        a, b = before["case"][key], after["case"][key]
        view[key] = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    notes = before["case"].get("notes") != after["case"].get("notes")
    return dict(finance=finance, releases=releases, new=sorted(right.keys()-left.keys()),
                absent=sorted(left.keys()-right.keys()),
                revised=sorted(k for k in left.keys() & right.keys() if left[k] != right[k]),
                schedule=before["schedule"]["text"] != after["schedule"]["text"],
                screen=before["screen"] != after["screen"], notes=notes,
                case=before["case"] != after["case"], **view)


def compare(a, b):
    if (any(a[k] != b[k] for k in ("date", "study", "budget", "stopped"))
            or instant(a["cutoff"]) >= instant(b["cutoff"]) or a["source"] == b["source"]
            or a["companies"].keys() != b["companies"].keys()):
        raise ValueError("同じ日付・同じ候補・同じ仮条件の資料を異なる照合時刻順で指定してください")
    result = {}
    for label, old in a["companies"].items():
        new = b["companies"][label]
        if (old["code"] != new["code"] or old["name"] != new["name"]
                or pricing(old["case"]) != pricing(new["case"])):
            raise ValueError("同じ記号で銘柄または日足の比較項目が異なります")
        result[label] = changes(old, new)
    return result


def pricing(case):
    return ({k: v for k, v in case["signs"].items() if team_signals.family(k) == "日足"},
            {k: v for k, v in case["missing"].items() if team_signals.FAMILY[k] == "日足"})


def inspect(root, paths, latest=False):
    if not paths:
        raise ValueError("固定した資料が必要です")
    snapshots = []
    for path in paths:
        data = team_inputs.load(path)
        if data["version"] != 4:
            raise ValueError("当時の第4版で照合してください")
        day, budget = data["date"], Budget(**data["budget"])
        run = calendar.saved_run(root, data)
        restored = team_inputs.assemble(root, run, budget, day, 4, archived=True)
        if digest(restored) != digest(data):
            raise ValueError("当時の資料を同じ起動記録から復元できません")
        snapshots.append(detail(root, restored, run))
    if latest:
        current, dates = light_review.history(root)
        if not current or not dates or dates[0]["day"] != day:
            raise ValueError("最新の起動と固定した資料の対象日が異なります")
        extra = team_inputs.assemble(root, current, budget, day, 4)
        if digest(extra) != snapshots[-1]["source"]:
            snapshots.append(detail(root, extra, current, latest=True))
    diffs = [compare(a, b) for a, b in zip(snapshots, snapshots[1:])]
    return dict(date=day, snapshots=snapshots, differences=diffs, model_calls=0, orders=False)


def show(result):
    print(result["date"], "照合時点", len(result["snapshots"]), "会社", len(result["snapshots"][0]["companies"]))
    for i, state in enumerate(result["snapshots"]):
        print(state["cutoff"], light_archive.SLOTS[state["stage"]], "比較用" if state["latest"] else "固定済み",
              "決算の日別取得", state["daily"]["status"], "通常停止", state["stopped"])
        for label, firm in state["companies"].items():
            print(label, "業績", firm["finance"]["status"], "開示", firm["releases"]["status"],
                  len(firm["disclosed"]), "予定", firm["schedule"]["status"],
                  team_exchange.SCREENS[firm["screen"]["status"]])
            if i:
                delta = result["differences"][i-1][label]
                print("  前回比　業績", delta["finance"], "開示", delta["releases"], "予定に差", delta["schedule"],
                      "仮条件に差", delta["screen"], "分析への入力に差", delta["case"])
    print("当時の資料の点検のみ。新規依頼・登録・発注なし")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, nargs="+", required=True)
    parser.add_argument("--latest", action="store_true")
    args = parser.parse_args(argv)
    result = inspect(root_dir(), args.inputs, args.latest)
    show(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
