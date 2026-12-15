"""同条件の週次研究と架空のモデル試験を、外部通信のないHTMLにまとめる。"""
from __future__ import annotations

import argparse
from datetime import date
from html import escape
import math
from pathlib import Path

import analyst_trial
import weekly_hypotheses
from earnings_study import read
from signal_outcomes import averages
from swing.forward import digest
from swing.sizing import SizingParams
from weekly_replay import actions

VARIANTS = {"original": "元の6例", "references": "同じ6例・項目を選択",
            "extra": "別の7例・項目を選択", "news-events": "ニュース3例・条件を限定"}
DECISIONS = {"base": "変更なし", "rank": "候補順を変更", "pause": "再購入を抑制", "both": "両方"}
STATES = {"loss": "銘柄損失・全体赤字", "offset": "銘柄損失・全体は赤字なし",
          "miss": "見送りのみ", "loss_miss": "銘柄損失と見送り・全体赤字",
          "offset_miss": "銘柄損失と見送り・全体は赤字なし"}


def validate(weekly, order, outcomes, replay, ideas):
    for item in (weekly, order, outcomes, replay):
        if item["stage"] != "retrospective" or item["model_calls"] != 0:
            raise ValueError("事後研究の比較結果を指定してください")
        if any(item[k] != weekly[k] for k in ("start", "date", "data", "bps")):
            raise ValueError("期間・元資料・費用が一致しません")
    for item in (order, replay):
        if (any(item[k] != weekly[k] for k in ("paths", "path_method", "seed"))
                or item["accounts"]["base"] != weekly["accounts"]["base"]):
            raise ValueError("日中経路または対照口座が一致しません")
    if replay["proposals"] != digest(ideas) or replay["menu"] != actions(ideas):
        raise ValueError("週次仮説の初回回答が一致しません")
    if (outcomes["sessions"] != order["sessions"]
            or len({x["signal"] for x in outcomes["signals"]}) != order["signals"]
            or averages(outcomes["signals"]) != outcomes["summary"]):
        raise ValueError("期間または候補の集計が一致しません")
    if type(weekly["paths"]) is not int or weekly["paths"] < 1:
        raise ValueError("経路数が不正です")
    if any(row["comparison"].get("delta") is not None and
           sum(row["comparison"][key] for key in ("better", "tied", "worse")) != weekly["paths"]
           for item in (order, weekly, replay) for name, row in item["accounts"].items() if name != "base"):
        raise ValueError("比較結果の経路数が一致しません")
    begin, end = (date.fromisoformat(weekly[k]) for k in ("start", "date"))
    if begin > end:
        raise ValueError("期間の指定が逆です")
    return f"{begin:%Y.%m.%d} – {end:%Y.%m.%d}"


def number(value, spec):
    if value is None:
        return "保留"
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("表示する数値が不正です")
    return format(value, spec).replace("-", "−")


def yen(value):
    if value is None:
        return "保留"
    return number(value, "+z,.0f" if abs(value) >= 0.5 else "z,.0f") + "円"


def rate(value):
    return number(value, "+z.2%") if value is not None else "保留"


def points(value):
    return number(value * 100, "+z.2f") if value is not None else "保留"


def table(headers, rows):
    titles = "".join(f'<th scope="col">{v}</th>' for v in headers)
    body = []
    for label, *cells in rows:
        data = "".join(f'<td data-col="{h}">{v}</td>' for h, v in zip(headers[1:], cells, strict=True))
        body.append(f'<tr><th scope="row">{label}</th>{data}</tr>')
    return f'<table><thead><tr>{titles}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def performance(weekly, order, replay):
    w, o, r = (item["accounts"] for item in (weekly, order, replay))
    rows = [("対照・コード昇順", w["base"]), ("コード降順", o["reverse"]),
            ("日別の無作為順", o["shuffle"]), ("20日騰落率順", o["momentum"]),
            ("前週の損失銘柄を抑制", w["pause"]), ("見送り後の順序変更", w["rank"]),
            ("該当する案を全て適用", r["mechanical"]), ("AIが選んだ週次案", r["selected"])]
    values = [v["profit"] for _, v in rows if v["profit"] is not None] + [0]
    lo, hi = min(values), max(values)
    scale = 100 / (hi - lo or 1)
    axis = -lo * scale
    results = []
    for label, row in rows:
        profit = row["profit"]
        length = (profit or 0) * scale
        color = "loss" if length < 0 else "gain"
        mark = (f'<span aria-hidden="true" class="scale" style="--zero:{axis:.4f}%">'
                f'<i class="{color}" style="left:{axis + min(length, 0):.4f}%;width:{abs(length):.4f}%"></i></span>')
        cell = f'<span class="measure">{mark}<b>{yen(profit)}</b></span>'
        delta = yen(row["comparison"].get("delta")) if "comparison" in row else "基準"
        results.append((label, cell, delta, number(row["drawdown"], ".2%")))
    return '<div class="accounts">' + table(["試した条件", "損益の中央値", "対照との差", "最大下落率"], results) + "</div>"


def signals(outcomes):
    rows = []
    for h in ("1", "5", "20"):
        group = outcomes["summary"][h]
        m, d = group["per_signal"], group["per_day"]
        rows.append((f"{h}日目", f'{group["n"]:,}件 / {group["days"]:,}日', rate(m["stock"]),
                     rate(m["etf"]), points(m["excess"]), points(d["excess"])))
    return table(["期間", "候補 / 発生日", "候補平均", "ETF平均", "候補別の差", "日別の差"], rows)


def accounts(outcomes):
    rows = []
    for name, key in (("安値が先", "low_first"), ("高値が先", "high_first")):
        row = outcomes["paths"][key]
        ledger, counts = row["breakdown"], row["counts"]
        fills = counts.get("filled", 0)
        closed = ledger["wins"] + ledger["losses"]
        value = ledger["mark"] + ledger["split"]
        net = row["net"]
        if (not math.isclose(closed + value - ledger["expense"], net, abs_tol=1e-6)
                or sum(counts.values()) != len(outcomes["signals"])):
            raise ValueError("口座の内訳を確認してください")
        count = f'{fills:,} / {counts.get("not_filled", 0):,} / {counts.get("skipped", 0):,}'
        rows.append((name, count, yen(closed), yen(value), yen(-ledger["expense"]), yen(net) if fills else "約定なし"))
    return table(["日中の順序", "約定 / 未成立 / 見送り", "決済", "評価・分割", "費用", "合計"], rows)


def period(title, weekly, order, outcomes, replay):
    full = order["exhaustive"]
    comp = replay["accounts"]["selected"]["comparison"]
    paths = weekly["paths"]
    orders = replay["selected_changes"]["mechanical"]
    if full["status"] == "complete":
        lo, hi = full["profit_range"]
        if full["cases"] != full["orders"] * paths or not 0 <= full["losses"] <= full["cases"]:
            raise ValueError("総当たりの件数が一致しません")
        if full["cases"] == full["losses"]:
            headline = f'候補順と高安順序を変えた{full["cases"]:,}通りすべてで赤字'
        else:
            headline = f'候補順と高安順序を変えた{full["cases"]:,}通りのうち、{full["losses"]:,}通りで赤字'
        note = f'候補順{full["orders"]:,}通りと日中の高安順序{paths:,}通りを組み合わせた期末損益は{yen(lo)}〜{yen(hi)}。'
    elif "delta" in comp:
        headline = f'AIが選んだ週次案の損益差は中央値で{yen(comp["delta"])}'
        note = (f'対照と同じ{paths:,}経路で比べると、改善{comp["better"]:,}、悪化{comp["worse"]:,}、同額{comp["tied"]:,}。'
                + ("候補順の組み合わせが多く、総当たりは省略。" if full["status"] == "over_limit" else "総当たりの判定は保留。"))
    else:
        headline = "約定のない経路があり、週次案の比較は保留"
        note = "損益のない経路を除外して採点することはしない。"
    return f"""<div class="meta">{title}　{order['sessions']:,}営業日　{len(outcomes['signals']):,}候補</div>
<h2>{headline}</h2><p>{note}</p>
{performance(weekly, order, replay)}
<p class="minor">対照との差は、同じ経路同士の損益を引いてから中央値を計算。最大下落率も経路別の値の中央値。棒の長さは期間ごとに調整。</p>
<details><summary>週次案が注文と約定に及ぼした影響</summary>
<p>該当案を全て適用した場合と比べ、AIの選択で注文が変わったのは{orders["orders"]["paths"]:,}経路、
約定が変わったのは{orders["fills"]["paths"]:,}経路。損益差の中央値は{yen(replay["versus_mechanical"].get("delta"))}。</p>
<p>直前の週の対照口座で損失があった銘柄の再購入を抑制する案と、枠や余力で見送った候補の5日間の騰落が
ETFを上回った週の翌週に候補順を変える案を検証。保有分を週ごとにリセットせず、同じ条件で比較した。</p></details>
<h3>候補の値動きとETFの差</h3>
{signals(outcomes)}
<p class="minor">翌日始値から各営業日目の終値まで。必要な日数に達した候補だけを数えた。差の単位はポイント。
候補別は各銘柄を、日別は候補が出た各日を同じ重さで平均。ETFは費用なし。参考値は口座損益に含めない。</p>
<details><summary>決済・期末評価・費用の内訳</summary>
<p>対照口座の全日を同じ高安順で計算。未成立は翌営業日だけ有効な指値が成立しなかった件数。翌営業日待ちや分割での中止は3分類に含めない。</p>
{accounts(outcomes)}</details>"""


def model_section(ideas, reviews):
    model = escape(ideas["model"].split("@")[0])
    weekly_rows = [(STATES[k], DECISIONS[a]) for k, a in actions(ideas).items()]
    content = f"""<section id="quality"><div class="meta">架空資料による別試験</div><h2>AI回答の検査</h2>
<p>週次案は架空の週末5例で取得した初回回答を全期間で再利用。試算中の追加呼び出しは0件。採点に使うのは選んだ案だけで、自由記述は計算に使わない。</p>
<details><summary>5つの状況で選んだ週次案</summary>{table(["前週の状態", "選択した案"], weekly_rows)}
<p class="minor">{model}　{ideas['started']:,}回　{ideas['tokens']:,}トークン　入力時点 {escape(ideas["as_of"])}</p></details>"""
    if reviews:
        rows = []
        notes = []
        for r in reviews:
            n = r["planned"]
            replied = sum(x["status"] in ("valid", "invalid", "wrong_model") for x in r["rows"])
            rows.append((VARIANTS[r["variant"]], f'{replied:,} / {n:,}', f'{r["valid"]:,} / {n:,}',
                         f'{r["matched"]:,} / {n:,}', f'{r["tokens"]:,}', f'{r["ms"]/1000:.1f}秒'))
            notes.append(f'{VARIANTS[r["variant"]]}　{escape(r["model"].split("@")[0])}　{escape(r["as_of"])}')
        content += f"""<h3>個別担当の初回回答</h3>{table(["試験", "回答 / 計画", "形式・引用", "期待と一致", "トークン", "時間"], rows)}
<p class="minor">保存した初回回答を現在の検査方法で確認。期待と一致した件数には形式・引用にも合格した回答だけを含めた。
期待判定は架空の例の目安。説明の正しさや、実際の利益を表すものではない。</p>
<details><summary>モデルと架空の判断時点</summary><p>{"<br>".join(notes)}</p></details>"""
    return content + "</section>"


def render(periods, ideas, reviews=()):
    if not periods:
        raise ValueError("比較期間がありません")
    titles, selectors, controls, panels = set(), [], [], []
    for i, group in enumerate(periods):
        title = validate(*group, ideas)
        if title in titles:
            raise ValueError("期間が重複しています")
        titles.add(title)
        selectors.append(f"#p{i}:checked ~ #view{i}{{display:block}}")
        controls.append(f'<input type="radio" name="period" id="p{i}" aria-controls="view{i}"'
                        f'{" checked" if not i else ""}><label for="p{i}">{title}</label>')
        panels.append(f'<article id="view{i}">{period(title, *group)}</article>')
    css = Path(__file__).with_name("research_report.css").read_text(encoding="utf-8")
    bps = {group[0]["bps"] for group in periods}
    if len(bps) != 1:
        raise ValueError("比較期間の費用が違います")
    return f"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>AUTOVEST　週次研究</title><style>{css}{"".join(selectors)}</style></head>
<body><main><header><strong>AUTOVEST</strong><span>日本株　／　事後検証</span></header>
<h1>模擬口座と週次案の検証</h1>
<p>各期間とも{SizingParams().capital_yen:,.0f}円で開始。値滑りは片道{number(bps.pop() / 10000, ".2%")}。配当・税・手数料は含めない。
検証済みの期間を使った研究記録で、実際の売買は行っていない。</p>
<fieldset><legend>比較期間</legend>{"".join(controls)}{"".join(panels)}</fieldset>
{model_section(ideas, reviews)}
<footer>日中の高安順序は日足だけでは確定しない。経路数は将来の発生確率や独立した取引数を示さない。</footer>
</main></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--period", action="append", type=Path, required=True, nargs=4,
                        metavar=("WEEKLY", "ORDER", "OUTCOMES", "REPLAY"))
    parser.add_argument("--ideas", type=Path, required=True)
    parser.add_argument("--analyst", type=Path, action="append", default=[])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.out.suffix.lower() != ".html":
            raise ValueError("出力先はHTMLファイルを指定してください")
        periods = [tuple(read(p) for p in row) for row in args.period]
        ideas = weekly_hypotheses.check(args.ideas)
        reviews = [analyst_trial.check(folder, regrade=True) for folder in args.analyst]
        body = render(periods, ideas, reviews).encode("utf-8")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        try:
            with args.out.open("xb") as handle:
                handle.write(body)
        except FileExistsError:
            if args.out.read_bytes() != body:
                raise ValueError("出力先に異なる内容があるため別のファイル名が必要です")
        print(args.out)
    except (ValueError, TypeError, KeyError, OSError, AttributeError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
