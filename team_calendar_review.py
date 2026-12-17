"""実測の決算予定の有無を、当時の取得時刻と公表履歴から説明する。通信なし。"""
from __future__ import annotations

import argparse
from datetime import datetime
from html import escape as esc
from pathlib import Path

import light_archive
import light_brief
import light_dates
import light_links
from light_roster import read_snapshot
import light_study
import light_team_check
from light_windows import root_dir
from swing.forward import digest, JST
import team_inputs

TERMS = {"FY": "通期", "1Q": "第1四半期", "2Q": "第2四半期", "3Q": "第3四半期"}
REASONS = dict(no_record="当時の実行で予定の照合記録なし", pending="履歴の受信を確認できず",
               error="履歴の取得に失敗", invalid="取得した履歴の形式を確認できず", empty="履歴の回答は空",
               unavailable="履歴は取得済み、次回の具体的な日付は確認できず",
               undecided="発表日未定の公表あり", known="予定日を確認")


def explain(plan, row, day):
    if light_team_check.calendar_label(plan) != row["schedule"]:
        raise ValueError("入力時に使った予定日と一致しません")
    current = plan["status"]
    used = []
    if current == "observed":
        if plan["undecided"]:
            current, used = "undecided", plan["undecided"]
        elif plan["upcoming"]:
            current, used = "known", plan["upcoming"][:1]
        else:
            current = "unavailable"
    elif current not in {"no_record", "pending", "error", "invalid", "empty"}:
        raise ValueError("予定日を取得した状態が不明です")
    if any(item["PubDate"] > day for item in used):
        raise ValueError("候補日後の発表予定が混ざっています")
    received = plan.get("received")
    text = REASONS[current]
    for item in used:
        when = item["SchDate"] or "未定"
        text += f'　{TERMS[item["FQName"]]} {when}（{item["PubDate"]} 公表）'
        if item.get("previous"):
            text += f'　変更前 {item["previous"]}'
    return dict(status=current, schedule=row["schedule"], received=received, text=text)


def saved_run(root, source):
    day, cutoff = source["date"], datetime.fromisoformat(source["report"]["cutoff"])
    if cutoff.tzinfo is None or source["report"]["day"] != day:
        raise ValueError("予定の照合時刻が不正です")
    last = cutoff.astimezone(JST).date().isoformat()
    for path in sorted((root/"runs").glob("*/*.json"), reverse=True):
        if day <= path.stem <= last:
            run, _ = read_snapshot(path, path.stem)
            if digest(run) == source["run_sha256"]:
                return run
    raise ValueError("固定資料に対応する起動記録を確認できません")


def selected_plans(study, record, plans, expected):
    # 予定の取得と照合値は発掘全社、記号と資料は上限内で選ばれた会社だけ。
    candidates = [r["code"] for r in study["candidates"]]
    linked = [r["code"] for r in record["entries"]]
    chosen = {r["code"] for r in study["candidates"] if r["selected"]}
    labels = study["labels"]
    if (len(candidates) != len(set(candidates)) or len(linked) != len(set(linked))
            or set(candidates) != set(linked) or set(plans) != set(candidates)
            or len(labels) != len(chosen) or set(labels.values()) != chosen
            or light_dates.counts(plans) != expected):
        raise ValueError("発表予定の全社または分析対象が当時の記録と一致しません")
    return {code: plans[code] for code in labels.values()}


def inspect(root, source):
    report, day = source["report"], source["date"]
    run = saved_run(root, source)
    events = [e for e in run["events"] if e["date"] == day and e["kind"] == "links"]
    if (len(events) != 1 or events[0]["reviewed"] != report["cutoff"]
            or not light_archive.reference(root, run, day)):
        raise ValueError("対象日の決算予定を当時の照合時刻に復元できません")
    check = events[0]
    record = light_links.read(root, day, report["cutoff"], check["sha256"])
    packet = light_brief.prepare(root, day, report["cutoff"], check["sha256"], check["packet"]["sha256"])
    _, _, sha = light_study.inputs(root, day)
    study = light_study.read_saved(root, day, sha)
    if (report["source"] != packet["input_sha256"] or digest(study) != record["study_sha256"]
            or set(study["labels"]) != set(report["rows"])):
        raise ValueError("銘柄と比較資料が一致しません")
    plans = {}
    if "dates" in check and "dates_error" not in check:
        plans = selected_plans(study, record, light_dates.attach(root, record), check["dates"])
    result = {}
    for lab, code in study["labels"].items():
        row = report["rows"][lab]
        item = explain(plans.get(code, dict(status="no_record")), row, day)
        result[lab] = dict(item, code=code, name=row["name"], day=day, at=report["cutoff"])
    return result


def render(item):
    received = item["received"]
    stamp = ""
    if received:
        stamp = "　受信 "+datetime.fromisoformat(received).astimezone(JST).strftime("%Y/%m/%d %H:%M:%S")+"（日本時間）"
    suffix = "予定は変更されることがあります。" if item["status"] == "known" else "直近に決算がないとは限りません。"
    return (f'<p class="schedule"><b>決算予定</b>　{esc(item["text"])}'
            f'<small>J-Quants　{esc(item["day"])}までの公表分。{suffix}{stamp}</small></p>')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args(argv)
    data = team_inputs.load(args.input)
    rows = inspect(root_dir(), data)
    print(data["date"], "照合時刻", data["report"]["cutoff"])
    for label, item in rows.items():
        print(label, item["name"], item["text"], "受信", item["received"] or "未確認")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
