"""模擬帳簿と照合済みの回答を端末内で閲覧する。AIの新規実行は行わない。"""
from __future__ import annotations

import base64
import hashlib
import json
import uuid
from pathlib import Path

from earnings_study import read
from paper_book import RULES
import paper_calendar_trial
import manual_check
import manual_readiness
import paper_trio as trio
import paper_quota
from swing.forward import digest, JST
import team_session
import team_inputs
from team_exchange import pack, SCREENS

ROOT = Path(__file__).resolve().parent
LOG_FIELDS = ("name", "started", "finished", "ms", "input_tokens", "output_tokens", "cached_input_tokens")


def discussion(home, row):
    if not row.get("trial"):
        return None
    folder = home/"sessions"/row["date"]
    path = folder/"inputs"/(row["date"]+".json")
    out = folder/"team"
    meta, cases = team_session.source(path)
    plan = team_session.plan_for(out, meta, cases)
    if (plan["source_sha256"] != row["source"] or meta["source_sha256"] != row["source"]
            or plan["model"] != row["rules"]["model"] or cases.keys() != row["firms"].keys()):
        raise ValueError("日次記録と資料の対応が不正です")
    engine = trio if row["rules"]["version"] == 2 else team_session
    result, fresh = engine.evaluate(out, plan, cases, limit=0)
    if (fresh or result["state"] != "complete" or digest(result) != row["trial"]
            or len(result["logs"]) != row["calls"]):
        raise ValueError("当初の回答と照合できません")
    report = result["comparison"]
    gaps = {}
    for label, item in row["firms"].items():
        record = pack(cases[label])
        if (item["observations"] != record["比較"] or item["name"] == ""
                or report["rows"][label]["統括"]["評価"] != item["assessment"]):
            raise ValueError("対象会社に相違があります")
        gaps[label] = record["不足"]
    return dict(rows=report["rows"], single=report["single"], lead=report["lead"],
                cutoff=meta["cutoff"], gaps=gaps, model=plan["model"],
                logs=[{k: entry[k] for k in LOG_FIELDS} for entry in result["logs"]])


def selection(home, row):
    if not row.get("source"):
        return None
    day = row["date"]
    snapshot = team_inputs.load(home/"sessions"/day/"inputs"/(day+".json"))
    if digest(snapshot) != row["source"]:
        raise ValueError("選出時の資料が異なります")
    result = snapshot.get("selection")
    comparison = result is None
    if comparison:
        path = home/"comparisons"/(day+".json")
        if not path.exists():
            return None
        saved = read(path)
        if saved.pop("checksum") != digest(saved) or saved["original"] != row["checksum"] or saved["date"] != day:
            raise ValueError("比較元の帳簿が異なります")
        result = saved["selection"]
    items = result["items"]
    if result["version"] != 1 or len(items) != len({r["code"] for r in items}):
        raise ValueError("選考の形式または会社の重複を確認してください")
    chosen = {r["label"]: r["code"] for r in items if "label" in r}
    if not comparison and chosen != {k: v["code"] for k, v in row["firms"].items()}:
        raise ValueError("選出先と帳簿が異なります")
    return dict(result, comparison=comparison)


def brief(home, row):
    # 配布用データには生の入力、CLIの設定や保管場所、取引日表を含めない。
    summary = {k: row[k] for k in ("date", "recorded", "next", "account", "reason",
                                  "order", "calls", "stopped", "firms")}
    try:
        summary["cap"] = row["rules"]["calls"]
        summary["alternatives"] = row.get("alternatives")
        summary["review"] = discussion(home, row)
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, OverflowError):
        summary.update(review=None, mismatch=True)
    try:
        summary["selection"] = selection(home, row)
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        summary["selection_error"] = True
    try:
        summary["experiment"] = paper_calendar_trial.load(home, row)
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError):
        summary["experiment_error"] = True
    return summary


def replace(target, content):
    temp = target.with_suffix("."+uuid.uuid4().hex+".tmp")
    try:
        temp.write_text(content, encoding="utf-8")
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def quota(home, at, fetch):
    cache = home/"usage.json"
    try:
        if fetch is None:
            raise OSError("保存済みの利用量だけを表示")
        raw = fetch()
        info = paper_quota.snapshot(raw, at)
        replace(cache, json.dumps(info, allow_nan=False))
        return dict(info, cached=False)
    except Exception:
        # オフラインや未ログイン時も日次判定を妨げず、古い残量は明示する。
        try:
            stored = read(cache)
            return paper_quota.cached_snapshot(stored)
        except (OSError, ValueError, KeyError, TypeError):
            return None


def render(data):
    js = (ROOT/"paper_dashboard.js").read_text(encoding="utf-8")
    css = (ROOT/"paper_dashboard.css").read_text(encoding="utf-8")
    content = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    content = content.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    signature = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
    return f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';script-src 'sha256-{signature}';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>AUTOVEST ｜ 投資チームのダッシュボード</title><style>{css}</style></head>
<body><noscript>表示にはJavaScriptが必要です。<a href="latest.html">簡易レポートへ</a></noscript>
<div id="app"></div><script type="application/json" id="records">{content}</script>
<script>{js}</script></body></html>"""


def backtest(home):
    path = home/"three-roles.json"
    if not path.exists():
        return None
    try:
        result = read(path)
        if result.pop("checksum") != digest(result) or set(result["results"]) != set(trio.ARMS):
            raise ValueError("過去比較の記録が一致しません")
        return result
    except (TypeError, ValueError, OSError, KeyError, AttributeError):
        return {"error": True}


def every_session(home):
    path = home/"all-sessions.json"
    if not path.exists():
        return None
    try:
        raw = read(path)
        comparison = raw["content"]
        results = comparison["results"]
        dates = [row["day"] for row in results["rule"]["days"]]
        if (raw["checksum"] != digest(comparison) or set(results) != set(trio.ARMS)
                or len(dates) != comparison["sessions"] or len(dates) < 2
                or dates != sorted(set(dates)) or dates[0] != comparison["first"]
                or dates[-1] != comparison["last"]
                or any([row["day"] for row in arm["days"]] != dates for arm in results.values())):
            raise ValueError("日次比較の記録が一致しません")
        return comparison
    except (TypeError, ValueError, OSError, KeyError, AttributeError):
        return {"error": True}


def publish(home, ledger, status, pending, at, fetch):
    data = dict(generated=at.astimezone(JST).isoformat(), status=status, pending=pending,
                rules=RULES, screens=SCREENS, backtest=backtest(home),
                manual=manual_check.summary(home, at),
                allSessions=every_session(home), days=[brief(home, rec) for rec in ledger],
                usage=quota(home, at, fetch))
    data["readiness"] = manual_readiness.review(home, data["days"][-1] if ledger else None, data["manual"], at)
    replace(home/"dashboard.html", render(data))
