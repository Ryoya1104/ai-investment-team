"""日次資料・模擬記録を完成後に一度だけ確定する。"""
from __future__ import annotations

import json
import os
import uuid
from datetime import date
from pathlib import Path


def _publish(tmp, path):
    # Windowsのrenameは既存ファイルがあれば失敗する。POSIXではlinkで上書きを防ぐ。
    if os.name == "nt":
        tmp.rename(path)
    else:
        os.link(tmp, path)


def save_once(folder: Path, day: str, data: dict, *, indent: int) -> Path:
    if not isinstance(day, str) or date.fromisoformat(day).isoformat() != day or data.get("date") != day:
        raise ValueError("日付はYYYY-MM-DD形式で記録と一致させてください")
    path = folder / f"{day}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(data, ensure_ascii=False, indent=indent, allow_nan=False)
    tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(body, encoding="utf-8")
        try:
            _publish(tmp, path)
        except FileExistsError:
            if path.read_text(encoding="utf-8") != body:
                raise ValueError("同日の結果が異なります。既存の記録を保持します")
    finally:
        tmp.unlink(missing_ok=True)
    return path
