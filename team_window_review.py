"""同じ候補日で、開示の受信時点ごとに何を照合できたかを本人用に表示する。"""
from __future__ import annotations

import argparse
from html import escape as esc
from pathlib import Path

from team_elements import table, tag, evidence
import team_financial_detail as detail_amounts
from team_exchange import SCREENS
from team_inputs import private_folder
import team_input_windows as windows
from team_signals import GAPS


def time_label(text):
    if not text:
        return "未確認"
    return windows.instant(text).strftime("%m/%d %H:%M:%S")


def receipt(stage):
    daily = stage["daily"]
    status = daily["status"]
    if status == "observed":
        word = "日別資料を受信"
    elif status == "pending":
        word = "日別資料の受信待ち"
    else:
        word = "日別資料を確認できず（"+esc(status)+"）"
    return word+"<small>受信　"+time_label(daily.get("received"))+"</small>"


def publications(row, delta):
    record = row["releases"]
    if record["status"] == "held":
        return tag(GAPS.get(record["reason"], "資料の確認待ち"), "hold")
    if record["status"] == "no_recent":
        return "直近7暦日の対象開示なし"
    lines = []
    for item in record["events"]:
        key = item["number"]
        note = ""
        if delta and key in delta["revised"]:
            note = tag("同じ開示番号で内容に差", "hold")
        elif delta and key in delta["new"]:
            note = tag("前回の資料には未掲載", "soft")
        lines.append(f'<b>{esc(item["headline"])}</b> {note}<small>公表　{time_label(item["published"])}'
                     f'<br>受信　{time_label(item["received"])}</small>')
    return "<hr>".join(lines)


def financial(row):
    data = row["finance"]
    extra = detail_amounts.render(row.get("amounts"))
    if data["status"] == "held":
        return tag(GAPS.get(row["case"]["missing"]["fundamental"], "資料の確認待ち"), "hold")+extra
    f = data["fields"]
    facts = "、".join(evidence(row["case"], k) for k in ("F1", "F2"))
    return esc(f["period_end"])+" 期末<small>"+facts+"</small>"+extra


def change(row, delta):
    if delta is None:
        return "最初の照合"
    flags = ["業績は"+delta["finance"], "開示は"+delta["releases"]]
    if delta["absent"]:
        flags.append("前の時点で確認した開示のうち今回未掲載 "+str(len(delta["absent"]))+"件")
    if delta["schedule"]:
        flags.append("決算予定の記録に差")
    if delta["screen"]:
        flags.append("仮条件の判定に差")
    if delta["notes"]:
        flags.append("決算の注記に差")
    keys = []
    for key in delta["signs"]:
        keys.append(evidence(row["case"], key) if key in row["case"]["signs"] else esc(key)+"を比較できず")
    for role in delta["missing"]:
        if role in row["case"]["missing"]:
            keys.append(esc(GAPS[row["case"]["missing"][role]]))
    head = tag("分析への入力に差", "hold") if delta["case"] else tag("分析への入力は同じ", "soft")
    return head+"<small>"+"、".join(flags+keys)+"</small>"


def moment(stage):
    how = "比較用に復元" if stage["latest"] else "固定した資料"
    return f'<b>{time_label(stage["cutoff"])}</b><small>{esc(windows.light_archive.SLOTS[stage["stage"]])}　{how}</small>'


def company(label, group, deltas):
    source = group[0]["companies"][label]
    name, code = esc(source["name"]), esc(source["code"])
    rows = []
    for stage, delta in zip(group, [None, *deltas], strict=True):
        row = stage["companies"][label]
        diff = delta[label] if delta else None
        plan = row["schedule"]
        schedule = esc(plan["text"])+f'<small>予定の受信　{time_label(plan["received"])}</small>'
        screen = esc(SCREENS[row["screen"]["status"]])
        rows.append([moment(stage), financial(row), publications(row, diff), schedule+screen, change(row, diff)])
    return f"""<article id="{esc(label)}"><div class="heading"><h2>{name} <small>{code}</small></h2>
    <a href="#top">先頭へ</a></div>
    {table(["照合時点", "業績の比較", "決算関連の開示", "発表予定と仮条件", "前回との違い"], rows)}</article>"""


def render(result):
    group = result["snapshots"]
    diffs = result["differences"]
    if (not group or result["model_calls"] or result["orders"]
            or result["date"] != group[0]["date"] or any(s["latest"] for s in group[:-1])
            or group[0]["latest"] or diffs != [windows.compare(a, b) for a, b in zip(group, group[1:])]):
        raise ValueError("当時の時点と照合結果が異なります")
    firms = group[0]["companies"]
    developments = {k for d in diffs for k, row in d.items() if row["case"]}
    gates = {k for d in diffs for k, row in d.items() if row["screen"]}
    mark = lambda keys: f"{len(keys)}社" if diffs else "比較前"
    stamps = []
    for s in group:
        rows = list(s["companies"].values())
        stamps.append([moment(s), receipt(s),
                       str(sum(r["finance"]["status"] == "prepared" for r in rows))+"社",
                       str(sum(r["releases"]["status"] == "observed" for r in rows))+"社",
                       str(sum(r["schedule"]["status"] == "known" for r in rows))+"社"])
    details = "".join(company(k, group, diffs) for k in firms)
    if not firms:
        details = "<p>当日の研究候補はありません。</p>"
    status = "通常の候補作成は停止中。" if group[0]["stopped"] else ""
    menu = "".join(f'<a href="#{esc(k)}">{esc(v["name"])}</a>' for k, v in firms.items())
    css = Path(__file__).with_name("team_dashboard.css").read_text(encoding="utf-8")
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
    <title>決算と開示の受信状況　{esc(result["date"])}</title><style>{css}
    td,th,small,.tag{{overflow-wrap:anywhere;white-space:normal}}td b{{font-size:.96em}}
    article .stack td{{vertical-align:top}}article td:first-child{{min-width:9em}}
    hr{{border:0;border-top:1px solid var(--line)}}.stack th{{white-space:normal}}
    </style></head><body><main id="top"><header><div class="brand"><span class="mark"></span>AUTOVEST</div>
    <small>{esc(result["date"])} の研究候補　／　日本時間</small></header>
    <nav>{menu}</nav><section class="hero"><div class="kicker">資料の照合　／　新規モデル依頼なし</div>
    <h1>どの時点で、何が分かったか</h1>
    <p>同じ日の候補について、受信時点ごとの業績、開示、予定を照合しました。
    表の「分析への入力」は、5役と議論に渡せる比較と、仮条件の判定です。</p>
    <div class="scores"><div><span>研究候補</span><b>{len(firms)}社</b></div>
    <div><span>照合時点</span><b>{len(group)}回</b></div>
    <div><span>分析への入力に差</span><b>{mark(developments)}</b></div>
    <div><span>仮条件に差</span><b>{mark(gates)}</b></div></div></section>
    <aside class="notice">{status}資料が同じでも、未確認の内容は残ります。
    「固定した資料」は入力を保存した時点です。AIの実行・寄り付き前の登録・発注はこの画面では行いません。</aside>
    <section class="box"><h2>受信の経過</h2>
    {table(["照合時点", "当日分の決算", "業績を比較可能", "7暦日以内に対象開示", "次の予定を確認"], stamps)}
    <small>候補日までの決算関連開示だけを使用します。数字はその時点で確認できた会社数です。
    差が出た会社は、複数回変わっても1社と数えます。</small></section>
    {details}<section class="box"><h3>時刻と表示の読み方</h3>
    <p>前の照合時点と比較します。開示の公表後にデータを受信し、照合したものだけを表示します。
    同じ開示番号で受信時刻だけが変わった場合、内容は同じです。
    過去に掲載のないものを確認しても、その間に公表されたとは限りません。</p>
    <p>最新の起動を比較用に復元した場合も、固定した時点の資料を維持しています。
    決算予定の未確認は、直近の決算がないことを保証しません。予定日が同じでも日付が変わると仮条件の判定が変わる場合があります。</p></section>
    <footer><span>本人用　／　日次資料の点検</span><a href="#top">先頭へ</a></footer></main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", nargs="+", type=Path, required=True)
    parser.add_argument("--latest", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    private_folder(args.out.parent)
    if args.out.exists() or args.out.suffix.lower() != ".html":
        parser.error("新規のHTMLファイルを指定してください")
    page = render(windows.inspect(windows.root_dir(), args.inputs, args.latest))
    with args.out.open("x", encoding="utf-8") as file:
        file.write(page)
    print("資料の時点比較を保存。新規のモデル依頼・登録・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
