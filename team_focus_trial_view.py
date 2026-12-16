"""統括が何を残し何を先に調べるか、選択肢の順序と再試行に分けて表示する。"""
from __future__ import annotations

import argparse
from collections import Counter
from html import escape as esc
from pathlib import Path

from earnings_study import read
from swing.forward import digest
from team_elements import table, tag
import team_focus_trial as trial

TITLES = dict(original="当初", repeat="同文を再試行", separate="両方を記録と明示")
TYPES = dict(live="実測の当初資料", chart="月初の日足", filing="月初の日足と決算")
NEXT = "次の確認"
CAUTION = "重視する懸念"


def verified(root, packets, settings, source):
    results, count = trial.conduct(root, packets, settings)
    if count or set(results) != set(packets) or set(packets) != set(source["packets"]):
        raise ValueError("比較する日の確定記録が不足しています")
    for day, (spec, data) in packets.items():
        result = results[day]
        if not data and result["state"] == "not_applicable":
            continue
        if result["state"] != "complete" or not data:
            raise ValueError("確認先の比較が保留です")
        final = read(root / day / "focus" / "result" / (day+".json"))
        if (final != dict(result, checksum=digest(result)) or result["turns"]["original"] != data["initial"]
                or result["protocol"] != digest(spec) or len(result["logs"]) != trial.LIMIT):
            raise ValueError("質問・原回答・完了記録の照合に失敗しました")
    return results


def readings(item, mode, k):
    return [item["turns"][mode][a][order][k] for a in trial.ACTORS for order in trial.ORDERS]


def repeat_changes(results, field):
    counts = Counter()
    for item in results:
        for label in item["rows"]:
            answers = [readings(item, m, label) for m in trial.MODES]
            for first, again, split in zip(*answers, strict=True):
                key = ("repeat" if first[field] != again[field] else
                       "separate" if first[field] != split[field] else "same")
                counts[key] += 1
    return counts


def abstentions(results, field):
    blank = "判断保留" if field == "仮説" else trial.ex.SKIP
    counts = Counter()
    for item in results:
        for label in item["rows"]:
            answers = [readings(item, m, label) for m in trial.MODES]
            for first, again, split in zip(*answers, strict=True):
                values = [first[field], again[field], split[field]]
                for mode, value in zip(trial.MODES, values, strict=True):
                    counts[mode] += int(value == blank)
                counts["specific"] += int(first[field] == again[field] == blank != split[field])
                counts["new_hold"] += int(first[field] == again[field] and first[field] != blank == split[field])
    return counts


def comparison(data, results, title):
    rows, changes, orders, choices, shifts, holds = [], [], [], [], [], []
    for m, name in TITLES.items():
        group = data["conditions"][m]
        fields = group["fields"]
        x, y = fields[NEXT], Counter(group["choices"])
        rows.append([name, *[x.get(key, 0) for key in ("any_order", "order_a", "order_b", "models", "unanimous")]])
        orders.append([name, *[fields[k].get("any_order", 0) for k in trial.FIELDS], group["split"]])
        choices.append([name, y["claim"], y["main"], y["other"], y["skip"]])
    for field in trial.FIELDS:
        c = repeat_changes(results, field)
        changes.append([field, c["same"], c["repeat"], c["separate"]])
        h = abstentions(results, field)
        holds.append([field, *[h[k] for k in trial.MODES], h["specific"], h["new_hold"]])
    for a, b in (("original", "repeat"), ("original", "separate"), ("repeat", "separate")):
        c = Counter(data["changes"][a+"_"+b])
        shifts.append([TITLES[a]+" → "+TITLES[b], c["resolved"], c["appeared"], c["both"], c["neither"]])
    return f"""<section class="box"><h2>{title}　延べ{data["companies"]}社</h2>
    <p>最初の確認先が選択肢の順で変わるか、モデルで異なるかを会社ごとに数えました。</p>
    {table(["質問", "順で変化", "Aで変化", "Bで変化", "モデル間に差", "4回答一致"], rows)}
    <small>「順で変化」はA、Bの一方でも変わった会社。モデル間は同じ順の回答が一つでも異なる会社。
    4回答の一致には全員留保を含みます。一致だけで正しさは分かりません。</small>
    <details><summary>入れ替わった会社数と、強気・弱気の違い</summary>
    {table(["質問の比較", "差が消えた", "差が生じた", "両方に差", "差なし"], shifts)}
    <p>選択肢の順で変わった項目です。強気と懸念の交代は、強気の根拠と懸念の間で先に見る項目が変わった会社です。</p>
    {table(["質問", *trial.FIELDS, "強気と懸念の交代"], orders)}
    <p>最初の確認先の内訳です。1社につき4回答あります。</p>
    {table(["質問", "強気の見直し", "重視した懸念", "別の懸念", "留保"], choices)}</details>
    <details><summary>懸念を無理に選んでいないか</summary>
    <p>各質問での留保の数と、当初と同文の再試行が一致した場合の変化を表示します。</p>
    {table(["項目", "当初の留保", "再試行の留保", "明示後の留保", "留保から選択へ", "選択から留保へ"], holds)}
    <small>資料を増やさずに留保が減っても、裏付けが増えたとはいえません。</small></details>
    <details><summary>同じモデル・同じ順での揺れ</summary>
    <p>初回と同文での再試行が違った組は「同文でも変化」にだけ数えます。</p>
    {table(["項目", "全て同じ", "同文でも変化", "明示したときだけ変化"], changes)}
    <small>初回と再試行が一致しても、変化の原因が質問文とは限りません。</small></details></section>"""


def note(topic, key):
    if key == trial.ex.SKIP:
        return "留保"
    return esc(key)+"　"+esc(topic["根拠資料"][key])


def verdict(item, label, topic):
    votes = [v[NEXT] for v in readings(item, "separate", label)]
    facts = item["rows"][label]["separate"]["metrics"][NEXT]
    if facts["unanimous"]:
        if votes[0] == trial.ex.SKIP:
            return tag("全員留保", "hold")
        return tag("4回答一致")+" "+note(topic, votes[0])
    flags = []
    if facts["any_order"]:
        flags.append("順で変化")
    if facts["models"]:
        flags.append("モデルで相違")
    if trial.ex.SKIP in votes:
        flags.append("留保あり")
    return tag("・".join(flags), "hold")+" "+esc(" ／ ".join(dict.fromkeys(votes)))


def card(key, name, day, k, topic, item):
    original = topic["強気"]
    chosen = readings(item, "separate", k)
    important = Counter(row[CAUTION] for row in chosen)
    first = Counter(row[NEXT] for row in chosen)
    checks = [[note(topic, original), esc(topic["見直す条件"]), "—", first[original]]]
    for label, question in topic["論点"].items():
        checks.append([note(topic, label), esc(question), important[label], first[label]])
    checks.append(["留保", "判断しない", important[trial.ex.SKIP], first[trial.ex.SKIP]])
    missing = " ／ ".join(esc(x) for x in topic["資料の不足"].values()) or "明記なし"
    lines = []
    for mode, title in TITLES.items():
        for description, vote in zip(("A 通常順", "A 逆順", "B 通常順", "B 逆順"),
                                     readings(item, mode, k), strict=True):
            lines.append([title+"<small>"+description+"</small>", *[esc(vote[field]) for field in trial.FIELDS]])
    return f"""<article id="{key}"><div class="heading"><h2>{esc(name)}　{esc(day)}</h2>
    <a href="#companies">会社一覧へ</a></div>
    <p>先に見る項目　{verdict(item, k, topic)}</p>
    <p class="rail">強気の根拠　{note(topic, original)}<br>見直す条件　{esc(topic["見直す条件"])}</p>
    <h3>忘れずに点検する項目</h3><small>両方を記録すると伝えた場合の4回答。0件の懸念も残します。</small>
    {table(["当初の観測", "次の点検", "重い懸念", "先に見る"], checks)}
    <small>資料の不足　{missing}</small>
    <details><summary>初回・同文の反復・両方を記録と明示した場合の全回答</summary>
    {table(["条件と担当", *trial.FIELDS], lines)}</details></article>"""


def render(source, packets, results):
    overlap = source["overlap"]
    info = trial.aggregate(results, overlap)
    index, cards, omitted = [], [], []
    skipped = Counter()
    for day in sorted(packets, reverse=True):
        spec, data = packets[day]
        rows = source["packets"][day]["rows"]
        used = set(results[day]["rows"])
        if used - set(rows) or (data and used != set(data["topics"])):
            raise ValueError("元の会社・日付と記録を照合できません")
        if not data:
            skipped[spec["initial"]] += 1
        for label, company in rows.items():
            name = company["name"]
            title = esc(name)+"　"+esc(day)
            if label not in used:
                omitted.append(title)
                continue
            key = "case-"+day+"-"+esc(label)
            index.append(f'<a href="#{key}">{title}</a>')
            cards.append(card(key, name, day, label, data["topics"][label], results[day]))
    kind, = {spec["mode"] for spec, _ in packets.values()}
    periods = comparison(info["full"], list(results.values()), "全対象")
    if overlap:
        kept = [v for d, v in results.items() if d not in overlap]
        periods += comparison(info["new_dates"], kept, "既出日を除外")
    totals = info["full"]["conditions"]
    counts = "".join(f'<div><b>{totals[m]["fields"][NEXT].get("any_order", 0)}社</b><span>{name}</span></div>'
                     for m, name in TITLES.items())
    calls = Counter(t["actor"] for item in results.values() for t in item.get("logs", []))
    models = " ／ ".join(f"{a}　{esc(model)}　{calls[actor]}回" for a, actor, model in
                        zip("AB", trial.ACTORS, trial.team_history.MODELS, strict=True))
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜確認先の違い</title><style>{css}
    th,td,.tag{{white-space:normal}}</style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>対話の記録　／　個人用</small></header>
    <nav><a href="#companies">銘柄ごとの確認先</a><a href="#method">試験の対象</a></nav>
    <section class="hero"><div class="kicker">{TYPES[kind]}　{esc(source["date"])} 時点　／　{len(packets)}日</div>
    <h1>先に調べる項目が、選択肢の順で変わった会社</h1>
    <p>対象は延べ{len(cards)}社。強気の見直し条件と最も重い懸念を両方残すと伝える前後を、同文の反復と比べます。</p>
    <div class="scores">{counts}</div></section>
    <aside class="notice">仮説の支持、重視する懸念、先に見る項目は別の問いです。
    一致しない場合にも当初の確認事項を残します。元の銘柄選択や売買判断には使いません。</aside>
    {periods}<section id="method" class="box"><h2>試験の対象</h2>
    <p>既出の日　{" ／ ".join(esc(d) for d in overlap) or "なし"}</p>
    <p>候補なし {skipped["no_candidates"]}日、元の段階で保留 {skipped["held"]}日、
    議論の対象なし {skipped["complete"]}日。</p>
    <p>議論の対象外　{"、".join(omitted) or "なし"}</p>
    <small>指定したモデルと今回の比較の追加依頼数　{models}。当初の回答は元の記録から再使用。
    同じ会社の回答を複数の独立した事例として扱いません。</small></section>
    <section id="companies" class="box"><h2>銘柄ごとの確認先</h2><nav>{"".join(index)}</nav></section>
    {"".join(cards)}<footer><span>個人用の研究記録</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trial.options(parser)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    trial.check(args, parser)
    trial.team_inputs.private_folder(args.out.parent)
    if args.out.suffix.lower() != ".html" or args.out.exists():
        parser.error("新しいHTMLファイルを指定してください")
    root, packets, settings, source = trial.inputs(args)
    results = verified(root, packets, settings, source)
    html = render(source, packets, results)
    with args.out.open("x", encoding="utf-8") as dst:
        dst.write(html)
    print("統括の確認先の比較を保存。追加依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
