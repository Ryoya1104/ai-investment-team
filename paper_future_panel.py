"""同じ選択用期間から複数の架空経路を作り、評価2期だけの費用後の差を並べる。"""
import argparse
import json
from statistics import median

import paper_series_rehearsal as rehearsal
from paper_weekly import same


LABELS = dict(value="3役−売買代金固定", single="3役−分析単独", rule="3役−AIなし",
              agreement="一致条件−3役")


REASONS = dict(both_empty="双方無約定", lead_empty="3役のみ無約定", control_empty="対照のみ無約定",
               identical_fills="同一約定", compared="異なる約定")


VETO_LABELS = dict(earnings="決算予定で除外", policy="選択方式で対象外", holding="保有中",
                   other_order="別会社の仮注文", no_order="仮注文なし", pending="判定待ち",
                   unfilled="未成立", gap_cancelled="寄り付き取消", open="期末保有", closed="決済")


def distribution(values):
    return dict(minimum=min(values), median=median(values), maximum=max(values),
                positive=sum(v > 0 for v in values), negative=sum(v < 0 for v in values),
                tied=values.count(0))


def paired(totals, weekly):
    net = totals["total"]
    charge = totals.get("ai_difference", 0)
    same(weekly["gross"] - weekly["fee_delta"] - charge, net)
    same(sum(row["net"] for row in weekly["weeks"].values()) - charge, net)
    worst = min(row["net"] for row in weekly["weeks"].values())
    return dict(net=net, comparable=totals["comparable"], gross=weekly["gross"],
                fee_delta=weekly["fee_delta"], ai_difference=charge,
                worst_weeks={day: row for day, row in weekly["weeks"].items() if row["net"] == worst < 0})


def scenario(seed, result):
    fixed = result["precommitted"]
    tests = fixed["tests"]
    weekly = result["weekly"]
    trial = weekly["agreement"]
    if (result["attention"] or result["model_calls"] or result["future_seeds"] != [2*seed, 2*seed+1]
            or fixed["stage"] != "precommitted" or trial["stage"] != "precommitted"
            or len(tests) != 2 or [t["source"] for t in tests] != [p["source"] for p in result["periods"][1:]]):
        raise ValueError("評価期の固定・再現を確認してください")
    rate = str(result["costs"]["fee_bps"])
    comparisons = dict(value=paired(fixed["robustness"]["value"]["rates"][rate], weekly["selected_vs_value"]),
                       agreement=paired(trial["comparison"], trial))
    for arm in ("single", "rule"):
        comparisons[arm] = paired(fixed["ai"][arm], weekly["selected_ai"][arm])
    same(sum(t["net_yen"] for t in tests), fixed["net_yen"])
    same(trial["net_yen"] - fixed["net_yen"], comparisons["agreement"]["net"])
    return dict(seed=seed, periods=result["evaluation_details"], policies=[t["policy"] for t in tests], net=fixed["net_yen"],
                worst_period_drawdown_pct=fixed["worst_period_drawdown_pct"], comparisons=comparisons)


def summarize(rows):
    # 同一経路の差額を先に確定する。口座別の中央値を引かず、保留経路も除かない。
    comparisons = {}
    for name in LABELS:
        gaps = [r["comparisons"][name] for r in rows]
        held = [r["seed"] for r, g in zip(rows, gaps) if not g["comparable"]]
        comparisons[name] = dict(distribution([g["net"] for g in gaps]), held_seeds=held)
    return dict(net=distribution([r["net"] for r in rows]), comparisons=comparisons)


def run(seeds, *, veto_t4=False):
    if len(seeds) < 2 or len(set(seeds)) != len(seeds) or any(type(s) is not int or s < 0 for s in seeds):
        raise ValueError("異なる非負整数の乱数種を2つ以上指定してください")
    rows = []
    baseline = None
    for seed in seeds:
        result = rehearsal.run(future_seed=seed, veto_t4=veto_t4)
        row = scenario(seed, result)
        # 保存記録の指紋には処理秒数が入る。各実行で照合済みの成績と生成前の日足を比較する。
        training = {k: v for k, v in result["periods"][0].items() if k != "source"}
        shared = (result["costs"], result["training_market"], training, row["policies"][0])
        if veto_t4:
            counts = result["t4_vetoes"]
            if len(counts) != 3 or any(type(n) is not int or n < 0 for n in counts):
                raise ValueError("期別の反証回数が不正です")
            shared += (counts[0],)
            row["t4_vetoes"] = counts[1:]
            row["veto_events"] = result["veto_events"]
            if len(row["veto_events"]) != sum(counts[1:]):
                raise ValueError("反証と評価期の件数が一致しません")
        if baseline is not None and shared != baseline:
            raise ValueError("選択用期間・初回選択・費用が一致しません")
        baseline = shared
        rows.append(row)
    data = dict(stage="synthetic", model_calls=0, costs=baseline[0], scenarios=rows, **summarize(rows))
    if veto_t4:
        data.update(condition="veto_t4", training_vetoes=baseline[-1])
    return data


def order_text(entry):
    net = entry["rule_net"]
    amount = "" if net is None else f'（売買費用込み {net:+,.2f}円）'
    return VETO_LABELS[entry["reason"]] + amount


def render(data):
    policies = {"switch": "相場切替", "value": "売買代金"}
    net = data["net"]
    lines = ["架空試験・定型応答のみ。各経路の評価2期は毎期資金を初期化。比較保留も集計に含む。",
             f'片道{data["costs"]["fee_bps"]}bp　選択した3役の費用後損益　中央値 {net["median"]:+,.2f}円'
             f'　黒字{net["positive"]}・赤字{net["negative"]}・同額{net["tied"]}経路',
             "差は左側から右側を引いた額。売買費用差は正なら費用増。期間AI費は週に配賦しない。"]
    if data.get("condition") == "veto_t4":
        lines.append(f'75日線が20日前より低いとき重大な反証。選択期は延べ{data["training_vetoes"]}社。'
                     '反証数は条件で絞る前の日次審査分。')
    for row in data["scenarios"]:
        lines.append(f'乱数種 {row["seed"]}　選択 {" → ".join(policies[p] for p in row["policies"])}　費用後 {row["net"]:+,.2f}円'
                     f'　最大下落率（期別最大） {row["worst_period_drawdown_pct"]:.3f}%')
        for number, period in enumerate(row["periods"], 2):
            if "t4_vetoes" in row:
                lines.append(f'  第{number}期　重大 T4 延べ{row["t4_vetoes"][number-2]}社')
            fills = period["fills"]
            lines.append(f'  第{number}期　買付約定 3役{fills["lead"]}・分析単独{fills["single"]}・AIなし{fills["rule"]}件'
                         f'　3役の売買費用控除後 {period["before_ai"]:+,.2f}円 → AI費控除後 {period["net"]:+,.2f}円')
            for arm, gap in period["ai"].items():
                note = "　マイナス差は期間AI費のみ" if gap["loss_only_from_ai"] else ""
                lines.append(f'    {LABELS[arm]}　{REASONS[gap["reason"]]}　AI費控除前の差 {gap["before_ai"]:+,.2f}円'
                             f' → 控除後の差 {gap["net"]:+,.2f}円{note}')
            for rate, item in period.get("earnings_comparison", {}).items():
                note = "" if item["comparable"] else "　比較保留"
                lines.append(f'    事後検算 {rate}bp　3役−AIなし（AI費込み）　決算見送り前 {item["original"]["net"]:+,.2f}円'
                             f' → 見送り後 {item["filtered"]["net"]:+,.2f}円　差の変化 {item["change"]:+,.2f}円{note}')
        for event in row.get("veto_events", []):
            lines.append(f'  反証 {event["week"]} {event["day"]} {event["label"]}　AIなしでの扱い')
            for rate, entry in event["rates"].items():
                lines.append(f'    {rate}bp　決算見送り前 {order_text(entry["before"])} → 見送り後 {order_text(entry)}')
        for key, label in LABELS.items():
            gap = row["comparisons"][key]
            note = "" if gap["comparable"] else "　比較保留"
            lines.append(f'  {label}　差 {gap["net"]:+,.2f}円　売買費用差 {gap["fee_delta"]:+,.2f}円'
                         f'　期間AI費差 {gap["ai_difference"]:+,.2f}円{note}')
            for week, item in gap["worst_weeks"].items():
                lines.append(f'    最小寄与 {week}　{item["net"]:+,.2f}円　追加損失 {item["added_loss"]:+,.2f}円'
                             f'　見送り利益 {item["missed_profit"]:+,.2f}円　未決済差 {item["open_delta"]:+,.2f}円')
    for key, label in LABELS.items():
        item = data["comparisons"][key]
        lines.append(f'{label}　経路内の差の中央値 {item["median"]:+,.2f}円'
                     f'　範囲 {item["minimum"]:+,.2f} ～ {item["maximum"]:+,.2f}円'
                     f'　比較保留 {len(item["held_seeds"])}/{len(data["scenarios"])}')
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", action="append", type=int, required=True)
    parser.add_argument("--veto-t4", action="store_true", help="75日線が20日前より低いときに重大とする定型反証")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = run(args.seed, veto_t4=args.veto_t4)
        print(json.dumps(data, allow_nan=False, ensure_ascii=False) if args.json else render(data))
    except (ValueError, KeyError, OSError, TypeError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
