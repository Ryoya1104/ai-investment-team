"""分割前後の月間四本値、当時の出来高と日数を別資料で点検する。"""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
import math
from pathlib import Path

from dividend_replay import source_url
from earnings_study import read
from swing.forward import digest, fingerprints
from weekly_review import history


def references(records, codes, sources):
    if not isinstance(records, list) or len(records) < 2:
        raise ValueError("異なる月の照合資料が必要です")
    result = {}
    used = set()
    for record in records:
        month = record["month"]
        if (date.fromisoformat(month + "-01").isoformat()[:7] != month or month in result
                or not isinstance(record["documents"], list)):
            raise ValueError("照合月の形式または重複を確認してください")
        rows = result[month] = {}
        for doc in record["documents"]:
            if not source_url(doc["source"]) or doc["sha256"] not in sources:
                raise ValueError("出典または照合資料の指紋が違います")
            if not isinstance(doc["rows"], list) or not doc["rows"]:
                raise ValueError("照合資料に明細が必要です")
            used.add(doc["sha256"])
            for row in doc["rows"]:
                code, count, volume = row["code"], row["days"], row["volume"]
                if code not in codes or code in rows:
                    raise ValueError("照合対象の重複または範囲外の銘柄です")
                if (type(count) is not int or not 1 <= count <= 31
                        or type(volume) is not int or volume < 1):
                    raise ValueError("値付日数と当時の出来高は正の整数で指定してください")
                if not isinstance(row["ohlc"], list):
                    raise ValueError("月間の四本値が必要です")
                o, h, low, c = row["ohlc"]
                if (any(type(x) not in (int, float) or not math.isfinite(x) for x in (o, h, low, c))
                        or not 0 < low <= min(o, c) <= max(o, c) <= h):
                    raise ValueError("照合資料の価格が不正です")
                rows[code] = row
        if rows.keys() != codes:
            raise ValueError("月間資料に不足する銘柄があります")
    if used != sources:
        raise ValueError("照合資料に使われていないファイルがあります")
    return result


def inspect(market, records, paths):
    if not market or any(not series for series in market.values()):
        raise ValueError("日足履歴が必要です")
    end = max(b.date for series in market.values() for b in series)
    stamps = fingerprints(market, end)
    files = {hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.stat().st_size}
    reference = references(records, market.keys(), files)
    months = sorted(reference)
    splits = [b.date[:7] for series in market.values() for b in series if b.factor != 1]
    if any(m in reference or not months[0] < m < months[-1] for m in splits):
        raise ValueError("各分割の前後に分割月以外の照合月が必要です")
    checks = {}
    differences = []
    for month in months:
        counts = checks[month] = dict(symbols=len(market), days=0, volume=0, ohlc=0)
        for code, series in sorted(market.items()):
            bars = [b for b in series if b.date[:7] == month]
            if not bars or any(not float(b.volume).is_integer() for b in bars):
                raise ValueError("照合月に日足がないか、当時の出来高が整数ではありません")
            row = reference[month][code]
            values = [bars[0].o, max(b.h for b in bars), min(b.l for b in bars), bars[-1].c]
            gap = max(abs(a - b) for a, b in zip(values, row["ohlc"], strict=True))
            # 分割倍率を掛け戻す浮動小数点の誤差だけを除く。呼値への丸めは行わない。
            flags = dict(days=len(bars) == row["days"], volume=sum(int(b.volume) for b in bars) == row["volume"],
                         ohlc=gap <= 1e-8)
            for field, same in flags.items():
                counts[field] += int(same)
            if not all(flags.values()):
                info = dict(month=month, code=code, fields=[k for k, same in flags.items() if not same])
                if not flags["ohlc"]:
                    info["max_price_gap"] = round(gap, 10)
                differences.append(info)
    return dict(date=end, data=digest(stamps), reference=digest(records), splits=len(splits),
                status="review" if differences else "matched", checks=checks, differences=differences)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--reference", type=Path, required=True)
    ap.add_argument("--source", type=Path, action="append", required=True)
    args = ap.parse_args(argv)
    try:
        result = inspect(history(args.root), read(args.reference)["months"], args.source)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(bool(result["differences"]))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
