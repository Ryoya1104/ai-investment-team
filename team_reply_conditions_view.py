"""反論後に何を確認し、どの条件なら見方が変わるかを比較する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
from html import escape as esc
from pathlib import Path

from swing.forward import digest, JST
import team_condition_changes as changes
import team_deliberation_live_view as live
from team_elements import table, tag
from team_inputs import private_folder
import team_reply_conditions as study
import team_reply_watch as watch

NAMES = {"forward": "通常順", "reverse": "逆順"}
STEPS = ("solo", "control", "answer")
MEANINGS = dict(unchanged="全て同じ", reply="相手の発言を見せた場合だけ変化", other="自分で再考しても変化",
                variable="提示順の間で回答が異なる")
ATTRS = [*study.SCENES, "次の確認"]


def ratings(record, actor, key, field):
    values = {order: tuple(record["rounds"][order][step][actor][key][field] for step in STEPS)
              for order in study.ORDERS}
    a, b = values.values()
    if a != b:
        code = "variable"
    elif a[0] == a[1]:
        code = "unchanged" if a[1] == a[2] else "reply"
    else:
        code = "other"
    return values, code


def match(outcome):
    if outcome["status"] != "observed":
        return None
    signs = outcome["weak"][-1], outcome["support"][-1]
    if None in signs or 0 in signs:
        return None
    return next(k for k, v in study.SCENES.items() if signs == v)


def counted(panel, record):
    modes = Counter()
    common = 0
    for key in panel:
        for field in study.SCENES:
            answers = []
            for actor in study.ACTORS:
                values, code = ratings(record, actor, key, field)
                modes[code] += 1
                answers.extend(row[-1] for row in values.values())
            common += len(set(answers)) == 1
    return modes, common


def choices(item, actor, key, record):
    tests = []
    for order, name in NAMES.items():
        sample = record["rounds"][order]
        target = sample["challenge"][study.other(actor)][key]
        review = target["仮定"]
        first = sample["solo"][actor][key][review]
        final = sample["answer"][actor][key][review]
        tests.append([name, esc(review), esc(target["問い"]), esc(first), esc(final)])
    heading = "<h3>"+study.ACTORS[actor]+"役への質問と答え</h3>"
    challenges = table(["順序", "取り上げた仮定", "相手からの質問", "初回", "質問の後"], tests)
    rows = []
    for field in ATTRS:
        values, code = ratings(record, actor, key, field)
        lines = [" → ".join(map(esc, row)) for row in values.values()]
        label = field
        if field in study.SCENES:
            label += "<small>"+" ／ ".join(map(esc, study.scene(item, field)))+"</small>"
        rows.append([label, *lines, tag(MEANINGS[code], "hold" if code == "variable" else "soft")])
    return heading+challenges+table(["比較条件", "通常順", "逆順", "両順での比較"], rows)


def card(key, item, results, bundle, markets):
    _, reg, _, original, snapshot = bundle
    lab, left, right = (item[k] for k in ("label", "left", "right"))
    label = esc(snapshot["report"]["rows"][lab]["name"])
    subject = original["topics"][lab]
    anchor, concern, counter = (esc(item["evidence"][item["ids"][item[k]]]) for k in ("claim", "left", "right"))
    verdict = esc(original["rounds"]["after"][key]["影響"])
    observations = watch.values(bundle, markets, lab, left, right)
    rows = []
    for h, v in observations.items():
        name = match(v)
        state = "同水準を含む" if not name and v["status"] == "observed" else name or "照合前・不足"
        deadline = esc(reg["scheduled"][int(h)-1])
        rows.append([h+"日目<small>"+deadline+"</small>", watch.state(left, right, v), state])
    timeline = table(["実際の期限", "その日の観測", "同じ組の仮定"], rows)
    views = "".join(choices(item, actor, key, results) for actor in study.ACTORS)
    title = label+"　"+esc(study.tests.CHECK[left])
    text = f"""<section class="box" id="{key}"><div class="heading"><h2>{title}</h2><a href="#top">一覧へ</a></div>
    <h3>元の対話</h3><p>強気の出発点　{anchor}。見直す条件　{esc(subject["見直す条件"])}。</p>
    <p>指摘　<strong>{concern}</strong>。強気側の別の支え　<strong>{counter}</strong>。
    弱気側の再判定　{verdict}。</p><p>元の確認事項　{esc(subject["論点"][left])}</p>
    <h3>実際に確認できた関係</h3>{timeline}
    <p>以下は仮定を示した追加の検討です。矢印は初回、自分だけで再確認、相手の初回と質問を見て再確認の順です。</p>
    {changes.details(changes.evaluate(results, key))}{views}</section>"""
    return f'<a href="#{key}">{title}</a>', text


def render(inputs, result, bundle, markets):
    _, _, spec, panel, previous, cases = inputs
    info, reg, extra, applied, snapshot = bundle
    if (spec["baseline"] != digest(applied) or applied != previous or spec["date"] != reg["date"]
            or spec["source"] != digest(snapshot) or reg["date"] != snapshot["date"]
            or set(cases) != set(reg["initial"]["rows"]) or spec["subjects"] != digest(panel)
            or study.prepare(cases, applied) != (panel, spec["excluded"])):
        raise ValueError("元の対話・指標・実測の日付が一致しません")
    timing = "対象となる日足の組がありません"
    if panel:
        if (result["state"] != "complete" or result["protocol"] != digest(spec) or
                result["date"] != reg["date"] or len(result["logs"]) != study.LIMIT):
            raise ValueError("両順の検討を完了してください")
        first, last = result["logs"][0]["started"], result["logs"][-1]["finished"]
        if live.follow.forward.stamp(first) < live.follow.forward.stamp(extra["finished"]):
            raise ValueError("元の対話より前に追加検査があります")
        timing = f'追加検査　{live.time_label(first)} 〜 {live.time_label(last)}（日本時間）'
    elif result["state"] != "not_applicable":
        raise ValueError("検査対象がないのに回答があります")
    cards = [card(k, item, result, bundle, markets) for k, item in panel.items()]
    nav = "".join(x for x, _ in cards)
    body = "".join(x for _, x in cards)
    modes, common = counted(panel, result)
    note = "元の全論点の対話も補足です。" if info["supplemental"] else "元の全論点の対話は別枠で登録済みです。"
    labels = [(len(panel), "指摘と支えの組"), (modes["reply"], "相手ありだけで変化"),
              (modes["variable"], "順序間で違う"), (common, "両役・両順で再回答一致")]
    scores = "".join(f"<div><b>{n}</b><span>{label}</span></div>" for n, label in labels)
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜問い返しと見直し条件</title><style>{css}
    .chips{{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0}}th,td,.tag,nav a{{white-space:normal}}.tag{{display:inline-block}}small{{margin-top:4px}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>本人用　／　{reg["date"]}</small></header>
    <section class="hero"><div class="kicker">{timing}</div><h1>相手の問いで見方は変わるか</h1>
    <p>当初の説明のあとに同じ2点だけを取り上げ、どんな場合に判断が変わるかを聞きました。</p>
    <div class="scores">{scores}</div></section>
    <aside class="notice">{note} 元の締め切りは {live.time_label(reg["deadline"])} より前。
    この画面の追加検査は事前の判断に含めません。仮定が実際に起きる確率や利益は検証していません。</aside>
    <nav>{nav}</nav>
    <section class="box"><h2>読み方</h2>
    <p>対象があるときは最初に強気と弱気が独立に回答し、双方の引用が正しい場合だけ相手に質問を返します。
    実際の元の指摘と支えの組を出発点に、今後のある1日にそれぞれの関係が変わった場合を仮定します。
    「継続」はその日も同じ関係を観測した場合で、途中の全ての日の維持は前提にしていません。</p>
    <p>矢印で並ぶ最後の2回答はどちらも初回から別々に見直したものです。相手の発言には質問と相手の初回の両方を含みます。
    順序間の違いは同じ資料での再試行と選択肢や仮定の逆順による揺れを区別できません。</p>
    <p>相手ありだけの変化、順序間の違いは、{len(panel)}組 × 4仮定 × 2役の{len(panel)*8}件が対象。
    再回答の一致は、{len(panel)*4}通りの仮定のうち、両方の役が両方の提示順で同じ再回答をした数です。
    「次の確認」は集計に加えません。元の決算同士の組で対象外　{len(spec["excluded"])}件。</p>
    <p>強気の指定は {study.debate.MODELS[0]}、弱気の指定は {study.debate.MODELS[1]}。
    両役が同じ答えを選んだことは正しさを保証しません。</p></section>
    {changes.overview(result, panel)}{body}<footer><span>検証用の対話</span><a href="#top">先頭へ</a></footer></main></body></html>"""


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
        raise ValueError("条件の照合を完了してください")
    markets = {}
    bundle = live.follow.evaluate(live.follow.guard.root_dir(), live.follow.forward.ledger_path(), args,
                                  lambda: datetime.now(JST), observe=watch.collect(markets))
    page = render(inputs, result, bundle, markets)
    with args.out.open("x", encoding="utf-8") as file:
        file.write(page)
    print("初回・独立の見直し・応答後の評価を照合し、実際の観測と分けて表示。新規依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
