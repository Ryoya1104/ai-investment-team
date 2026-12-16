"""売り方の事後比較をローカルHTMLにまとめる。AI・通信・注文なし。"""
from __future__ import annotations

import argparse
import json
import math
from datetime import date
from html import escape
from pathlib import Path

from swing.dividends import unique
from swing.forward import digest

NAMES = {"original": "従来の追従", "fixed": "固定利確・損切り", "atr": "ATRで幅を決めて追従"}
SHARED = ("start", "date", "data", "payouts", "paths", "seed", "path_method", "costs", "rules")
STYLE = """
*{box-sizing:border-box}body{background:#f0f4f5;color:#163244;font:16px/1.7 system-ui,sans-serif;margin:0}
main{max-width:1040px;margin:auto;padding:32px 18px}section,header{padding:24px;border-radius:15px;
background:white;margin:0 0 18px}header{background:#153749;color:white}header small{color:#a7e9d7}
h1,h2,p{margin:0 0 10px}h1{font-size:clamp(22px,4vw,32px)}h2{font-size:20px}
small,footer{color:#446274}b,td,.rate{font-variant-numeric:tabular-nums}
.scroll{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap}
th,td{font-size:14px;border-bottom:1px solid #dae4e6;padding:10px 7px;text-align:right}
tr>:first-child{text-align:left}thead{background:#f0f6f6}
.rate{display:grid;grid-template-columns:180px 1fr 88px;align-items:center;gap:12px;margin:12px 0}
.rate b{text-align:right}.line{background:#eef3f4;position:relative;height:15px}
.line i{position:absolute;height:100%;background:#087b71}.line i.neg{background:#b95335}
.line i.etf{background:#546f96}.line:after{content:"";height:100%;width:1px;background:#53636c;position:absolute;left:50%}
aside{background:#fff6df;padding:10px 12px;margin:10px 0;font-size:14px}
@media(max-width:600px){main{padding:12px}section,header{padding:14px}.rate{font-size:13px;grid-template-columns:105px 1fr 66px;gap:6px}}
@media print{section{break-inside:avoid}body{print-color-adjust:exact}}
"""


def verify(pair, budget):
    if (pair["stage"] != "paired_retrospective" or budget["stage"] != "budget_retrospective"
            or any(pair[k] != budget[k] for k in SHARED)
            or pair["status"] != "complete" or pair["model_calls"] or budget["model_calls"]):
        raise ValueError("期間・材料・仮条件・評価状態が一致しません")
    if date.fromisoformat(pair["start"]) >= date.fromisoformat(pair["date"]):
        raise ValueError("期間が不正です")
    capital = budget["sizing"]["capital_yen"]
    for name in NAMES:
        row = budget["accounts"][name]
        if row["missing"] or row["means"]["fills"] <= 0:
            raise ValueError("約定のない経路は評価保留です")
        net = row["means"]["net"]
        diff = net / capital - budget["benchmark"]
        if not math.isclose(diff, row["means"]["excess"], abs_tol=1e-9):
            raise ValueError("口座の損益とETFとの差が一致しません")
    return digest([budget[k] for k in ("sizing", "paths", "seed", "path_method", "costs", "rules")])


def chart(rates):
    scale = max(0.01, *map(abs, rates.values()))
    parts = []
    for key, rate in rates.items():
        width = abs(rate) * 50 / scale
        start = 50 - width if rate < 0 else 50
        style = "etf" if key == "1306" else ("neg" if rate < 0 else "")
        parts.append(f'<div class="rate"><span>{NAMES.get(key, "1306（比較用）")}</span>'
                     f'<div class="line"><i class="{style}" style="left:{start}%;width:{width}%"></i></div>'
                     f'<b>{rate:+.2%}</b></div>')
    return "".join(parts)


def section(pair, budget, number):
    start, end = budget["start"], budget["date"]
    title = f"区間 {number}" if number else "全期間"
    rates, rows, sparse = {}, [], []
    for name, label in NAMES.items():
        one = pair["means"][name]
        acct = budget["accounts"][name]["means"]
        rates[name] = acct["net"] / budget["sizing"]["capital_yen"]
        if acct["fills"] <= 1:
            sparse.append(label)
        rows.append(f"""<tr><th>{label}</th><td>{acct["net"]:+,.0f}円</td>
        <td>{acct["excess"]*100:+.2f}pt</td><td>{acct["drawdown"]:.2%}</td>
        <td>{acct["fills"]:.1f}件</td><td>{acct["open"]:.1f}件</td>
        <td>{one["per_fill"]:+,.0f}円</td><td>{one["holding"]:.1f}日</td></tr>""")
    rates["1306"] = budget["benchmark"]
    warning = f'<aside>{"、".join(sparse)}は平均約定が1件以下です。優劣の判定は保留です。</aside>' if sparse else ""
    return f"""<section><h2>{title}　{escape(start)} 〜 {escape(end)}</h2>
    <small>期間収益率　中央が0%です。棒の縮尺は区間ごとに異なります。</small>
    {chart(rates)}{warning}
    <div class="scroll"><table><thead><tr><th>売り方</th><th colspan="5">株数と余力を再計算した口座</th>
    <th colspan="2">同じ買い約定</th></tr><tr><th>経路平均</th><th>損益</th><th>1306との差</th>
    <th>最大下落</th><th>約定</th><th>期末保有</th><th>1件損益</th><th>保有</th></tr></thead>
    <tbody>{"".join(rows)}</tbody></table></div></section>"""


def render(pairs):
    if not pairs or len({verify(*pair) for pair in pairs}) != 1:
        raise ValueError("各期間の試算設定をそろえてください")
    _, base = pairs[0]
    previous = ""
    for _, item in pairs[1:]:
        if not (previous < item["start"] and base["start"] <= item["start"] < item["date"] <= base["date"]):
            raise ValueError("分割区間の重複または対象期間外です")
        previous = item["date"]
    rules, sizing = base["rules"], base["sizing"]
    costs = base["costs"]
    digest(pairs)  # NaNや無限値を含む記録を拒否する。
    parts = "".join(section(*pair, n) for n, pair in enumerate(pairs))
    return f"""<!doctype html><html lang="ja"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>AUTOVEST｜売り方の比較</title><style>{STYLE}</style><main>
    <header><small>AUTOVEST　／　事後検証　・　研究用</small><h1>売り方で損益と下落幅はどう変わるか</h1>
    <p>仮の元手 {sizing["capital_yen"]:,d}円　1回の想定損失 {sizing["risk_fraction"]:.1%}　
    {sizing["lot"]:d}株単位</p>
    <small>固定型は利確 +{rules["take_pct"]:g}%・損切り −{rules["stop_pct"]:g}%。
    ATR型は直近{rules["atr_days"]:d}日の値幅の平均を{rules["atr_multiple"]:g}倍して追従します。</small></header>
    <section>同じ候補から売り方ごとに株数と余力を計算した結果を左に、従来の買いを固定した試算を右に示します。
    各期間は元手から再開するため、区間損益は合算できません。<br>
    <small>同じ日足の高値と安値の順序を変えた{base["paths"]:d}経路の平均です。実取引の件数とは異なります。</small></section>
    {parts}<footer>税引前の配当と未決済の終値評価を含みます。1約定の価格ずれ {costs["slippage_bps"]:g}bp、
    手数料 {costs["fee_yen"]:g}円。比較用の1306は分配金込み、売買費用なし。
    急落時は想定損失を超え得ます。既に検証に使用した期間の試算です。実際の注文や採用の判断は行っていません。</footer>
    </main></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pair", type=Path, nargs=2, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    pairs = [[json.loads(path.read_text(encoding="utf8"), object_pairs_hook=unique) for path in paths]
             for paths in args.pair]
    html = render(pairs)
    with args.out.open("x", encoding="utf8") as stream:
        stream.write(html)
    print(args.out)


if __name__ == "__main__":
    main()
