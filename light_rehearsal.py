"""架空の日足・決算と定型応答で、3方式の比較資料・引用の受け渡しを無通信で試す。"""
from __future__ import annotations

import argparse
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import evidence_keys
import light_day
import light_fins
import light_history
import light_links
import light_packet
import light_schedule
from swing.analyst import REQUIRED, check_answer
from swing.daily import AiTask
from swing.forward import digest
from swing.materials import Material

FIXTURE = "synthetic-fixed-response-v1"


class Market(light_day.Demo):
    """同じ開示番号での営業利益訂正と、もう一社の前年実績不足を再現する。"""
    def __init__(self):
        super().__init__()
        self.day = self.now.date().isoformat()
        self.subjects = []

    def announcements(self):
        first, second = self.subjects
        common = dict(DiscDate=self.day, DiscTime="15:30:00", DocType="2QFinancialStatements_Consolidated_JP",
                      CurPerType="2Q", CurFYSt="2024-01-01", CurFYEn="2024-12-31",
                      CurPerSt="2024-01-01", CurPerEn="2024-06-30", Sales="500", NP="30", CFO="38")
        night = self.now.date().isoformat() > self.day
        return [
            dict(common, Code=first, DiscNo="10", OP="30" if night else "50"),
            dict(common, Code=second, DiscNo="11", OP="20"),
            dict(common, Code=first, DiscNo="9", DiscDate="2023-07-31", Sales="450", OP="40",
                 CurFYSt="2023-01-01", CurFYEn="2023-12-31", CurPerSt="2023-01-01", CurPerEn="2023-06-30"),
        ]

    def _get(self, path, params):
        if path == "/markets/calendar":
            start = datetime.fromisoformat(params["from"])
            end = datetime.fromisoformat(params["to"])
            dates = (start + timedelta(days=i) for i in range((end - start).days + 1))
            return [dict(Date=d.date().isoformat(), HolDiv=int(d.weekday() < 5)) for d in dates]
        if path == "/fins/summary":
            [(param, value)] = params.items()
            key = {"code": "Code", "date": "DiscDate"}[param]
            return [r for r in self.announcements() if r[key] == value]
        return super()._get(path, params)


def task_for(row):
    return AiTask("", row["role"], row["label"], [Material(**m) for m in row["materials"]],
                  light_packet.prompt(row))


def required_keys(task):
    return [key for key, item in evidence_keys.index(task).items()
            if item.field in REQUIRED[task.ai]]


def reply(row, method, source):
    """回答の形と引用だけを試す。評価対象は架空資料、判定文は全件同一。"""
    raw = dict(verdict="insufficient", summary="架空資料の引用試験", evidence=required_keys(task_for(row)),
               entry_timing=None, expected_move=None, exit_hint=None, risks=[],
               missing=["判定を実施しない試験"], confidence="low")
    return dict(label=row["label"], role=row["role"], cutoff=row["decision_time"], method=method,
                input_sha256=source, model=FIXTURE, answer=raw)


def check(row, method, source, response):
    if row["status"] == "held":
        return ("held" if response is None else "invalid"), []
    if response is None:
        return "unanswered", []
    identity = dict(label=row["label"], role=row["role"], cutoff=row["decision_time"],
                    method=method, input_sha256=source, model=FIXTURE)
    if (not isinstance(response, dict) or set(response) != set(identity) | {"answer"}
            or any(response[k] != v for k, v in identity.items())):
        return "invalid", []
    task = task_for(row)
    try:
        answer = evidence_keys.expand(task, response["answer"])
        if (check_answer(answer, task.materials, task.ai)
                or response["answer"]["evidence"] != required_keys(task)):
            return "invalid", []
    except (ValueError, KeyError, TypeError, AttributeError):
        return "invalid", []
    return "valid", answer["evidence"]


def trial(packet):
    results = {}
    for method in light_packet.METHODS:
        calls = 0
        evidence = {}
        for bucket in light_packet.groups(packet, method).values():
            active = [r for r in bucket if r["status"] == "prepared"]
            if method != "program" and active:
                calls += 1
            for row in bucket:
                role = row["role"]
                if method == "program":
                    # 取得した必須項目をそのまま対照にする。銘柄を売買判定しない。
                    status = "valid" if row["status"] == "prepared" else "held"
                    fields = [m for m in row["materials"] if m["field"] in REQUIRED[role]]
                else:
                    source = packet["inputs_sha256"]
                    fixed = reply(row, method, source) if row["status"] == "prepared" else None
                    status, fields = check(row, method, source, fixed)
                evidence[(row["label"], role)] = (status, fields)
        results[method] = dict(evidence=evidence, fixture_groups=calls)
    baseline = results["program"]["evidence"]
    if any(result["evidence"] != baseline for result in results.values()):
        raise ValueError("定型応答の引用が対照資料と一致しません")
    return results


def run(root):
    api = Market()
    clock = lambda: api.now
    start = api.now
    day = api.day
    events = light_schedule.run(api, root, start.date(), clock=clock, min_stocks=30)
    if any(e["status"] == "error" for e in events):
        raise ValueError("架空の日足の照合が失敗しました")
    study = light_history.candidates(root, day, clock())
    if set(study["labels"]) != {"S01", "S02"}:
        raise ValueError("試験で想定した架空2社と異なります")
    api.subjects = [study["labels"][k] for k in ("S01", "S02")]
    records = []
    summaries = []
    for delta in (timedelta(hours=2), timedelta(hours=8)):
        api.now = start + delta
        light_fins.capture(api, root, day, clock=clock)
        light_history.refresh(api, root, day, clock=clock)
        links = light_links.freeze(root, day, clock)
        packet = light_packet.freeze(root, day, links["reviewed"], digest(links))
        records.append((links, packet))
        summaries.append(trial(packet))
    old, new = [p["inputs"]["candidates"] for _, p in records]
    if any(old[label][r] != new[label][r] for label in old for r in light_packet.PRICE):
        raise ValueError("決算の訂正で日足資料が変わりました")
    for (links, packet), trial_rows, expected in zip(records, summaries, ("25.00", "-25.00")):
        if packet != light_packet.read(root, day, links["reviewed"], digest(links), digest(packet)):
            raise ValueError("架空の比較資料の再現に失敗しました")
        for result in trial_rows.values():
            status, fields = result["evidence"][("S01", "fundamental")]
            growth = [m["value"] for m in fields if m["field"] == "op_growth_pct"]
            if (status != "valid" or growth != [expected]
                    or result["evidence"][("S02", "fundamental")] != ("held", [])):
                raise ValueError("訂正または前年同期の不足を検出できません")
    return records, summaries


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", required=True)
    parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as folder:
        _, summaries = run(Path(folder))
    groups = summaries[-1]
    print("架空2社で3方式の引用が一致。営業利益の前年同期比 +25% → -25%、別の1社は業績保留。")
    print(f"各時点の定型応答　単独 {groups['single']['fixture_groups']}組、"
          f"複数担当 {groups['team']['fixture_groups']}組。実モデル・発注なし。成績は未評価。")


if __name__ == "__main__":
    main()
