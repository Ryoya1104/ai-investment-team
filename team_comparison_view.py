"""同一の資料に対する独立評価と、その後の応答を分けて表示する。"""
from __future__ import annotations

from collections import Counter
from html import escape as esc

import team_dialogue
import team_exchange as ex
import team_peer
from team_signals import ITEMS
from team_elements import evidence, priority_text, table, tag


def replay(folder, plan, cases, result, flags, model):
    peer, _ = team_peer.evaluate(folder, plan, cases, result, flags, model)
    if peer["state"] != "complete":
        raise ValueError("比較先の評価が未完了です")
    dialogue, _ = team_dialogue.evaluate(folder, plan, cases, result, flags, model)
    if dialogue["state"] not in ("complete", "not_applicable"):
        raise ValueError("対話を保留しています。未回答または注記の寄与に関する根拠を確認してください")
    return dict(model=model, peer=peer, dialogue=dialogue)


def verdict(data):
    text = f'{esc(data["関連"])}・{esc(data["影響"])}'
    if "業績への寄与" in data:
        text += "<small>利益への寄与　" + esc(data["業績への寄与"]) + "</small>"
    return text


def summary(bundle, plan, rows):
    if not bundle:
        return ""
    peer, dialogue = bundle["peer"], bundle["dialogue"]
    stats = peer["changes"]
    same = len(rows) - len(stats["evaluation"])
    chosen = priority_text(peer["single"]["priority"], rows)
    match = "同じ" if stats["same_priority"] else "異なる"
    differences = dialogue["differences"]
    count = len(differences)
    if count:
        def total(key):
            return sum(r[key] for r in differences.values())

        items = []
        for k in stats["both_stable_different"]:
            label, key = k.split("/")
            pair = dialogue["rounds"]
            before = verdict(pair["own"][f"{label}_{key}"])
            other = verdict(pair["opponent"][f"{label}_{key}"])
            detail = f"両者とも {before}" if before == other else f"A　{before} ／ B　{other}"
            items.append(f'<li><a href="#compare-{label}">{esc(rows[label]["name"])}</a>　'
                         f'{esc(ITEMS[key][1])}　{detail}</li>')
        links = ('<p><b>分類が分かれた論点を、主張との関係と仮説への影響に分けて再確認</b></p>'
                 '<ul>' + "".join(items) + "</ul>") if items else ""
        changes = f"""<p>個々の論点を3回ずつ分類し、各モデル内では同じ回答でも互いに異なったのは
        {len(items)}/{count}件。途中で分類が揺れたのはAで{len(stats["original_varied"])}件、Bで{len(stats["peer_varied"])}件でした。</p>
        {links}<div class="grid"><div class="pane"><h3>対話前の一致</h3>
        <p>主張との関連　{total("same_relation")}/{count}件<br>仮説への影響　{total("same_effect")}/{count}件</p></div>
        <div class="pane"><h3>Bの初回判定からの変化</h3>
        <p>相手の意見を見ずに再回答　{total("varied")}/{count}件<br>強気の応答を読んだ後　{total("revised")}/{count}件</p></div></div>
        <small>同じ資料を読み、BがAの応答を検討しました。保留どうしも一致に含みます。
        回答の変化だけでは説得の効果や予測の正しさは分かりません。</small>"""
    else:
        changes = "<p>今回、対話に進む主張と論点の組み合わせはありません。</p>"
    return f"""<section class="box" id="models"><h2>別のモデルはどこを違って見たか</h2>
    <small>指定モデル　A　{esc(plan["model"])}　／　B　{esc(bundle["model"])}</small>
    <p>単独評価は{same}/{len(rows)}社で一致し、選んだ根拠は{len(stats["single_basis"])}社で異なりました。
    B単独の優先は「{chosen}」です。A単独と{match}結果です。チームの優先は変更していません。</p>
    {changes}</section>"""


def distribution(values):
    return "／".join(f"{esc(k)} {n}回" for k, n in Counter(values).items())


def exchange(label, case, key, issue, bundle):
    peer, dialogue = bundle["peer"], bundle["dialogue"]
    topic = f"{label}_{key}"
    delta = dialogue["differences"][topic]
    rounds = dialogue["rounds"]
    first, second = (rounds[k][topic] for k in ("own", "opponent"))
    answer = rounds["response"][topic]["応答"]
    if answer.startswith(team_dialogue.REPLY):
        cited = answer.removeprefix(team_dialogue.REPLY)
        answer = "影響は限定的と回答。根拠は「" + evidence(case, cited) + "」"
    else:
        answer = esc(answer)
    control = verdict(rounds["control"][topic]) if delta["varied"] else "Bの初回と同じ"
    final = verdict(rounds["after"][topic]) if delta["revised"] else "Bの初回から変更なし"
    original = distribution(issue["grades"])
    other = distribution([r[label][key] for r in peer["grades"]])
    common = verdict(first) if first == second else f"A　{verdict(first)}<br>B　{verdict(second)}"
    initial = ("両者とも　" if first == second else "") + common
    return [evidence(case, key) + f"<small>A　{original}<br>B　{other}</small>", initial,
            f"{answer}<small>再回答の対照　{control}</small>", f"{final}<small>{esc(issue['check'])}</small>"]


def company(label, case, row, cross, bundle):
    peer = bundle["peer"]
    data = peer["single"]["rows"][label]
    original = row["単独"]
    diff = [k for k in ("評価", "根拠") if data[k] != original[k]]
    marker = tag("・".join(diff) + "が相違", "hold") if diff else tag("単独の評価・根拠が一致", "soft")
    blind = f"""<p>単独A　{esc(original["評価"])}　{evidence(case, original["根拠"])}<br>
    単独B　{esc(data["評価"])}　{evidence(case, data["根拠"])}</p>"""
    focus = '<p>強気の主張がなく、反証と対話は対象外です。</p>'
    if label in peer["bear"]:
        normal, flipped = (peer[k][label][ex.FOCUS] for k in ("bear", "flipped"))
        focus = f"""<p>主な反証　A　{evidence(case, row["弱気"][ex.FOCUS])}<br>
        B　{evidence(case, normal)}　／　Bで順序を逆にした場合　{evidence(case, flipped)}</p>"""
    info = cross["rows"].get(label)
    matrix = ""
    if info:
        lines = [exchange(label, case, key, item, bundle) for key, item in info["issues"].items()]
        matrix = table(["論点・元の分類", "対話前の判定", "Aの応答・Bの対照", "Bの再評価・確認点"], lines)
        matrix += """<small>元の分類は各3回。対話前の判定は主張との関連と仮説への影響です。
        対照ではBがAの応答を見ずに再回答。Bの再評価ではAの応答を読みました。</small>"""
    elif label in peer["bear"]:
        matrix = '<p>追加で検討する論点はありません。</p>'
    expanded = " open" if any(k.startswith(label + "/") for k in peer["changes"]["both_stable_different"]) else ""
    return f"""<details id="compare-{label}"{expanded}><summary>2モデルの比較と対話　{marker}</summary>
    {blind}{focus}{matrix}</details>"""
