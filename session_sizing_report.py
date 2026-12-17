"""株数と想定損失の比較表・明細を本人用に出力。"""
import argparse
from pathlib import Path

from paper_dashboard import replace
from session_entry_report import CSS, export, rate, table, yen
from session_prices import checked
from session_sizing import BUDGETS, LOTS, ODD
from swing.forward import digest
from team_inputs import private_folder


def shares(r):
    return {"odd":"1〜99株可変", "lots":"100株単位可変"}.get(r["size"],f'{r["size"]}株')


def limit(r):
    return "残高2%" if r["budget"]=="2%" else f'{r["budget"]:,}円'


def name(r):
    return shares(r)+" ／ "+limit(r)


def matrix(group, case=None):
    lookup = {(r["size"],r["budget"]):r for r in group}
    def cell(n,b):
        row = lookup[n,b]
        s = row[case] if case else row
        sign = "good" if s["net"]>0 else "bad"
        return f'<td class="{sign}"><b>{yen(s["net"])}</b><small>{s["dd"]:.2f}% ／ {s["trades"]}件</small></td>'
    headers = "".join(f"<th>{limit(lookup[group[0]['size'],b])}</th>" for b in BUDGETS)
    body = "".join("<tr><td>"+shares(r)+"</td>"+"".join(cell(r["size"],b) for b in BUDGETS)+"</tr>"
                   for r in group if r["budget"]==BUDGETS[0])
    return f'<div class="scroll"><table class="grid"><thead><tr><th>株数 ／ 枠</th>{headers}</tr></thead><tbody>{body}</tbody></table></div>'


def section(group, odd):
    title = "単元未満の仮想比較" if odd else "通常の100株単位"
    costs = "スプレッドと丸めの負担" if odd else "超割コースの通常手数料"
    leader = max(group,key=lambda r:r["net"])
    small = max((r for r in group if r["budget"] in (500,1000)),key=lambda r:r["net"])
    robust = [r for r in group if r["stable"]]
    robust_label = name(max(robust,key=lambda r:r["net"])) if robust else "該当なし"
    note = ("単元未満は同じ注文を出せたと仮定した計算です。かぶミニの銘柄対象、取引時間、気配・売り条件を再現していません。"
            if odd else "1社100株の準備画面は固定のままです。200株以上や可変株数は研究用です。")
    html = f"""<section id="{'odd' if odd else 'regular'}"><h2>{title}</h2><p>{note}</p>
    <div class="cards"><article>共通費用での利益首位<strong>{yen(leader['net'])}</strong>{name(leader)}</article>
    <article>固定枠1,000円以内の首位<strong>{yen(small['net'])}</strong>{name(small)}</article>
    <article>安定性の仮基準内で利益首位<h3>{robust_label}</h3>重複する結果は小さい固定枠を先に表示</article></div>
    <h3>共通費用での損益</h3>各欄の下段は最大下落率と決済数です。損失枠は1回あたりの予定額。残高2%だけは毎回変わります。
    {matrix(group)}
    <details><summary>{costs}で再計算</summary>{matrix(group,"cost")}</details>"""
    if not odd:
        html += "<details><summary>手数料無料で再計算</summary>"+matrix(group,"zero")+"</details>"
    ranked = sorted(group,key=lambda r:-r["net"])
    html += "<details><summary>利益順・年別の内訳と偏り</summary>"
    html += table(["株数 ／ 損失枠","通算","勝率","2025年","2026年","最悪月","利益上位2件を除外","仮基準"],
                  [[name(r),yen(r["net"]),rate(r),yen(r["early"]["net"]),yen(r["late"]["net"]),
                    yen(r["worst_month"]),yen(r["no_two"]),"該当" if r["stable"] else "—"] for r in ranked])
    html += "</details><details><summary>費用、日中の約定順、損失超過</summary>"
    html += table(["株数 ／ 損失枠","共通費用","費用倍","高値先行","接触のみ失効","別費用","別費用で利益上位2件除外","枠超過"],
                  [[name(r),yen(r["net"]),yen(r["double"]["net"]),yen(r["high"]["net"]),yen(r["strict"]["net"]),
                    yen(r["cost"]["net"]),yen(r["cost"]["no_two"]),f'{r["over"]}件'] for r in ranked])
    return html+"</details></section>"


def files(work,rows):
    summary = [["区分","数量","予定損失枠","共通費用での損益","最大下落率%","勝ち","決済","最悪月","1回最悪損益","上限超過件数",
                "25年損益","25年決済","26年損益","26年決済","最大利益除外","利益上位2件除外","費用倍","高値先行","接触のみ失効",
                "利益上位2件除外後の別費用損益","別費用損益","別費用最大下落率%","別費用決済","別費用の上限超過","手数料ゼロ損益（通常単元のみ）",
                "5千円停止込み","停止日","仮基準","保有損益"]]
    trades = [["数量方式","予定損失枠","判断日","銘柄","コード","株数","予算上限内の買付額","想定損失","今回の枠","指値","初期損切り",
               "購入日","買値","決済日","売値","状態","確定損益"]]
    for r in rows:
        summary.append(["単元未満" if r["odd"] else "通常",shares(r),limit(r),r["net"],r["dd"],r["wins"],r["trades"],
                        r["worst_month"],r["worst_trade"],r["over"],r["early"]["net"],r["early"]["trades"],
                        r["late"]["net"],r["late"]["trades"],r["no_best"],r["no_two"],r["double"]["net"],r["high"]["net"],
                        r["strict"]["net"],r["cost"]["no_two"],r["cost"]["net"],r["cost"]["dd"],r["cost"]["trades"],
                        r["cost"]["over"],r.get("zero",{}).get("net"),r["halt"]["net"],r["halt"]["halted"],
                        "該当" if r["stable"] else "非該当",r["marked"]])
        for o in r["orders"]:
            trades.append([shares(r),limit(r),o["signal"],o["name"],o["code"][:4],*[o.get(k) for k in
                           ("n","spend","planned","bound","limit","stop","fill","buy","sold","sell","state","pnl")]])
    export(work,"sizing-summary.csv",summary)
    export(work,"sizing-orders.csv",trades)

def render(work):
    s = checked(work/"sizing.json")
    if s["prior"] != digest(checked(work/"all-sessions.json")) or s["features"] != digest(checked(work/"entry-features.json")):
        raise ValueError("元の検証資料が異なります")
    rows = s["results"]
    regular = [r for r in rows if r["size"] in LOTS]
    odd = [r for r in rows if r["size"] in ODD]
    unique = len({digest(r["daily"]) for r in rows})
    html = f"""<!doctype html><html lang="ja"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
    <title>AUTOVEST ｜ 元手10万円の比較</title><style>{CSS}
    .grid small{{display:block;font-size:11px;color:#576f82}}
    .grid td:first-child,.grid th:first-child{{position:sticky;left:0;background:#f2f6fa;min-width:94px;max-width:105px}}
    .grid th:first-child{{z-index:2}}.grid td{{font-size:14px}}.grid b{{font-size:15px}}
    a{{display:inline-block;white-space:nowrap}}h3{{font-size:16px;margin:10px 0}}
    article:first-child+article{{background:#f1f5f9}}article:last-child{{background:#e3f5f1}}
    </style><main><header><small>AUTOVEST　／　3役の過去判定　／　元手10万円</small>
    <h1>購入株数と1回の想定損失</h1>{s['first']} 〜 {s['last']}　{s['days']}営業日
    <br>売買代金1億円以上・現物1社・翌日指値・追従損切り・原則5営業日</header>
    <section><h2>読み方</h2>
    <p>各方式で当時の上位5社から3役が承認した銘柄を順に確認。指値から初期損切りまでの損と往復費用が枠を超えると見送り。
    可変は現金、買付上限10万円、損失枠、元資料の株数上限を満たす最大株数です。想定損失を超えて売れる場合もあります。</p>
    <p>共通費用は片道0.05%。{len(rows)}条件のうち同じ資産推移をまとめると{unique}通りです。
    年別は現金10万円から独立に再生。通算は保有・損益を繰り越し、最終日の保有は終値で評価。税・配当・サービス費は含みません。</p>
    <a href="#regular">100株単位</a><a href="#odd">単元未満</a><a href="#method">仮基準と費用</a>
    <a href="sizing-summary.csv">全条件CSV</a><a href="sizing-orders.csv">仮注文CSV</a></section>
    {section(regular,False)}{section(odd,True)}
    <section id="method"><h2>安定性の仮基準と注意点</h2>
    <p>共通費用で最大下落率5%以内、年別で各15決済以上かつ各年黒字。通算で利益上位2件を差し引いた場合、費用倍、高値先行、指値に触れただけなら失効、別費用の各試算でも黒字を求めました。複数条件の同時悪化までは含めていません。</p>
    <p>別費用は通常単元では超割コースの通常手数料。手数料ゼロも別途表示します。単元未満では元の約定単価に片道0.22%の負担を加え、買いは円未満切り上げ、売りは切り捨て。費用が変わると選べる銘柄も変わります。</p>
    <p>かぶミニの寄付は成行のみで、リアルタイム指値は寄り付き後の取引時間内かつ前後場別です。
    単元未満の計算は価格負担の影響を調べる例で、同じ取引ができる保証はありません。</p>
    <p>確定損益が−5,000円以下で新規停止する場合も別に検算しています。損失の保証はなく、結果は以前から成績が分かっている期間の追加研究です。発注や実運用設定の変更はありません。</p>
    <a rel="noreferrer" href="https://www.rakuten-sec.co.jp/web/domestic/stock/commission.html">楽天の現物手数料</a>
    <a rel="noreferrer" href="https://www.rakuten-sec.co.jp/web/domestic/ols/rule/">かぶミニ取引ルール</a>
    <a rel="noreferrer" href="https://www.rakuten-sec.co.jp/web/domestic/ols/commission/">かぶミニの価格</a></section></main></html>"""
    files(work,rows)
    replace(work/"sizing-report.html",html)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    render(private_folder(parser.parse_args().out))
