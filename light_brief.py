"""決算関連開示を含む4担当の依頼件数・引用をオフラインで点検する。"""
from __future__ import annotations

import argparse
import tempfile
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

import light_history
import light_links
import light_news
import light_packet
import light_rehearsal
import news_analyst
from light_fins import stamp_id
from light_roster import read_snapshot
from light_windows import root_dir
from swing.forward import digest
from swing.materials import Material

FIELDS = ("published", "received", "headline", "fact", "risk")


def news_row(label, reviewed, entry):
    materials = [asdict(Material(f"N{i}", key, row[key]))
                 for i, row in enumerate(entry["events"], 1) for key in FIELDS]
    held = entry["status"] != "observed" or any(e["kind"] == "other" for e in entry["events"])
    if not held and not materials:
        raise ValueError("開示の必須項目が不足しています")
    return dict(label=label, role="news", decision_time=reviewed,
                status="held" if held else "prepared",
                reason=entry.get("reason", "unknown_type" if materials else "no_recent") if held else None,
                materials=[] if held else materials)


def prepare(root, day, reviewed, links_sha, packet_sha):
    packet = light_packet.read(root, day, reviewed, links_sha, packet_sha)
    record = light_links.read(root, day, reviewed, links_sha)
    news = light_news.build(root, record)
    study = light_history.candidates(root, day, datetime.fromisoformat(reviewed))
    if digest(study) != packet["study_sha256"]:
        raise ValueError("候補記号の対応が一致しません")
    rows = {}
    for label, code in study["labels"].items():
        rows[label] = news_row(label, reviewed, news["entries"][code])
    return dict(packet=packet, news=rows, news_sha256=digest(news),
                input_sha256=digest([packet_sha, digest(news), rows]), model_calls=0)


def latest(root, day):
    path = max((root / "links" / day).glob(f"*/{day}.json"), default=None)
    if not path:
        raise ValueError("対象日の照合資料がありません")
    links, _ = read_snapshot(path, day)
    at = links["reviewed"]
    if stamp_id(datetime.fromisoformat(at)) != path.parent.name:
        raise ValueError("確認時刻が一致しません")
    packet, _ = read_snapshot(light_packet.path_for(root, day, at) / f"{day}.json", day)
    return prepare(root, day, at, links["checksum"], packet["checksum"])


def groups(brief, method):
    packet = brief["packet"]
    news = brief["news"]
    if (digest([digest(packet), brief["news_sha256"], news]) != brief["input_sha256"]
            or packet["inputs"]["candidates"].keys() != news.keys()):
        raise ValueError("開示または比較入力が変わりました")
    grouped = light_packet.groups(packet, method)
    for label, row in sorted(news.items()):
        key = {"program": "all", "single": label, "team": f"{label}/news"}[method]
        grouped.setdefault(key, []).append(row)
    return grouped


def estimate(brief):
    expected = None
    counts = {}
    for method in light_packet.METHODS:
        buckets = groups(brief, method)
        rows = [r for batch in buckets.values() for r in batch]
        stamp = digest(sorted(rows, key=lambda r: (r["label"], r["role"])))
        if expected and stamp != expected:
            raise ValueError("方式間で材料が異なります")
        expected = stamp
        counts[method] = (0 if method == "program" else
                          sum(any(r["status"] == "prepared" for r in batch) for batch in buckets.values()))
    return counts


def task(row):
    if row["role"] != "news" or row["status"] != "prepared":
        raise ValueError("開示のない担当は保留です")
    return news_analyst.render_task("", row["label"], row["decision_time"],
                                    [Material(**m) for m in row["materials"]])


def check(brief, method, label, response):
    if method not in ("single", "team"):
        raise ValueError("プログラムには回答を依頼できません")
    rows = groups(brief, method)
    key = label if method == "single" else f"{label}/news"
    row, = [r for r in rows[key] if r["role"] == "news"]
    if row["status"] == "held":
        return "held" if response is None else "invalid"
    if response is None:
        return "unanswered"
    expected = dict(label=label, method=method, role="news", cutoff=row["decision_time"],
                    input_sha256=brief["input_sha256"])
    if (not isinstance(response, dict) or set(response) != set(expected) | {"answer"}
            or any(response[k] != v for k, v in expected.items())):
        return "invalid"
    try:
        return "invalid" if news_analyst.validate(task(row), response["answer"]) else "valid"
    except (KeyError, ValueError, TypeError, AttributeError):
        return "invalid"


def fixture(brief, method, label):
    """架空入力で同じ発表の事実・公表時刻・懸念を引用する定型回答。"""
    row = brief["news"][label]
    cite = {m["field"]: dict(m) for m in row["materials"] if m["material_id"] == "N1"}
    answer = dict(verdict="not_recommend", summary="架空の引用試験",
                  evidence=[cite["fact"], cite["published"]], entry_timing=dict(ok_now=False, evidence=[]),
                  expected_move=dict(direction="down", min_days=1, max_days=20), exit_hint=None,
                  risks=[dict(text=cite["risk"]["value"], evidence=[cite["risk"]])],
                  missing=[], confidence="low")
    return dict(label=label, method=method, role="news", cutoff=row["decision_time"],
                input_sha256=brief["input_sha256"], answer=answer)


def demo(root):
    records, _ = light_rehearsal.run(root)
    briefs = [prepare(root, rec["date"], rec["reviewed"], digest(rec), digest(packet)) for rec, packet in records]
    for method in ("single", "team"):
        for brief in briefs:
            for label in brief["news"]:
                if check(brief, method, label, fixture(brief, method, label)) != "valid":
                    raise ValueError("架空資料の引用が一致しません")
        old, new = briefs
        stale = fixture(new, method, "S01")
        stale["answer"] = fixture(old, method, "S01")["answer"]
        if check(new, method, "S01", stale) != "invalid":
            raise ValueError("訂正前の引用を見逃しました")
    return briefs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--date", type=date.fromisoformat)
    mode.add_argument("--demo", action="store_true")
    args = parser.parse_args(argv)
    if args.demo:
        with tempfile.TemporaryDirectory() as folder:
            _, brief = demo(Path(folder))
        print("架空2社で訂正前の引用を検出")
    else:
        brief = latest(root_dir(), args.date.isoformat())
    counts = estimate(brief)
    ready = sum(r["status"] == "prepared" for r in brief["news"].values())
    print(brief["packet"]["inputs"]["decision_time"], f'候補 {len(brief["news"])}社　決算関連開示の資料 {ready}社')
    print(f'依頼数の試算　単独 {counts["single"]}回　チーム {counts["team"]}回　討論・統括を除く')
    print("3方式の資料一致。AI呼び出し・発注 0回")


if __name__ == "__main__":
    main()
