"""楽天マーケットスピードII RSS から書き出したCSVの読み込みと点検（段階0、毎日の運用用）。

本人のPC（Excel＋RSS）が、データ専用の非公開リポジトリに次のCSVを置く。形は docs/DATA_PULL.md を参照。
- daily/YYYY-MM-DD.csv     毎日の全銘柄の当日分（RssMarket）
- backfill/YYYY-MM-DD_hhnn_p0001.csv など  過去の日足のまとめ取り（RssChart）。最初の1回と、取り直しを頼んだ銘柄。
  ファイル名の先頭が取得日。15:30より前に取った分には、その日の足を入れない（PC側のマクロが外す）
- meta/codes.csv           対象銘柄の一覧（JPXの上場銘柄一覧から、プライム・スタンダード・グロースの内国株式）

列名（daily）: date,code,open,high,low,close,volume,value,prev_close
列名（backfill）: date,code,open,high,low,close,volume

分割の扱い【仮説・実機で確認する】：RSSの「前日終値」は分割の翌日に分割後の基準で出ると想定し、
手元の前日の終値と食い違ったら、その比を調整係数（J-Quants の AdjFactor と同じ向き）とみなす。
食い違った銘柄は「取り直し依頼」に載せ、PC側が過去の日足を取り直す。
手元の前日の足が直前の平日のものでない（PCを動かさなかった日や祝日をはさむ）ときは、比べない。
その場合は分割を見落とすおそれがあるので、定期的なまとめ取りで補う（残る制約）。

まとめ取りの値段は分割調整済みと想定して、そのまま正とする【未確認】。調整済みなら、分割より前の
「当時の実際の値段」（raw）も調整後の値段になる（株価の上限や株数の計算は直近の足で行うので影響は小さい見込み）。
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
from dataclasses import dataclass, field
from pathlib import Path

from .bars import Bar, _num, readjust

DAILY_COLUMNS = ("date", "code", "open", "high", "low", "close", "volume", "value", "prev_close")
BACKFILL_COLUMNS = ("date", "code", "open", "high", "low", "close", "volume")


def to5(code: str) -> str:
    """4桁（英字入りも含む）の銘柄コードを、J-Quantsと同じ5桁にする。"""
    code = str(code).strip()
    if code.endswith(".T"):
        code = code[:-2]
    return code + "0" if len(code) == 4 else code


@dataclass
class StoreReport:
    """読み込みの点検結果。止める理由（errors）と、確認すればよいこと（warnings）を分ける。"""
    days: list[str] = field(default_factory=list)
    codes: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    refetch: list[str] = field(default_factory=list)  # 過去の日足を取り直したい銘柄（5桁）


def _read_csv(path: Path, columns: tuple[str, ...]) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if rows:
        missing = [c for c in columns if c not in rows[0]]
        if missing:
            raise ValueError(f"{path.name}: 列が足りない {missing}")
    return rows


def _bar(row: dict, value_scale: float) -> Bar | None:
    o, h, l, c = (_num(row.get(k)) for k in ("open", "high", "low", "close"))
    if None in (o, h, l, c) or c <= 0:
        return None  # 売買なし・取得できなかった
    volume = _num(row.get("volume")) or 0.0
    value = _num(row.get("value"))
    value = value * value_scale if value is not None else c * volume
    return Bar(str(row["date"])[:10], to5(row["code"]), o, h, l, c, volume, value, o, h, l, c, volume)


def _is_stale(today: dict[str, Bar], prev: dict[str, Bar], ratio: float = 0.9) -> bool:
    """前の日と4本値・出来高がほぼ全部同じなら、休場日や更新前の値を取ったとみなす。"""
    common = [c for c in today if c in prev]
    if len(common) < 10:
        return False
    same = sum(1 for c in common
               if (today[c].o, today[c].h, today[c].l, today[c].c, today[c].volume)
               == (prev[c].o, prev[c].h, prev[c].l, prev[c].c, prev[c].volume))
    return same >= ratio * len(common)


def _no_weekday_between(a: str, b: str) -> bool:
    """a と b の間に平日がないか（祝日は分からないので平日として数える。祝日の翌日は比べない側に倒れる）。"""
    d, end = date.fromisoformat(a) + timedelta(days=1), date.fromisoformat(b)
    while d < end:
        if d.weekday() < 5:
            return False
        d += timedelta(days=1)
    return True


def load_store(root: str | Path, value_scale: float = 1.0, split_tolerance: float = 0.005,
               min_codes: int = 100) -> tuple[dict[str, list[Bar]], StoreReport]:
    """データ用リポジトリを読み、銘柄ごとの日付順の日足（調整後の値段つき）と点検結果を返す。

    value_scale: 売買代金の単位の補正（RSSの単位が千円なら1000）。東証3銘柄で千円を確認。円換算済みなら1。
    min_codes: 1日分の銘柄数がこれより少ない日は、取得の失敗とみなして使わない（研究用の仮の値）。
    """
    root = Path(root)
    rep = StoreReport()
    rows_by_key: dict[tuple[str, str], Bar] = {}

    # 1) まとめ取り（古い取得から順に。後から取ったものが同じ日付を上書きする）
    backfill_dates: dict[str, str] = {}  # 銘柄 → 最後にまとめ取りした日
    for path in sorted((root / "backfill").glob("*.csv")):
        for row in _read_csv(path, BACKFILL_COLUMNS):
            b = _bar(row, value_scale)
            if b is not None:
                rows_by_key[(b.code, b.date)] = b
                backfill_dates[b.code] = path.stem

    # まとめ取りの最後の足（最初の毎日の分の「前の日と同じ値か」の点検に使う）
    last_backfill: dict[str, Bar] = {}
    for (code, _), b in sorted(rows_by_key.items()):
        last_backfill[code] = b

    # 2) 毎日の分
    prev_day: dict[str, Bar] = {}
    prev_accepted: dict[str, str] = {}  # 毎日の分の日付 → その前に使った毎日の分の日付
    prev_close_rss: dict[tuple[str, str], float] = {}
    for path in sorted((root / "daily").glob("*.csv")):
        rows = _read_csv(path, DAILY_COLUMNS)
        today: dict[str, Bar] = {}
        for row in rows:
            b = _bar(row, value_scale)
            if b is None:
                continue
            if b.date != path.stem:
                rep.errors.append(f"{path.name}: 中の日付 {b.date} がファイル名と違う")
                break
            today[b.code] = b
            pc = _num(row.get("prev_close"))
            if pc:
                prev_close_rss[(b.code, b.date)] = pc
        else:
            if len(today) < min_codes:
                rep.errors.append(f"{path.name}: 取れた銘柄が {len(today)} 社しかない（取得の失敗とみなして使わない）")
                continue
            base = prev_day or {c: b for c, b in last_backfill.items() if b.date < path.stem}
            if _is_stale(today, base):
                rep.errors.append(f"{path.name}: 前の日とほぼ同じ値（休場日か、更新前の値）なので使わない")
                continue
            for b in today.values():
                # 同じ日付のまとめ取りがあれば、それより後に取った毎日の分を優先しない（まとめ取りは調整済みのため）
                key = (b.code, b.date)
                if key in rows_by_key and backfill_dates.get(b.code, "") >= b.date:
                    continue
                rows_by_key[key] = b
            prev_accepted[path.stem] = rep.days[-1] if rep.days else ""
            rep.days.append(path.stem)
            prev_day = today

    # 3) 銘柄ごとに並べ、前日終値の食い違いから調整係数を推定する
    by_code: dict[str, list[Bar]] = {}
    for b in rows_by_key.values():
        by_code.setdefault(b.code, []).append(b)
    out: dict[str, list[Bar]] = {}
    for code, series in by_code.items():
        series.sort(key=lambda b: b.date)
        fixed = []
        for i, b in enumerate(series):
            pc = prev_close_rss.get((code, b.date))
            before = prev_accepted.get(b.date)
            # 直前に使った毎日の分の日付と、手元の前の足の日付が一致するときだけ比べる。
            # 最初の毎日の分（before が ""）は、まとめ取りの最後の足と比べる。
            contiguous = (i > 0 and before is not None and (before == "" or series[i - 1].date == before)
                          and _no_weekday_between(series[i - 1].date, b.date))
            if i > 0 and pc and contiguous and series[i - 1].c > 0 and backfill_dates.get(code, "") < b.date:
                ratio = pc / series[i - 1].c
                if abs(ratio - 1) > split_tolerance:
                    b = Bar(b.date, b.code, b.o, b.h, b.l, b.c, b.volume, b.value,
                            b.ao, b.ah, b.al, b.ac, b.av, ratio)
                    rep.warnings.append(f"{code} {b.date}: 前日終値が手元と違う（比 {ratio:.4f}）。分割などとみなした")
                    rep.refetch.append(code)
            fixed.append(b)
        out[code] = readjust(fixed)
    rep.codes = len(out)
    rep.refetch = sorted(set(rep.refetch))
    return out, rep


def write_refetch_request(root: str | Path, codes: list[str]) -> Path:
    """取り直してほしい銘柄を requests/refetch.txt に書く（PC側のマクロが次の実行で読む）。4桁で書く。"""
    path = Path(root) / "requests" / "refetch.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [c[:-1] if len(c) == 5 and c.endswith("0") else c for c in codes]
    path.write_text("".join(f"{c}\n" for c in lines), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="RSSのCSV（データ用リポジトリ）を読み、点検結果を表示する")
    ap.add_argument("root", help="データ用リポジトリのフォルダ")
    ap.add_argument("--value-scale", type=float, default=1.0, help="売買代金の単位の補正（千円なら1000）")
    ap.add_argument("--write-refetch", action="store_true", help="取り直し依頼を requests/refetch.txt に書く")
    args = ap.parse_args(argv)
    by_code, rep = load_store(args.root, value_scale=args.value_scale)
    print(f"日数 {len(rep.days)}（最新 {rep.days[-1] if rep.days else 'なし'}）、銘柄 {rep.codes}")
    for e in rep.errors:
        print("エラー:", e)
    for w in rep.warnings:
        print("確認:", w)
    if args.write_refetch and rep.refetch:
        print("取り直し依頼:", write_refetch_request(args.root, rep.refetch))
    return 1 if rep.errors and not rep.days else 0


if __name__ == "__main__":
    raise SystemExit(main())
