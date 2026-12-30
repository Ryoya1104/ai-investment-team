"""架空5社＋ETFと定型回答だけで20営業日を2〜3期間、夜間の障害から週別検算まで試す。"""
import argparse
from dataclasses import asdict
from datetime import timedelta
import json
import random
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cloud_preview
import light_schedule
import paper_book as book
import paper_daily
import paper_dashboard
import paper_policy_agreement as agreement
import paper_policy_forward as forward
import paper_policy_health as health
import paper_policy_holdout as holdout
import paper_policy_monitor as monitor
import paper_policy_protocol as protocol
import paper_policy_series as series
import paper_veto_audit
from paper_policy_summary import render
from paper_weekly import same
from swing.forward import digest
from swing.synthetic import business_dates, make_market, make_series


class Market(cloud_preview.Fixture):
    def __init__(self, *, length=170, codes=("10140", "10840", "10910", "11260", "12030")):
        super().__init__()
        # 固定乱数のうち、保有、未成立、最終日注文を含む5社と比較ETFだけを残す。
        market = make_market(30, length, seed=5)
        self.market = {c: market[c] for c in (*codes, "13060")}
        self.dates = {b.date: i for i, b in enumerate(self.market["13060"])}

    def announcements(self):
        current, _, prior = super().announcements()
        return [dict(row, Code=code, DiscNo=code+row["DiscDate"].replace("-", ""))
                for code in self.market if code != "13060" for row in (current, prior)]


def respond(model, job, *, veto_t4=False):
    reply = {}
    for label, options in job["schema"]["properties"].items():
        values = options["enum"]
        if veto_t4 and job["name"] == "challenge" and "重大 T4" in values:
            reply[label] = "重大 T4"
            continue
        reply[label] = next((v for v in values if job["name"] == "lead" and v.startswith("候補 ")), values[0])
    return dict(text=json.dumps(reply), ms=1, reported_model=None,
                input_tokens=10, output_tokens=1, cached_input_tokens=0)


def split_response(model, job):
    """当日の選択肢だけを使い、採否が異なる例を作る。実モデルの代用評価には使わない。"""
    preferred = {"analysis": "候補 T2", "challenge": "重大 T3", "lead": "候補 T1"}
    fallback = {"analysis": "保留", "challenge": "該当なし", "lead": "保留"}
    role = job["name"]
    reply = {}
    for label, options in job["schema"]["properties"].items():
        values = options["enum"]
        answer = preferred[role] if preferred[role] in values else fallback[role]
        if answer not in values:
            raise ValueError("定型回答が選択肢にありません")
        reply[label] = answer
    return dict(text=json.dumps(reply), ms=1, reported_model=None,
                input_tokens=10, output_tokens=1, cached_input_tokens=0)


class TwoPeriods(Market):
    def __init__(self):
        super().__init__(length=190, codes=("10630", "11960", "11400", "11610", "12030"))

    def extend(self, seed=6):
        # 既存の期間は作り直さず、最終終値から架空の20営業日を追加する。
        rng = random.Random(seed)
        future = business_dates(self.market["13060"][-1].date, 21)[1:]
        for code, bars in self.market.items():
            benchmark = code == "13060"
            bars.extend(make_series(code, future, bars[-1].c, 0.0003 if benchmark else 0,
                                    0.01 if benchmark else 0.02, rng,
                                    volume=1_000_000 if benchmark else 200_000))
        self.dates = {b.date: i for i, b in enumerate(self.market["13060"])}

    def _get(self, path, params):
        rows = super()._get(path, params)
        if path == "/fins/earnings-date" and int(params["code"]) % 3 == 0:
            rows[0]["SchDate"] = (self.now.date() + timedelta(days=5)).isoformat()
        return rows


def initial_market(seed):
    api = TwoPeriods()
    if seed is not None:
        if type(seed) is not int or seed < 0:
            raise ValueError("架空試験の乱数種は0以上の整数で指定してください")
        # 通常試験と同じ選択用の20日だけを残し、既知の第2期は使用しない。
        api.market = {code: bars[:-20] for code, bars in api.market.items()}
        api.dates = {b.date: i for i, b in enumerate(api.market["13060"])}
    return api


def add_period(api, days, i, seed, choice, registration):
    # 評価開始前の2種類の登録が完了するまで次期の値動きを作らない。
    if any(r["status"] != "locked" or (r["first"], r["last"]) != (days[i+1], days[i+20])
           for r in (choice, registration)):
        raise ValueError("次期の方式または一致条件の固定が未完了です")
    if any(bars[-1].date != days[i] for bars in api.market.values()):
        raise ValueError("架空資料の末日が方式選択の基準日と一致しません")
    api.extend(seed)
    if any([bar.date for bar in bars[-20:]] != days[i+1:i+21] for bars in api.market.values()):
        raise ValueError("生成した架空資料の営業日が異なります")


def night(args, api, i):
    def job(factory, moment):
        return light_schedule.job(args.root, factory=factory, clock=lambda: moment,
                                  first=moment.date(), min_stocks=5)

    early = book.moment(api.day, 20, 30)
    if i == 3:
        # 起動は記録し、終了記録の確定だけを中断する。
        original = light_schedule.save_once

        def interrupt(folder, day, data, **options):
            if "finished" in data:
                raise InterruptedError
            return original(folder, day, data, **options)

        with patch.object(light_schedule, "save_once", interrupt):
            try:
                job(Mock(side_effect=OSError), early)
            except InterruptedError:
                pass
            else:
                raise AssertionError("終了記録の中断を再現できません")
    if i in (21, 41) and job(Mock(side_effect=OSError), early)["status"] != "error":
        raise AssertionError("夜間取得の失敗を再現できません")
    if job(lambda: api, api.now)["status"] != "ok":
        raise AssertionError("夜間記録を確定できません")


def check_deadline(args, day, following):
    for at, due in ((book.moment(following, 8, 59), False), (book.moment(following, 9), True)):
        data = monitor.inspect(args, at)
        state = data["health"]
        if (data["attention"] != due or data["stage"] != "waiting" or "analysis" in data
                or state["runs"][day]["state"] != "recovered"
                or state["overdue"] != ([day] if due else [])
                or (not due and state["waiting"]["day"] != day)):
            raise AssertionError("取得の復旧と日次確定の期限を区別できません")


def evaluation_details(studies, result):
    """検証済みの評価期だけを読み、無約定と同一約定を費用差から区別する。"""
    fixed = result["precommitted"]
    rate = str(result["costs"]["fee_bps"])
    periods = []
    for index, ((folder, _, _), test) in enumerate(zip(studies[1:], fixed["tests"], strict=True)):
        saved = protocol.read(folder/"scenario-score"/(test["last"]+".json"))
        if digest(saved) != test["source"]:
            raise ValueError("評価期の採点記録が異なります")
        group = saved["report"]["rates"][rate]
        policy = test["policy"]
        accounts = group["filtered"]["accounts"][policy]
        lead = accounts["lead"]
        same(lead["net_yen"], test["net_yen"])
        fills = {arm: row["trades"] + int(row["active"]) for arm, row in group["effect"][policy].items()}
        for arm, count in fills.items():
            if not count:
                same(accounts[arm]["net_yen"], -accounts[arm]["ai_yen"])
        gaps = {}
        for arm in ("single", "rule"):
            comparison = fixed["ai"][arm]
            delta = comparison["deltas"][index]
            status = comparison["statuses"][index]
            same(lead["net_yen"] - accounts[arm]["net_yen"], delta)
            charge = lead["ai_yen"] - accounts[arm]["ai_yen"]
            gaps[arm] = explain_gap(status, fills["lead"], fills[arm], delta, charge)
        overlap = {k: paper_veto_audit.earnings_comparison(v, policy)
                   for k, v in saved["report"]["rates"].items()} if "t4_vetoes" in result else {}
        periods.append(dict(first=test["first"], last=test["last"], fills=fills, ai=gaps,
                            net=lead["net_yen"], before_ai=round(lead["net_yen"] + lead["ai_yen"], 5)))
        if overlap:
            periods[-1]["earnings_comparison"] = overlap
    return periods


def explain_gap(status, lead, other, delta, charge):
    # 両側無約定か同じ約定の場合だけ、差を期間AI費だけに帰属できる。
    if status == "no_fills" and not (lead and other):
        reason = "both_empty"
        if lead or other:
            reason = "control_empty" if lead else "lead_empty"
    elif status == "identical_fills" and lead == other and lead:
        reason = status
    elif status == "compared" and lead and other:
        reason = status
    else:
        raise ValueError("約定件数と比較結果が一致しません")
    unchanged = reason in ("both_empty", "identical_fills")
    if unchanged:
        same(delta, -charge)
    return dict(reason=reason, net=delta, ai_difference=charge, before_ai=round(delta + charge, 5),
                loss_only_from_ai=unchanged and delta < 0)


def veto_counts(home, ledger, periods):
    """日次の審査記録を再読する。期初直前の基準日は含めない。"""
    counts = []
    for period in periods:
        rows = [r for r in ledger if period["first"] <= r["date"] <= period["last"]]
        if len(rows) != forward.LENGTH:
            raise ValueError("反証を検査する日数が異なります")
        count = 0
        for row in rows:
            review = paper_dashboard.discussion(home, row)
            if review is None:
                continue
            for decision in review["rows"].values():
                if decision["反証"]["評価"] == "重大":
                    if decision["反証"]["根拠"] != "T4" or decision["統括"]["評価"] == "候補":
                        raise ValueError("定型の反証と統括の判断が一致しません")
                    count += 1
        counts.append(count)
    return counts


def run(*, late=False, precommit=False, chain=False, register=False, future_seed=None, split_roles=False,
        veto_t4=False):
    if veto_t4 and future_seed is None:
        raise ValueError("T4反証試験には架空の乱数種が必要です")
    if split_roles and (late or precommit or chain or register or future_seed is not None):
        raise ValueError("役別の定型回答は回答不足を検査する独立試験です")
    register = register or future_seed is not None
    chain = chain or register
    precommit = precommit or chain
    if late and precommit:
        raise ValueError("期限超過試験は単独で指定してください")
    with TemporaryDirectory() as folder:
        base = Path(folder)
        api = initial_market(future_seed)
        requests = []
        gaps = {}
        days = list(api.dates)[149:]
        if future_seed is not None:
            training_market = digest({code: [asdict(bar) for bar in bars] for code, bars in api.market.items()})
            days.extend(business_dates(days[-1], 41)[1:])
        elif chain:
            api.extend()
            days = list(api.dates)[149:]
        args = SimpleNamespace(home=base/"paper", root=base/"light", start=days[0], study=[],
                               fee_bps=10, single_yen=30, lead_yen=100, replay_weeks=True, runs=True,
                               without_recovery=True, walk_forward=True, no_replacement=chain, agreement=chain)

        def answer(model, job):
            return split_response(model, job) if split_roles else respond(model, job, veto_t4=veto_t4)

        runner = Mock(side_effect=answer)
        login = Mock(return_value=("fixture", runner))

        def process():
            return paper_daily.process(args.root, args.home, args.start, now=lambda: api.now,
                                       login=login, client=lambda: api)[0]

        for i, day in enumerate(days):
            api.day = day
            api.now = book.moment(day, 21)
            night(args, api, i)
            delayed = late and i == 21
            if delayed:
                # 取得は当夜に復旧したが、日次確定は次の寄り付きまで起動しない。
                check_deadline(args, day, days[i+1])
                api.now = book.moment(days[i+1], 9)
                login.side_effect = AssertionError("期限後に再依頼")
            with patch("team_session.datetime") as clock:
                clock.now.return_value = api.now
                if i == 3:
                    with patch.object(paper_daily, "commit", side_effect=InterruptedError):
                        try:
                            process()
                        except InterruptedError:
                            if runner.call_count != 3:
                                raise AssertionError("3回答の保存前に中断しました")
                        else:
                            raise AssertionError("確定直前の中断を再現できません")
                    login.side_effect = AssertionError("再開時に再依頼")
                ledger = process()
            if delayed:
                row = ledger[-1]
                if (row["date"] != day or row["recorded"] != api.now.isoformat()
                        or row["calls"] or row["order"] or row["firms"]
                        or any(r["order"] for r in row["alternatives"].values())
                        or process() != ledger):
                    raise AssertionError("期限超過日の新規なし・再起動時の一意性を確認できません")
            login.side_effect = None
            if len(ledger) != i+1 or runner.call_count != sum(row["calls"] for row in ledger):
                raise AssertionError("確定日数か定型回答数が一致しません")
            if i and i % 20 == 0:
                state = health.inspect(args, api.now)
                if split_roles:
                    gaps.update(monitor.answer_context(args, state))
                failed = 3 if i == 20 else i-19
                if state["runs"][days[failed]] != dict(attempts=2, incomplete=int(i == 20),
                                                       errors=int(i > 20), state="recovered"):
                    raise AssertionError("未完了と取得エラーを区別できません")
                args.action = "score"
                forward.run(args, api.now)
                protocol.run(args, api.now)
            if i % 20 == 0 and i < len(days)-1:
                args.out = base/f"study-{i}"
                args.action, args.sha = "lock", None
                args.sha = forward.run(args, api.now)["sha"]
                args.receipt = protocol.run(args, api.now)["receipt"]
                args.study.append((args.out, args.sha, args.receipt))
                if precommit and i:
                    request = SimpleNamespace(root=args.root, home=args.home, start=args.start,
                                              study=args.study[-2:], action="lock", seal=None)
                    locked = holdout.run(request, lambda: api.now)
                    requests.append(request)
                    args.seal = [*getattr(args, "seal", []), locked["seal"]]
                    request.action, request.seal = "check", locked["seal"]
                    if register:
                        saved = agreement.lock(request, lambda: api.now)
                        args.agreement_seal = [*getattr(args, "agreement_seal", []), saved["agreement_seal"]]
                        if future_seed is not None:
                            add_period(api, days, i, 2*future_seed + len(requests)-1, locked, saved)
                    elif holdout.run(request, lambda: api.now)["status"] != "waiting":
                        raise AssertionError("次期開始前に待機していません")

        result = series.review(args, api.now)
        expected = [1, 1, 1] if chain else [1, 1]
        attention = [days[21]] if late else []
        if split_roles:
            if not gaps or any(row["reason"] != "both_occupied" for row in gaps.values()):
                raise AssertionError("両仮口座の保有時に起きる回答不足を再現できません")
            attention = [p["first"] for p in result["periods"] if p["missing_answers"]]
            if not attention or result["walk_forward"] is not None or result["filtered_switch"]["comparable"]:
                raise AssertionError("回答不足時に方式比較を保留できません")
            result["answer_context"] = gaps
        if result["attention"] != attention or [p["recovered"] for p in result["periods"]] != expected:
            raise AssertionError("各期間1日の復旧を確認できません")
        if late and (result["periods"][1]["expired"] != 1 or result["filtered_switch"]["comparable"]
                     or result["weekly"]["without_recovery"] is not None):
            raise AssertionError("期限後確定時に比較を保留できません")
        if precommit:
            verified = []
            for request, test in zip(requests, result["walk_forward"]["tests"], strict=True):
                request.action = "verify"
                item = holdout.run(request, lambda: api.now)
                if item["result"] != test:
                    raise AssertionError("事前固定した判断と事後の再生が一致しません")
                verified.append(item)
            result["holdout"] = verified[0]
            if chain:
                result["holdouts"] = verified
        if future_seed is not None:
            if veto_t4:
                result["t4_vetoes"] = veto_counts(args.home, ledger, result["periods"])
                result["veto_events"] = paper_veto_audit.audit(args, api.now, result)
            result["evaluation_details"] = evaluation_details(args.study, result)
            result["training_market"] = training_market
            result["future_seeds"] = [2*future_seed, 2*future_seed+1]
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--precommit", action="store_true", help="第2期の方式を第1期の両採点直後に固定")
    mode.add_argument("--chain", action="store_true", help="第2期・第3期の方式を順次固定し両期を評価")
    mode.add_argument("--agreement-chain", action="store_true", help="各評価期の開始前に方式と一致条件を順次固定")
    mode.add_argument("--future-seed", type=int, help="方式と一致条件の固定後に評価2期の架空日足を順次生成")
    mode.add_argument("--late", action="store_true", help="取得復旧後の日次処理を翌営業日9時に遅らせる")
    mode.add_argument("--split-roles", action="store_true", help="役別の定型応答で両仮口座の保有と回答不足を検査")
    args = parser.parse_args()
    if args.future_seed is not None and args.future_seed < 0:
        parser.error("乱数種は0以上の整数です")
    print("架空の障害試験・定型回答のみ。実測ではありません。")
    result = run(late=args.late, precommit=args.precommit, chain=args.chain, register=args.agreement_chain,
                 future_seed=args.future_seed, split_roles=args.split_roles)
    if args.split_roles:
        print("役別の定型回答　分析は候補 T2、反証は重大 T3、統括は候補 T1 が選択可能な場合のみ")
        print("両仮口座の保有中に回答不足　" + "、".join(result["answer_context"]))
        print("方式選択は保留。追加の依頼なし。")
    if "future_seeds" in result:
        print("方式と一致条件の固定後に生成　第2期・第3期の乱数種", *result["future_seeds"])
    print(render(result))
    if args.precommit:
        print("第2期の事前固定と両採点後の検算が一致")
    if args.chain or args.agreement_chain or args.future_seed is not None:
        print("第2期と第3期の事前固定と両採点後の検算が一致")
