"""購入条件の比較結果を本人用のローカルHTMLとCSVへ出力する。"""
import argparse
import csv
from html import escape
from io import StringIO
from pathlib import Path

from paper_dashboard import replace
from session_features import NAMES, UNITS
from session_prices import checked
from swing.forward import digest
from team_inputs import private_folder

CSS = """
*{box-sizing:border-box}body{background:#f2f5f8;color:#10283c;font:15px/1.72 system-ui,sans-serif;margin:0}
main{max-width:1110px;margin:32px auto;padding:0 15px}
section,header{background:white;border:1px solid #dde5ec;border-radius:18px;margin-bottom:18px;padding:25px}
header{background:#10283c;color:white}h1,h2,h3,p{margin:0 0 10px}h1{font-size:26px}h2{font-size:19px}
small,summary,a{color:#006b64;font-weight:650}header small{color:#7be1cc}
a{margin-right:18px}summary{cursor:pointer;padding:10px 0}
.scroll{overflow:auto;max-height:560px;margin:12px 0 18px}
table{width:100%;border-collapse:separate;border-spacing:0;white-space:nowrap;text-align:right;
font-size:14px;font-variant-numeric:tabular-nums}
td,th{padding:9px 12px;border-bottom:1px solid #e0e8ee}th{background:#edf2f7;position:sticky;top:0}
td:first-child,th:first-child{text-align:left;white-space:normal;min-width:150px}
.good{color:#007468}.bad{color:#b53e37}.mark{background:#eaf8f5}tr:hover{background:#f3f7fc}
.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:14px 0}
article{background:#f1f5f9;padding:16px;border-radius:12px}article strong{display:block;font-size:25px}
article.mark{background:#e4f7f1}details{border-top:1px solid #dee6ee}
@media(max-width:720px){main{margin:12px auto}section,header{padding:16px}.cards{grid-template-columns:1fr}
h1{font-size:22px}td,th{padding:8px}article strong{font-size:21px}}
"""


def yen(value):
    return f"{value:+,.0f}円" if value else "0円"


def table(titles, rows, mark=None):
    def cell(v):
        color = "good" if v.startswith("+") else "bad" if v.startswith("-") else ""
        return f'<td class="{color}">{escape(v)}</td>'
    header = "".join(f"<th>{escape(t)}</th>" for t in titles)
    body = "".join(('<tr class="mark">' if r[0] == mark else '<tr>') +
                   "".join(cell(str(x)) for x in r)+"</tr>" for r in rows)
    return f'<div class="scroll"><table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table></div>'


def export(folder, name, rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    for row in rows:
        writer.writerow(["'"+v if isinstance(v,str) and v.lstrip().startswith(("=","@","+","-")) else v for v in row])
    replace(folder/name, "\ufeff"+stream.getvalue())


def rate(r):
    return f'{100*r["wins"]/r["trades"]:.1f}%' if r["trades"] else "—"


def panel(study, details):
    labels = dict(all="追加条件なし", **NAMES)
    pick = study["train"]["selected"]
    title = labels.get(pick, "選定なし")
    test = study["test"]
    keys = list(details["test"]["conditions"])
    cards = ""
    for k in keys:
        row = test[k]
        cards += f"""<article class="{'mark' if k==pick else ''}">{labels[k]}<strong class="{'good' if row['net']>0 else 'bad'}">{yen(row['net'])}</strong>
        決済 {row['trades']}件 ・ 勝率 {rate(row)}<br>最大下落率 {row['dd']:.2f}%</article>"""
    header = f"""<!doctype html><html lang="ja"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
    <title>AUTOVEST ｜ 購入条件の比較</title><style>{CSS}</style><main>
    <header><small>AUTOVEST　 /　 3役チーム　 /　 419営業日の過去検証</small>
    <h1>利益が出た銘柄の特徴と購入条件</h1>
    2025年4月1日 〜 2026年12月17日　各30万円・1銘柄100株・売買費用控除後</header>
    <section><small>01　検証期間</small><h2>2026年の成績はどう変わったか</h2>
    2025年の結果だけで選んだ条件は「{title}」。薄緑はこの条件、ほかの条件は比較用です。
    <div class="cards">{cards}</div>
    20条件を別々に試しました。条件を重ねた効果は調べていません。売買代金はその日の市場での取引総額です。
    初期損切り幅は仮指値から初期損切り価格までの割合で、口座の損失率とは異なります。</section>"""
    stress, solo, arms = [], [], []
    for k in keys:
        r, extra = test[k], details["test"]["conditions"][k]
        arm = extra["arms"]["lead"]
        stress.append([labels[k],yen(r["net"]),yen(r["higher"]),yen(arm["strict"]),yen(arm["high"]),
                       yen(r["no_best"]),yen(extra["no_two"])])
        arms.append([labels[k], *[yen(extra["arms"][a]["net"]) for a in ("rule","single","lead")]])
        if k != "all":
            for name, stage in (("2025","train"),("2026","test")):
                g = details[stage]["separate"][k]
                solo.append([labels[k], name, *[f"{g[l]['filled']}件" for l in ("yes","no")],
                             *[yen(g[l]["mean"]) if g[l]["mean"] is not None else "—" for l in ("yes","no")]])
    header += """<section><small>02　利益の偏り</small><h2>約定の想定や大勝ちの影響を確認する</h2>
    2026年の口座を条件ごとに再計算。日足から高値と安値の先後は分からず、順序で追従損切りの結果が変わります。"""
    header += table(["条件","通常","費用倍","指値接触のみ失効","高値先行","最大利益を除く","利益上位2件を除く"],stress,title)
    header += """費用倍は片道0.10%。始値が指値を超えて安値が指値と同額のときに買えない場合も確認しました。
    利益除外の2列は決済益を差し引いた感度分析で、代替売買は入れていません。"""
    header += table(["2026年の損益","AIなし","単独AI","3役"],arms,title)
    header += """<details open><summary>1銘柄ずつ独立に買えたと仮定した平均損益</summary>
    各期の末尾5日を除く統括の候補を、保有制限を外して1件ずつ試算。5日以内に決済できた分のみ。
    同じ日に複数社が含まれ、同じ資金を重複して使うため合算できません。"""
    header += table(["条件","期間","該当","非該当","該当平均","非該当平均"],solo,title)+"</details></section>"
    return header

def render(work):
    study = checked(work/"entry-study.json")
    detail = checked(work/"entry-detail.json")
    source = checked(work/"all-sessions.json")
    features = checked(work/"entry-features.json")
    if (detail["source"] != digest(study) or study["source"] != digest(source)
            or source["pool"] != features["source"] or study["train"]["criteria"] != NAMES
            or source["sessions"] != 419 or source["last"] != "2026-12-17"):
        raise ValueError("集計と資料が一致しません")
    data = detail["detail"]
    html = panel(study,data)
    names = dict(all="追加条件なし", **NAMES)
    pick = names.get(study["train"]["selected"])
    early, test, total = study["train"]["rows"], study["test"], study["full"]
    keys = list(data["test"]["conditions"])
    html += """<section><small>03　月ごとの推移</small><h2>保有も残高も引き継いだ21か月</h2>"""
    html += table(["年月"]+[names[k] for k in keys],
                  [[m]+[yen(total[k]["months"][m]) for k in keys] for m in total["all"]["months"]])
    html += """</section><section><small>04　20条件一覧</small><h2>同じ売買ルールで口座を再計算</h2>
    2025年（4〜12月）と2026年（1〜12月17日）はそれぞれ元手30万円から開始。
    通算は年末の残高・保有を繰り越すため、2列の単純合計と異なる場合があります。"""
    rows = [[names[k],yen(early[k]["net"]),yen(test[k]["net"]),yen(total[k]["net"]),total[k]["trades"],
             rate(total[k]),f'{total[k]["dd"]:.2f}%'] for k in names]
    html += table(["追加した条件","2025年","2026年","通算損益","決済","勝率","最大下落率"],rows,pick)
    html += """<a href="entry-conditions.csv">全条件の明細 CSV</a><a href="entry-orders.csv">比較した注文と特徴 CSV</a></section>
    <section><small>05　勝った銘柄と負けた銘柄</small><h2>元の3役口座で決済した取引</h2>
    下表は判定時点の中央値です。見送り後の買い直しを含む上の口座比較とは集計対象が異なります。"""
    base = study["base"]["lead"]
    html += table(["指標","利益になった取引","損失になった取引"],
                  [[v]+[f"{base['medians'][k][w]:,.2f}" for w in ("win","loss")] for k,v in UNITS.items()])
    def group(g):
        return f'{g["wins"]}勝 / {g["n"]}件　{yen(g["net"])}' if g["n"] else "—"
    html += "<details open><summary>条件の該当・非該当・資料不足別の確定損益</summary>"
    html += table(["条件","該当","非該当","資料不足"],[[label]+[group(base["split"][k][v])
                  for v in ("yes","no","missing")] for k,label in NAMES.items()],pick)
    html += """</details></section><section><small>06　読み方</small><h2>条件選びと限界</h2>
    <p>2025年に決済15件以上、最大利益を除いても黒字、費用を倍にしても黒字、基準超過を満たす中で
    最大利益を除いた損益が最も大きい条件を選定。2026年の結果を見て選び直していません。</p>
    <p>既存順位の上位5社から条件を満たす最初の3役承認候補を審査し、余力不足なら次に進みます。
    翌日限りの指値、追従損切り、原則5営業日。基準ETFは1306。通常は安値が先、片道0.05%。
    期末保有を終値で評価。税、配当、サービス料金は含みません。</p>
    <p>全体成績を確認した後の研究で、後日取得した開示と既存の一括AI判定を再利用。複数条件の比較と
    少数の大幅利益による偏りがあります。日中の約定順や板は未確認です。模擬運用の設定は変更していません。</p>
    </section></main></html>"""
    summary = [["対象","条件","決済","勝ち","売買費用","確定損益","保有損益","純損益","最大下落率（%）",
                "費用倍","最大利益除外","最良月除外","黒字月数","基準超過月数","月別差再抽出下側2.5%","同上側2.5%"]]
    for term, results in (("選定期",early),("検証期",test),("通算",total)):
        for k,r in results.items():
            summary.append([term,names[k],*[r[v] for v in ("trades","wins","fees","realized","open_pnl","net",
                            "dd","higher","no_best","drop_month","positive","better","low","high")]])
    orders = [["条件","判定日","コード","銘柄","買付日","買値","当初損切り","決済日","売値","状態","確定損益",
               *UNITS.values(),*NAMES.values()]]
    for k in keys:
        for o in data["full"]["conditions"][k]["orders"]:
            f = features["rows"][o["signal"]][o["code"]]
            orders.append([names[k],o["signal"],o["code"][:4],o["name"],o.get("fill"),o.get("buy"),o["stop"],
                           o.get("sold"),o.get("sell"),o["state"],o.get("pnl"),
                           *[round(f["values"][v],5) for v in UNITS],
                           *[{True:"該当",False:"非該当",None:"不明"}[f["checks"][v]] for v in NAMES]])
    export(work,"entry-conditions.csv",summary)
    export(work,"entry-orders.csv",orders)
    replace(work/"entry-report.html",html)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    render(private_folder(parser.parse_args().out))
