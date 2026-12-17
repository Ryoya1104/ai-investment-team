"""補足した決算の事実、議論と後日の確認を同じ月初の会社ごとに表示する。"""
from __future__ import annotations

import argparse
from datetime import datetime
from decimal import Decimal as D
from html import escape as esc
from pathlib import Path

import light_news
from swing.forward import digest
from team_elements import table, tag
import team_exchange as ex
import team_history_score as moves
from team_history_view import anchor, company
import team_independent_review as separate
from team_inputs import private_folder
from team_monthly_cash_view import percent
import team_partial_finance as finance
import team_pair_review as pair_review
import team_priority_score as priority
import team_risk_notes as notes
import team_statement_dialogue as debate
import team_statement_watch as watch

STAGES = dict(first="反証側", repeat="同文で反復", reverse="選択肢を逆順",
              reply="強気側の応答", after="反証側の再検討")
ARMS = dict(initial="当初の資料", added="業績の補足あり")
STATUS = dict(review="見直し条件に到達", maintained="根拠を維持", recovered="一度割り込み回復",
              not_due="期間未到来", unpublished="期間内の公表なし", empty="開示履歴が空",
              same_period="同じ期末の発表", older_period="過去の期末の発表のみ", missing="資料不足",
              no_origin="当初の決算を特定できず", ambiguous="同時刻の発表が複数", invalid="照合不可",
              held="前年との比較保留", notes="注記の確認が必要", basis_changed="区分・基準に違い",
              growth_unavailable="増減率は未確認", no_period="前年同期資料なし",
              inconsistent="同じ実績を特定できず", different_year="予想年度が異なる")
FIELDS = ("仮説全体", "次の確認", "業績面", "主な材料")


def timestamp(value):
    return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M:%S")


def caution(item):
    details = finance.statements(item)
    lines = []
    for key in ("当期の注記", "前年同期の注記"):
        if details[key]:
            lines.append(key+"　"+"、".join(details[key]))
    return "<small>"+"<br>".join(esc(v) for v in lines+["増減への影響は未確認"])+"</small>" if lines else ""


def information(item):
    if item["state"] == "held":
        return esc(ex.COMPARISON_GAPS.get(item["reason"], STATUS.get(item["reason"], "前年との比較保留")))
    facts = finance.statements(item)
    origin = item["dates"]["current"]
    earlier = item["dates"]["previous"]
    return (f'{esc(facts["Sales"])} ／ {esc(facts["OP"])}{caution(item)}'
            f'<small>期末 {esc(origin["end"])} と前年同期 {esc(earlier["end"])}　'
            f'公表 {timestamp(origin["published"])} ／ 前年分 {timestamp(earlier["published"])}</small>')


def outcome(row):
    if row["varied"]:
        return tag("揺れあり", "hold")
    if row["moved"]:
        return tag("各条件で安定し相違")
    if not row["same"]:
        raise ValueError("判定を比較できません")
    return tag("一致", "soft")


def conversation(result, label):
    evidence = result["rows"][label]
    comparisons, transcript = [], []
    for field in FIELDS:
        row = evidence[field]
        comparisons.append([field, outcome(row), *[" ／ ".join(esc(v) for v in row[arm]) for arm in ARMS],
                            " → ".join(esc(v) for v in row["final"])])
    for phase, speaker in STAGES.items():
        cells = [speaker]
        for arm in ARMS:
            answer = result["rounds"][arm][phase][label]
            major = (esc(answer["応答"]) if phase == "reply" else
                     esc(answer["仮説全体"])+" ／ 業績面は"+esc(answer["業績面"]))
            cells.append(major+f'<small>主な材料　{esc(answer["主な材料"])}<br>次の確認　{esc(answer["次の確認"])}</small>')
        transcript.append(cells)
    return f"""<div class="discussion"><h3>業績の事実を補ったときの差</h3>
    {table(["項目", "反復の結果", "当初の資料", "補足あり", "応答後の両条件"], comparisons)}
    <small>各資料の3回答は初回、同文の反復、選択肢逆順。右端は応答後の「当初の資料 → 補足あり」です。</small>
    <details><summary>両条件の対話を順に読む</summary>
    {table(["検討の段階", *ARMS.values()], transcript)}
    <small>応答には反証側の初回だけを渡しました。反証側はその応答と自分の初回を読み、再検討しました。</small>
    </details></div>"""


def returns(market, calendar, code, day, size, last):
    begin = calendar.index(day)+1
    dates = calendar[begin:begin+size]
    if len(dates) != size or dates[-1] != last:
        raise ValueError("比較期間と日付が合いません")
    stock = moves.series_return(market, code, day, dates)
    etf = moves.series_return(market, moves.light_day.BENCHMARK_CODE, day, dates)
    if etf is None:
        raise ValueError("比較対象の日足が不明です")
    if stock is None:
        return ["日足不足", percent(str(etf)), "—"]
    return [percent(str(stock)), percent(str(etf)), percent(str(D(str(stock))-D(str(etf))))[:-1]+"pt"]


def status(item):
    state = item.get("test", item["status"])
    return STATUS.get(state, "確認を保留")


def review_day(row):
    item = row["claim"]
    note = status(item)
    if item.get("first"):
        note += "<small>初回 "+esc(item["first"])+"</small>"
    if item.get("published"):
        note += "<small>実績等 "+timestamp(item["published"])+"</small>"
    for key, detail in row["prices"].get("anchors", {}).items():
        caption = "候補日前日の25日線" if key == "R1" else "候補日の5営業日前の終値"
        ending = ("未満", "同値", "超")[detail["values"][-1]+1]
        values = (("超えた初日", "first_above"), ("以下の初日", "first_not_above"))
        dates = " ／ ".join(text+" "+esc(detail[k]) for text, k in values if detail[k])
        note += f"<small>{caption}　{ending}<br>{dates}</small>"
    return note


def publication(facts):
    if not facts["first"]:
        return "履歴が空" if facts["history"] == "empty" else "対象開示なし"
    kinds = "、".join(light_news.TITLES[k] for k in facts["categories"])
    return f'{esc(kinds)}<small>{timestamp(facts["first"])}　以降を含め計{facts["amount"]}件</small>'


def actual(item):
    if "details" not in item:
        return status(item)
    detail = information(item["details"])
    if item["details"]["state"] == "held":
        detail += "<small>"+timestamp(item["published"])+"</small>"
    if item["corrected_before"]:
        detail += "<small>その前または同時に候補時と同じ期末の発表あり</small>"
    if item["changed_basis"]:
        detail += "<small>候補時から会計基準または連結・単体の区分に変化</small>"
    return detail


def subsequent(item, calendar, market, day):
    rows, updates = [], []
    for num in watch.history.PERIODS:
        stage = f"{num}営業日"
        row = item["horizons"][str(num)]
        if row["status"] == "not_due":
            rows.append([stage, "期間未到来", "—", "—", "—"])
            continue
        last = row["last"]
        move = returns(market, calendar, item["code"], day, num, last)
        if (move[0] == "日足不足") != (row["prices"]["status"] == "missing"):
            raise ValueError("価格と根拠の点検状態が異なります")
        rows.append([stage+"<small>"+esc(last)+"</small>", review_day(row), *move])
        release = row["releases"]
        updates.append([stage, publication(release), actual(release["next"])])
    event = table(["期日まで", "最初の開示", "次の実績を前年同期と比較"], updates) if updates else ""
    return f"""<section class="later"><h3>後日の検証</h3>
    <small>候補日の次の始値から各期日の終値。ETFは1306。費用・配当・税を含みません。</small>
    {table(["期間", "当初の根拠", "銘柄", "ETF", "差"], rows)}
    {event}</section>"""


def per_company(day, label, report, bundle, decisions, financial, item, checked, independent, explanation=""):
    _, samples, _, verified, source, market = bundle
    entry = verified["daily"][day][label]
    origin = samples[day][1]
    claim = origin["prior"][label]["強気"]
    evidence = ex.observation(origin["cases"][label], claim)
    if (claim != item["case"]["key"] or entry["code"] != item["code"] or financial["code"] != item["code"]
            or entry["screen"]["status"] != "passed" or report["daily"][day]["codes"][label] != entry["code"]):
        raise ValueError("当初の会社または根拠と異なります")
    lead = label in report["daily"][day]["groups"]["lead"]
    rating = decisions[day]["risks"][label]["確認"]
    group = "統括の優先" if lead else "統括の優先外"
    pid = anchor(day)+"-"+label
    trial = ""
    discussion = ""
    if item["case"]["statement"]:
        if label not in checked["rows"] or financial["state"] != "partial":
            raise ValueError("業績の対話または復元資料がありません")
        trial = conversation(checked, label)
        summary = outcome(checked["rows"][label]["仮説全体"])
    else:
        summary = tag("独立確認のみ", "soft")
    topics, result = independent
    extra = [separate.display(v, k, result) for k, v in topics.items() if v["company"] == label]
    if len(extra) != len(item["case"]["independent"]):
        raise ValueError("独立確認に対応する回答がありません")
    if extra:
        discussion = ('<details><summary>独立した確認で挙がった問い　'+str(len(extra))+"件</summary>"
                      +"".join(extra)+"</details>")
    title = company(entry)
    trace = subsequent(item, source["calendar"], market, day)
    presentation = ("両指標の率がそろわず当初は業績比較を保留。金額で確認した内容"
                    if financial["state"] == "partial" else "当初の業績資料での確認")
    row = [f'<a href="#{pid}">{esc(day)}</a>', title, group, summary]
    page = f"""<article id="{pid}"><div class="heading"><div><small>{day}　／　{group}　／　当初のリスクは{esc(rating)}</small>
    <h2>{title}</h2></div><a href="#companies">会社一覧</a></div>
    <div class="grid"><div class="pane"><h3>当初の強気の根拠</h3><p>{esc(evidence)}</p>
    <small>見直す条件　{esc(ex.CHECKS[claim])}</small></div>
    <div class="pane"><h3>{presentation}</h3><p>{information(financial)}</p></div></div>
    {trial}{explanation}{discussion}{trace}</article>"""
    return row, page


def intro(counts, fields, facts, track):
    total = counts.get("companies", 0)
    all_view = fields["仮説全体"]
    checked = []
    for name in FIELDS:
        record = fields[name]
        values = [str(record.get(k, 0)) for k in ("same", "moved", "varied", "after_changed")]
        checked.append([name, *values])
    n = facts.get("partial", 0)
    later = []
    for num, data in track.items():
        reports = data["next"]
        next_count = sum(reports.get(k, 0) for k in ("prepared", "partial", "held"))
        later.append([num+"営業日", str(data["due"]), str(data["first"]), str(next_count)])
    return f"""<section class="hero"><div class="kicker">月初の材料で再検証　／　本人用　／　発注なし</div>
    <h1>決算の事実で、銘柄全体の見方は変わったか</h1>
    <p>元の強気の主張を固定し、売上高と営業損益の変化を補った場合と比べました。</p>
    <div class="scores"><div><span>両条件で検討</span><b>延べ{total}社</b></div>
    <div><span>3回ずつで同じ見方</span><b>{all_view.get("same", 0)}社</b></div>
    <div><span>3回ずつで違う見方</span><b>{all_view.get("moved", 0)}社</b></div>
    <div><span>どちらかで揺れ</span><b>{all_view.get("varied", 0)}社</b></div></div></section>
    <aside class="notice">当初の統括による優先と仮の損益は変更していません。
    「追跡」は上昇仮説の観察対象です。「補強材料あり」でも営業赤字の継続や営業損益の欠損に注意してください。
    評価の変化だけでは成績が向上したとは言えません。</aside>
    <section class="box"><h2>何が変わったか</h2>
    <p>同じ資料で通常、同文反復、選択肢逆順の回答を比較しました。両条件で3回答がそろい、
    補足の有無で別の答えになった場合だけ「相違」です。</p>
    {table(["反証側の回答", "一致", "相違", "揺れあり", "応答後の両条件で差"], checked)}
    <small>右端は応答を読んだ後の両条件を直接比較した数で、回答が揺れた会社も含みます。
    業績の資料がないときは業績面を保留し、比較の不足を挙げる設定です。
    元の主張と次に調べる点の違いを分けて見てください。</small></section>
    <div class="grid"><section class="pane"><h3>月初の資料からの補足</h3>
    <p>両方の増減率がそろわなかった延べ{n}社から、売上高{facts.get("Sales", 0)}社と営業損益{facts.get("OP", 0)}社の
    金額の方向を確認。どちらかの期に注記があったのは{facts.get("with_flags", 0)}社です。</p>
    <small>仮条件外{counts.get("仮条件外", 0)}社、当初の強気の主張なし{counts.get("主張なし", 0)}社、
    比較できる金額なし{counts.get("金額なし", 0)}社は、この業績の対話から外しました。</small></section>
    <section class="pane"><h3>後日に確認できた開示</h3>
    {table(["期間", "期日到来", "開示あり", "次の実績あり"], later)}
    <small>独立確認の追加の問いだけを扱った会社も含みます。実績の公表と前年同期比の比較可否は別です。</small>
    </section></div>"""


def complete(data):
    if data.get("checksum") != digest({k: v for k, v in data.items() if k != "checksum"}):
        raise ValueError("保存済みの結果が異なります")


def render(report, bundle, decisions, financial, independent, batch, later, pairs=None):
    for data in (report, financial, later):
        complete(data)
    _, samples, _, verified, source, _ = bundle
    if (report["decisions"] != digest(decisions) or report["source"] != digest(source)
            or report["schedule"] != digest(verified) or later["plan"] != watch.PLAN
            or later["source"] != financial["source"] or not later["date"] == financial["date"] == source["date"]
            or not samples.keys() == later["daily"].keys() == financial["daily"].keys()):
        raise ValueError("元の判断や業績の入力に相違があります")
    targets = watch.select(bundle, independent[0], batch[0])
    if later["targets"] != digest(targets) or any(
            targets[d] != {lab: r["case"] for lab, r in daily.items()} for d, daily in later["daily"].items()):
        raise ValueError("点検した問いとその後の対象が一致しません")
    separate.trial.summarize(*independent)
    tally = debate.summarize(*batch)
    totals = intro(tally["counts"], tally["fields"], financial["totals"], watch.summary(later))
    overview, explain = pair_review.sections(pairs, batch, financial, verified["daily"])
    cards, rows = [], []
    for d, daily in sorted(later["daily"].items()):
        details = independent[0][1][d][1], independent[1][d]
        for label, item in sorted(daily.items()):
            line, word = per_company(d, label, report, bundle, decisions, financial["daily"][d][label],
                                     item, batch[1][d], details, explain.get((d, label), ""))
            rows.append(line)
            cards.append(word)
    if any(lab not in targets[d] or not targets[d][lab]["statement"] for d, lab in explain):
        raise ValueError("説明がある会社を確認できません")
    style = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>決算を補った議論とその後</title><style>{style}
    th{{white-space:normal}}td{{overflow-wrap:anywhere}}.discussion{{margin:20px 0}}
    .later{{border-top:2px solid var(--line);margin-top:22px;padding-top:15px}}
    .later h3{{color:var(--teal)}}.grid .pane table{{font-size:14px}}
    </style></head><body><main id="top"><header><div class="brand"><span class="mark"></span>AUTOVEST</div>
    <small>{min(samples)} 〜 {source["date"]}　／　月初{len(samples)}回　／　事後検証</small></header>
    <nav><a href="#companies">会社別の結果</a><a href="#method">資料と検証方法</a>
    {'<a href="#pairs">説明を加えた差</a>' if overview else ""}</nav>
    {totals}{overview}<section class="box" id="companies"><h2>会社別の結果　延べ{len(rows)}社</h2>
    <p>日付から会社別の議論へ移動できます。独立確認のみの会社は別の問いを点検しています。</p>
    {table(["候補日", "会社", "当初の選択", "補足で仮説全体が変わったか"], rows)}</section>
    <details class="box" id="method"><summary>資料と検証方法</summary>
    <p>J-Quantsで後から受信した履歴を候補日の15時30分で区切って再構成しました。
    当時の配信版や、当時実際に判断した成績とは異なります。</p>
    <p>補足した資料には売上高欄と営業損益、当期・前年同期の注記を使用しています。
    一部の指標がない場合にゼロを入れず、注記や発表が増減にどう寄与したかも仮定しません。</p>
    <p>後日の実績は候補の時点より後、各期日15時30分までに公表されたものです。
    日足は株式分割に合わせて調整し、仮説を見直す条件に触れた最初の日と期日での状態を区別します。
    後日のデータはモデルに渡していません。価格差の単位はパーセントポイントです。</p></details>
    {"".join(cards)}<footer><span>個人用の検証資料　／　発注なし</span>
    <a href="#top">先頭へ</a></footer></main></body></html>"""


def generate(args):
    report, bundle, decisions = priority.evaluate(args)
    financial = debate.source(bundle, args.snapshot.isoformat())
    reviews = notes.monthly(bundle, decisions)
    independent = separate.review(bundle, decisions, reviews)
    study = debate.from_priority(bundle, decisions, financial)
    results, n = debate.conduct(study)
    if n:
        raise ValueError("対話を再生できません")
    later = watch.from_priority(args, bundle, decisions, reviews, financial)
    pairs = pair_review.load(study, results, financial) if args.pairs else None
    return render(report, bundle, decisions, financial, independent, (study, results), later, pairs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    watch.filings.add_options(parser)
    parser.add_argument("--pairs", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html":
        parser.error("新規のHTMLを指定してください")
    page = generate(args)
    with args.out.open("x", encoding="utf-8") as target:
        target.write(page)
    print("業績の補足と応答後の比較を保存。新規モデル依頼・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
