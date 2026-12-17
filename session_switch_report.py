"""固定4方式と相場切替方式を比較する本人用レポート。"""
import argparse
from itertools import accumulate
from math import ceil, floor
from pathlib import Path

from paper_dashboard import replace
from session_entry_report import CSS, export, rate, table, yen
from session_market import TERMS
from session_market_report import win
from session_prices import checked
from session_switch import LABELS, POLICY
from swing.forward import digest
from team_inputs import private_folder

EXTRA = {"limited":"売買代金のみ＋下落見送り", "up":"上昇時だけ売買代金で選ぶ",
         "alternate":"25日平均基準で切替"}
MARK = LABELS["switch"]


def chart(accounts):
    months = list(accounts["all"]["months"])
    points = {k:list(accumulate((a["months"][m] for m in months), initial=0)) for k,a in accounts.items()}
    bottom = 10000*floor(min(map(min, points.values()))/10000)
    top = max(bottom+10000, 10000*ceil(max(map(max, points.values()))/10000))
    def y(v):
        return 15+210*(top-v)/(top-bottom)
    paths, legend = [], []
    for k,c in zip(LABELS, ("#7c8697","#3859bf","#b45100","#983d93","#007367")):
        line = " ".join(f"{900*i/len(months):.1f},{y(v):.1f}" for i,v in enumerate(points[k]))
        paths.append(f'<polyline stroke="{c}" stroke-width="{3 if k=="switch" else 1.7}" '
                     f'fill="none" points="{line}" vector-effect="non-scaling-stroke"/>')
        legend.append(f'<b style="color:{c}">● {LABELS[k]}</b>')
    return f"""<div class="key">{'　'.join(legend)}</div>
    <div class="plot"><div><span>{yen(top)}</span><span>{yen(bottom)}</span></div>
    <svg viewBox="0 0 900 240" preserveAspectRatio="none" role="img" aria-label="月末の累計損益">
    <path d="M0 15H900M0 225H900" stroke="#d6e1e5"/>
    <path d="M0 {y(0)}H900" stroke="#637c8e" stroke-dasharray="6 5"/>{''.join(paths)}</svg></div>
    <div class="axis"><span>開始時</span><span>破線は損益ゼロ</span><span>{months[-1]}</span></div>"""


def compare(report):
    a, options = report["accounts"], report["variants"]
    rows = [[LABELS[k],yen(s["net"]),s["trades"],s["wins"],rate(s),f'{s["dd"]:.2f}%',
             s["positive"],yen(s["net"]-a["value"]["net"])] for k,s in a.items()]
    html = table(["購入条件","損益","決済","勝ち","勝率","最大下落率","黒字月","売買代金のみとの差"],rows,MARK)
    html += "<h3>切替方式の内訳</h3>"
    html += table(["判定日の相場","営業日","仮注文","未約定","勝ち / 決済","勝率","確定損益"],
                  [[label,g["days"],g["submitted"],g["unfilled"],f'{g["wins"]} / {g["closed"]}',win(g),
                    yen(g["net"])] for label,g in a["switch"]["primary"].items()])
    html += "<h3>下落時の見送りと横ばい時の変更を切り分ける</h3>"
    sequence = [("value",a["value"]),("limited",options["limited"]),("switch",a["switch"])]
    changes = [[{**LABELS,**EXTRA}[k],yen(r["net"]),yen(r["net"]-sequence[i-1][1]["net"]) if i else "—",
                rate(r),f'{r["dd"]:.2f}%'] for i,(k,r) in enumerate(sequence)]
    html += table(["段階","損益","直前からの差","勝率","最大下落率"],changes,MARK)
    html += f"""<p>保有中は次の購入を見送るため、条件を変えるたびに初日から再計算しました。
    上昇時だけ売買代金で選ぶと {yen(options['up']['net'])}、
    5日騰落率の代わりに25日平均からの乖離率を同じ±1%で区分し切り替えると {yen(options['alternate']['net'])} でした。</p>"""
    html += "<h3>約定順と利益の偏り</h3>"
    html += table(["購入条件","通常","費用倍","指値接触のみ失効","高値先行","最大益を除外","利益上位2件を除外"],
                  [[LABELS[k],yen(r["net"]),yen(r["higher"]),yen(r["arms"]["lead"]["strict"]),
                    yen(r["arms"]["lead"]["high"]),yen(r["no_best"]),yen(r["no_two"])] for k,r in a.items()],MARK)
    html += "<details><summary>切替条件を同じにしてAIの有無を比較</summary>"
    html += table(["方式","通常","指値接触のみ失効","高値先行"],
                  [[name,*[yen(a["switch"]["arms"][arm][j]) for j in ("net","strict","high")]]
                   for arm,name in (("rule","AIなし"),("single","単独AI"),("lead","3役"))])
    return html+"</details>"

def render(work):
    data = checked(work/"switch.json")
    prior = checked(work/"joint-market.json")
    if data["source"] != digest(prior) or data["policy"] != POLICY:
        raise ValueError("相場区分または検査条件を照合できません")
    tape, results = prior["market"], data["results"]
    accounts = results["full"]["accounts"]
    s = accounts["switch"]
    capital = data["rules"]["capital"]
    html = f"""<!doctype html><html lang="ja"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
    <title>AUTOVEST ｜ 相場で購入条件を変えた結果</title><style>{CSS}
    .axis,.plot{{display:flex;justify-content:space-between;color:#4a6174;font-size:12px}}
    a,.key b{{display:inline-block;white-space:nowrap}}.key{{text-align:center;font-size:13px}}.plot svg{{min-width:0;width:100%;height:227px}}
    .plot div{{display:flex;flex-direction:column;justify-content:space-between;min-width:77px;padding:6px 0}}
    .axis{{margin:0 0 16px 77px}}h3{{margin-top:21px}}.cards strong{{font-size:22px}}
    @media(max-width:650px){{.plot svg{{height:160px}}article{{padding:10px}}.cards strong{{font-size:18px}}}}
    </style><main><header><small>AUTOVEST　 /　 3役チーム　 /　 過去検証</small>
    <h1>相場で購入条件を変えた結果</h1>
    {data['first']} 〜 {data['last']}　{len(tape)}営業日　<span style="white-space:nowrap">元手{capital:,}円・100株・1枠</span></header>
    <section><h2>切替方式の通算損益</h2><div class="cards">
    <article class="mark">売買費用控除後<strong>{yen(s['net'])}　{100*s['net']/capital:+.2f}%</strong>期末資産 {s['net']+capital:,.0f}円</article>
    <article>売買代金だけの方式との差<strong>{yen(s['net']-accounts['value']['net'])}</strong>
    最大下落率 {accounts['value']['dd']:.2f}% → {s['dd']:.2f}%</article>
    <article>上昇時に判定した取引の確定損益<strong>{yen(s['primary']['上昇']['net'])}</strong>
    横ばい時 {yen(s['primary']['横ばい']['net'])}</article></div>
    <p>判定日のTOPIX連動ETF（1306）の終値が5営業日前から＋1%以上なら当日売買代金1億円以上、
    −1%以下なら新規見送り。その間なら仮指値から当初損切りまでの幅が3%以内の銘柄に絞ります。
    前日の注文や保有株は従来のルールで処理します。</p>
    <a href="#year">年別比較</a><a href="#monthly">月別損益</a>
    <a href="switch-summary.csv">比較CSV</a><a href="switch-days.csv">日別CSV</a><a href="switch-orders.csv">注文CSV</a></section>
    <section><h2>5方式の累計損益（月末と最終日）</h2>{chart(accounts)}{compare(results['full'])}</section>
    <section id="year"><h2>年別に30万円から再計算</h2>
    <p>通算は年をまたいで保有・残高を繰り越します。年別の合計と異なる場合があります。</p>"""
    for term in ("train","test"):
        html += f'<details><summary>{TERMS[term]}の成績を見る</summary>{compare(results[term])}</details>'
    html += '</section><section id="monthly"><h2>各月の資産増減</h2>'
    html += table(["年月",*LABELS.values()],[[m,*[yen(accounts[k]["months"][m]) for k in LABELS]]
                                              for m in s["months"]])
    html += "<details><summary>切替方式の全注文</summary>"
    html += table(["判定日","相場","銘柄","買付日","結果","確定損益"],
                  [[o["signal"],tape[o["signal"]]["primary"],o["name"],o.get("fill","—"),
                    o["state"],yen(o["pnl"]) if "pnl" in o else "—"] for o in s["orders"]])
    html += """</details></section><section><h2>再生条件と限界</h2>
    <p>上位5社までの既存判断を使い、条件を満たす先頭の購入可能銘柄を選択。翌日限定の指値、追従損切り、原則5営業日で決済。
    期末は終値で評価。通常は日中の安値が先、費用は片道0.05%。税・配当・サービス費は含めていません。</p>
    <p>費用倍は片道0.10%。指値接触のみ失効は始値が指値より高く安値と指値が同額なら買えない想定です。
    利益除外は上位の決済益を差し引いた金額です。金額表示は円単位で丸めています。</p>
    <p>過去の相場別成績から決めた条件を同じ期間で検査しています。将来の再現性や日中の約定順は未確認です。
    日々の模擬運用条件は変更していません。</p></section></main></html>"""
    summary = [["期間","方式","損益","決済","勝ち","最大下落率（%）","費用倍","高値先行","指値接触のみ失効","最大益除外","利益上位2件除外"]]
    for k,name in TERMS.items():
        for j,r in results[k]["accounts"].items():
            summary.append([name,LABELS[j],r["net"],r["trades"],r["wins"],r["dd"],r["higher"],
                            r["arms"]["lead"]["high"],r["arms"]["lead"]["strict"],r["no_best"],r["no_two"]])
        for j,r in results[k]["variants"].items():
            summary.append([name,EXTRA[j],r["net"],r["trades"],r["wins"],r["dd"],None,None,None,r["no_best"],None])
    daily = [["日付","5日騰落率（%）","判定時相場","当日判断の条件","現金","評価額","イベント","引けの保有","翌日注文","理由"]]
    for d in results["full"]["daily"]:
        info = tape[d["day"]]
        daily.append([d["day"],info["five"],info["primary"],LABELS.get(POLICY[info["primary"]],"新規見送り"),
                      d["cash"],d["equity"],d["event"],d["held"],d["next"],d["reason"]])
    orders = [["方式","判定日","判定時相場","銘柄","コード","指値","損切り","購入日","買値","売却日","売値","結果","確定損益"]]
    for k,v in accounts.items():
        for o in v["orders"]:
            orders.append([LABELS[k],o["signal"],tape[o["signal"]]["primary"],o["name"],o["code"][:4],
                           *[o.get(t) for t in ("limit","stop","fill","buy","sold","sell","state","pnl")]])
    export(work,"switch-summary.csv",summary)
    export(work,"switch-days.csv",daily)
    export(work,"switch-orders.csv",orders)
    replace(work/"switch-report.html",html)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    render(private_folder(parser.parse_args().out))
