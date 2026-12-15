"""調整済みチャートの分割設定を独立した四半期別資料と照合する。"""
from __future__ import annotations

import argparse
import csv
from datetime import date
import json
import math
from pathlib import Path
import re
import shutil
import tempfile

from dividend_replay import source_url
from earnings_study import read
from swing.backtest import BENCHMARK_CODE
from swing.forward import digest, fingerprints
from weekly_review import history


def quarter(day):
    d = date.fromisoformat(day)
    return f"{d.year}-Q{1 + (d.month - 1) // 3}"


def expected_events(ref, days, codes):
    if (ref["start"] != days[0] or ref["end"] != days[-1]
            or not isinstance(ref["symbols"], list) or sorted(ref["symbols"]) != sorted(codes)):
        raise ValueError("照合資料の期間または対象銘柄が一致しません")
    required = {quarter(d) for d in days}
    events = {}
    for doc in ref["quarters"]:
        key = doc["quarter"]
        if (key not in required or not source_url(doc["source"])
                or not re.fullmatch("[0-9a-f]{64}", doc["sha256"]) or not isinstance(doc["events"], list)):
            raise ValueError("四半期の重複・範囲外・出典を確認してください")
        required.remove(key)
        for row in doc["events"]:
            code, day, ratio = row["code"], row["ex_date"], row["ratio"]
            if (code not in codes or day not in days or quarter(day) != key or (code, day) in events
                    or type(ratio) not in (float, int) or not math.isfinite(ratio) or ratio <= 0 or ratio == 1):
                raise ValueError("分割対象・権利落ち日・比率または重複を確認してください")
            events[code, day] = ratio
    if required:
        raise ValueError("照合していない四半期があります")
    return events


def inspect(market, ref):
    days = [b.date for b in market[BENCHMARK_CODE]]
    if not days or any(not s or s[-1].date != days[-1] for s in market.values()):
        raise ValueError("銘柄間で期間が一致しません")
    stamp = digest(fingerprints(market, days[-1]))
    expected = expected_events(ref, days, market.keys())
    found = {(c, b.date): 1 / b.factor for c, series in market.items() for b in series if b.factor != 1}
    differences = []
    for key in sorted(expected.keys() | found.keys()):
        if key not in found:
            reason = "missing"
        elif key not in expected:
            reason = "extra"
        elif not math.isclose(found[key], expected[key], rel_tol=1e-12):
            reason = "ratio"
        else:
            continue
        differences.append(dict(code=key[0], ex_date=key[1], reason=reason,
                                observed=found.get(key), expected=expected.get(key)))
    return dict(date=days[-1], start=days[0], symbols=len(market), sessions=len(days),
                data=stamp, reference=digest(ref), expected=len(expected), observed=len(found),
                differences=differences), expected


def adjusted_match(before, after):
    return before.keys() == after.keys() and all(
        len(before[c]) == len(after[c]) and all(
            old.date == new.date and old.volume == new.volume and
            all(math.isclose(getattr(old, k), getattr(new, k), rel_tol=1e-12) for k in ("ao", "ah", "al", "ac"))
            for old, new in zip(before[c], after[c]))
        for c in before)


def audit(root, ref, copy_to=None):
    market = history(root)
    report, expected = inspect(market, ref)
    if copy_to is None:
        return report
    if (copy_to.exists() or copy_to.is_symlink() or copy_to.resolve().is_relative_to(root.resolve())):
        raise ValueError("コピー先には元のフォルダ外の新しい場所が必要です")
    copy_to.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=copy_to.parent) as td:
        staging = Path(td) / "study"
        backfill = staging / "backfill"
        backfill.mkdir(parents=True)
        for src in (root / "backfill").glob("*.csv"):
            shutil.copyfile(src, backfill / src.name)
        if expected:
            with (staging / "splits.csv").open("x", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["code", "ex_date", "ratio"])
                for (code, day), ratio in sorted(expected.items()):
                    writer.writerow([code, day, ratio])
        corrected = history(staging)
        updated, _ = inspect(corrected, ref)
        if updated["differences"] or not adjusted_match(market, corrected):
            raise ValueError("分割の再検査または調整後価格の照合に失敗しました")
        report["verified_copy"] = updated["data"]
        staging.rename(copy_to)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--copy-to", type=Path)
    args = parser.parse_args(argv)
    try:
        result = audit(args.root, read(args.reference), args.copy_to)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(bool(result["differences"]))
    except (ValueError, KeyError, TypeError, OSError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
