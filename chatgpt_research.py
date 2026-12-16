"""ChatGPTでサインイン済みの公式CLIに匿名の分類を1回依頼する。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from time import monotonic

from swing.dividends import unique

DISABLED = ("shell_tool", "apps", "plugins", "multi_agent", "multi_agent_v2", "hooks", "memories")
ENVIRONMENT = {"APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "USERPROFILE", "TEMP", "TMP", "PATH", "SYSTEMDRIVE",
               "PROGRAMDATA", "COMSPEC", "HOMEDRIVE", "HOMEPATH", "WINDIR", "PROGRAMFILES", "PROGRAMFILES(X86)",
               "PATHEXT"}


def environment():
    # 認証はCLIが自身で扱う。APIキー・接続先の環境変数を子プロセスに引き継がない。
    return {k: v for k, v in os.environ.items() if k.upper() in ENVIRONMENT}


def arguments(exe, schema, model):
    if not re.fullmatch(r"gpt-[a-z0-9.]+(?:-[a-z0-9.]+)*", model):
        raise ValueError("指定モデルの形式が不正です")
    args = [exe, "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
            "--sandbox", "read-only", "--color", "never", "--json", "--model", model,
            "--output-schema", schema]
    for key in DISABLED:
        args.extend(["--disable", key])
    for option in ("forced_login_method=chatgpt", "web_search=disabled",
                   "model_reasoning_effort=medium", "model_provider=openai"):
        key, value = option.split("=")
        args.extend(["-c", f'{key}="{value}"'])
    return [*args, "-"]


def check_login(exe, cwd):
    result = subprocess.run([exe, "login", "status"], cwd=cwd, env=environment(), capture_output=True, timeout=20)
    if result.returncode or (result.stdout + result.stderr).strip() != b"Logged in using ChatGPT":
        raise ValueError("ChatGPTログインを確認できないため実行を停止しました")


def settings(exe):
    with tempfile.TemporaryDirectory() as temp:
        check_login(exe, temp)
        output = subprocess.run([exe, "--version"], cwd=temp, env=environment(), capture_output=True,
                                check=True, timeout=20)
    version = output.stdout.decode().strip()
    if not re.fullmatch(r"codex-cli [a-zA-Z0-9.+-]+", version):
        raise ValueError("CLIの版を確認できません")
    with exe.open("rb") as stream:
        fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(login="ChatGPT", cli=version, engine_sha256=fingerprint,
                flags=arguments("codex", "SCHEMA", "gpt-model")[1:], effort="medium")


def decode(raw, model):
    events = [json.loads(line, object_pairs_hook=unique) for line in raw.decode("utf-8").splitlines() if line]
    kinds = [e["type"] for e in events]
    if (kinds[:2] != ["thread.started", "turn.started"] or kinds[-1:] != ["turn.completed"]
            or any(k not in ("item.started", "item.completed") for k in kinds[2:-1])):
        raise ValueError("応答が未完了または想定外のイベントがあります")
    replies, reported = [], set()
    for e in events:
        if e.get("model"):
            reported.add(e["model"])
        if e["type"].startswith("item."):
            item = e["item"]
            if item["type"] not in ("agent_message", "reasoning"):
                raise ValueError("分類以外の操作が含まれています")
            if e["type"] == "item.completed" and item["type"] == "agent_message":
                replies.append(item["text"])
    if reported - {model} or len(replies) != 1 or not isinstance(replies[0], str):
        raise ValueError("モデルまたは回答数を照合できません")
    usage = events[-1]["usage"]
    tokens = {k: usage[k] for k in ("input_tokens", "output_tokens", "cached_input_tokens")}
    if (any(type(v) is not int or v < 0 for v in tokens.values())
            or tokens["cached_input_tokens"] > tokens["input_tokens"]):
        raise ValueError("使用量が不正です")
    return dict(text=replies[0], reported_model=next(iter(reported), None), **tokens)


def infer(exe, model, job):
    with tempfile.TemporaryDirectory() as temp:
        check_login(exe, temp)
        schema = Path(temp) / "schema.json"
        schema.write_text(json.dumps(job["schema"]), encoding="utf-8")
        start = monotonic()
        result = subprocess.run(arguments(exe, schema, model), cwd=temp, env=environment(),
                                input=job["prompt"].encode("utf-8"), capture_output=True, timeout=180)
        if result.returncode:
            raise RuntimeError("CLIが完了しませんでした")
        return dict(ms=round((monotonic() - start) * 1000), **decode(result.stdout, model))
