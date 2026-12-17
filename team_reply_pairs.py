"""強気の再応答が引用した材料と、元の弱気の指摘を同じ日の記録で照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime

from swing.forward import JST, digest
import team_dialogue
import team_exchange as ex
import team_history as history
import team_hypotheses as anchor
import team_issue_path as path
import team_monthly_claims as claims
import team_monthly_filing_trial as trial
import team_monthly_filings as filings
import team_monthly_followup as follow
from team_session import fixed
from team_signals import ITEMS


def support(key, response, primary, case):
    if not response.startswith(team_dialogue.REPLY):
        raise ValueError("別の根拠を引用した応答ではありません")
    other = response.removeprefix(team_dialogue.REPLY)
    if (other not in ex.ANSWERS.get(key, ()) or other == primary
            or case["signs"].get(key) != -1 or case["signs"].get(other) != 1
            or key.startswith("F") != other.startswith("F")):
        raise ValueError("指摘と応答の根拠が元の観測と異なります")
    return other


def price_pair(series, code, day, sessions, left, right, original):
    if not sessions:
        raise ValueError("観測する営業日がありません")
    verified = path.trace(series, code, day, sessions, [left])[left]
    if verified != original:
        raise ValueError("元の懸念の追跡と一致しません")
    if series is None:
        return dict(status="missing")
    offset = len(series)-len(sessions)-1
    index = range(offset+1, len(series))
    roles = {ITEMS[right][0]}
    if path.signals(series, offset, roles).get(right) != 1:
        raise ValueError("応答の根拠を再現できません")
    values = [path.signals(series, i, roles).get(right) for i in index]
    high = None
    if "B1" in (left, right):
        high = [anchor.sign_at(series, "B1", offset, i) for i in index]
    signs = verified["values"]
    absent = [d for d, a, b in zip(sessions, signs, values, strict=True) if a is None or b is None]
    record = dict(weak=signs, support=values, original_high=high, absent=absent)
    if absent:
        return dict(record, status="incomplete")
    lost = next((d for d, v in zip(sessions, values, strict=True) if v <= 0), None)
    return dict(record, status="observed", crossed=verified["first"], lost=lost,
                together=signs[-1] == -1 and values[-1] == 1)


def financial_pair(d, last, packet, label, state, history_record, left, right, previous):
    item = dict(state, key=right, claim=dict(status="needs_filing"), concerns={left: state["concerns"][left]})
    if item["concerns"][left]["status"] != "needs_filing":
        raise ValueError("日足と決算の取り違えです")
    # 元の主張ではなく、再応答が引用した好材料を同じ開示期限で調べる。
    checked = follow.review(d, last, packet, label, item, history_record)
    if checked[left] != previous or checked[right]["role"] != "claim":
        raise ValueError("元の決算の確認先と一致しません")
    weak, current = checked[left], checked[right]
    return dict(status="filing", weak=weak, support=current,
                comparable=weak["status"] == current["status"] == "observed")


def summarize(rows):
    counts = Counter(x["outcome"]["status"] for x in rows)
    measured = [x for x in rows if x["outcome"]["status"] == "observed"]
    grid = Counter()
    crossed, lost, together = 0, 0, 0
    for row in measured:
        outcome = row["outcome"]
        grid[str(outcome["weak"][-1])+","+str(outcome["support"][-1])] += 1
        crossed += outcome["crossed"] is not None
        lost += outcome["lost"] is not None
        together += outcome["together"]
    return dict(total=len(rows), companies=len({(x["day"], x["label"]) for x in rows}),
                measured_companies=len({(x["day"], x["label"]) for x in measured}), counts=dict(counts),
                grid=dict(grid), crossed=crossed, lost=lost, together=together)



def selection(issues, cases):
    selected = []
    if not issues.keys() <= cases.keys():
        raise ValueError("議論の会社が候補と違います")
    for label, item in issues.items():
        for key, issue in item["issues"].items():
            if issue["response"].startswith(team_dialogue.REPLY) != (issue["category"] == "限定的"):
                raise ValueError("応答の分類を確認できません")
            if issue["category"] == "限定的":
                other = support(key, issue["response"], None, cases[label])
                selected.append(dict(label=label, left=key, right=other, initial=issue["initial"],
                                     response=issue["response"], effect=issue["effect"]))
    return selected


def inspect(d, sessions, window, packet, selected, entries, later, records, market):
    rows = []
    for item in selected:
        label, left, right = (item[k] for k in ("label", "left", "right"))
        code = packet["rows"][label]["code"]
        if sessions is None:
            outcome = dict(status="not_due")
        else:
            state = entries[label]
            if code != state["code"] or state["key"] == right:
                raise ValueError("元の強気の主張と別の根拠または会社を照合できません")
            if left.startswith("F"):
                outcome = financial_pair(d, sessions[-1], packet, label, state, records[code],
                                         left, right, later[label][left])
            else:
                bars = [market[t].get(code) for t in window + sessions]
                if len(window) != history.WINDOW or None in bars[:len(window)]:
                    raise ValueError("当初の観測が不完全です")
                outcome = price_pair(None if None in bars else bars, code, d, sessions,
                                     left, right, state["concerns"][left])
        rows.append(dict(item, day=d, code=code, outcome=outcome))
    return rows


def analyze(enriched, trace, quality, followup, records, market):
    calendar, packets = enriched["calendar"], enriched["packets"]
    if (quality["source"] != digest(enriched) or trace["quality"] != digest(quality)
            or followup["source"] != digest(trace) or followup["input"] != digest(enriched)
            or set(quality["daily"]) != set(packets) or calendar != sorted(set(calendar))):
        raise ValueError("根拠・日付・議論の版が異なります")
    selected = {d: selection(quality["daily"][d], trial.cases_for(packet)) for d, packet in packets.items()}
    outcomes = {}
    for n in history.PERIODS:
        steps, items, deferred = {}, [], {}
        period, released = (v["horizons"][str(n)] for v in (trace, followup))
        for d, packet in packets.items():
            start = calendar.index(d)+1
            window = calendar[start-history.WINDOW:start]
            sessions = calendar[start:start+n]
            if len(sessions) < n:
                deferred[d] = len(sessions)
                sessions = None
            else:
                steps[d] = sessions
            items.extend(inspect(d, sessions, window, packet, selected[d], period["daily"].get(d),
                                 released["daily"].get(d), records, market))
        if any(deferred != v["not_due"] or set(steps) != set(v["daily"]) for v in (period, released)):
            raise ValueError("元の営業日と一致しません")
        new = [v for v in items if v["day"] not in enriched["overlap"]]
        outcomes[str(n)] = dict(rows=items, sessions=steps, not_due=deferred,
                                summary=dict(full=summarize(items), new_dates=summarize(new)))
    data = dict(date=enriched["date"], version=1, followup=digest(followup),
                overlap=enriched["overlap"], horizons=outcomes)
    return dict(data, checksum=digest(data))


def evaluate(ref, inputs, archive, snapshot, *, save=False):
    trace, quality = claims.evaluate(ref.folder, inputs, ref)
    folder = ref.folder / "publications"
    spec = filings.plan(inputs[0], snapshot)
    records, sha = filings.obtain(folder, archive, spec, lambda: datetime.now(JST))
    if sha != ref.enriched["archive"]:
        raise ValueError("決算履歴の版が異なります")
    followup = follow.audit(ref.enriched, trace, records)
    claims.check(folder, "followup", followup)
    market = claims.scores.histories(ref.folder, inputs[0], lookback=True)
    data = analyze(ref.enriched, trace, quality, followup, records, market)
    fixed(folder / "reply-pairs", ref.anchor, data, save)
    return data, trace, quality, followup


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    _, archive = filings.locations(args)
    ref, inputs = trial.load(args)
    data, *_ = evaluate(ref, inputs, archive, args.snapshot.isoformat(), save=args.save)
    for h, item in data["horizons"].items():
        for k, value in item["summary"].items():
            print(h, k, value)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
