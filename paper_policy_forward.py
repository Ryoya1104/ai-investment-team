"""日次模擬記録の次の20営業日を使う別研究。固定・進捗確認・完了後の採点を分離する。"""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

from earnings_study import read
import light_study
import paper_book as book
import paper_policy_replay as replay
from session_weekly_effects import contrast
from swing.forward import JST, digest
from swing.jquants import business_days
from swing.dividends import unique
from swing.record_store import save_once
from team_forward import sessions, stamp
from team_inputs import private_folder
from team_session import Pending

LENGTH = 20


def sources():
    # 日次選考・回答の復元、相場判定、売買再生と集計に用いる版を固定する。
    root = Path(__file__).parent
    names = ("paper_policy_forward", "paper_policy_replay", "paper_book", "paper_trio",
             "paper_dashboard", "paper_weekly", "session_accounts", "session_market",
             "session_switch", "session_features", "session_weekly_effects", "team_priority_exits",
             "team_forward", "team_inputs", "team_session", "team_exchange", "model_calls",
             "light_study", "light_day", "light_roster", "earnings_study")
    files = [root/(n+".py") for n in names] + list((root/"swing").glob("*.py"))
    return {p.relative_to(root).as_posix(): digest(p.read_text(encoding="utf8")) for p in files}


def plan(args, anchor, sealed):
    day = anchor["date"]
    calendar = read(args.home/"calendar"/(day+".json"))
    if calendar.pop("checksum") != digest(calendar) or calendar["date"] != day:
        raise ValueError("保存済みの営業日表が一致しません")
    days = sessions(day, calendar["sessions"])
    calendar_days = business_days(calendar["sessions"])
    if len(calendar_days) <= LENGTH+1:
        raise ValueError("最終日の仮注文期限までの営業日表が必要です")
    if (len(days) != LENGTH or days[0] != anchor["next"] or "alternatives" not in anchor
            or not book.moment(day, 15, 30) <= stamp(anchor["recorded"]) <= sealed < book.moment(days[0], 9)):
        raise ValueError("確定後から次の寄り付き前までの固定が必要です")
    return dict(date=day, sealed_at=sealed.isoformat(), stage="paper_policy_plan",
                start=args.start, anchor=anchor["checksum"], calendar=digest(calendar), days=days,
                after=calendar_days[LENGTH+1], code=sources(), rules=book.RULES, switch=replay.POLICY, min_value=replay.MIN_VALUE,
                max_width_pct=replay.MAX_WIDTH_PCT, fresh_cash=True, primary="switch_lead_minus_value_lead",
                secondary="lead_minus_single_and_rule", metric="net_marked_yen",
                missing_answers="skip_ai", expired="skip_new", model_calls=0)


def evaluate(args, rows, sha):
    # 読み込む前後の検査記録が変わったら採点は確定しない。
    def audits():
        return [light_study.inputs(args.root, r["date"])[2] for r in rows]

    fingerprints = audits()
    report = replay.compare(replay.inputs(args.root, args.home, rows))
    if fingerprints != audits():
        raise ValueError("検査中に日足の照合記録が変わりました")
    accounts = report["accounts"]
    primary = contrast(accounts["switch"]["lead"], accounts["value"]["lead"])
    secondary = {key: {arm: contrast(group["lead"], group[arm]) for arm in ("single", "rule")}
                 for key, group in accounts.items()}
    limited = bool(report["expired"] or report["missing_answers"])
    return dict(report, date=rows[-1]["date"], stage="completed_paper_policy",
                lock_sha=sha, journal=digest(rows), audits=fingerprints,
                primary=primary, secondary=secondary, incomplete_coverage=limited)


def run(args, now):
    if now.tzinfo is None:
        raise ValueError("時刻にはタイムゾーンが必要です")
    now = now.astimezone(JST)
    folder = private_folder(args.out)
    for source in (args.home.resolve(), args.root.resolve()):
        if folder.is_relative_to(source) or source.is_relative_to(folder):
            raise ValueError("専用の出力先を日次資料・帳簿から分離してください")
    ledger = book.history(args.home, args.start)
    if not ledger:
        raise ValueError("日次確定記録がありません")
    plans, scores = folder/"plan", folder/"score"
    if plans.is_symlink() or scores.is_symlink():
        raise ValueError("計画と採点の保存先を専用フォルダ内にしてください")
    paths = list(plans.glob("*.json"))
    if args.action == "lock":
        if paths or args.sha or any(scores.glob("*.json")):
            raise ValueError("既存の研究の再固定はできません")
        data = plan(args, ledger[-1], now)
        path = save_once(plans, data["date"], data, indent=2)
        return dict(status="locked", first=data["days"][0], last=data["days"][-1],
                    sha=hashlib.sha256(path.read_bytes()).hexdigest())
    if len(paths) != 1 or not args.sha:
        raise ValueError("固定時の指紋と一致する計画が1件必要です")
    raw = paths[0].read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.sha.lower():
        raise ValueError("固定時の指紋と一致する計画が1件必要です")
    data = json.loads(raw, object_pairs_hook=unique)
    sealed = stamp(data["sealed_at"])
    index = next((i for i, r in enumerate(ledger) if r["date"] == paths[0].stem), None)
    if index is None or sealed > now or digest(plan(args, ledger[index], sealed)) != digest(data):
        raise ValueError("固定時の資料・条件・コードと一致しません")
    days = data["days"]
    rows = ledger[index+1:index+1+LENGTH]
    following = days[1:] + [data["after"]]
    for i, row in enumerate(rows):
        if (row["date"] != days[i] or row["next"] != following[i]
                or not book.moment(days[i], 15, 30) <= stamp(row["recorded"]) <= now):
            raise ValueError("対象営業日または確定時刻が不正です")
    ready = len(rows) == LENGTH
    if args.action == "check":
        return dict(status="ready" if ready else "waiting", recorded=len(rows), required=LENGTH,
                    first=days[0], last=days[-1])
    if args.action != "score" or not ready:
        raise ValueError("対象の全営業日が確定するまで採点できません")
    if any(p.stem != days[-1] for p in scores.glob("*.json")):
        raise ValueError("別の期間の採点が保存されています")
    result = evaluate(args, rows, args.sha.lower())
    if digest(book.history(args.home, args.start)[index+1:index+1+LENGTH]) != result["journal"]:
        raise ValueError("採点中に確定記録が変わりました")
    save_once(scores, days[-1], result, indent=2)
    return dict(status="scored", primary=result["primary"], incomplete_coverage=result["incomplete_coverage"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("lock", "check", "score"))
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--sha")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(args, datetime.now(JST)), ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, TypeError, KeyError, IndexError, OverflowError, Pending) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
