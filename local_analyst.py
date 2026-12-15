"""手元のGGUFと llama-completion で4担当の架空資料をオフライン評価する。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import analyst_trial
import evidence_keys
from swing.forward import digest

OPTIONS = ["--offline", "--no-conversation", "--no-display-prompt", "--no-escape",
           "--simple-io", "--no-warmup", "--perf", "-ngl", "0", "-t", "3", "-c", "4096",
           "-n", "1200", "--seed", "20260310", "--temp", "0"]


def schema(keys=None, *, news_events=False):
    def obj(**fields):
        return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)

    def array(item):
        return dict(type="array", items=item, maxItems=8)

    string = dict(type="string")
    days = dict(type="integer", minimum=0)
    item = obj(material_id=string, field=string, value=string) if keys is None else dict(enum=list(keys))
    citations = array(item)
    if news_events:
        sources = evidence_keys.event_sources(keys or {})
        if not sources:
            raise ValueError("見直し条件の根拠となる開示がありません")
        hint = obj(type=dict(enum=["event"]), condition=dict(enum=list(evidence_keys.NEWS_EVENTS)),
                   price=dict(type="null"), evidence=dict(array(dict(enum=sources)), minItems=1))
    else:
        hint = obj(type=dict(enum=["price", "indicator", "event"]), condition=string,
                   price=dict(type=["number", "null"]), evidence=citations)
    return obj(
        verdict=dict(enum=["recommend", "not_recommend", "insufficient"]),
        summary=string,
        evidence=citations,
        entry_timing=obj(ok_now=dict(type="boolean"), evidence=citations),
        expected_move=obj(direction=dict(enum=["up", "down", "flat"]), min_days=days, max_days=days),
        exit_hint=hint,
        risks=array(obj(text=string, evidence=citations)), missing=array(string),
        confidence=dict(enum=["high", "mid", "low"]),
    )


def formatted(prompt):
    """ChatML形式。思考文を出力しないテンプレートのモデルを対象にする。"""
    return ("<|im_start|>system\n架空の資料を判断する試験です。日本語のJSONだけを返してください。"
            "<|im_end|>\n<|im_start|>user\n" + prompt +
            "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n")


def sha(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def token_count(log):
    total = re.search(r"total time\s*=.*?/\s*(\d+)\s*tokens", log)
    if not total:
        raise ValueError("実行元の処理トークン数を確認できません")
    return int(total[1])


def infer(engine, weights, model, prompt, shape):
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "input.txt").write_text(formatted(prompt), encoding="utf-8", newline="\n")
        (folder / "format.json").write_text(json.dumps(shape), encoding="utf-8")
        command = [str(engine), *OPTIONS, "-m", str(weights), "-f", "input.txt", "-jf", "format.json"]
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("LLAMA_ARG_")}
        start = time.monotonic()
        result = subprocess.run(command, cwd=tmp, capture_output=True, stdin=subprocess.DEVNULL,
                                timeout=240, encoding="utf-8", errors="replace", env=env, check=True)
        elapsed = round((time.monotonic() - start) * 1000)
        return dict(model=model, text=result.stdout.strip(), tokens=token_count(result.stderr), ms=elapsed)


def setup(engine, weights, shapes):
    engine, weights = engine.resolve(strict=True), weights.resolve(strict=True)
    if not engine.is_file() or not weights.is_file() or weights.suffix.lower() != ".gguf":
        raise ValueError("実行ファイルとローカルのGGUFが必要です")
    model = weights.name + "@" + sha(weights)
    settings = dict(engine=sha(engine), adapter=digest(Path(__file__).read_text(encoding="utf-8")),
                    options=OPTIONS, schema=digest(shapes))

    def runner(name, prompt):
        return infer(engine, weights, name, prompt, shapes[prompt])

    return model, json.dumps(settings, sort_keys=True), runner


def run(engine, weights, out, limit, *, variant="original"):
    shapes = {t.prompt: schema(evidence_keys.index(t) if variant != "original" else None,
                               news_events=variant == "news-events")
              for t, _ in analyst_trial.cases(variant).values()}
    model, settings, runner = setup(engine, weights, shapes)
    return analyst_trial.run(out, model, settings, runner, limit=limit, variant=variant)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("engine", "weights", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--limit", type=int, default=1)
    parser.add_argument("--variant", choices=analyst_trial.VARIANTS, default="original")
    args = parser.parse_args(argv)
    try:
        result = run(args.engine, args.weights, args.out, args.limit, variant=args.variant)
    except (KeyError, ValueError, OSError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(f"架空資料 {result['planned']}件、開始 {result['started']}件、"
          f"形式合格 {result['valid']}件、期待と一致 {result['matched']}件")
    for row in result["rows"]:
        print(row["job"], row["status"], row.get("verdict", ""), "／".join(row.get("errors", [])))


if __name__ == "__main__":
    main()
