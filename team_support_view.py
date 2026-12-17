"""高値更新に含まれる根拠を重ねて選んだか、選び直した後の見解と併せて確認する。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

from swing.forward import digest
import team_deliberation_live_view as live
from team_elements import evidence, table, tag
from team_inputs import private_folder
import team_support_trial as study
import team_support_lead_view as leader

STRONG = dict(initial="元の応答", response="同文で再試行", guided="説明を追加",
              filtered="重複を除外", reverse="除外・逆順")
PEER = dict(initial="当時", after="同文で再試行", revised="修正を提示", reversed="逆順の修正を提示")
MEANING = dict(repeat_changed="弱気の評価は元の応答でも変動", correction_varied="修正を見せた2回で評価に差",
               changed="同文では同じ、修正の2回とも変化", same="弱気の評価は4回とも同じ")


def price_check(high):
    if high is None or not high["close"] > max(high["high"], high["mean"]):
        raise ValueError("当初の比較が一致しません")
    return (f'終値 {high["close"]:,.2f}円　／　直前60日の高値 {high["high"]:,.2f}円　／　'
            f'25日平均 {high["mean"]:,.2f}円')


def answer(case, value):
    if value == study.DUPLICATE:
        return tag("根拠が重複", "hold")+"<small>終値が25日線より上</small>"
    if value.startswith(study.talk.REPLY):
        key = value.removeprefix(study.talk.REPLY)
        if case["signs"].get(key) != 1:
            raise ValueError("比較する材料が当初の観測にありません")
        return "影響は限定的<small>支え　"+evidence(case, key)+"</small>"
    return esc(value)


def issue(data, result, key):
    label, left = data["eligible"][key]
    case = data["cases"][label]
    item = result["rows"][key]
    reasons, peer = item["choices"], item["peer"]
    cells = [answer(case, reasons[k]) for k in STRONG]
    control = ("同じ問いでも回答に差" if reasons["initial"] != reasons["response"] else "同じ問いでは同じ回答")
    order = ("選択肢の順序間で差" if reasons["filtered"] != reasons["reverse"] else "順序を変えても同じ回答")
    title = "<h3>弱気の指摘　"+evidence(case, left)+"</h3>"
    note = "<p>"+esc(data["topics"][label]["論点"][left])+"</p>"
    if peer:
        scores = [esc(peer[k]["影響"])+"<small>"+esc(peer[k]["関連"])+"</small>" for k in PEER]
        review = ("<p><b>弱気役の再判定</b>　"+MEANING[study.effect(peer)]+"</p>"
                  +table(["比較", *PEER.values()], [["弱気役", *scores]]))
    elif key in data["duplicates"]:
        review = "<p><b>弱気役の再判定は保留</b>　応答を確認できなかったため、この日の修正前後を比較しません。</p>"
    else:
        review = "<p>元の応答にこの重複はなく、弱気の再判定の比較は対象外です。</p>"
    return (title+note+"<p><b>強気役の答え</b>　"+control+"。"+order+"。</p>"
            + table(["比較", *STRONG.values()], [["強気役", *cells]])+review)


def company(day, label, data, report, result):
    detail = report["daily"][day]
    candidate = detail["companies"][label]
    relevant = [k for k, (lab, _) in data["eligible"].items() if lab == label]
    old = [v for v in detail["items"] if v["label"] == label and v["kind"] == "implied"]
    original = sum(v["stage"] == "initial" for v in old)
    others = sum(v["stage"] == "dialogue" for v in old)
    flag = "同じ材料を複数の論点に使用。" if any(v["uses"] > 1 for v in old) else ""
    markup = "".join(issue(data, result, k) for k in relevant)
    return f"""<p>検査した強気の根拠は、当日終値での直前60日高値の更新です。</p>
    <p>{price_check(candidate["high"])}（候補日基準の調整値）</p>
    <p>同じ観測の再利用　第4版の主な反証への応答 {original}件、全論点の応答 {others}件。{flag}</p>
    {markup}"""


def source(args):
    if getattr(args, "support_lead", False):
        return leader.lead.inputs(args)
    return study.prepare(args), None


def charts(bundle, comparison=None):
    _, _, samples, prior = bundle
    results, n = study.replay(bundle)
    if n or prior["checksum"] != digest({k: v for k, v in prior.items() if k != "checksum"}):
        raise ValueError("資料の確認が必要です")
    counts = study.summarize(samples, results)
    notes, summary = leader.compare(comparison, results) if comparison else ({}, "")
    entries, stamps = {}, []
    for day, (plan, data) in samples.items():
        result = results[day]
        if plan["date"] != day or plan["origin"] != digest(prior):
            raise ValueError("元の高値・日足の確認記録が異なります")
        if not data:
            continue
        if result["date"] != day or result["protocol"] != digest(plan):
            raise ValueError("議論の時点と資料を照合できません")
        if result["state"] == "complete":
            logs = result["logs"]
            stamps.append((logs[0]["started"], logs[-1]["finished"]))
        labels = sorted({x[0] for x in data["eligible"].values()})
        for label in labels:
            entries[day, label] = company(day, label, data, prior, result)+notes.get((day, label), "")
    if not notes.keys() <= entries.keys():
        raise ValueError("統括と議論の対象会社が異なります")
    if stamps:
        start, end = min(a for a, _ in stamps), max(b for _, b in stamps)
        timing = "追加検査　"+live.time_label(start)+" 〜 "+live.time_label(end)+"（日本時間）"
        if counts.get("peer_held"):
            timing += "。予定した検査を完了した日のみの時刻です"
    elif counts.get("peer_held"):
        timing = "弱気役の再判定は保留。強気役の回答のみ照合しました"
    else:
        timing = "今回の根拠の選び直しは対象なし"
    return entries, counts, timing, summary


def daily(args, bundle):
    inputs, comparison = source(args)
    prior = inputs[-1]
    data, reg, saved, result, _ = bundle
    day = reg["date"]
    if (prior["date"] != day or set(prior["daily"]) != {day} or prior["saved"] != digest(saved)
            or prior["discussion"] != digest({day: result})
            or prior["mode"] != ("supplement" if data["supplemental"] else "live")):
        raise ValueError("表示している実測の日付・登録と根拠の確認が異なります")
    sections, _, timing, _ = charts(inputs, comparison)
    notes = {}
    for (_, label), body in sections.items():
        if prior["daily"][day]["companies"][label]["code"] != reg["initial"]["rows"][label]["code"]:
            raise ValueError("表示する銘柄と当初の高値の照合が異なります")
        notes[label] = (f'<details><summary>追加の点検　高値更新から分かることを二重に数えたか</summary>'
                        f'<p>{study.audit.NOTE}</p><small>{timing}。{CAUTION}</small>{body}</details>')
    return notes, timing


CAUTION = ("候補日の初回判断や優先は変えません。同じ日の複数の応答を同時に修正した場合、"
           "一つの応答の効果だけを特定できません。")


def overview(prior, counts):
    initial, group = [prior["counts"][k] for k in ("initial", "dialogue")]
    summary = []
    for flag, row in (("第4版の主な反証に回答", initial), ("全ての論点に回答", group)):
        summary.append([flag, str(row["total"]), str(row["implied"]),
                        str(row["companies"]), str(row["codes"])])
    first = table(["議論の範囲", "別の支えを引用", "高値更新と重複", "該当の延べ社数", "銘柄数"], summary)
    if not counts.get("eligible"):
        return first+"<p>全論点の応答で該当の根拠を選べた会社はありません。</p>"
    rows = []
    for k, title in STRONG.items():
        rule = "選択不可" if k in ("filtered", "reverse") else "選択可能"
        rows.append([title, rule, str(counts.get(k, 0))+"件"])
    metrics = table(["強気側の条件", "25日線超を支えにする回答", "重複した応答数"], rows)
    votes = [[name, str(counts.get("peer_"+k, 0))+"件"] for k, name in MEANING.items()]
    if counts.get("peer_held"):
        votes.append(["応答未確認で再判定を保留", str(counts["peer_held"])+"件"])
    peer = table(["弱気の影響判定の変化", "該当の論点"], votes)
    return f"""{first}
    <p>上の表は、別の材料を支えにした反論だけが対象です。
    ここからは、元の全論点の質問で重複する根拠を選べた{counts["eligible"]}件を比べます。
    選ばなかった例も含めています。</p>{metrics}
    <p>同じ質問でも応答が変わったのは{counts.get("baseline_varied", 0)}件です。
    当初と同じ問いで2回とも根拠が重複した{counts.get("twice", 0)}件のうち、
    説明を加えても重複したのは{counts.get("guided_after_twice", 0)}件です。
    重複を選択肢から外した後、並べ方で答えが異なったのは{counts.get("order_varied", 0)}件です。</p>
    <h3>弱気役の確認　元の応答が重複した{counts.get("initial", 0)}件</h3>
    <p>相手に見せる応答は、当初の全論点のうち重複した箇所だけを選び直した回答に差し替えました。
    元の応答をもう一度見せるだけで評価が変わる場合は、先に区別します。</p>{peer}"""


def render(bundle, comparison=None):
    prior = bundle[-1]
    entries, counts, timing, summary = charts(bundle, comparison)
    mode = dict(supplement="実測の補足", live="実測の登録後に再検討", filing="月初の事後検査")[prior["mode"]]
    stats = [("重複を選べた論点", counts.get("eligible", 0)), ("元の応答で重複", counts.get("initial", 0)),
             ("同じ問いで再び重複", counts.get("twice", 0)), ("説明後も重複が継続", counts.get("guided_after_twice", 0))]
    scores = "".join(f"<div><span>{k}</span><b>{v}件</b></div>" for k, v in stats)
    links, content = [], []
    for (day, label), note in entries.items():
        item = prior["daily"][day]["companies"][label]
        codes = item["code"]
        title = esc(day+"　"+item["name"]+"　"+(codes[:4] if codes.endswith("0") else codes))
        ident = day+"-"+label
        links.append(f'<a href="#{ident}">{title}</a>')
        content.append(f'<article id="{ident}"><div class="heading"><h2>{title}</h2>'
                       f'<a href="#index">一覧へ</a></div>{note}</article>')
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <title>AI投資チーム｜反論の根拠</title><style>{css}
    th,td,.tag,nav a{{white-space:normal}}small{{margin-top:4px}}h3{{margin:18px 0 8px}}
    </style></head><body><main id="top">
    <header><div class="brand"><i class="mark"></i>AUTOVEST</div><small>本人用　／　{mode}</small></header>
    <section class="hero"><div class="kicker">{timing}</div><h1>高値突破の裏付けを二重に数えたか</h1>
    <p>{study.audit.NOTE}</p><div class="scores">{scores}</div></section>
    <aside class="notice">調査対象は候補時点の値動きです。その後も当初の高値を保つかどうかは別途確認します。
    選択肢から外せば重複は防げます。議論の正しさや利益への効果は別に確かめる必要があります。{CAUTION}</aside>
    <section class="box"><h2>元の議論と根拠を選び直した結果</h2>{overview(prior, counts)}{summary}
    <small>強気役の指定 {study.audit.debate.MODELS[0]}、弱気役の指定 {study.audit.debate.MODELS[1]}。
    元の回答を確認した後に設計した検査です。</small></section>
    <section class="box" id="index"><h2>候補日と会社から確認する</h2>
    <nav>{"".join(links) or "該当なし"}</nav></section>{"".join(content)}
    <footer><span>追加の検証　／　発注なし</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    study.audit.options(parser)
    parser.add_argument("--support-lead", action="store_true")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    study.audit.check(parser, args)
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html":
        parser.error("新しいHTMLファイルを指定してください")
    page = render(*source(args))
    with args.out.open("x", encoding="utf-8") as file:
        file.write(page)
    print("反論の支えを点検。モデルの依頼・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
