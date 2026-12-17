"""架空2社だけを使い、別の起動でも保存資料と3役の審査結果を再読できるか確認する。"""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import secrets

import cloud_preview
from swing.forward import JST, digest
import team_inputs


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(folder):
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("試験用の保存先がありません")
    files = {}
    for item in folder.rglob("*"):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError("試験用の通常ファイルだけを使用してください")
        if item.is_file():
            files[item.relative_to(folder).as_posix()] = fingerprint(item)
    return digest(files)


def result(folder):
    api = cloud_preview.Fixture()
    day = api.now.date().isoformat()
    path = folder / "inputs" / (day + ".json")
    labels = team_inputs.load(path)["labels"]
    if list(labels.values()) != api.subjects:
        raise ValueError("架空2社の選考が異なります")
    replay = cloud_preview.review(path, api.now)
    if not isinstance(replay, str):
        raise ValueError("未完了の審査です")
    return replay


def start(root):
    # 初回だけ新しい領域を作る。中断時も同じ場所を初期化し直さない。
    root.mkdir(mode=0o700)
    folder = root / "fixture"
    folder.mkdir(mode=0o700)
    original = cloud_preview.demo(folder).split("\n", 1)[1]
    if result(folder) != original:
        raise ValueError("初回の選考結果が異なります")
    record = dict(version=1, sample=True, run=secrets.token_hex(16),
                  created=datetime.now(JST).isoformat(), files=inventory(folder),
                  summary=digest(original), companies=2, roles=3, model_calls=0)
    path = root / "receipt.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, sort_keys=True)
    return dict(record, status="created", sha=fingerprint(path))


def check(root, sha):
    path = root / "receipt.json"
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError("初回の記録がありません")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("初回の指紋が異なります")
    record = cloud_preview.parse(raw.decode("utf-8"))
    folder = root / "fixture"
    if (record["version"] != 1 or record["sample"] is not True
            or inventory(folder) != record["files"]):
        raise ValueError("初回の保存資料が異なります")
    if digest(result(folder)) != record["summary"] or inventory(folder) != record["files"]:
        raise ValueError("再読結果または保存資料が異なります")
    return dict(record, status="verified", sha=sha)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for name in ("start", "check"):
        mode = modes.add_parser(name)
        mode.add_argument("--root", type=Path, required=True)
        if name == "check":
            mode.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        report = start(args.root) if args.mode == "start" else check(args.root, args.sha)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError, OverflowError,
            cloud_preview.team_session.Pending):
        print("架空試験を確認できません。保存先・初回の指紋・資料と回答を確認してください。")
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
