"""確定した実測と過去試験で、個々の反証を再点検する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import chatgpt_research
from earnings_study import read
from light_windows import root_dir
from swing.forward import JST, digest
import team_cross
import team_dialogue
import team_extension
import team_forward
import team_history as history
import team_history_score as scores
from team_inputs import private_folder
import team_issue_path as paths
import team_prices
import team_rebuttal as debate


def latest(signals, code, day, sessions, series):
    if series is None:
        return {}
    if len(series) < history.WINDOW + len(sessions):
        raise ValueError("元の材料から照合するための日足が不足しています")
    series = series[-history.WINDOW-len(sessions):]
    offset = history.WINDOW - 1
    if ([b.date for b in series[offset:]] != [day, *sessions] or any(b.code != code for b in series)
            or [b.date for b in series] != sorted({b.date for b in series})):
        raise ValueError("銘柄または照合時点が異なります")
    roles = {"trend", "breakout"}
    before = {k: v for k, v in signals.items() if k.startswith(("T", "B"))}
    if paths.signals(series, offset, roles) != before:
        raise ValueError("当初の比較を再現できません")
    return paths.signals(series, len(series)-1, roles)


def packet(day, cutoff, sessions, inputs, topics, rounds, evidence, market=None, codes=None):
    if (market is None) != (not sessions) or [day, *sessions] != sorted({day, *sessions}):
        raise ValueError("時点と資料の組み合わせが不正です")
    if sessions:
        if not codes or set(inputs) != set(codes) or len(set(codes.values())) != len(codes):
            raise ValueError("対象会社が異なります")
        current = {k: latest(inputs[k], code, day, sessions, market.get(code)) for k, code in codes.items()}
    else:
        current = inputs
    items = debate.prepare(inputs, current, topics, rounds)
    spec = dict(date=day, cutoff=cutoff, version=1, sessions=sessions, horizon=len(sessions),
                reference=digest(evidence), items=digest(items), models=list(history.MODELS),
                conditions=list(debate.CONDITIONS), visibility=list(debate.VISIBILITY),
                orders=["base", "reverse"], changes_priority=False, orders_enabled=False)
    return spec, items


def live(root, folder, path, horizon, *, observe=None):
    if horizon not in (0, *team_forward.HORIZONS):
        raise ValueError("登録していない期間です")
    base = team_forward.initial(root, folder, path)
    plan, cases, first, notes = team_extension.baseline(folder, path)
    if plan["model"] != history.MODELS[0]:
        raise ValueError("初回のモデルが異なります")
    dialog, _ = team_dialogue.evaluate(folder, plan, cases, first, notes, history.MODELS[1])
    if dialog["state"] not in ("complete", "not_applicable"):
        raise ValueError("元の対話が未完了です")
    day = base["date"]
    ledger = team_forward.ledger_path()
    reg = team_forward.load(ledger / (day + ".json"))
    if digest(reg["initial"]) != digest(base):
        raise ValueError("寄り付き前に登録した対象と一致しません")
    evidence = dict(registration=reg["checksum"], dialogue=digest(dialog))
    market = None
    if horizon:
        def capture(verified, h, prices):
            nonlocal market
            if h == horizon and digest(verified) == digest(reg):
                market = prices

        _, outcomes = team_prices.evaluate(root, ledger, day, lambda: datetime.now(JST), observe=capture)
        path_to_result = ledger.parent / "outcomes" / str(horizon) / (day + ".json")
        if market is None or not path_to_result.exists() or digest(read(path_to_result)) != digest(outcomes[horizon]):
            raise ValueError("指定した期間が未到来、または照合済みの日足が未保存です")
        evidence["observed"] = digest(outcomes[horizon])
    initial = {k: item["signs"] for k, item in cases.items()}
    topics = team_cross.targets(cases, first, notes)
    codes = {k: item["code"] for k, item in base["rows"].items()}
    result = packet(day, base["cutoff"], reg["scheduled"][:horizon], initial, topics, dialog["rounds"],
                    evidence, market, codes)
    if observe is not None:
        observe(*result, codes, market)
    return {day: result}, plan["settings"]


def historical(root, folder, anchor, *, observe=None):
    source = history.freeze(root, folder, anchor)
    packets = {}
    settings = read(folder / "guarded" / "execution" / (anchor+".json"))["settings"]

    def checked(market, scores_by_date, records):
        dates = source["calendar"]
        completed = records["guarded"]
        group = scores_by_date["runs"]["guarded"]["horizons"][str(history.PRIMARY)]["daily"]
        if set(completed) != set(group) or any(r["state"] != "complete" for r in completed.values()):
            raise ValueError("過去の試験で議論を終えていない日があります")
        for day, record in sorted(completed.items()):
            start = dates.index(day) + 1
            period = dates[start-history.WINDOW:start+history.PRIMARY]
            if (len(period) != history.WINDOW+history.PRIMARY or group[day]["last"] != period[-1]
                    or source["packets"][day]["start"] != period[0]):
                raise ValueError("基準日・照合先の営業日が異なります")
            rows = source["packets"][day]["rows"]
            initial = {k: row["research"]["signals"] for k, row in rows.items()}
            codes = {k: row["code"] for k, row in rows.items()}
            available = {}
            for code in codes.values():
                series = [market[d].get(code) for d in period]
                if None not in series:
                    available[code] = series
            evidence = dict(initial=digest(record), source=digest(source), comparison=digest(group[day]))
            packets[day] = packet(day, day+"T15:30:00+09:00", period[history.WINDOW:], initial,
                                  record["test"].get("topics", {}), record["dialogue"]["rounds"],
                                  evidence, available, codes)
            if observe is not None:
                observe(*packets[day], codes, available)
    scores.evaluate(root, folder, source, observe=checked)
    return packets, settings


def conduct(folder, packets, settings, limit=0, runner=None, through=None, progress=None):
    if (type(limit) is not int or not 0 <= limit <= len(packets)*debate.MAX_CALLS or limit and not runner
            or through is not None and through not in packets):
        raise ValueError("日付または依頼の上限が不正です")
    results, fresh = {}, 0
    for day, (spec, items) in sorted(packets.items()):
        if day != spec["date"] or spec["items"] != digest(items) or spec["models"] != list(history.MODELS):
            raise ValueError("試験日や検査対象が異なります")
        dest = folder / "rebuttal-check" / str(spec["horizon"]) / day
        if limit == fresh and not (dest / "review" / "protocol" / (day+".json")).exists():
            if limit:
                break
            raise ValueError("試験が未実行です")
        plans = [dict(date=day, kind="rebuttal", settings=settings, model=model, spec=digest(spec))
                 for model in history.MODELS]
        result, count = team_extension.paired(dest, *plans, "review", spec,
                                              lambda call: debate.study(items, call), limit-fresh, runner)
        results[day] = result
        fresh += count
        if progress:
            progress(day, result, count)
        if through == day or result["state"] == "held":
            break
    return results, fresh


def options(parser):
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--input", type=Path)
    mode.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--folder", required=True, type=Path)
    parser.add_argument("--horizon", type=int, required=True)


def inputs(args, *, observe=None):
    folder = private_folder(args.folder)
    if args.input:
        packets, settings = live(root_dir(), folder, args.input, args.horizon, observe=observe)
    else:
        if args.horizon != history.PRIMARY:
            raise ValueError("過去の試験は5営業日です")
        packets, settings = historical(root_dir(), folder, args.as_of.isoformat(), observe=observe)
    return folder, packets, settings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options(parser)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--inspect", action="store_true")
    args = parser.parse_args(argv)
    if args.limit and (not args.codex or args.inspect) or args.inspect and args.through:
        parser.error("新規の依頼は公式CLIを指定。資料の検査は上限0で単独実行してください")
    folder, packets, settings = inputs(args)
    if args.inspect:
        for day, (spec, items) in sorted(packets.items()):
            print(day, spec["sessions"][-1:] or ["当初"], "論点", len(items),
                  dict(Counter(r["expected"]["判定"] for r in debate.panel(items, "normal").values())))
        print("検査対象だけを確認。追加依頼なし")
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("使用した実行元・設定が異なります")
        for model in history.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def show(day, item, count):
        print(day, item["state"], item.get("stopped_at", ""), "新規", count, flush=True)
        for vis, group in item.get("results", {}).items():
            report = group["summaries"]["any"]
            print(vis, "3点一致", {k: v["correct"] for k, v in report["by_name"].items()}, flush=True)
    end = args.through.isoformat() if args.through else None
    results, fresh = conduct(folder, packets, settings, args.limit, runner, end, show)
    print("今回の新規", fresh, "元の判断を変更せず、指摘の比較だけを検査しました")
    return int((end or max(packets)) not in results or any(r["state"] == "held" for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
