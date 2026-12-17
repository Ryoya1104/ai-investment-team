"""当時の決算を匿名の補足にし、候補時点の事実と二つの仮定を分けて点検する。"""
from __future__ import annotations

from earnings_study import read
from swing.forward import digest
import team_financial_detail as quality
import team_input_windows as windows

KEY = "決算の補足"
NO_PAIR = "補足に比較なし"
OP = ("黒字から赤字", "赤字から黒字", "両期黒字", "両期赤字", "一方か両方がゼロ", NO_PAIR)
REVISIONS = ("引き上げ", "引き下げ", "据え置き", NO_PAIR)
CAUTION = ("警告あり", "補足に警告なし")
OPTIONS = {"営業実績の符号": OP, "通期の営業予想": REVISIONS, "通期の最終予想": REVISIONS, "別の期間で公表額に差": CAUTION}
PROMPT = ("決算の補足は当初と同じ資料の再確認。根拠に二重に数えず、当初の保留理由は残す。"
          "別の期間の公表額に差がある場合は原文確認が必要。期間をまたいで訂正額を移さない。"
          "営業と最終、既に発表した実績と会社予想を区別する。修正理由や持続性を想像しない。"
          "最後の決算4欄は仮定に左右されず、決算の補足だけから答える。"
          "営業実績の符号は前年同期から当期、予想は前回から今回への修正方向。"
          "数値を比べられないものや記載のないものは補足に比較なし。"
          "別の期間の金額差を明記した場合だけ警告あり。警告なしでも訂正がないとは断定できない。")
GUIDE = dict(options=OPTIONS, prompt=PROMPT, orders=False, changes_priority=False)


def enabled(args, path):
    requested = getattr(args, "financial_context", None)
    if not path.exists():
        return bool(requested)
    chosen = "financial_context" in read(path)
    if requested is not None and requested != chosen:
        raise ValueError("決算の補足の有無は検査開始後に変更できません")
    return chosen


def operating(pair):
    a, b = pair.get("prior"), pair.get("current")
    if a is None or b is None:
        return NO_PAIR
    if not a or not b:
        return OP[4]
    if a > 0:
        return OP[2] if b > 0 else OP[0]
    return OP[1] if b > 0 else OP[3]


def direction(pair):
    a, b = pair.get("prior"), pair.get("current")
    if a is None or b is None:
        return NO_PAIR
    return REVISIONS[0] if b > a else REVISIONS[1] if b < a else REVISIONS[2]


def expected(amounts):
    actual = amounts.get("actual", {})
    forecast = amounts.get("revision", {}).get("pairs", {})
    return dict(zip(OPTIONS, (operating(actual.get("pairs", {}).get("OP", {})),
                              direction(forecast.get("OP", {})), direction(forecast.get("NP", {})),
                              CAUTION[0] if actual.get("check") else CAUTION[1]), strict=True))


def attach(args, base, reference, data):
    day = reference["date"]
    mode = "supplement" if args.supplement else "live"
    snapshot, = windows.inspect(windows.root_dir(), [args.revised or args.input])["snapshots"]
    rows = reference["daily"][day]["rows"]
    companies = snapshot["companies"]
    if (snapshot["date"] != day or snapshot["latest"] or snapshot["source"] != base["source"]
            or base["date"] != day or base["mode"] != mode or reference["mode"] != mode
            or rows.keys() != companies.keys() or set(data) != {k for k, r in rows.items() if r["status"] == "compared"}
            or any(r["code"] != companies[k]["code"] or r["name"] != companies[k]["name"] for k, r in rows.items())):
        raise ValueError("補足と当初の会社・対象・時点が一致しません")
    saved, material = {}, {}
    for label, subject in data.items():
        facts = companies[label]["amounts"]
        saved[label] = dict(source=digest(facts), answers=expected(facts))
        material[label] = dict(subject, **{KEY: quality.phrases(facts)})
    return material, saved


def audit(material, saved, rounds):
    """4段階を繰り返しても同一企業。銘柄数、役ごとの判定、各回答を区別する。"""
    if saved.keys() != material.keys():
        raise ValueError("決算の対象が異なります")
    checks = {}
    for label, item in saved.items():
        rows = checks[label] = []
        for stage, actors in rounds.items():
            for actor, units in actors.items():
                row = units[label]
                expected_values = item["answers"]
                wrong = [f for f, value in expected_values.items() if row[f] != value]
                rows.append(dict(stage=stage, actor=actor, wrong=wrong))
    return checks
