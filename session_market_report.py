"""本人用の相場別レポートと、検算用の全口座の仮注文・集計表。"""
import argparse
from pathlib import Path

from paper_dashboard import replace
from session_entry_report import CSS, export, rate, table, yen
from session_market import LABELS, STATES, TERMS
from session_prices import checked
from swing.forward import digest
from team_inputs import private_folder


def win(g):
    return f'{g["rate"]:.1f}%' if g["rate"] is not None else "—"


def splits(rows, field):
    data = []
    for key, label in LABELS.items():
        for state in STATES:
            g = rows[key][field][state]
            data.append([label, state, g["days"], f'{g["wins"]} / {g["closed"]}', win(g),
                         yen(g["net"]), yen(g["mean"]) if g["closed"] else "—"])
    return table(["条件","相場","営業日","勝ち / 決済","勝率","確定損益","1件平均"],data,LABELS["both"])


def overlap(rows):
    def closed(key):
        return {(o["signal"],o["code"]):o["pnl"] for o in rows[key]["orders"] if "sold" in o}
    both = closed("both")
    info = []
    for key in ("value","risk"):
        single = closed(key)
        shared = single.keys() & both.keys()
        if any(single[k] != both[k] for k in shared):
            raise ValueError("共通の決済額が一致しません")
        parts = [(shared, single), (single.keys()-shared,single), (both.keys()-shared,both)]
        info.append([LABELS[key],*[f"{len(s)}件　{yen(sum(x[k] for k in s))}" for s,x in parts],
                     yen(rows["both"]["realized"]-rows[key]["realized"])])
    return table(["比較元","両口座に共通","単独条件のみ","併用のみ","併用での差"],info)


def panel(report, title):
    rows = report["accounts"]
    joint = rows["both"]
    cards = ""
    for state, g in joint["primary"].items():
        cls = "bad" if g["net"] < 0 else "good"
        cards += f"""<article>{state}　{g['days']}営業日<strong>{win(g)}</strong>
        {g['wins']}勝 / {g['closed']}決済　<b class="{cls}">{yen(g['net'])}</b></article>"""
    html = f"""<h2>{title}　2条件を併用したときの勝率</h2>
    <div class="cards">{cards}</div>
    <p>判定日の5日騰落率で分類。勝率は売買費用を引いて利益が出た件数を決済数で割った値です。
    未約定・翌日待ち・保有中は除外し、表の金額は円単位に丸めています。</p>"""
    data = [[v,yen(r["net"]), r["trades"], r["wins"], rate(r),f'{r["dd"]:.2f}%',f'{r["fees"]:,.0f}円',
             yen(r["open_pnl"])] for k,v in LABELS.items() for r in [rows[k]]]
    html += table(["購入条件","評価損益込み","決済","勝ち","勝率","最大下落率","控除済費用","保有分"],
                  data,LABELS["both"])
    html += "<h3>4口座の相場別内訳</h3><p>各口座で実際に成立した模擬取引を判定日の相場で分けています。決済日に相場が変わっても分類は変えません。</p>"+splits(rows,"primary")
    html += "<details><summary>25日平均を基準にした場合</summary><p>判定日の終値が25日平均より1%以上高ければ上昇、1%以上低ければ下落、その間は横ばいです。</p>"
    html += splits(rows,"alternate")+"</details>"
    html += "<details><summary>特定の相場だけで新規購入する場合</summary><p>条件併用のもとで購入機会を制限し、口座を最初から再生。空いた保有枠で別の銘柄を買えるため、上の内訳と異なります。決済は毎営業日判定します。</p>"
    html += table(["新規購入できる相場","勝ち / 決済","勝率","損益","最大下落率"],
                  [[s, f'{v["wins"]} / {v["trades"]}',rate(v),yen(v["net"]),f'{v["dd"]:.2f}%']
                   for s,v in report["restricted"].items()])+"</details>"
    html += "<h3>利益が特定の取引に偏っていないか</h3>"
    html += table(["購入条件","通常","費用倍","高値先行","接触のみ失効","最大益を除く","利益上位2件を除く"],
                  [[LABELS[k],yen(r["net"]),yen(r["higher"]),yen(r["arms"]["lead"]["high"]),
                    yen(r["arms"]["lead"]["strict"]),yen(r["no_best"]),yen(r["no_two"])]
                   for k,r in rows.items()],LABELS["both"])
    html += "<p>通常は日中の安値が先、費用は片道0.05%。費用倍は片道0.10%。接触のみ失効は始値が指値を超え、安値と指値が同額のときに買えない想定です。利益の除外は上位の決済益を差し引く計算です。</p>"
    html += "<details><summary>2条件併用でのAI有無の差</summary>"
    html += table(["方式","通常","高値先行","接触のみ失効"],
                  [[label,*[yen(joint["arms"][k][v]) for v in ("net","high","strict")]]
                   for k,label in (("rule","AIなし"),("single","単独AI"),("lead","3役"))])
    return html+"</details>"

def render(work):
    data = checked(work/"joint-market.json")
    if data["source"] != digest(checked(work/"entry-detail.json")):
        raise ValueError("前回の比較結果と照合できません")
    market, results = data["market"], data["results"]
    full = results["full"]["accounts"]
    days = list(market)
    title = "2条件の併用と相場別の成績"
    html = f"""<!doctype html><html lang="ja"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
    <title>AUTOVEST ｜ {title}</title><style>{CSS}
    article strong{{font-size:30px}}summary{{line-height:2}}h3{{margin-top:18px}}
    #orders details .scroll{{max-height:480px}}article b{{white-space:nowrap}}td:first-child,th:first-child{{min-width:110px}}
    @media(max-width:720px){{article strong{{display:inline;font-size:18px;margin:0 12px}}article{{padding:9px}}}}
    </style><main><header><small>AUTOVEST　/　3役チーム　/　過去検証</small>
    <h1>{title}</h1>{days[0]} 〜 {days[-1]}　{len(days)}営業日　各30万円・100株・1枠</header>
    <section><p><b>判定日の売買代金が1億円以上</b>、かつ<b>指値から当初の損切りまでの幅が3%以内</b>。
    既存の上位5社の中で条件を満たす銘柄を順位順に確認します。損切り価格は変更していません。</p>
    <p>TOPIX連動ETF（1306）の判定日終値が5営業日前比で＋1%以上なら上昇、−1%以下なら下落、その間は横ばいと仮定。</p>
    <a href="#annual">年別の結果</a><a href="#orders">売買の入れ替わり</a><a href="market-breakdown.csv">相場別CSV</a>
    <a href="market-orders.csv">注文CSV</a></section><section>"""
    joint = full["both"]
    leader = max(full,key=lambda k:full[k]["net"])
    lowest = min(full,key=lambda k:full[k]["dd"])
    html += f"""<small>通算の比較</small><h2>2条件併用の損益は {yen(joint['net'])}</h2>
    <p>損益が最も高いのは「{LABELS[leader]}」、最大下落率が最も小さいのは「{LABELS[lowest]}」でした。
    併用で利益上位2件を除くと {yen(joint['no_two'])} です。</p></section><section>"""
    html += panel(results["full"],"全期間")
    html += '</section><section id="orders"><h2>条件を加えると、どの取引が入れ替わるか</h2>'
    html += "<p>判定日と銘柄が同一の決済を共通とし、他を口座ごとに集計しました。保有中の注文制限も含めた差です。</p>"
    html += overlap(full)
    html += "<details open><summary>2条件を併用した口座の仮注文</summary>"
    orders = full["both"]["orders"]
    html += table(["判定日","相場","銘柄","買付日","決済日","結果","確定損益"],
                  [[o["signal"],market[o["signal"]]["primary"],o["name"],o.get("fill","—"),o.get("sold","—"),
                    o["state"],yen(o["pnl"]) if "pnl" in o else "—"] for o in orders])+"</details></section>"
    html += '<section id="annual"><h2>年ごとに30万円から再スタート</h2><p>通算では年末の残高と保有を引き継ぎます。年別の合計と通算は異なる場合があります。</p>'
    for k in ("train","test"):
        html += f'<details><summary>{TERMS[k]}の比較を開く</summary>'+panel(results[k],TERMS[k])+"</details>"
    html += """</section><section><h2>確認できていないこと</h2>
    過去の成績を確認した後に2条件を併用した追加検証です。1社の大幅利益、少数の売買、相場の区切りで順位が変わります。
    日足で約定順は確定できません。原則5営業日保有、追従損切り、翌営業日限定の仮指値。税・配当・サービス費は対象外です。
    既存AI回答を再利用し、日々の模擬設定は変更していません。</section></main></html>"""
    rows = [["期間","購入条件","基準","相場","営業日","仮注文","未約定","翌日待ち","保有中","決済","勝ち","勝率（%）","確定損益","平均損益"]]
    trades = [["期間","購入条件","判定日","5日騰落率（%）","5日区分","25日乖離（%）","25日区分",
               "銘柄","コード","指値","当初損切り","買付日","買値","決済日","売値","結果","確定損益"]]
    for term,label in TERMS.items():
        for k,v in results[term]["accounts"].items():
            for field,word in (("primary","5日騰落"),("alternate","25日乖離")):
                for s,g in v[field].items():
                    rows.append([label,LABELS[k],word,s,*[g[x] for x in ("days","submitted","unfilled","pending",
                               "held","closed","wins","rate","net","mean")]])
            for o in v["orders"]:
                m = market[o["signal"]]
                trades.append([label,LABELS[k],o["signal"],m["five"],m["primary"],m["ma"],m["alternate"],
                               o["name"],o["code"][:4],*[o.get(x) for x in ("limit","stop","fill","buy","sold","sell","state","pnl")]])
    export(work,"market-breakdown.csv",rows)
    export(work,"market-orders.csv",trades)
    replace(work/"market-report.html",html)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    render(private_folder(parser.parse_args().out))
