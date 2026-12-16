"""月初の決算追加の対照。日足のみの回答を確定した後に行う。"""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import chatgpt_research
from earnings_study import read
from swing.forward import digest
import team_exchange as ex
import team_history as history
import team_history_trial as trial
import team_monthly_filings as filings
import team_monthly_trial as monthly

DAILY = history.MAX_REQUESTS + 2


def cases_for(packet):
    cases = ex.public_cases(packet["rows"], include_flat=True, defer_rebound=True)
    if set(packet["evidence"]) != set(cases):
        raise ValueError("決算情報と候補が一致しません")
    for k, case in cases.items():
        if case["gate"] != "unknown_schedule":
            raise ValueError("検証中は決算予定を未確認とします")
        reason = packet["evidence"][k]["reason"]
        if bool(reason) != ("fundamental" in case["missing"]):
            raise ValueError("業績の不足理由を照合できません")
        if reason in ex.COMPARISON_GAPS:
            case["comparison_gap"] = reason
    return ex.financial_cases(cases, packet["notes"])


class Reference:
    """同じ会社・担当・時点・入力の質問だけ、日足の試行から回答を読む。"""

    def __init__(self, folder, inputs, prior, enriched):
        source, past, _ = inputs
        self.anchor = source["date"]
        self.folder = folder
        self.prior = prior
        self.past = past
        if (digest(source) != enriched["history"] or source["date"] != enriched["date"]
                or source["calendar"] != enriched["calendar"] or source["overlap"] != enriched["overlap"]
                or set(source["packets"]) != set(enriched["packets"])):
            raise ValueError("日足だけの資料と決算追加の資料を照合できません")
        self.enriched = enriched
        for d, packet in enriched["packets"].items():
            original = source["packets"][d]
            if packet["date"] != d or set(original["rows"]) != set(packet["rows"]):
                raise ValueError("日付や候補が異なります")
            for k, row in packet["rows"].items():
                base = original["rows"][k]
                a, b = base["research"], row["research"]
                signs = {key: v for key, v in b["signals"].items() if key[0] in "TBR"}
                if (a["signals"] != signs or a["screen"] != b["screen"] or row["code"] != base["code"]
                        or row["name"] != base["name"]):
                    raise ValueError("同じ会社・観測を比較してください")
            cases_for(packet)
        self.reports = monthly.verified_results(folder, inputs)
        self.settings = read(folder / "execution" / (self.anchor + ".json"))["settings"]
        self.source = dict(date=self.anchor, packets=enriched["packets"], inputs=digest(enriched),
                           price_only=digest(self.reports), overlap=[],
                           settings=dict(rebound_guard=True, daily_limit=DAILY))

    def match(self, day, actor, job):
        report = self.reports[day]
        failure = report.get("failure", {})
        if failure.get("actor") == actor and failure["job"] == job["name"]:
            raise trial.RecordedFailure(dict(failure, prior=True))
        request = digest(job)
        known = [(log, part) for part in ("logs", "reused") for log in report.get(part, [])
                 if log["actor"] == actor and log["name"] == job["name"] and log["request"] == request]
        if not known:
            return None
        (log, part), = known
        parent, anchor = self.folder, self.anchor
        if day in self.past:
            parent, anchor = self.prior.parent.parent, self.prior.stem
            if part == "logs":
                parent /= "guarded"
        elif part == "reused":
            raise ValueError("以前の回答の保存場所を特定できません")
        root = parent / "sessions" / anchor / day / "historical" / actor / "calls" / job["name"]
        item = read(root / (day + ".json"))
        if (digest(item) != log["record"] or item["date"] != day or item["job"] != job["name"]
                or item["prompt"] != request):
            raise ValueError("元の回答が一致しません")
        return item["response"]["text"], log

    def experiment(self, folder, packet, execution, limit, runner, *, guard):
        cases = cases_for(packet)
        return trial.run_day(folder, packet, execution, cases, limit, runner, self, guard, notes=packet["notes"])

    def conduct(self, settings=None, limit=0, runner=None, *, through=None, seal=False, progress=None):
        return monthly.run(self.folder / "publications", (self.source, {}, self.settings), settings, limit,
                           runner, through, seal, progress, daily_limit=DAILY, run_day=self.experiment)

    def verified(self):
        if not (self.folder / "publications" / "sealed" / (self.anchor + ".json")).exists():
            raise ValueError("決算追加の全日分の試行を確定してください")
        return self.conduct()[0]


def load(args):
    folder, archive = filings.locations(args)
    inputs = monthly.load(folder, args.from_month, args.as_of, args.prior)
    enriched = filings.restore(folder / "publications", inputs[0], archive, args.snapshot.isoformat())
    return Reference(folder, inputs, args.prior, enriched), inputs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    filings.add_options(parser)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--seal", action="store_true")
    parser.add_argument("--check-inputs", action="store_true")
    args = parser.parse_args(argv)
    if args.limit and (not args.codex or args.seal):
        parser.error("新規依頼では公式CLIを指定し、確定と分けてください")
    if args.check_inputs and (args.limit or args.seal or args.through):
        parser.error("入力の検査は上限0で単独実行してください")
    ref, _ = load(args)
    print("日足のみの記録を照合", len(ref.reports), "日", flush=True)
    if args.check_inputs:
        print("追加試験の資料を確認。モデルの追加依頼なし")
        return 0
    settings = runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        settings = chatgpt_research.settings(exe)
        for model in history.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def progress(d, report, added, same):
        print(d, report["state"], report.get("stopped_at", ""), "今回の新規", added,
              "日足分から再利用", len(report.get("reused", [])),
              "確定可" if "protocol" in report else "途中", flush=True)

    end = args.through.isoformat() if args.through else None
    result, fresh = ref.conduct(settings, args.limit, runner, through=end, seal=args.seal, progress=progress)
    print("今回の新規", fresh, "決算追加での累計", trial.counts(result),
          "再利用", sum(len(r.get("reused", [])) for r in result.values()))
    return int((end or max(ref.reports)) not in result or any(r["state"] == "held" for r in result.values()))


if __name__ == "__main__":
    raise SystemExit(main())
