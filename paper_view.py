"""日次の模擬帳簿をローカルの一枚にまとめる。"""
from html import escape as esc

from paper_book import RULES, balance
from team_elements import table
from team_exchange import SCREENS


def money(value, sign=False):
    return (f"{value:+,.2f}" if sign else f"{value:,.2f}").rstrip("0").rstrip(".")+"円"


def candidate(row):
    fields = []
    for item in row["firms"].values():
        def evidence(field):
            key = item.get(field, "—")
            return esc(item["observations"].get(key, key))

        name = esc(item["name"])+"<small>"+esc(item["code"][:4])+"</small>"
        reason = SCREENS[item["screen"]["status"]]
        if item["schedule"] != "予定未確認":
            reason += "<small>発表予定　"+esc(item["schedule"])+"</small>"
        opinion = "未評価"
        if "assessment" in item:
            opinion = esc(item["assessment"])+"<small>"+evidence("basis")+"</small>"
        if row.get("alternatives"):
            fields.append([name, reason, esc(item.get("analysis", "—"))+"　"+evidence("claim"),
                           esc(item.get("challenge", "—"))+"　"+evidence("objection"), opinion])
            continue
        fields.append([name, reason, evidence("claim"),
                       evidence("objection")+"<small>"+esc(item.get("reply", ""))+"</small>",
                       esc(item.get("risk", "—"))+"<small>"+evidence("focus")+"</small>", opinion])
    if not fields:
        return "<p>対象なし、または判定期限超過。</p>"
    if row.get("alternatives"):
        return table(["銘柄", "仮条件", "分析・単独", "反証", "統括"], fields)
    return table(["銘柄", "仮条件", "強気の根拠", "弱気の指摘と再応答", "リスク", "統括"], fields)


def position_text(pos):
    if not pos:
        return "なし"
    return esc(pos["name"])+"　"+str(RULES["shares"])+"株"


def transactions(info):
    if "buy" not in info:
        return ""
    body = esc(info["name"])+"　"+info["entered"]+" に "+money(info["buy"])+" で模擬買い"
    if "sell" in info:
        body += "　"+money(info["sell"])+" で決済　損益 "+money(info["pnl"], True)
    else:
        body += "　終値 "+money(info["close"])
    return "<small>"+body+"</small>"


def render(ledger, status, pending, at):
    last = ledger[-1] if ledger else {}
    account = pending[1] if pending else last.get("account", balance(RULES["capital"]))
    day = pending[0] if pending else last.get("date", "未開始")
    title = "夜間の判定待ち" if pending else last.get("reason", "記録待ち")
    order = None if pending else last.get("order")
    order_text = ""
    if order:
        title += "　"+position_text(order)
        order_text = ("<p>仮指値 "+money(order["limit"])+"　初期損切り "+money(order["stop"])+
                      "　追随幅 "+money(order["width"])+"</p>")
    if last and not pending:
        order_text += "<p>"+last["next"]+" の記録用　／　固定 "+esc(last["recorded"][:19].replace("T"," "))+"</p>"
    if "要確認" in status or "未着" in status:
        title = "データ確認中・新規保留"
        order_text = "<p>下記は最後に確認できた記録です。</p>"
    metrics = [("模擬評価額", money(account["equity"])),
               ("元手比", money(account["equity"]-RULES["capital"], True)),
               ("現金", money(account["cash"])), ("保有", position_text(account["active"]))]
    settled = [r["account"] for r in ledger if "pnl" in r["account"]]
    if pending and "pnl" in pending[1]:
        settled.append(pending[1])
    realized = sum(r["pnl"] for r in settled)
    wins = sum(r["pnl"] > 0 for r in settled)
    losses = sum(r["pnl"] < 0 for r in settled)
    peak, drawdown = RULES["capital"], 0
    for equity in [*[r["account"]["equity"] for r in ledger], account["equity"]]:
        peak = max(peak, equity)
        drawdown = min(drawdown, equity/peak-1)
    scores = "".join("<div><small>"+k+"</small><b>"+v+"</b></div>" for k, v in metrics)
    notice = ""
    firms = ""
    if last and not last.get("alternatives") and not pending and last["reason"] == "統括が見送り" and title == last["reason"]:
        for item in last["firms"].values():
            if item["screen"]["status"] == "passed":
                issue = item["observations"].get(item["focus"], item["focus"])
                order_text += ("<p>"+esc(item["name"])+"　"+esc(item["risk"])+" ／ "+
                               esc(issue)+"</p>")
    if last:
        if last["stopped"]:
            notice = "<p class='alert'>日足の連続率が基準未満。通常の候補提示は停止中です。照合済みの研究候補だけを別に集計しています。</p>"
        firms = (f'<section><h2>{last["date"]} 分の候補</h2><p>AIへの依頼 {last["calls"]} 回 ／ 日別上限 {last["rules"]["calls"]} 回</p>'
                 + candidate(last)+"<small>模擬買いの有無は上の判定と日別記録で確認できます。</small></section>")
    entries = []
    for row in reversed(ledger):
        acc = row["account"]
        label = row["date"]+"<small>次回 "+row["next"]+"</small>"
        decision = esc(row["reason"])
        if row["order"]:
            decision += "<small>"+position_text(row["order"])+"　"+money(row["order"]["limit"])+"</small>"
        entries.append([label, esc(acc["event"])+transactions(acc), decision, money(acc["equity"]), str(row["calls"])])
    history = table(["資料日", "当日分の照合", "翌営業日分", "仮評価額", "AI回数"], entries) if entries else "判定前"
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none'">
    <meta name="viewport" content="width=device-width,initial-scale=1"><title>毎日の模擬運用｜AUTOVEST</title>
    <style>
    *{{box-sizing:border-box}}body{{margin:0;background:#f2f5f4;color:#153536;font:15px/1.75 "Yu Gothic UI",Meiryo,sans-serif}}
    main{{max-width:1130px;margin:auto;padding:22px 3% 50px}}header{{display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px}}
    section,aside{{background:white;border:1px solid #d9e4e1;border-radius:16px;padding:clamp(14px,3vw,28px);margin-top:17px}}
    aside{{background:#114842;color:#fff}}h1,h2,p{{margin:0 0 10px}}h1{{font-size:clamp(22px,3vw,30px)}}h2{{font-size:20px}}
    .scores{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,190px),1fr));gap:12px;margin-top:22px}}
    .scores div{{padding:10px 14px;background:#ffffff14;border-radius:10px}}.scores b{{font-size:21px}}
    small{{display:block;color:#496361;font-size:13px}}aside small{{color:#d9f5ef}}
    table{{width:100%;border-collapse:collapse}}th,td{{border-bottom:1px solid #deebe8;padding:11px 8px;text-align:left;vertical-align:top;overflow-wrap:anywhere;max-width:240px}}th{{background:#edf5f3}}
    .alert{{background:#fff0d8;padding:12px 18px;color:#70430b;border-radius:10px;margin:16px 0}}summary{{cursor:pointer;font-weight:bold}}
    @media(max-width:760px){{table,tbody,tr,td{{display:block}}thead{{display:none}}tr{{padding:12px 0;border-bottom:2px solid #afc8c4}}
    td{{max-width:none;padding:5px 0}}td:before{{content:attr(data-label);display:block;font-size:12px;color:#53736d}}}}
    </style></head><body><main><header><b>AUTOVEST　／　毎日の模擬運用</b><span>更新 {at:%Y-%m-%d %H:%M}　日本時間</span></header>
    <p><a href="dashboard.html">ダッシュボードで銘柄別の議論・模擬資産・利用枠を見る</a></p>
    <aside><p>{day}　研究専用・実際の発注なし</p><h1>{title}</h1>{order_text}
    <div class="scores">{scores}</div><small>決済済みの損益 {money(realized, True)}　／　決済 {len(settled)}件（{wins}勝 {losses}敗）　／　最大下落率 {drawdown:.2%}</small></aside>
    <section><h2>{esc(status)}</h2><p>{esc(account["event"])}{transactions(account)}</p>{notice}
    <small>営業日の夕方に日足を照合し、夜に翌営業日の仮注文を決定します。再表示するときは更新日時をご確認ください。</small></section>
    {firms}<section><h2>日別記録　{len(ledger)}日</h2>{history}</section>
    <section><details><summary>研究用の仮条件と限界</summary>
    <p>元手30万円、現物1銘柄100株、予定損失2%以内、決算まで3暦日以内・予定不明は除外。翌日だけ指値が有効。初日の始値が初期損切り以下なら買いません。</p>
    <p>日足で安値が先と仮定して損切りを引き上げ、原則5営業日目の引けまで。日中の順序や約定は推定です。急落で損失が想定を超える場合があります。
    売買ごとに0.05%を仮控除。保有中は終値で評価し、税・配当・契約費は含みません。</p>
    <p>ChatGPTログインの公式CLIを使用。指定モデル {RULES["model"]}。実行モデル名は応答で確認できない場合があります。</p>
    <p>候補をまとめて分析。仮条件の通過なし、保有中、資料不足、期限後は新規購入を見送ります。実口座と連携せず、実際の売買操作は不要です。</p>
    </details></section></main></body></html>"""
