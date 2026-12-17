"""リスク担当が個別に挙げた材料、議論後の確認先、同じ論点の応答を一緒に保持する。"""
from __future__ import annotations

from html import escape as esc

from earnings_study import read
from swing.forward import digest
import team_controls as controls
import team_cross
import team_dialogue as dialogue
from team_elements import table
import team_exchange as ex
import team_priority_risk as study

ORDER = {2: ("通常", "逆順"), 3: ("通常", "反復", "逆順")}


def material(case, key):
    if key == "仮条件":
        return ex.SCREENS[case["gate"]]
    if key == "資料不足":
        gaps = list(ex.pack(case)["不足"].values())
        if not gaps:
            raise ValueError("不足の指定が資料と異なります")
        return "資料不足（"+"、".join(gaps)+"）"
    if key not in case["signs"]:
        raise ValueError("リスクに挙げた比較がありません")
    return ex.observation(case, key)


def follow(case, key, prior, topics, rounds, label):
    if key not in topics.get(label, {}).get("論点", {}):
        if key == "仮条件":
            return "仮条件を資料と照合。議論の対象外です。"
        if key == "資料不足":
            extra = "どの不足を優先したかは指定されていません。" if len(case["missing"]) > 1 else ""
            return "不足している資料を確認。"+extra
        if key == prior["強気"]:
            return "強気の根拠を見直す条件　"+ex.CHECKS[key]
        if key.startswith("N"):
            return "追加の対話では未検討。開示本文と理由を確認。"
        return "この観測について個別の追加の対話はありません。"
    name = label+"_"+key
    question = topics[label]["論点"][key]
    if (topics[label]["強気"] != prior["強気"] or key not in case["signs"]
            or not question or name not in rounds["response"] or name not in rounds["after"]):
        raise ValueError("当初の主張に対応する問いと応答がありません")
    answer = rounds["response"][name]["応答"]
    if answer.startswith(dialogue.REPLY):
        other = answer[len(dialogue.REPLY):]
        if other not in ex.ANSWERS.get(key, ()) or case["signs"].get(other) != 1 or other == prior["強気"]:
            raise ValueError("応答の引用先に不一致があります")
        answer = "影響は限定的（"+material(case, other)+"）"
        if prior["強気"] == "B1" and other == "T1":
            answer += "。高値突破と重なるため追加の根拠には数えません"
    elif answer not in (dialogue.RESERVE, dialogue.ADMIT, dialogue.SEPARATE):
        raise ValueError("当初の応答を確認できません")
    final = rounds["after"][name]
    if (final["影響"] not in dialogue.EFFECT or final["関連"] not in dialogue.RELATED
            or key == "F5" and final.get("業績への寄与") != "資料不足"):
        raise ValueError("応答後の再点検に不一致があります")
    return f'{question}　強気の回答は「{answer}」。応答後の弱気の見方は「{final["関連"]}・{final["影響"]}」。'


def assess(label, case, prior, rating, before, after, topics, rounds):
    if (len(before) not in ORDER or len(before) != len(after) or after[0] != rating
            or (label in topics and topics[label]["強気"] != prior["強気"])):
        raise ValueError("リスクの試行と元の判定を確認してください")
    replies = before+after
    forced = case["gate"] != "passed"
    if any(r["確認"] not in ("要確認", "追跡可") or forced and r["確認"] != "要確認" for r in replies):
        raise ValueError("機械の条件とリスクの回答が異なります")
    focus = (prior.get("弱気") or {}).get(ex.FOCUS, ex.SKIP)
    keys = list(dict.fromkeys(r["注目"] for r in replies))
    notes = {}
    for key in keys:
        notes[key] = dict(title=material(case, key), shared=key == focus,
                          covered=key in topics.get(label, {}).get("論点", {}),
                          follow=follow(case, key, prior, topics, rounds, label))
    fields = {}
    for field in ("確認", "注目"):
        stable = all(len({r[field] for r in seq}) == 1 for seq in (before, after))
        fields[field] = ("揺れあり" if not stable else
                         "一致" if before[0][field] == after[0][field] else "議論の表示で相違")
    if forced:
        fields["確認"] = "仮条件で要確認に限定"
    return dict(before=before, after=after, notes=notes, fields=fields, focus=focus, forced=forced)


def series(row, key):
    fields = [row[field][key] for field in ("確認", "注目")]
    return [dict(確認=decision, 注目=item) for decision, item in zip(*fields, strict=True)]


def monthly(bundle, decisions):
    research = study.from_priority(bundle, decisions)
    results, fresh = study.conduct(research)
    if fresh:
        raise ValueError("当初のリスク確認が必要です")
    study.summarize(research[1], results)
    notes = {}
    for day, (_, data) in bundle[1].items():
        current = notes[day] = {}
        if not data:
            continue
        for label, row in results[day]["rows"].items():
            current[label] = assess(label, data["cases"][label], data["prior"][label],
                                    decisions[day]["risks"][label], series(row, "blind"), series(row, "shown"),
                                    data["topics"], data["rounds"])
    return notes


def live(folder, ledger, reg, plan, cases, first, flags):
    day = reg["date"]
    if digest(plan) != reg["initial"]["plan"]:
        raise ValueError("当初の設定と異なります")
    saved = read(ledger.parent/"controls"/(day+".json"))
    peer = saved["models"][1]
    record, fresh = controls.verify(ledger, reg, plan, cases, first, flags, folder, peer)
    probe, n = study.visibility.conduct(folder, plan, plan, cases, first)
    prior, extra = dialogue.evaluate(folder, plan, cases, first, flags, peer)
    topics = team_cross.targets(cases, first, flags)
    if (record != saved or fresh or n or extra or record["visibility"] != digest(probe)
            or prior["state"] != ("complete" if topics else "not_applicable")
            or record["registration"] != reg["checksum"] or set(cases) != set(probe["rows"])):
        raise ValueError("寄り付き前の対話・リスクの記録に差があります")
    study.priority.debate.validate(topics, prior["rounds"])
    notes = {}
    for label, case in cases.items():
        row = probe["rows"][label]
        values = series(row, "values")
        original = first["comparison"]["rows"][label]
        if len(values) != 4 or row["constrained"] != (case["gate"] != "passed"):
            raise ValueError("寄り付き前の比較が不足しています")
        notes[label] = assess(label, case, original, original["リスク"], values[:2], values[2:],
                              topics, prior["rounds"])
    return notes


def display(info, rating, *, company=""):
    if info["after"][0] != rating:
        raise ValueError("初回の回答と比較結果が異なります")
    rows = []
    for name, before, after in zip(ORDER[len(info["before"])], info["before"], info["after"], strict=True):
        line = [name]
        for item in (before, after):
            target = info["notes"][item["注目"]]
            line.append(esc(item["確認"])+"<small>"+esc(target["title"])+"</small>")
        rows.append(line)
    points = []
    for note in info["notes"].values():
        shared = "　主な反証と同じ材料" if note["shared"] else ""
        points.append(f'<li><b>{esc(note["title"])}{shared}</b><br>{esc(note["follow"])}</li>')
    title = esc(company)+"　" if company else ""
    field = info["fields"]
    phase = "決算予定を復元した月初" if len(rows) == 3 else "寄り付き前に登録した初回の資料"
    return f"""<details class="risk-check"><summary>{title}リスクの確認　{esc(field["確認"])}
    ／ 注目した材料　{esc(field["注目"])}</summary>
    <small>{phase}で、他の担当の発言一式を伏せた場合と読んだ場合を比べました。
    逆順では選択肢の順番を反転しました。同じ観測が重なっても、別の事実として数えません。</small>
    {table(["試行", "発言を伏せた場合", "発言を読んだ場合"], rows)}
    <h4>挙がった材料と追加の対話</h4><ul>{"".join(points)}</ul>
    <small>同じ候補の別の検査です。追加の対話はリスク担当に渡さず、元の優先判断は変更していません。</small>
    </details>"""


def overview(results):
    if results is None:
        return ""
    records = [x for group in results.values() for x in group.values()]
    if not records:
        return ""
    size = len(records)
    counts = []
    for field in ("確認", "注目"):
        counts.append(["要確認かどうか" if field == "確認" else "注目した材料",
                       *[str(sum(rec["fields"][field] == k for rec in records))
                         for k in ("一致", "議論の表示で相違", "揺れあり")]])
    return f"""<section class="box" id="risk"><h2>他の担当の発言による違い</h2>
    <p>仮条件を通った延べ{size}社。発言を伏せた場合と読んだ場合で、
    各3回の答えがそろっていて、両者で違う場合だけ「相違」としました。</p>
    {table(["比較項目", "一致", "相違", "反復・逆順で揺れ"], counts)}
    <small>同じ会社でも、要確認という結論とその際に注目した材料は別に比較しています。
    各月の詳細から、片方だけが挙げた点と当初の応答を確認できます。</small></section>"""
