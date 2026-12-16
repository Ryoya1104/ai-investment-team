"""固定した判断時点の決算注記を、当該時点の照合済み資料から復元する。"""
from __future__ import annotations

from datetime import datetime

import light_brief
import light_packet
import light_study
from light_results import FLAGS
from light_roster import read_snapshot
from swing.forward import digest
from team_signals import financials

QUESTIONS = {
    "MatChgSub": "異動した子会社の寄与を除いた場合でも同じ増減か。",
    "SigChgInC": "連結に加わった会社や外れた会社の影響を除いても、同じ範囲で増減を説明できるか。",
    "ChgByASRev": "基準改正の影響額と、前年の数値が同じ基準で示されているか。",
    "ChgNoASRev": "変更した会計方針の影響額と、過去の数値を修正した範囲はどこか。",
    "ChgAcEst": "会計上の見積もりの変更による一時的な影響はいくらか。",
    "RetroRst": "遡及修正後の前年の数値で比較できているか。",
}


def identify(row, at, signs):
    expected = {k: v for k, v in signs.items() if k.startswith("F")}
    fresh = financials(row["materials"], at) if row["status"] == "prepared" else {}
    if expected != fresh:
        raise ValueError("固定した業績の比較結果が一致しません")
    notes = []
    for field in row["materials"]:
        key = field["field"]
        if key in FLAGS:
            if field["value"] != FLAGS[key] or key not in QUESTIONS or key in notes:
                raise ValueError("決算注記の種類が異なります")
            notes.append(key)
    if bool(notes) != ("F5" in fresh):
        raise ValueError("注記の有無が一致しません")
    return notes


def restore(root, report):
    day, cutoff = report["day"], report["cutoff"]
    packet, _ = read_snapshot(light_packet.path_for(root, day, cutoff) / (day + ".json"), day)
    brief = light_brief.prepare(root, day, cutoff, packet["links_sha256"], packet["checksum"])
    if brief["input_sha256"] != report["source"]:
        raise ValueError("当時の比較資料が一致しません")
    _, _, sha = light_study.inputs(root, day)
    study = light_study.read_saved(root, day, sha)
    if digest(study) != packet["study_sha256"] or set(study["labels"]) != set(report["rows"]):
        raise ValueError("銘柄の対応が異なります")
    result = {}
    for label, parts in light_brief.groups(brief, "single").items():
        row, = [r for r in parts if r["role"] == "fundamental"]
        notes = identify(row, datetime.fromisoformat(cutoff), report["rows"][label]["research"]["signals"])
        code = study["labels"][label]
        result[label] = dict(ticker=code[:4] if code.endswith("0") else code, notes=notes)
    if "filing_notes" in report and report["filing_notes"] != {k: v["notes"] for k, v in result.items() if v["notes"]}:
        raise ValueError("初回の決算注記と当時の資料が一致しません")
    return result
