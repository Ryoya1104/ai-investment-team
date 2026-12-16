"""架空の試験で、モデル呼び出しを1試行につき1回だけ確保し保存する。"""
from __future__ import annotations

from earnings_study import read
from swing.forward import digest
from swing.record_store import save_once


def jobs(out, plan):
    fingerprint = digest(plan)
    for index in range(plan["repeat"]):
        for key, task in plan["tasks"].items():
            label = f"{key}-{index + 1}"
            folder = out / "responses" / label
            identity = dict(date=plan["date"], job=label, plan=fingerprint, prompt=task["prompt_hash"])
            yield key, folder, identity


def response_for(folder, identity):
    marker = folder / "started"
    path = folder / (identity["date"] + ".json")
    if not marker.exists() and not path.exists():
        return "pending", None
    if not marker.exists() or marker.read_text(encoding="ascii") != digest(identity):
        raise ValueError("試行開始の記録が一致しません")
    if not path.exists():
        return "interrupted", None
    record = read(path)
    if (not isinstance(record, dict) or record.pop("checksum", None) != digest(record)
            or any(k not in record or record[k] != v for k, v in identity.items())
            or ("response" in record) == ("error" in record)):
        raise ValueError("試行の記録または回答が変わりました")
    if "error" in record:
        return "failed", None
    return "completed", record["response"]


def collect(out, plan, runner, limit):
    model = plan["model"]
    day = plan["date"]
    started = 0
    for key, folder, identity in jobs(out, plan):
        if limit is not None and started >= limit:
            break
        if (folder / (day + ".json")).exists():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        try:
            with (folder / "started").open("x", encoding="ascii") as stream:
                stream.write(digest(identity))
        except FileExistsError:
            continue
        started += 1
        try:
            response = runner(model, plan["tasks"][key]["task"]["prompt"])
            if (not isinstance(response, dict) or set(response) != {"model", "text", "tokens", "ms"}
                    or not isinstance(response["text"], str) or not isinstance(response["model"], str)
                    or any(type(response[k]) is not int or response[k] < 0 for k in ("tokens", "ms"))):
                raise ValueError("モデル実行結果の形式が不正です")
            record = dict(identity, response=response)
        except Exception as exc:
            # 例外本文には実行元の個人情報が混ざり得るため、種類だけを残す。
            record = dict(identity, error=type(exc).__name__)
            save_once(folder, day, dict(record, checksum=digest(record)), indent=2)
            raise
        save_once(folder, day, dict(record, checksum=digest(record)), indent=2)
        if response["model"] != plan["model"]:
            raise ValueError("応答したモデルが事前設定と違います")
