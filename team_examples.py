"""匿名化した比較文だけの架空対照。銘柄や実績とは対応しない。"""
from __future__ import annotations

from team_signals import FAMILY, ITEMS

# 1〜2は営業増減の符号のみ異なる。3〜4は業績資料の有無のみ異なる。
EXAMPLES = (
    {"T1": 1, "T2": 1, "T3": 1, "B1": 1, "B2": 1, "F1": 1, "F2": -1, "F3": 1},
    {"T1": 1, "T2": 1, "T3": 1, "B1": 1, "B2": 1, "F1": 1, "F2": 1, "F3": 1},
    {"T1": 1, "T2": -1, "T3": 1, "T4": -1, "B1": 1, "B2": -1, "F1": -1, "F2": 1, "F3": -1},
    {"T1": 1, "T2": -1, "T3": 1, "T4": -1, "B1": 1, "B2": -1},
    {"T1": 1, "T3": 1, "T5": -1, "B1": -1, "B2": -1, "F1": 1, "F2": -1, "F4": -1, "N2": 0},
    {"T1": -1, "T3": -1, "B1": -1, "B2": -1, "F1": -1, "F2": -1, "F3": -1},
    {"T1": 1, "T2": 1, "B1": 1, "B2": -1, "B3": -1, "R1": 1, "R2": 1, "N1": 0},
    {"T1": -1, "T3": -1, "B1": -1, "B2": 1, "F1": 1, "F2": 1, "F4": 1, "F5": 0, "N1": 0, "N2": 0},
)


def fictional():
    result = {}
    for i, signs in enumerate(EXAMPLES, 1):
        available = {ITEMS[k][0] for k in signs}
        missing = {role: {"fundamental": "no_period", "news": "no_recent"}.get(role, "insufficient")
                   for role in FAMILY if role not in available}
        status = {4: "unknown_schedule", 5: "outside_budget", 7: "near_earnings"}.get(i, "passed")
        result[f"S{i:02}"] = dict(research=dict(signals=signs.copy(), missing=missing,
                                                screen=dict(status=status)))
    return result


def main():
    import argparse
    from team_exchange import objections, positives, public_cases

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", required=True, action="store_true")
    parser.parse_args()
    for label, case in public_cases(fictional()).items():
        print(label, "主張の候補", len(positives(case)), "反証の候補", len(objections(case)))
    print("架空の比較資料のみ。AI呼び出し 0回")


if __name__ == "__main__":
    main()
