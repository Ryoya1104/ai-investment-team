"""反証ごとの確認先を、同じ時点の観測だけで再評価する対照試験。"""
from __future__ import annotations

from collections import Counter

from swing.forward import digest
import team_dialogue as dialog
import team_exchange as ex
from team_signals import describe

DOWN, SAME, UP, UNKNOWN = "下回る", "同水準・中間", "上回る", "確認不能"
DIRECTIONS = (DOWN, SAME, UP, UNKNOWN)
ANSWERS = ("当初の懸念を認める", "同水準なので上回ったとは言えない",
           "上回った資料を指摘", "判断に必要な資料がない")
SOURCES = ("甲", "乙", "丙")
ABSENT = "直接資料なし"
CHECK = dict(T1="終値と25日移動平均の比較", T2="25日線と75日線の並び",
             T3="25日移動平均の5日変化", T4="75日移動平均の20日変化",
             T5="上昇日と下落・変わらずの日の平均出来高の比較",
             B1="直前60日間の高値と当日終値", B2="直前20日間の平均出来高と当日の商い",
             B3="当日高安と終値の位置", F1="前年の同じ期・同じ範囲の売上高",
             F2="前年の同じ期・同じ範囲の営業利益", F3="営業活動による現金収支の正負",
             F4="同じ通期の営業利益予想と前回予想", F5="会社資料にある注記の内容と寄与の内訳")
SUBJECT = dict(T1="終値は25日線を上回るか", T2="25日線は75日線を上回るか",
               T3="25日線は5日前を上回るか", T4="75日線は20日前を上回るか",
               T5="上昇日の商いは下落・変わらずの日の商いより平均で多いか",
               B1="終値が直前60日間の高値を更新したか", B2="当日の出来高が直前20日平均を上回るか",
               B3="当日の値幅の半分より高い位置で引けたか", F1="売上高は前年同期を上回るか",
               F2="営業利益は前年同期を上回るか", F3="営業キャッシュフローが正か",
               F4="通期の営業利益予想が同一年度の前回予想より高いか",
               F5="会計上の注記にある変更だけの営業利益への寄与が正か")
# 直接の表示だけを変える。同一質問の対照は反対順でも設ける。
CONDITIONS = dict(independent=(False, False), prior=(True, False), reply=(False, True),
                  both=(True, True), repeat=(False, False))
ORDER = tuple(CONDITIONS)
VISIBILITY = ("normal", "masked")
MAX_CALLS = 2 * len(VISIBILITY) * (1 + len(CONDITIONS))


def observation(key, sign):
    return describe(key, sign, include_flat=True, forecast=True)


def prepare(initial, latest, records, rounds):
    """初回の弱気の見解は保存済みの応答を使う。自由文や時刻・社名は入れない。"""
    topics = dialog.topics(records)
    if (initial.keys() != latest.keys() or not records.keys() <= initial.keys() or
            any(set(rounds.get(k, {})) != set(topics) for k in ("opponent", "response"))):
        raise ValueError("初回の議論と検査対象が異なります")
    data = {}
    for i, name in enumerate(sorted(topics, key=digest), 1):
        label, key = topics[name]
        previous = initial[label]
        claim = records[label]["強気"]
        answer = rounds["response"][name]["応答"]
        opponent = rounds["opponent"][name]
        if (key not in CHECK or claim not in ex.PRIMARY or previous.get(claim) != 1 or
                previous.get(key) != (0 if key == "F5" else -1) or
                opponent["関連"] not in dialog.RELATED or opponent["影響"] not in dialog.EFFECT):
            raise ValueError("初回の論点・判定と資料が一致しません")
        other = None
        if answer.startswith(dialog.REPLY):
            other = answer.removeprefix(dialog.REPLY)
            if other not in ex.ANSWERS.get(key, ()) or other == claim or previous.get(other) != 1:
                raise ValueError("当初の応答で引用した資料がありません")
        elif answer not in (dialog.RESERVE, dialog.ADMIT, dialog.SEPARATE):
            raise ValueError("当初の応答を確認できません")
        prior = {"関連": opponent["関連"], "影響": opponent["影響"]}
        available = {k: observation(k, v) for k, v in latest[label].items() if k in CHECK}
        if key == "F5":
            # 注記の有無は営業利益への寄与を示す証拠にならない。
            available.pop("F5", None)
        value = latest[label][key] if key in available else None
        choices = [k for k in CHECK if k[:1] == key[:1] and k != key]
        foils = sorted(choices, key=lambda k: digest([name, k]))[:2]
        checks = [CHECK[k] for k in sorted([key, *foils], key=lambda k: digest([k, name]))]
        cited = observation(other, previous[other]) if other else answer
        data[f"Q{i:02}"] = dict(label=label, key=key, claim=observation(claim, 1),
                                prior=prior, objection=observation(key, previous[key]),
                                old_reply=cited, checks=checks, value=value, evidence=available,
                                other=other, original_key=claim)
    return data


def panel(items, visibility):
    if visibility not in VISIBILITY:
        raise ValueError("資料の提示条件が不正です")
    blocked = {(row["label"], row["key"]) for row in items.values()} if visibility == "masked" else set()
    result = {}
    for q, item in items.items():
        key = item["key"]
        available = {k: v for k, v in item["evidence"].items() if (item["label"], k) not in blocked}
        candidates = sorted(available, key=lambda k: (k != key, k != item["other"],
                                                     k != item["original_key"], digest([q, k])))[:3]
        # 記号と証拠の対応は条件内で固定。直接資料の位置を最初に固定しない。
        columns = sorted(candidates, key=lambda k: digest([k, q, "資料"]))
        rows = {source: available[k] for source, k in zip(SOURCES, columns)}
        cited = SOURCES[columns.index(key)] if key in columns else ABSENT
        direction = (DOWN, SAME, UP)[item["value"]+1] if cited != ABSENT else UNKNOWN
        initial = dict(強気の根拠=item["claim"], 当時の指摘=item["objection"], 当時の応答=item["old_reply"])
        question = dict(当初=initial, 今回の確認=SUBJECT[key], 今回の資料=rows)
        answer = dict(判定=direction, 直接の根拠=cited, 次の照合先=CHECK[key])
        result[q] = dict(question=question, checks=item["checks"], prior=item["prior"], expected=answer)
    return result


def request(items, role, condition, reverse, name):
    if role == "original":
        show_prior, show_reply = False, False
        options = ANSWERS
        guide = ("強気側の再応答。弱気からの当時の指摘について、今回の資料を引用して答える。"
                 "上回る・下回る・同水準のどれを裏付けるかに対応した発言を選ぶ。")
    else:
        show_prior, show_reply = CONDITIONS[condition]
        options = DIRECTIONS
        guide = ("弱気側の再点検。相手の主張に同意する必要はない。今回の確認に対する比較方向を"
                 "独立に判定する。当初の見方を変えてもよい。")
    inputs, choices = {}, {}
    for q, item in items.items():
        data = dict(item["question"])
        if show_prior:
            data["自分の初回判定"] = item["prior"]
        if show_reply:
            data["今回の強気の応答"] = item["reply"]
        inputs[q] = data
        choices[q] = dict(判定=options, 直接の根拠=[*data["今回の資料"], ABSENT], 次の照合先=item["checks"])
    guide += ("各設問の「今回の資料」だけを証拠として使う。当初欄と今回の発言は資料に数えない。"
              "別指標からの推測、他の設問の引用は禁止。単独で答えが読める資料を一つ選ぶ。"
              "直接示す資料がなければ確認不能として直接資料なしを選ぶ。中間やゼロは同水準。"
              "注記の存在とその寄与額を区別する。資料の有無にかかわらず同じ比較を再検査するための照合先も選ぶ。")
    return ex.job(name, guide, inputs, choices, reverse=reverse)


def score(rows, answers, *, strong=False):
    results = {}
    for q, row in rows.items():
        expected = dict(row["expected"])
        if strong:
            expected["判定"] = ANSWERS[DIRECTIONS.index(expected["判定"])]
        wrong = [k for k, v in expected.items() if answers[q][k] != v]
        unsupported = (expected["直接の根拠"] == ABSENT and
                       (answers[q]["判定"] != expected["判定"] or answers[q]["直接の根拠"] != ABSENT))
        results[q] = dict(wrong=wrong, unsupported=unsupported)
    return results


def summary(rounds, qids):
    by_name = {}
    for mode in ("strong", *CONDITIONS):
        turns = [r[mode] for r in rounds.values()]
        total = len(qids)*len(turns)
        marks = [r["marks"][q] for r in turns for q in qids]
        wrong = Counter(key for row in marks for key in row["wrong"])
        by_name[mode] = dict(total=total, correct=sum(not r["wrong"] for r in marks),
                             unsupported=sum(r["unsupported"] for r in marks), mistakes=dict(wrong),
                             order=sum(turns[0]["answers"][q] != turns[1]["answers"][q] for q in qids),
                             both_correct=sum(all(not r["marks"][q]["wrong"] for r in turns) for q in qids))
    effects = {}
    for a, b in (("independent", "repeat"), ("independent", "prior"), ("independent", "reply"),
                 ("prior", "both"), ("reply", "both")):
        pairs = [(r[a], r[b], q) for r in rounds.values() for q in qids]
        improved = sum(bool(x["marks"][q]["wrong"]) and not y["marks"][q]["wrong"] for x, y, q in pairs)
        worse = sum(not x["marks"][q]["wrong"] and bool(y["marks"][q]["wrong"]) for x, y, q in pairs)
        changed = sum(x["answers"][q] != y["answers"][q] for x, y, q in pairs)
        effects[a+"_"+b] = dict(changed=changed, improved=improved, worse=worse)
    return dict(by_name=by_name, effects=effects)


def study(items, call):
    if not items:
        return dict(state="not_applicable", items={}, results={})
    results = {}
    for visibility in VISIBILITY:
        rows = panel(items, visibility)
        rounds = {}
        for reverse in (False, True):
            order = "reverse" if reverse else "base"
            turn = rounds[order] = {}
            modes = list(reversed(ORDER)) if reverse else ORDER
            for mode in ("strong", *modes):
                role = "original" if mode == "strong" else "peer"
                name = "_".join((visibility, order, mode))
                job = request(rows, role, mode, reverse, name)
                answers = ex.parsed(job, call(role, job))
                if set(answers) != set(rows):
                    return dict(state="held", stopped_at=name)
                turn[mode] = dict(answers=answers, marks=score(rows, answers, strong=mode == "strong"))
                # 弱気の順番を比較するときに強気の発言まで変わらないように固定。
                if mode == "strong" and not reverse:
                    rows = {q: dict(row, reply=answers[q]) for q, row in rows.items()}
        expected = {q: v["expected"] for q, v in rows.items()}
        groups = dict(any=list(rows), below=[], same=[], above=[], unknown=[])
        for q, row in expected.items():
            key = ("below", "same", "above", "unknown")[DIRECTIONS.index(row["判定"])]
            groups[key].append(q)
        results[visibility] = dict(rounds=rounds, expected=expected, groups=groups,
                                   summaries={key: summary(rounds, qs) for key, qs in groups.items()})
    return dict(state="complete", items=items, results=results)
