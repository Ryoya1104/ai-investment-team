"""研究用のLight資料と仮条件を端末で固定する。通信・モデル呼び出し・発注なし。"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

from earnings_study import read
import light_review
import light_team_check
import team_notes
from light_windows import root_dir
from swing.forward import JST, digest
from swing.record_store import save_once
from team_review import Budget


def private_folder(folder):
    path = folder.resolve()
    if path.is_relative_to(Path(__file__).resolve().parent) or any(
            (parent / ".git").exists() for parent in (path, *path.parents)):
        raise ValueError("保存先はリポジトリ外の非共有フォルダにしてください")
    return path


def freeze(root, out, budget, day):
    folder = private_folder(out)
    run, days = light_review.history(root)
    if not days or not run or days[0]["day"] != day:
        raise ValueError("指定日と最新の日次資料が異なります")
    existing = folder / "inputs" / f"{day}.json"
    version = load(existing)["version"] if existing.exists() else 4
    record = assemble(root, run, budget, day, version)
    return save_once(folder / "inputs", day, dict(record, checksum=digest(record)), indent=2)


def assemble(root, run, budget, day, version, *, archived=False):
    data = light_team_check.inspect(root, run, day, budget=budget, archived=archived)
    if datetime.fromisoformat(data["cutoff"]) > datetime.now(JST):
        raise ValueError("照合時点が未来です")
    if version >= 4 and any("F5" in v["research"]["signals"] for v in data["rows"].values()):
        restored = team_notes.restore(root, data)
        data["filing_notes"] = {k: v["notes"] for k, v in restored.items() if v["notes"]}
    return dict(date=day, stage="light_research", version=version, budget=asdict(budget),
                report=data, run_sha256=digest(run))


def load(path):
    data = read(path)
    checksum = data.pop("checksum")
    if (checksum != digest(data) or data["stage"] != "light_research"
            or type(data["version"]) is not int or data["version"] not in (1, 2, 3, 4)
            or data["date"] != data["report"]["day"] or path.stem != data["date"]):
        raise ValueError("照合済み資料の内容または日付が異なります")
    Budget(**data["budget"])
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--capital", type=int, required=True)
    parser.add_argument("--risk-pct", type=float, required=True)
    parser.add_argument("--positions", type=int, required=True)
    parser.add_argument("--earnings-days", type=int, required=True)
    args = parser.parse_args(argv)
    budget = Budget(args.capital, args.risk_pct, args.positions, args.earnings_days)
    path = freeze(root_dir(), args.out, budget, args.date.isoformat())
    data = load(path)["report"]
    print(data["day"], "研究対象", len(data["rows"]), "通常停止", data["stopped"], "モデル呼び出し 0回")
    for label, row in data["rows"].items():
        result = row["research"]
        print(label, "比較項目", len(result["signals"]), "資料保留", len(result["missing"]),
              "仮の確認", result["screen"]["status"])


if __name__ == "__main__":
    main()
