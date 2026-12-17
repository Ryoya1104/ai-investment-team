"""中立と判定困難を分け、同じ資料・仮定で両役が示した理由を表示する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from html import escape as esc
from pathlib import Path

from swing.forward import digest, JST
import team_condition_changes as gaps
import team_deliberation_live_view as live
from team_elements import table, tag
from team_inputs import private_folder
import team_pair_reasons as study
import team_reply_conditions as base
import team_reply_conditions_view as first
import team_reply_watch as watch

TITLES = dict(solo="初回", repeat="同文で再試行", defined="説明を追加",
              separate="理由まで回答", self="自分だけで再確認", exchange="相手も読んで再確認")
TARGET = "中立と判定困難"
CONSISTENT = "同じ役で残った"
SWAPPED = "両役が入れ替わった"


def opinions(original, result, key, scenario):
    series = {}
    for stage in TITLES:
        data = original if stage == "solo" else result
        series[stage] = {o: tuple(study.weight(data["rounds"][o][stage][r][key], scenario)
                                  for r in base.ACTORS) for o in base.ORDERS}
    return series


def classification(series):
    unique = set(series)
    if len(unique) != 1:
        return gaps.VARIED
    a, b = next(iter(unique))
    return gaps.gap(a, b)


def effect(series, stage):
    before = [row for k in ("solo", "repeat") for row in series[k].values()]
    group = classification(before)
    if group != TARGET:
        return None
    after = list(series[stage].values())
    kind = classification(after)
    if kind == TARGET:
        return CONSISTENT if after[0] == before[0] else SWAPPED
    return kind


def revisit(states):
    # 各行は理由を初めて求めた回答、単独の再検討、相手を見た再検討。
    values = list(states)
    if len(set(values)) != 1:
        return gaps.VARIED
    a, b, c = values[0]
    if a != b:
        return first.MEANINGS["other"]
    return first.MEANINGS["unchanged"] if c == b else first.MEANINGS["reply"]


def reconsider(record, key, actor, name, field):
    return revisit(tuple(record["rounds"][order][stage][actor][key][name+field]
                         for stage in ("separate", "self", "exchange")) for order in base.ORDERS)


def overview(original, result, panel):
    comparison = [opinions(original, result, key, name) for key in panel for name in base.SCENES]
    changes = {k: dict(Counter(x for row in comparison if (x := effect(row, k)) is not None))
               for k in ("defined", "separate", "self", "exchange")}
    unchanged = changes["defined"]
    total = sum(unchanged.values())
    if any(sum(summary.values()) != total for summary in changes.values()):
        raise ValueError("比較対象の仮定の数が違います")
    return dict(total=len(comparison), main=total, changes=changes,
                initial=dict(Counter(classification(x["solo"].values()) for x in comparison)),
                repeated=dict(Counter(classification([*x["solo"].values(), *x["repeat"].values()])
                                      for x in comparison)),
                final=dict(Counter(classification(x["exchange"].values()) for x in comparison)))


def pairs_text(item):
    return " ／ ".join(map(esc, item))


def explain(original, result, key, scene):
    series = opinions(original, result, key, scene)
    cells = []
    for stage, label in TITLES.items():
        row = series[stage]
        cells.append([label, pairs_text(row["forward"]), pairs_text(row["reverse"]),
                      classification(row.values())])
    relation = effect(series, "defined")
    title = ("主比較の対象外" if not relation else "説明追加後　"+relation)
    unit = tag(title, "hold" if relation in (CONSISTENT, SWAPPED, gaps.VARIED) else "soft")
    contrasts = table(["条件", "通常順　強気 ／ 弱気", "逆順　強気 ／ 弱気", "両順での比較"], cells)
    evidence = []
    for actor in base.ACTORS:
        for order, name in first.NAMES.items():
            answers = result["rounds"][order]
            rows = [answers[s][actor][key] for s in ("separate", "self", "exchange")]
            reasons = [esc(ans[scene+"の評価"]) for ans in rows]
            checks = [esc(ans[scene+"の確認"]) for ans in rows]
            evidence.append([base.ACTORS[actor]+"　"+name,
                             *[a+"<small>確認　"+b+"</small>" for a, b in zip(reasons, checks, strict=True)]])
    steps = table(["担当と提示順", *[TITLES[k] for k in ("separate", "self", "exchange")]], evidence)
    notes = []
    for actor, name in base.ACTORS.items():
        change = reconsider(result, key, actor, scene, "の評価")
        next_step = reconsider(result, key, actor, scene, "の確認")
        notes.append([name, change, next_step])
    return unit+contrasts+steps+table(["担当", "評価と理由の組", "次に確認する項目"], notes)


def section(key, case, inputs, results, bundle, markets):
    original = inputs[4]
    _, reg, _, discussion, snapshot = bundle
    label, left, right = case["label"], case["left"], case["right"]
    company = esc(snapshot["report"]["rows"][label]["name"])
    start = discussion["topics"][label]
    fields = start["根拠資料"]
    checks = watch.values(bundle, markets, label, left, right)
    paths, seen = [], set()
    for h, item in checks.items():
        same = first.match(item)
        if same:
            seen.add(same)
        caption = same or ("同水準を含む" if item["status"] == "observed" else "対応させず")
        paths.append([h+"日目<small>"+reg["scheduled"][int(h)-1]+"</small>",
                      watch.state(left, right, item), caption])
    prices = table(["実際の期限", "確認状況", "同じ組になった仮定"], paths)
    grid = ""
    for name in base.SCENES:
        a, b = base.scene(case, name)
        expanded = " open" if name == "継続" or name in seen else ""
        text = explain(original, results, key, name)
        grid += (f'<details{expanded}><summary>{name}　{esc(a)} ／ {esc(b)}</summary>'
                 f'<p>この仮定の解釈は強気・弱気の順です。指標の読み取り　{study.SIGN[base.SCENES[name]]}</p>'
                 f'{text}</details>')
    name = company + "　" + esc(base.tests.CHECK[left])
    link = f'<a href="#{key}">{name}</a>'
    html = f"""<section class="box" id="{key}"><div class="heading"><h2>{name}</h2><a href="#top">一覧へ</a></div>
    <p>強気の出発点　{esc(fields[case["claim"]])}。見直す条件　{esc(start["見直す条件"])}。</p>
    <p>弱気の指摘　<strong>{esc(fields[left])}</strong>。強気側が挙げた支え　<strong>{esc(fields[right])}</strong>。</p>
    <h3>その後の実測</h3>{prices}<h3>4通りを仮定して聞いた結果</h3>{grid}</section>"""
    return link, html


def summary_rows(summary):
    def listing(row):
        return " ／ ".join(f"{k} {v}件" for k, v in row.items()) if row else "対象なし"

    detail = [[TITLES[k], listing(row)] for k, row in summary["changes"].items()]
    contrast = [[label, listing(summary[k])] for k, label in [("initial", "初回の両順"),
                ("repeated", "初回と同文の再試行の両順"), ("final", "相手も読んだ後の両順")]]
    return ("<h3>初回と再試行で同じ意見差があった仮定だけ</h3>"+table(["条件", "主比較の内訳"], detail)
            + "<h3>全ての仮定での違い</h3>"+table(["比較する回答", "全体の内訳"], contrast))


def verify(inputs, result, bundle):
    _, _, spec, panel, prior, first_inputs = inputs
    data, reg, _, previous, snapshot = bundle
    if (digest(previous) != spec["baseline"] or digest(prior) != spec["prior"]
            or spec["date"] != reg["date"] or reg["date"] != snapshot["date"]
            or spec["source"] != digest(snapshot) or spec["subjects"] != digest(panel)
            or base.prepare(first_inputs[-1], previous) != (panel, spec["excluded"])):
        raise ValueError("元の質問と資料が一致しません")
    timing = "この日の検査対象はありません"
    if panel:
        if (result["state"] != "complete" or prior["state"] != "complete"
                or result["protocol"] != digest(spec) or spec["date"] != result["date"]
                or len(result["logs"]) != study.LIMIT or prior["protocol"] != digest(first_inputs[2])):
            raise ValueError("比較する回答がそろっていません")
        begin, end = result["logs"][0]["started"], result["logs"][-1]["finished"]
        if live.follow.forward.stamp(begin) < live.follow.forward.stamp(prior["logs"][-1]["finished"]):
            raise ValueError("初回と追加質問の時刻が異なります")
        timing = "追加検査　"+live.time_label(begin)+" 〜 "+live.time_label(end)+"（日本時間）"
    elif result["state"] != "not_applicable" or prior["state"] != "not_applicable":
        raise ValueError("対象のない日に回答が含まれています")
    return timing


def render(inputs, result, bundle, markets):
    timing = verify(inputs, result, bundle)
    _, _, _, panel, prior, _ = inputs
    data, reg, *_ = bundle
    sections = [section(key, entry, inputs, result, bundle, markets) for key, entry in panel.items()]
    links = "".join(x for x, _ in sections)
    content = "".join(x for _, x in sections)
    totals = overview(prior, result, panel)
    fixed = totals["changes"]["defined"]
    rows = [(totals["total"], "全ての仮定"), (totals["main"], "主比較の対象"),
            (fixed.get(CONSISTENT, 0), "説明後も同じ意見差"), (fixed.get("同じ", 0), "説明後は同じ評価")]
    stats = "".join(f'<div><b>{n}件</b><span>{title}</span></div>' for n, title in rows)
    notice = "元の全論点も事後の補足です。" if data["supplemental"] else "元の全論点は別枠で登録済みです。"
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜中立と材料不足の点検</title><style>{css}
    th,td,.tag,nav a{{white-space:normal}}.tag{{display:inline-block}}small{{margin-top:4px}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>本人用　／　{reg["date"]}</small></header>
    <section class="hero"><div class="kicker">{timing}</div><h1>「中立」か、判断材料が足りないのか</h1>
    <p>{len(panel)}組の論点に対する4通りの仮定で比べました。主比較の対象は同じ質問を繰り返し、
    提示順を変えても、同じ役が中立、もう一方が判定困難とした仮定です。</p>
    <div class="scores">{stats}</div></section>
    <aside class="notice">{notice} 今回の問いは最初の結果を確認した後の研究用です。
    意見がそろっても、見方が正しいことや利益が出ることは確認できません。初回の判断は変えていません。</aside>
    <nav>{links}</nav>
    <section class="box"><h2>言葉の意味をそろえて読み直す</h2>
    <p>{esc(study.MEANING)}</p>
    <p>「説明を追加」は初回の問いに上記の説明だけを追加。「理由まで回答」では問いの形式も変わります。
    「自分だけ」「相手も」はそれぞれ理由付きの回答から別々に再検討しています。
    強気役に {base.debate.MODELS[0]}、弱気役に {base.debate.MODELS[1]} を指定しました。</p>
    {summary_rows(totals)}
    <p>比較する回答が順序間または再試行で変わったときは「順序間で変動」に含めます。
    最後の2段階で同じ評価でも理由や確認先が異なる場合があります。
    「相手の発言を見せた場合だけ変化」は両順で同じ経過をたどり、自分で見直しただけでは変わらなかった場合です。</p>
    </section>{content}<footer><span>研究用の照合</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    live.follow.arguments(parser)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html" or args.revised and not args.supplement:
        parser.error("未使用のHTMLと、版変更時は補足を指定してください")
    inputs = study.inspect(args)
    result, n = study.evaluate(inputs)
    if n or result["state"] == "held":
        raise ValueError("理由の検査を完了してください")
    markets = {}
    bundle = live.follow.evaluate(live.follow.guard.root_dir(), live.follow.forward.ledger_path(), args,
                                  lambda: datetime.now(JST), observe=watch.collect(markets))
    page = render(inputs, result, bundle, markets)
    with args.out.open("x", encoding="utf-8") as file:
        file.write(page)
    print("見方が分かれた理由と次の確認項目を照合して表示。新規依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
