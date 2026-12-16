"""保存した単独評価とチームの議論を照合し、本人用のHTMLにまとめる。モデルは呼び出さない。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from html import escape as esc
from pathlib import Path

import light_team_check
from light_windows import root_dir
import team_comparison_view as comparison_view
import team_cross
import team_digest
import team_controls
from team_elements import evidence, priority_text, table, tag
import team_exchange as ex
import team_forward
import team_focus
import team_note_probe
from team_inputs import load, private_folder
import team_notes
import team_objections
import team_price_view
import team_quality_view as quality_view
import team_repeat
import team_risk_probe
import team_risk_view
import team_prior
import team_prior_view
import team_session
from swing.forward import JST, digest
from team_signals import GAPS, ITEMS

ROLES = light_team_check.ROLES
SKIP = ex.SKIP


def risk_reason(case, row, details):
    risk = row["リスク"]
    selected = risk["注目"]
    if selected == "仮条件":
        return ex.SCREENS[case["gate"]]
    if selected == "資料不足":
        return "、".join(GAPS[v] for v in case["missing"].values())
    if selected == "F5":
        return "決算の比較に注意（" + "・".join(team_notes.FLAGS[k] for k in details["notes"]) + "）"
    return ITEMS[selected][1] + "の再確認" if risk["確認"] == "要確認" else ITEMS[selected][1]


def exclusion(case, row):
    if case["gate"] != "passed":
        return ex.SCREENS[case["gate"]]
    if row["リスク"]["確認"] != "追跡可":
        return "リスク担当が要確認"
    if row["強気"] == SKIP:
        return "強気側が留保"
    if (row["再応答"] or {}).get("応答") == "反証を受容":
        return "反証を受容"
    return ""


def reason(summary, cases, details):
    single, lead, rows = (summary[k] for k in ("single", "lead", "rows"))
    phrases = []
    if single != SKIP and single != lead:
        case, row = cases[single], rows[single]
        block = exclusion(case, row)
        if block:
            extra = risk_reason(case, row, details[single])
            if block == "リスク担当が要確認":
                phrases.append(f"リスク担当が「{extra}」を要確認としたため、プログラムがこの会社を優先対象から外しました。")
            else:
                phrases.append(f"除外理由は「{block}」です。プログラムがこの会社を優先対象から外しました。")
    if lead == SKIP and not phrases:
        phrases.append("統括の優先候補はありません。" if any(not exclusion(cases[k], v) for k, v in rows.items())
                       else "機械的な制限とリスク確認の結果、優先対象が残りませんでした。")
    if single == lead and lead != SKIP:
        phrases.append("単独とチームが同じ会社を研究上の優先候補に選びました。")
    return "".join(phrases)


def debate(case, row):
    claim, bear, reply = row["強気"], row["弱気"], row["再応答"]
    if claim == SKIP:
        return ('<div class="rail"><b>強気側が仮説を留保</b>'
                '<p>強気の主張がないため、反証と再応答は省略しました。専門担当の評価は下に残しています。</p></div>')
    key = bear[ex.FOCUS]
    main = (evidence(case, key) if key != SKIP else
            "仮説への明確な反証を選びませんでした。懸念は残り得ます。")
    opposing = [evidence(case, bear[k]) for k in ("日足", "決算") if bear[k] not in (key, SKIP)]
    extra = "<small>ほかの指摘　" + "／".join(opposing) + "</small>" if opposing else ""
    if reply:
        answer = reply["応答"]
        if reply["追加根拠"] != SKIP:
            answer += "。追加の根拠は「" + evidence(case, reply["追加根拠"]) + "」"
        answer += "。主な反証への応答で、指摘自体は残ります。"
    else:
        answer = "弱気側が留保したため再応答はありません。"
    return f"""<div class="grid">
      <div class="pane good"><h3>強気の根拠</h3><p>{evidence(case, claim)}</p></div>
      <div class="pane bad"><h3>弱気側の反証</h3><p>{main}</p>{extra}</div></div>
      <div class="rail"><p><b>再応答</b>　{answer}</p>
      <p><b>仮説を見直す条件</b>　{ex.CHECKS[claim]}</p></div>"""


def evidence_rows(case, row):
    rows = []
    for role, title in ROLES.items():
        answer = row["専門"].get(role)
        if answer:
            status = "機械保留" if role == "rebound" and case.get("defer_rebound") else answer["見方"]
            rows.append([title, status, evidence(case, answer["根拠"])])
        else:
            rows.append([title, "資料保留", GAPS[case["missing"][role]]])
    return table(["担当", "見方", "選択した根拠・保留の理由"], rows)


def consistency(repeated, label):
    if not repeated:
        return ""
    summary = []
    for key, method in (("bear", "分野別"), ("flat", "一括")):
        trial = repeated["stats"][key]["rows"].get(label)
        if not trial or trial["status"] != "compared":
            continue

        def names(seq):
            return "・".join(f"{ITEMS[k][1] if k != SKIP else '留保'} {n}回" for k, n in Counter(seq).items())

        all_values = trial["normal"] + trial["reverse"]
        state = ("6回とも同じ" if trial["stable"] else
                 "反証と留保の両方あり" if SKIP in all_values else "選んだ根拠が変化")
        if trial["varied"]:
            state += "。同じ順序でも変化"
        summary.append([method, names(trial["normal"]), names(trial["reverse"]), state])
    if not summary:
        return '<p class="muted">反証の比較対象外です。主張か反証の選択肢がありません。</p>'
    return ('<details><summary>反証はどこまで安定していたか</summary>'
            + table(["検討方法", "通常順", "逆順", "違い"], summary)
            + '<p class="muted">強気の発言を変えず、弱気だけを再検査。回答の揺れと並び順の影響は分離しきれません。</p></details>')


def note_box(details):
    if not details["notes"]:
        return ""
    items = "".join(f'<li><b>{team_notes.FLAGS[k]}</b>　{team_notes.QUESTIONS[k]}</li>' for k in details["notes"])
    return f"""<div class="notice"><b>元資料で確かめた決算上の注意</b><ul>{items}</ul>
    初回のAIには比較上の注意があることだけを伝えました。変更の種類は同じ時点の資料を端末で再確認して補いました。
    金額への影響は未確認です。</div>"""

def extension_section(label, case, extra):
    if not extra:
        return ""
    cross, notes = extra
    row = cross["rows"].get(label)
    document = ""
    if any(label in rows for rows in notes["results"].values()):
        hidden = [r[label] for k, r in notes["results"].items() if k.startswith("hidden")]
        shown = [r[label] for k, r in notes["results"].items() if k.startswith("specified")]
        ok = sum(r["status"] == "matched" for r in shown)
        held = sum(r["chosen"] == [] for r in hidden)
        doc_list = sorted({team_note_probe.DOCUMENTS[k] for r in shown for k in r["chosen"]})
        answer = "、".join(doc_list) or "特定できず"
        document = f"""<div class="notice"><b>注記の種類を伏せた場合との比較</b>
        <p>種類を伏せたときは{held}/2回で判断を保留。種類を伝えると{ok}/2回で確認先が一致しました。
        AIが選んだ確認先は「{answer}」です。実際の影響額はまだ確認できていません。</p></div>"""
    if not row:
        return document + '<p class="muted">強気の主張または対応する逆風の候補がなく、追加の再応答は対象外です。</p>'
    lines = []
    for key, issue in row["issues"].items():
        grades = "／".join(f"{k} {n}回" for k, n in Counter(issue["grades"]).items())
        text = issue["reply"]
        if text.startswith(team_cross.BUFFER):
            text = "影響を限定的とみる。追加の根拠は「" + evidence(case, text.removeprefix(team_cross.BUFFER)) + "」"
        status = "初回に再応答あり" if issue["original"] else "追加で再応答"
        title = evidence(case, key)
        lines.append([f"{title}<small>{status}</small>", grades, text, esc(issue["check"])])
    matrix = table(["論点", "弱気の見方", "強気の再応答", "見直す条件・調べる資料"], lines)
    focus = row["next"]
    next_check = (row["issues"][focus]["check"] if focus != SKIP else "統括は追加点検の優先順位を留保しました。")
    return f"""<div class="pane"><h3>追加点検　次に確認すること</h3>
    <p>{esc(next_check)}</p><details><summary>{len(lines)}件の懸念と再応答</summary>
    {matrix}<small>弱気の検討は通常順・逆順・通常順の3回です。別の根拠があっても指摘は残ります。</small></details></div>{document}"""


def extension_summary(extra, rows):
    if not extra:
        return ""
    cross, _ = extra
    if not cross["rows"]:
        return '<section class="box"><h2>追加点検</h2><p>対象となる主張と論点の組み合わせはありません。</p></section>'
    counts = cross["counts"]
    pending = []
    for label, data in cross["rows"].items():
        for key, issue in data["issues"].items():
            if issue["reply"] == team_cross.HOLD:
                pending.append(f'<li><a href="#{label}">{esc(rows[label]["name"])}</a>　{esc(issue["check"])}</li>')
    unresolved = ("<ul>" + "".join(pending) + "</ul>") if pending else ""
    return f"""<section class="box" id="open"><h2>明示的に未解決となった論点　{len(pending)}件</h2>
    {unresolved}<p>初回に再応答があったのは{counts["original"]}件。
    対象を個別に提示すると、{counts["issues"]}件のうち{counts["answered"]}件に再応答がありました。
    3回の検討で弱気側の分類が変わったのは{counts["varied"]}件です。</p>
    <small>同じ主張に対する追加検査です。懸念を認めた回答や別の根拠を示した回答も、問題が解消したことを意味しません。
    初回の優先と各社の評価は変更していません。</small></section>"""


def volume_note(case):
    if "T5" not in case["signs"] or case.get("include_flat"):
        return ""
    return ('<div class="notice"><b>出来高の説明を訂正</b>　当時の資料で「下落日」と表した比較先には、'
            '前日と終値が変わらなかった日も含まれます。元の対話の文面は当時のままです。</div>')


def company(label, record, case, row, details, repeated, extra, comparison=None, audit=None, concerns=None):
    title = esc(record["name"])
    caution = exclusion(case, row)
    attention = risk_reason(case, row, details)
    experts = evidence_rows(case, row)
    badges = "".join(tag(k + "　" + row[k]["評価"], "soft") for k in ("単独", "統括"))
    base = "　／　".join(f'{k}　{evidence(case, row[k]["根拠"])}' for k in ("単独", "統括"))
    return f"""<article id="{label}">
      <div class="heading"><div><small>{esc(details["ticker"])}　{label}</small><h2>{title}</h2></div>
      <div class="chips">{badges}</div></div>
      <p><strong>評価の根拠</strong>{base}</p>
      {debate(case, row)}
      <p><strong>機械確認</strong>{ex.SCREENS[case["gate"]]}　／　決算発表　{esc(record["schedule"])}</p>
      <p><strong>リスク担当</strong>{row["リスク"]["確認"]}　／　{attention}</p>
      <p><strong>リスクの注目点と主な反証</strong>{team_focus.explanation(case, row)}</p>
      <p><strong>優先の扱い</strong>{'対象外　' + caution if caution else '研究上の優先対象に含めて比較'}</p>
      {volume_note(case)}
      {note_box(details)}
      {extension_section(label, case, extra)}
      {team_objections.company(concerns)}
      {quality_view.discussion(audit, label)}
      {comparison_view.company(label, case, row, extra[0], comparison) if comparison else ""}
      <details><summary>5担当の根拠と資料の不足</summary>{experts}
      <p class="muted">トレンド・高値突破・逆張りは同じ日足、業績と開示は同じ決算群です。逆張りは研究用です。</p></details>
      {consistency(repeated, label)}
      <footer><a href="#list">一覧に戻る</a><a href="#top">先頭に戻る</a></footer></article>"""


def metrics(stats):
    rows = []
    for k, name in (("bear", "分野別"), ("flat", "一括")):
        d = stats[k]
        rows.append([name, *[str(d[v]) + "社" for v in ("compared", "stable", "varied", "mode_changed", "tied")]])
    return table(["方法", "対象", "6回すべて一致", "同じ順序でも変化", "順序別の最多が違う", "最多同数"], rows)


def methodology(usage, plan, repeated, budget, key, extra, comparison=None, audit=None, prior=None, visibility=None):
    logs = usage + (repeated["logs"] if repeated else [])
    counts = f"反証の再試行{len(logs)-len(usage)}回"
    if extra:
        cross, notes = extra
        logs += notes["logs"] + cross["logs"]
        counts += f'、注記{len(notes["logs"])}回、追加の議論{len(cross["logs"])}回'
    if visibility:
        logs += visibility["logs"]
        counts += f'、リスクと統括の対照{len(visibility["logs"])}回'
    model = esc(plan["model"])
    if comparison:
        peer = comparison["peer"]["logs"]
        dialogue = comparison["dialogue"]["logs"]
        second_count = len(peer) + sum(log["actor"] == "peer" for log in dialogue)
        logs += peer + dialogue
        counts += f'、別モデルとの比較{len(peer)}回、対話{len(dialogue)}回'
        if audit:
            for stage, title in (("evidence", "事実確認"), ("synthesis", "統括の対照")):
                more = audit[stage]["logs"]
                second_count += sum(log["actor"] == "peer" for log in more)
                logs += more
                counts += f"、{title}{len(more)}回"
        if prior:
            extra_calls = prior["logs"]
            logs += extra_calls
            second_count += len(extra_calls)
            counts += f"、初回判定の対照{len(extra_calls)}回"
        model = f'A　{model}（{len(logs)-second_count}回） ／ B　{esc(comparison["model"])}（{second_count}回）'
    service = esc(plan["settings"]["cli"])
    elapsed = sum(log["ms"] for log in logs) / 1000
    count = len(logs)
    inputs = sum(log["input_tokens"] for log in logs)
    outputs = sum(log["output_tokens"] for log in logs)
    stamp = datetime.fromisoformat(logs[0]["started"]).astimezone(JST)
    model_notice = ("全依頼で応答モデル名を照合済み。" if all(log["reported_model"] for log in logs)
                    else "応答モデル名を返さない依頼があり、記録は指定したモデル名です。")
    skipped = not any(log.get("name") == "bear" for log in usage)
    if skipped:
        description = "強気が全社で留保したため、反証と順序の検査は対象外です。"
    else:
        description = ("強気の意見を固定し、弱気が日足と決算を別々に調べる場合と、一括で調べる場合を比較しました。"
                       "根拠の候補の順序だけを逆にした試験を含みます。再検査では統括の結論を変更していません。")
    probe = metrics(repeated["stats"]) if repeated and not skipped else ""
    note = "" if skipped else "（順序検査を含む）"
    return f"""<section class="box" id="method"><h2>検証方法と限界</h2>
    <p>{description}</p>
    {probe}
    <p>同じ資料を役ごとに別の文脈で読み、同じ担当が複数社をまとめて評価しました。
    比較の文章と仮説を見直す条件はプログラムが作り、モデルが論点を選びました。一般ニュースと決算短信の本文は対象外です。</p>
    <p>仮の確認条件は資金{budget["capital"]:,}円、1件{budget["risk_pct"]:g}%、空き{budget["positions"]}枠、決算まで
    {budget["earnings_days"]}暦日以内を除外。保有なしで1社ずつ計算し、同時保有や約定、損失の上限は検証していません。</p>
    <details><summary>実行の記録</summary><dl><dt>実行開始</dt><dd>{stamp:%Y/%m/%d %H:%M} 日本時間</dd>
    <dt>利用経路</dt><dd>ChatGPTログイン ／ {service}</dd>
    <dt>指定モデル</dt><dd>{model} ／ medium　{model_notice}</dd>
    <dt>新規依頼</dt><dd>初回{len(usage)}回{note}、{counts}。合計{count}回。再表示は0回</dd>
    <dt>処理時間</dt><dd>依頼の合計 {elapsed:.1f} 秒</dd>
    <dt>トークン</dt><dd>入力 {inputs:,} ／ 出力 {outputs:,}。実行元の共通指示を含みます。</dd>
    <dt>資料の指紋</dt><dd>{esc(key[:16])}</dd></dl></details></section>"""


def render(source, cases, plan, result, details, repeated=None, extra=None, comparison=None, prices="", audit=None, prior=None, visibility=None, timeline=None):
    report = source["report"]
    data, usage = result["comparison"], result["logs"]
    rows, summary = report["rows"], data["rows"]
    single, lead = data["single"], data["lead"]
    cutoff = datetime.fromisoformat(report["cutoff"]).astimezone(JST)
    changed = sum(v["単独"]["評価"] != v["統括"]["評価"] for v in summary.values())
    voiced = sum(v["強気"] != SKIP for v in summary.values())
    passed = sum(c["gate"] == "passed" for c in cases.values())
    concerns = team_objections.extract(data, audit["synthesis"], comparison["dialogue"]) if audit else {}
    overview, companies = [], []
    for label, row in summary.items():
        origin, case, ref = rows[label], cases[label], details[label]
        first = f'<a href="#{label}">{esc(origin["name"])}</a><small>{esc(ref["ticker"])}　{label}</small>'
        risk = row["リスク"]["確認"]
        overview.append([first, row["単独"]["評価"], row["統括"]["評価"], ex.SCREENS[case["gate"]],
                         tag(risk, "hold" if risk == "要確認" else ""), risk_reason(case, row, ref)])
        companies.append(company(label, origin, case, row, ref, repeated, extra, comparison, audit, concerns.get(label)))
    grid = table(["会社・証券コード", "単独", "統括", "仮条件", "リスク", "確認点"], overview)
    caution = ("日足の連続率が基準未満のため、通常の候補作成は停止中です。" if report["stopped"] else "")
    model_link = '<a href="#models">2モデルの比較</a>' if comparison else ""
    audit_link = '<a href="#audit">議論の効果を検討</a>' if audit else ""
    prior_link = '<a href="#prior">前の答えの影響</a>' if prior else ""
    study = team_prior_view.block([(report["day"], prior, rows)], comparison["model"]) if prior else ""
    focus_link = '<a href="#visibility">先に意見を読んだ影響</a>' if visibility else ""
    second = (team_risk_view.block([(report["day"], visibility, rows)], plan["model"], plan["model"])
              if visibility else "")
    price_link = '<a href="#prices">その後の値動き</a>' if prices else ""
    css = Path(__file__).with_suffix(".css").read_text(encoding="utf-8")
    heading = "今回は優先候補なし" if lead == SKIP else "優先して検証する候補"
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チームの検証記録｜{esc(report["day"])}</title><style>{css}</style></head>
    <body><main id="top"><header><div class="brand"><i class="mark"></i>AUTOVEST</div>
    <small>AI投資チーム　／　個人用の研究記録</small></header>
    <nav><a href="#list">会社別の比較</a><a href="#debate">議論を読む</a>{model_link}{audit_link}{prior_link}{focus_link}{price_link}<a href="#method">検証方法</a></nav>
    <section class="hero"><div class="kicker">対象日 {esc(report["day"])}　｜　資料の照合 {cutoff:%m/%d %H:%M}（日本時間）</div>
    <h1>{heading}</h1><p><b>単独　{priority_text(single, rows)}　→　チーム　{priority_text(lead, rows)}</b></p>
    <p>{reason(data, cases, details)}</p>
    <div class="scores"><div><b>{len(rows)}社</b><span>研究の対象</span></div>
    <div><b>{voiced}社</b><span>強気側が仮説を提示</span></div><div><b>{passed}社</b><span>仮の機械条件内</span></div>
    <div><b>{changed}社</b><span>単独と統括で評価が変化</span></div></div></section>
    <aside class="notice"><b>売買の操作は不要です。</b> {caution}これは議論の検証です。発注は行っていません。</aside>
    {team_digest.block(cases, data, visibility, concerns, rows, details, timeline)}
    <section class="box" id="list"><h2>会社別の比較</h2>
    <p class="muted">社名を選ぶと議論を読めます。「追跡」は観察を続ける評価です。優先候補は仮条件とリスクの確認を経て決めます。</p>
    {grid}<small>決算関連開示は直近7暦日。確認できなかった資料を悪材料として数えていません。</small>
    {team_focus.summary(summary.values())}{team_objections.findings(concerns.values())}</section>
    {extension_summary(extra, rows)}
    {comparison_view.summary(comparison, plan, rows)}
    {quality_view.summary(audit, rows)}
    {study}{second}
    <div id="debate">{"".join(companies)}</div>
    {prices}
    {methodology(usage, plan, repeated, source["budget"], report["source"], extra, comparison, audit, prior, visibility)}
    <footer><span>資料　J-Quants 日足・決算サマリー・決算発表予定</span><a href="#top">先頭に戻る</a></footer>
    </main></body></html>"""


def build(root, path, folder, repeat, *, extended=False, peer_model=None, prices=False, quality=False, prior=False, risk_probe=False, controls=False):
    if controls and not (prices and quality and risk_probe and peer_model):
        raise ValueError("追加検査の事前登録の表示には価格・統括の対照・リスクの比較が必要です")
    if prior and not peer_model:
        raise ValueError("弱気役の再検査には比較先のモデル名が必要です")
    if quality and not peer_model:
        raise ValueError("統括の対照には比較先のモデル名が必要です")
    if peer_model is not None and not extended:
        raise ValueError("モデル間の対話には追加点検が必要です")
    source = load(path)
    info, cases = team_session.source(path)
    if digest(source) != info["source_sha256"]:
        raise ValueError("確認中に資料が変更されました")
    plan = team_session.plan_for(folder, info, cases)
    result, _ = team_session.evaluate(folder, plan, cases, probe=True)
    if result["state"] != "complete":
        raise ValueError("初回の比較が未完了です")
    repeated = None
    if repeat:
        repeated, _ = team_repeat.sample(folder, plan, cases)
        if repeated["state"] not in ("complete", "not_applicable"):
            raise ValueError("繰り返し検査が未完了です")
    details = team_notes.restore(root, source["report"])
    extra = comparison = audit = prior_result = None
    if extended:
        flags = {k: v["notes"] for k, v in details.items()}
        data = team_note_probe.extract(cases, flags)
        notes, _ = team_note_probe.evaluate(folder, plan, result, data)
        cross, _ = team_cross.evaluate(folder, plan, cases, result, flags)
        if any(r["state"] not in ("complete", "not_applicable") for r in (notes, cross)):
            raise ValueError("追加点検が未完了です")
        extra = cross, notes
        if peer_model is not None:
            comparison = comparison_view.replay(folder, plan, cases, result, flags, peer_model)
            if prior:
                prior_result, _ = team_prior.evaluate(folder, plan, cases, result, flags, peer_model)
            if quality:
                audit = quality_view.replay(folder, plan, cases, result, flags, peer_model)
    visibility = None
    if risk_probe:
        visibility, _ = team_risk_probe.conduct(folder, plan, plan, cases, result)
    outcomes, timeline = "", None
    if prices:
        ledger = team_forward.ledger_path()
        fixed = None
        if controls:
            reg = team_forward.load(ledger / (source["date"] + ".json"))
            record = team_controls.prepare(reg, result, audit["synthesis"], visibility, peer_model)
            fixed, _ = team_controls.register(ledger, reg, record)
        issues = (team_objections.extract(result["comparison"], audit["synthesis"], comparison["dialogue"])
                  if controls else None)
        outcomes, timeline = team_price_view.report(root, ledger, source, plan, result, datetime.now(JST),
                                                    controls=fixed, issues=issues)
    return render(source, cases, plan, result, details, repeated, extra, comparison, outcomes, audit, prior_result, visibility, timeline)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--repeat", action="store_true")
    parser.add_argument("--extended", action="store_true")
    parser.add_argument("--peer-model", help="比較先の指定モデル名。--extended が必要")
    parser.add_argument("--risk-probe", action="store_true", help="リスクと統括の事前情報を伏せた場合を比較")
    parser.add_argument("--prior", action="store_true", help="弱気役の初回判定と応答の表示を対照")
    parser.add_argument("--quality", action="store_true", help="事実確認と統括の対照。比較先モデルの指定が必要")
    parser.add_argument("--controls", action="store_true", help="追加検査の事前登録と価格比較も表示")
    parser.add_argument("--prices", action="store_true", help="初回の事前登録を照合し、後日の価格比較を別に表示")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html":
        parser.error("新しいHTMLファイルを指定してください")
    html = build(root_dir(), args.input, args.folder, args.repeat, extended=args.extended,
                 peer_model=args.peer_model, prices=args.prices, quality=args.quality, prior=args.prior, risk_probe=args.risk_probe,
                 controls=args.controls)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(html)
    print("研究用の確認画面を保存しました。AIの新規呼び出し 0回")


if __name__ == "__main__":
    main()
