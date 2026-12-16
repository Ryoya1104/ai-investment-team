"""選択しない懸念の扱いを変えた場合の留保と仮説を、同じ会社の4条件で確認する。"""
from __future__ import annotations

import argparse
from collections import Counter
from html import escape as esc
from pathlib import Path

from earnings_study import read
from swing.forward import digest
from team_elements import table, tag
import team_focus_optional as study
import team_focus_trial as trial
import team_focus_trial_view as prior

TITLES = dict(original="当初", repeat="同文の反復", separate="両方を記録", optional="留保も明示")
CHANGES = ("stayed_held", "selected", "kept", "dropped", "other", "unstable")
VIEWS = ("A 通常順", "A 逆順", "B 通常順", "B 逆順")


def verify(folder, packets, settings, source):
    results, n = study.conduct(folder, packets, settings)
    if n or set(results) != set(packets) or set(packets) != set(source["packets"]):
        raise ValueError("期間内の追加記録が不足しています")
    for day, (plan, data) in packets.items():
        result = results[day]
        if not data and result["state"] == "not_applicable":
            continue
        if not data or result["state"] != "complete":
            raise ValueError("未完了の比較は表示できません")
        saved = read(folder / day / "optional" / "result" / (day+".json"))
        if (saved != dict(result, checksum=digest(result)) or saved["protocol"] != digest(plan)
                or len(saved["logs"]) != study.LIMIT):
            raise ValueError("保存した比較と異なります")
        if not result["rows"].keys() <= source["packets"][day]["rows"].keys():
            raise ValueError("当初の会社と異なります")
    return results


def counts(row):
    return Counter(row["changes"][study.CAUTION])


def scores(report):
    series = report["conditions"]
    first, last = (counts(series[k]) for k in ("separate", "optional"))
    total = first["stayed_held"] + first["selected"]
    stable = last["kept"] + last["other"] + last["dropped"]
    fields = [(total, "当初・同文とも懸念を留保"), (first["selected"], "両方を記録して選択へ"),
              (last["selected"], "留保も明示して選択へ"), (f'{last["kept"]} / {stable}' if stable else "対象なし",
                                                     "当初の懸念を維持")]
    return "".join(f"<div><b>{value}</b><span>{title}</span></div>" for value, title in fields)


def overview(report, title):
    lines, shifts = [], []
    for mode, info in report["conditions"].items():
        fields = info["fields"]
        for field in trial.FIELDS:
            row = Counter(fields[field])
            lines.append([TITLES[mode], field, row["any_order"], row["models"], row["unanimous"]])
            if field in info["changes"]:
                changes = Counter(info["changes"][field])
                shifts.append([TITLES[mode], field, *[changes[k] for k in CHANGES]])
    pair = Counter(report["held_pairs"])
    return f"""<section class="box"><h2>{title}　延べ{report["companies"]}社</h2>
    <p>当初と同じ質問を繰り返して、ともに最も重い懸念を留保した組を比べます。
    1社につき2モデルと2通りの選択肢の順で4組です。</p>
    {table(["元はどちらも留保", "留保も明示して留保", "留保も明示して選択"],
           [["両方を記録して留保", pair["stayed_held_stayed_held"], pair["stayed_held_selected"]],
            ["両方を記録して選択", pair["selected_stayed_held"], pair["selected_selected"]]])}
    <details><summary>当初の回答に対する変化　回答の組数</summary>
    <p>「同文で変化」は初回と同文の再試行が違った組です。それ以外では両方で一致した内容からの変化を数えました。</p>
    {table(["条件", "項目", "留保のまま", "留保→選択", "同じ選択", "選択→留保", "別の選択", "同文で変化"], shifts)}
    </details><details><summary>順番やモデルによって意見が異なる会社の数</summary>
    <p>順による差は、どちらかのモデルで選択肢の順を逆にすると回答が違った会社です。
    モデルによる差は、同じ順で異なる回答が一つでもあった会社です。</p>
    {table(["条件", "項目", "順による差", "モデルによる差", "4回答一致"], lines)}</details></section>"""


def state(metrics):
    if metrics["unanimous"]:
        return "一致"
    return "・".join(title for key, title in (("any_order", "順で相違"), ("models", "モデルで相違"))
                    if metrics[key])


def describe(values):
    return " ／ ".join(f"{esc(v)} {n}" for v, n in Counter(values).items())


def card(day, k, name, data, result):
    topic = data["topics"][k]
    item = result["rows"][k]
    turns = dict(data["earlier"], optional=result["answers"])
    answers = {m: prior.readings(dict(turns=turns), m, k) for m in study.MODES}
    changes = item["changes"]["optional"]
    caution = Counter(changes[study.CAUTION])
    flags = []
    if caution["selected"] or caution["dropped"]:
        flags.append(tag("懸念の留保に変化", "hold"))
    if any(x in ("other", "selected", "dropped") for x in changes["仮説"]):
        flags.append(tag("仮説に変化", "hold"))
    if any("unstable" in values for values in changes.values()):
        flags.append(tag("同文でも変化", "soft"))
    summary, lines = [], []
    for mode, votes in answers.items():
        metrics = item["readings"][mode]["metrics"]
        summary.append([TITLES[mode], *[describe([row[f] for row in votes])+"<small>"+state(metrics[f])+"</small>"
                                       for f in trial.FIELDS]])
        for vote, who in zip(votes, VIEWS, strict=True):
            lines.append([TITLES[mode]+f"<small>{who}</small>", *[esc(vote[f]) for f in trial.FIELDS]])
    main = topic["強気"]
    questions = "".join(f'<li><strong>{prior.note(topic, label)}</strong><br>{esc(word)}</li>'
                        for label, word in topic["論点"].items())
    missing = " ／ ".join(esc(s) for s in topic["資料の不足"].values()) or "明記なし"
    return f"""<article id="company-{esc(day)}-{esc(k)}">
    <div class="heading"><h2>{esc(name)}　{esc(day)}</h2><a href="#companies">一覧へ</a></div>
    <div class="chips">{"".join(flags)}</div>
    <div class="grid"><div class="pane good"><h3>当初の強気材料</h3>{prior.note(topic, main)}
    <p>見直す条件　{esc(topic["見直す条件"])}</p></div>
    <div class="pane bad"><h3>選択にかかわらず残す懸念</h3><ul>{questions}</ul></div></div>
    <p>資料の不足　{missing}</p>
    {table(["条件", *trial.FIELDS], summary)}
    <small>項目の後の数は回答数です。同じ資料を使った意見の比較で、得票順の評価は行いません。</small>
    <details><summary>担当と順番を区別して全回答を見る</summary>
    {table(["条件と担当", *trial.FIELDS], lines)}</details></article>"""


def render(packets, results, source, kind):
    overlap = source["overlap"]
    reports = trial.aggregate(results, overlap, score=study.summarize)
    links, cards, skipped = [], [], []
    for day in sorted(packets, reverse=True):
        _, data = packets[day]
        result = results[day]
        for k, company in source["packets"][day]["rows"].items():
            name = company["name"]
            title = esc(name)+"　"+esc(day)
            if k not in result["rows"]:
                skipped.append(title)
                continue
            links.append(f'<a href="#company-{esc(day)}-{esc(k)}">{title}</a>')
            cards.append(card(day, k, name, data, result))
    full = reports["full"]
    periods = overview(full, "全対象")
    if overlap:
        periods += overview(reports["new_dates"], "既出日を除く")
    calls = Counter(t["actor"] for item in results.values() for t in item.get("logs", []))
    models = " ／ ".join(f"{a}　{esc(name)}　{calls[k]}回" for a, k, name in
                        zip("AB", trial.ACTORS, trial.team_history.MODELS, strict=True))
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜留保と仮説の比較</title><style>{css}
    th,td,.tag{{white-space:normal}}th,td{{line-height:1.5}}</style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>議論の検査　／　個人用</small></header>
    <nav><a href="#companies">銘柄別の確認</a><a href="#method">変えた質問</a></nav>
    <section class="hero"><div class="kicker">{prior.TYPES[kind]}　／　{esc(source["date"])} 時点　／　{len(packets)}日　延べ{len(cards)}社</div>
    <h1>懸念を無理に選ばせていないか</h1>
    <p>強気の根拠と弱気の懸念の両方が記録されると伝えた場合と、懸念を選ばずに留保できることも伝えた場合を比べます。</p>
    <div class="scores">{scores(full)}</div></section>
    <aside class="notice">元の資料は共通です。留保の数や意見の一致だけで、判断の正しさを測ることはできません。
    株価や運用成績の予測には使いません。</aside>
    <section class="box" id="method"><h2>同じ資料で変えた質問</h2>
    <p>当初と同文の反復の後、強気と懸念の両方を記録すると説明しました。
    最後の条件では、次の箇所だけ置き換えています。</p>
    <dl><dt>両方を記録</dt><dd>{esc(study.ORIGINAL)}</dd><dt>留保も明示</dt><dd>{esc(study.OPTIONAL)}</dd></dl>
    <small>追加の依頼　{models}。他の3条件は同じ日の回答を再使用しました。</small>
    <small>既出日　{"、".join(esc(d) for d in overlap) or "なし"}</small></section>
    {periods}<section class="box" id="companies"><h2>会社ごとの比較</h2>
    <nav>{"".join(links)}</nav><p>議論の対象外・当初の保留　{"、".join(skipped) or "なし"}</p>
    <small>「仮説に変化」は、当初と同文反復で同じだった支持・弱める・保留のいずれかが、
    留保も明示した場合に1組以上変わった状態です。</small></section>
    {"".join(cards)}<footer><span>当初の追跡判断は変更していません</span>
    <a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trial.options(parser)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    trial.check(args, parser)
    trial.team_inputs.private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    folder, packets, settings, source = study.inputs(args)
    results = verify(folder, packets, settings, source)
    kind = "live" if args.input else "filing" if args.archive else "chart"
    html = render(packets, results, source, kind)
    with args.out.open("x", encoding="utf-8") as dst:
        dst.write(html)
    print("留保と仮説の比較を保存。新規依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
