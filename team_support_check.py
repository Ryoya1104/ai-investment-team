"""別の指標で反論したとき、当初の強気の観測に含まれるものを区別する。"""
from __future__ import annotations

import argparse
from collections import Counter
import math

import light_study
from swing.bars import readjust
from swing.forward import digest
from swing.materials import MaterialParams
import team_deliberation as debate
import team_deliberation_forward as guard
import team_dialogue
import team_exchange as ex
import team_history as history
import team_issue_path
import team_monthly_score
import team_reply_pairs as pairs
import team_session

KINDS = dict(implied="高値更新に含まれる", averages="終値の参照期間が重なる",
             volume="出来高の参照期間が重なる", price="同じ日の終値を含む",
             financial="決算に関する別の比較")
NOTE = ("当日の終値が前日までの60営業日の高値を超える場合、直近24日間の終値を全て上回る。"
        "同じ調整系列なら当日を含めた25日移動平均の上にあることも分かる。"
        "終値が25日線の上にあることを、高値突破に加わる独立した根拠とは数えない。")


def verify_bars(bars, code, day, case):
    p = MaterialParams()
    days = [v.date for v in bars]
    if (len(days) < history.WINDOW or days != sorted(set(days)) or days[-1] != day
            or p.short_n != 25 or p.high_n != 60 or p.window_n != 20 or p.volume_n != 20
            or any(b.code != code or b.h < b.c or b.c < b.l
                   or any(not math.isfinite(v) or v <= 0 for v in (b.h, b.l, b.c, b.factor))
                   or not math.isfinite(b.volume) or b.volume < 0 for b in bars)):
        raise ValueError("当日までの日足と銘柄を確認できません")
    signals = case["signs"]
    original = {k: v for k, v in signals.items() if k[0] in "TB"}
    roles = {ex.ITEMS[k][0] for k in original}
    current = team_issue_path.signals(bars, len(bars)-1, roles)
    if current != original:
        raise ValueError("元の比較を当時の日足から再現できません")
    if current.get("B1") != 1:
        return None
    series = readjust(bars)
    high = max(b.ah for b in series[-61:-1])
    recent = [b.ac for b in series[-25:]]
    mean, close = math.fsum(recent)/25, recent[-1]
    if (not all(math.isfinite(x) for x in (mean, close, high))
            or not close > high >= max(recent[:-1]) or not close > mean):
        raise ValueError("高値突破と移動平均の関係を照合できません")
    return dict(close=close, high=high, mean=mean)


def category(claim, left, right):
    if claim == "B1" and right == "T1":
        return "implied"
    if left.startswith("F"):
        return "financial"
    if {left, right} == {"T5", "B2"}:
        return "volume"
    if left.startswith("T") and right.startswith("T"):
        return "averages"
    return "price"


def links(label, material, result, proof):
    case = material["cases"][label]
    first = material["team"][label]
    claim = first["強気"]
    topic = result["topics"].get(label)
    answer = first.get("再応答")
    items = []
    if answer and answer["追加根拠"] != ex.SKIP:
        if answer["応答"] != "仮説維持" or answer["応答対象"] != first["弱気"][ex.FOCUS]:
            raise ValueError("当初の主張への応答が一致しません")
        items.append(("initial", answer["応答対象"], team_dialogue.REPLY+answer["追加根拠"]))
    if topic:
        if topic["強気"] != claim or case["signs"].get(claim) != 1:
            raise ValueError("強気の主張が一致しません")
        for left in topic["論点"]:
            text = result["rounds"]["response"][label+"_"+left]["応答"]
            if text.startswith(team_dialogue.REPLY):
                items.append(("dialogue", left, text))
    values = []
    for stage, left, text in items:
        right = pairs.support(left, text, claim, case)
        kind = category(claim, left, right)
        if kind == "implied" and not proof:
            raise ValueError("高値更新時の終値と移動平均を再現できません")
        experts = [k for k, row in first["専門"].items() if row["根拠"] == right]
        item = dict(stage=stage, label=label, claim=claim, left=left, right=right, kind=kind,
                    specialists=experts, already_used=any(v["right"] == right for v in values))
        if stage == "dialogue":
            if any(topic["根拠資料"][k] != ex.observation(case, k) for k in (claim, left, right)):
                raise ValueError("応答で引用した比較が異なります")
            key = label+"_"+left
            item["impact"] = {k: result["rounds"][k][key]["影響"] for k in ("opponent", "control", "after")}
            item["comparison"] = {k: result["turns"][k]["rows"][label] for k in (*debate.CONTROL, *debate.TREATMENT)}
        values.append(item)
    counts = Counter((v["stage"], v["right"]) for v in values)
    for v in values:
        v["uses"] = counts[v["stage"], v["right"]]
    return values


def audit(day, rows, packets, result, prices):
    spec, data = packets
    if spec["date"] != day or spec["subjects"] != digest(data):
        raise ValueError("候補日の入力が異なります")
    if not data:
        if result["state"] != "not_applicable":
            raise ValueError("対象外なのに回答があります")
        return dict(status=spec["initial"], companies={}, items=[])
    if (result["state"] != "complete" or result["protocol"] != digest(spec)
            or result["date"] != day or result["topics"] != data["topics"] or data["rounds"] is not None
            and result["rounds"] != data["rounds"] or result["turns"]["original"] != data["initial"]
            or any(set(x) != set(rows) for x in [data["cases"], data["team"], result["rows"]])):
        raise ValueError("実行した議論・対象会社が一致しません")
    debate.validate(result["topics"], result["rounds"])
    companies, items = {}, []
    for label, entry in rows.items():
        code = entry["code"]
        case = data["cases"][label]
        if code not in prices or case["signs"] != entry["research"]["signals"]:
            raise ValueError("当時の銘柄と比較が一致しません")
        proof = verify_bars(prices[code], code, day, case)
        companies[label] = dict(code=code, high=proof, name=entry["name"])
        items.extend(links(label, data, result, proof))
    return dict(status="complete", companies=companies, items=items)


def analyze(samples):
    counts = {}
    for stage in ("initial", "dialogue"):
        values = [(d, x) for d, s in samples.items() for x in s["items"] if x["stage"] == stage]
        subset = [(d, x) for d, x in values if x["kind"] == "implied"]
        counts[stage] = dict(total=len(values), categories=dict(Counter(r["kind"] for _, r in values)),
                             repeated=sum(x["uses"] > 1 for d, x in values),
                             implied=len(subset), companies=len({(d, x["label"]) for d, x in subset}),
                             codes=len({samples[d]["companies"][x["label"]]["code"] for d, x in subset}))
    return counts


def inspect(args, *, observe=None, observe_day=None):
    folder = debate.team_inputs.private_folder(args.folder)
    saved = None
    if args.input:
        root = guard.root_dir()
        reg, record, _, checked, snapshot = guard.verify(root, guard.forward.ledger_path(), args)
        day = reg["date"]
        saved = digest(record)
        if observe:
            origin = checked if args.revised else debate.live_records(args, folder)[3]
            observe({day: origin})
        packets, settings, source = debate.live(args, folder)
        if source["date"] != day or packets[day][0]["source"] != digest(snapshot):
            raise ValueError("実測の入力が変わりました")
        evidence, coverage, _ = light_study.inputs(root, day)
        market, _ = light_study.market(root, day, evidence, coverage)
        mode = "supplement" if args.supplement else "live"
    else:
        ref, inputs = debate.filing.load(args)
        packets, settings, source = debate.archive(ref, observe=observe)
        day = source["date"]
        folder /= "publications"
        mode = "filing"
        market = team_monthly_score.histories(ref.folder, inputs[0], lookback=True)
    output = folder / "reconsider" / day
    results, n = debate.conduct(output, packets, settings)
    if (n or set(results) != set(packets) or set(packets) != set(source["packets"])
            or args.input and digest(results[day]) != digest(checked)):
        raise ValueError("対話を確認できません")
    daily = {}
    for d, group in source["packets"].items():
        if args.input:
            rows = {k: dict(row, code=reg["initial"]["rows"][k]["code"]) for k, row in group["rows"].items()}
            bars = market
        else:
            rows = group["rows"]
            calendar = source["calendar"]
            end = calendar.index(d)+1
            days = calendar[end-history.WINDOW:end]
            if len(days) != history.WINDOW or calendar != sorted(set(calendar)):
                raise ValueError("日足の照合期間が不正です")
            bars = {r["code"]: [market[t].get(r["code"]) for t in days] for r in rows.values()}
            if any(None in v for v in bars.values()):
                raise ValueError("当日までの日足が不足しています")
        daily[d] = audit(d, rows, packets[d], results[d], bars)
        if observe_day:
            observe_day(d, packets[d][1], daily[d], bars)
    report = dict(date=day, mode=mode, saved=saved, sources=digest(packets), discussion=digest(results),
                  counts=analyze(daily), daily=daily, orders=False, changes_priority=False)
    return output, settings, packets, results, dict(report, checksum=digest(report))


def options(parser):
    debate.options(parser)
    parser.add_argument("--supplement", action="store_true")


def check(parser, args):
    debate.trial.check(args, parser)
    if (not args.input and (not args.archive or args.revised or args.supplement)
            or args.revised and not args.supplement):
        parser.error("決算を含む月初、または実測の第4版。版を直した実測は補足です")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    check(parser, args)
    folder, *_, result = inspect(args)
    team_session.fixed(folder/"support-check", result["date"], result, args.save)
    print(result["mode"], result["date"], "対象", len(result["daily"]), "日")
    for key, title in (("initial", "初回の応答"), ("dialogue", "全論点の応答")):
        print(title, result["counts"][key])
    print("日足と応答を照合。新しい依頼なし。初回の記録と優先を維持")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
