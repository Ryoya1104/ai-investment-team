"""元の質問で繰り返し選ばれた懸念と、質問変更時の留保、その後の方向を突合。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from pathlib import Path

from swing.forward import digest
import team_focus_optional as optional
import team_focus_trial as trial
import team_monthly_claims as claims
import team_monthly_followup as filings
from team_monthly_filings import locations

MODES = ("separate", "optional")
ORDER = tuple((a, o) for a in trial.ACTORS for o in trial.ORDERS)
FIELD = optional.CAUTION


def transition(turns, label, key, mode):
    """同じモデル・同じ選択肢順での変化。全4回答に残った論点も別に数える。"""
    compared = []
    choices = Counter()
    for actor, order in ORDER:
        initial, repeat, last = [turns[m][actor][order][label] for m in ("original", "repeat", mode)]
        if initial[FIELD] == key == repeat[FIELD]:
            choice = optional.change(key, key, last[FIELD], FIELD)
            compared.append(dict(actor=actor, order=order, choice=choice, answer=last[FIELD],
                                 next=last["次の確認"], stance=last["仮説"], before=initial["仮説"]))
            choices[choice] += 1
    if not compared:
        return None
    answers = [turns[mode][actor][order][label] for actor, order in ORDER]
    main = sum(v[FIELD] == key for v in answers)
    check = sum(v["次の確認"] == key for v in answers)
    return dict(changes=compared, votes=dict(choices), main=main, next=check,
                dropped=bool(choices["dropped"]), absent=not main, neither=not (main or check))


def status(item, release, sessions):
    if item["status"] == "needs_filing":
        if not release or release["role"] != "concern":
            raise ValueError("決算の確認先がありません")
        return dict(state="filing_"+release.get("test", release["status"]), detail=release)
    if release is not None:
        raise ValueError("日足を決算と重ねて扱えません")
    if item["status"] == "missing":
        return dict(state="missing")
    signs = item["values"]
    if (item["status"] != "observed" or len(signs) != len(sessions) or not signs
            or any(v not in (-1, 0, 1, None) for v in signs) or item["missing"] != signs.count(None)
            or item["first"] != next((d for d, v in zip(sessions, signs) if v == 1), None)):
        raise ValueError("比較日または観測の方向が一致しません")
    if None in signs:
        state = "incomplete"
    elif signs[-1] == 1:
        state = "positive"
    elif signs[-1] == 0:
        state = "equal"
    elif 1 in signs:
        state = "negative_again"
    elif 0 in signs:
        state = "negative_after_equal"
    else:
        state = "negative_throughout"
    return dict(state=state, detail=item)


def observation(day, label, code, key, calendar, trace, follow):
    start = calendar.index(day)+1
    output = {}
    for n, section in trace["horizons"].items():
        sessions = calendar[start:start+int(n)]
        later = follow["horizons"][n] if follow else None
        if len(sessions) < int(n):
            if section["not_due"].get(day) != len(sessions) or day in section["daily"]:
                raise ValueError("追跡期間が一致しません")
            output[n] = dict(state="not_due", days=len(sessions))
            continue
        case = section["daily"][day][label]
        if day in section["not_due"] or case["code"] != code or key not in case["concerns"]:
            raise ValueError("会社・論点の追跡に差があります")
        release = later["daily"][day][label].get(key) if later else None
        result = status(case["concerns"][key], release, sessions)
        output[n] = dict(result, first=sessions[0], last=sessions[-1])
    return output


def summary(rows, periods, mode):
    votes = Counter()
    for r in rows:
        votes.update(r[mode]["votes"])
    picked = [r for r in rows if r[mode]["dropped"]]
    levels = {}
    for name, group in (("any", picked), ("absent", [r for r in picked if r[mode]["absent"]]),
                        ("neither", [r for r in picked if r[mode]["neither"]]),
                        ("no_drop", [r for r in rows if not r[mode]["dropped"]])):
        periods_seen = {n: dict(Counter(r["observations"][n]["state"] for r in group)) for n in periods}
        levels[name] = dict(total=len(group), companies=len({(r["day"], r["code"]) for r in group}),
                            keys=dict(Counter(r["key"] for r in group)), outcomes=periods_seen)
    return dict(issues=len(rows), votes=dict(votes), groups=levels)


def combine(packets, answers, source, trace, quality, follow=None):
    date_key, calendar = source["date"], source["calendar"]
    if (set(packets) != set(answers) or set(packets) != set(source["packets"]) or
            calendar != sorted(set(calendar)) or quality["source"] != digest(source)
            or trace["quality"] != digest(quality) or trace["date"] != date_key
            or set(trace["horizons"]) != {str(h) for h in trial.team_history.PERIODS}):
        raise ValueError("質問と元の対話・追跡記録が一致しません")
    if follow and (follow["input"] != digest(source) or follow["source"] != digest(trace)):
        raise ValueError("開示の確認記録が当初と異なります")
    items, seen = [], set()
    for day, (_, data) in packets.items():
        if not data:
            continue
        result = answers[day]
        turns = dict(data["earlier"], optional=result["answers"])
        if optional.inspect(data["topics"], turns) != result["rows"]:
            raise ValueError("質問の比較結果が一致しません")
        for label, topic in data["topics"].items():
            code = source["packets"][day]["rows"][label]["code"]
            reference = quality["daily"][day][label]["issues"]
            if (day, code) in seen or set(topic["論点"]) != set(reference):
                raise ValueError("会社の重複または論点の違いがあります")
            seen.add((day, code))
            for key, issue in reference.items():
                selected = {actor: [turns["original"][actor][order][label][FIELD] == key for order in trial.ORDERS]
                            for actor in trial.ACTORS}
                if (any(issue["choices"][a][2:] != selected[a] for a in trial.ACTORS)
                        or issue["check"] != topic["論点"][key] or issue["observation"] != topic["根拠資料"][key]):
                    raise ValueError("当初の懸念と回答の対応が異なります")
                modes = {m: transition(turns, label, key, m) for m in MODES}
                if not modes["optional"]:
                    continue
                obs = observation(day, label, code, key, calendar, trace, follow)
                items.append(dict(day=day, code=code, label=label, key=key, original=issue,
                                  bull=topic["強気"], test=topic["見直す条件"], observations=obs, **modes))
    groups = {}
    for scope in ("full", "new_dates"):
        filtered = [v for v in items if scope == "full" or v["day"] not in source["overlap"]]
        groups[scope] = {m: summary(filtered, trace["horizons"], m) for m in MODES}
    report = dict(date=date_key, version=1, source=digest(source), answers=digest(answers), trace=digest(trace),
                  follow=digest(follow) if follow else None, items=items, summary=groups, models=0, orders=False)
    return dict(report, checksum=digest(report))


def evaluate(args, *, save=False):
    root, packets, settings, source = optional.inputs(args)
    results = optional.verify(root, packets, settings, source)
    folder = claims.private_folder(args.folder)
    ref, follow, target = None, None, folder
    if args.archive:
        ref, base = trial.filing.load(args)
        target = folder / "publications"
    else:
        base = trial.monthly.load(folder, args.from_month, args.as_of, args.prior)
    trace, quality = claims.evaluate(folder, base, ref)
    if args.archive:
        _, archive = locations(args)
        follow = filings.evaluate(ref, base, archive, args.snapshot.isoformat(), trace)
    compared = combine(packets, results, source, trace, quality, follow)
    claims.check(target, "focus-followup", compared, save=save)
    return compared, source


def options(parser):
    trial.monthly.add_options(parser)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--snapshot", type=date.fromisoformat)
    parser.set_defaults(input=None)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    trial.check(args, parser)
    data, _ = evaluate(args, save=args.save)
    for scope, modes in data["summary"].items():
        for m, totals in modes.items():
            print(scope, m, "同文でも重視した論点", totals["issues"], "回答の変化", totals["votes"])
            for k in ("any", "absent", "neither"):
                g = totals["groups"][k]
                print(k, g["total"], "件", g["companies"], "社", g["outcomes"]["5"])
    print("同じ日の同じ会社・論点を1件として集計。判断の正しさや損益の評価を含みません")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
