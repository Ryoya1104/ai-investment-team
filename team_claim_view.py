"""初回の価格の根拠と、その後の終値での点検を会社ごとに表示する。"""
from __future__ import annotations

from decimal import Decimal
from html import escape as esc

from swing.forward import digest
import team_claim_numbers as numbers
from team_elements import table, tag


def collect(previous, benchmarks):
    def observe(reg, n, market):
        previous(reg, n, market)
        benchmarks[n] = market.get(numbers.prices.BENCHMARK_CODE)
    return observe


def evaluate(root, bundle, markets, benchmarks):
    data, reg, *_ = bundle
    if benchmarks.keys() != markets.keys():
        raise ValueError("比較ETFと実測の期間に差があります")
    timeline, observed = {}, {}
    for key, item in data["horizons"].items():
        n = int(key)
        if n not in markets:
            if "companies" in item:
                raise ValueError("比較対象の日足がありません")
            timeline[n] = item
        else:
            sha, companies = markets[n]
            if sha != digest(reg):
                raise ValueError("初回の評価の照合番号が異なります")
            observed[n] = {**companies, numbers.prices.BENCHMARK_CODE: benchmarks[n]}
            timeline[n] = numbers.prices.measure(reg, n, observed[n])
    if markets.keys() != observed.keys():
        raise ValueError("期間外の価格があります")
    return numbers.audit(reg, numbers.original_market(root, reg), timeline, observed)


def money(value):
    number = format(Decimal(str(value)), ",.6f")
    return number.rstrip("0").rstrip(".")+"円"


def quote(movement):
    if movement is None:
        return "日足不足"
    value = money(movement["open"])
    adjusted = movement["adjusted"]
    if Decimal(str(movement["open"])) != Decimal(adjusted):
        value += "（期末基準 "+money(adjusted)+"）"
    return value+" → "+money(movement["close"])+f'<small>{movement["pct"]:+.2f}%</small>'


def numbers_table(figures, label):
    selected = figures["initial"][label]
    key, origin = selected["claim"], selected["origin"]
    rows, latest = [], []
    for period, item in figures["horizons"].items():
        if "companies" not in item:
            continue
        row = item["companies"][label]
        diff = "—" if row["difference"] is None else f'{row["difference"]:+.2f}pt'
        name = f'{period}営業日目<small>{item["first"]} 〜 {item["last"]}</small>'
        rows.append([name, quote(row["move"]), quote(item["benchmark"]), diff])
        if row["rows"]:
            latest = row["rows"]
    prices = ""
    if rows:
        prices = f"""<details><summary>銘柄と比較ETFの始値・終値を確認</summary>
        {table(["比較期間", "銘柄", "比較ETF 1306", "ETFとの差"], rows)}
        <small>翌営業日の始値から各期限の終値まで。同じ調整基準での価格比較です。
        費用、配当、税金、実際の売買は含みません。</small></details>"""
    mark = "強気の主張なし。終値で追う条件はありません。"
    if origin["status"] == "needs_filing":
        mark = "次の対象開示で確認　"+esc(numbers.ex.CHECKS[key])+"。日足だけでは結論を出せません。"
    if origin["status"] == "observed":
        mark = (f'{figures["date"]}　{esc(numbers.sentence(key, origin))}'
                f'<small>見直す条件　{esc(numbers.ex.CHECKS[key])}。各日の終値が確定してから点検します。</small>')
    details = ""
    if latest:
        tests = [[v["day"], esc(numbers.sentence(key, v)),
                  tag("条件に該当", "hold") if v["sign"] <= 0 else tag("根拠を維持", "soft")] for v in latest]
        details = f"""<details><summary>日別の数値と見直し条件</summary>
        {table(["営業日", "終値時点の数値", "その日の判定"], tests)}
        <small>各日までに適用された株式分割等を反映した比較です。価格は小数1桁、変化率は小数2桁で判定します。</small>
        </details>"""
    status = ""
    if origin["status"] == "observed" and not latest:
        first = figures["horizons"]["1"]
        term = dict(not_due="採点時刻前", awaiting_data="日足の照合待ち").get(first["status"], "日足不足")
        status = f'<small>初回の確認日　{first["last"]}　{term}</small>'
    return f"""<section class="numbers"><h3>当初の強気の根拠を確認</h3>
    <p>{mark}{status}</p>{details}{prices}
    <small>研究の見直し条件です。指値や損切りの水準には使っていません。</small></section>"""


def sections(figures, reg, data, tests):
    if figures is None:
        return {}
    firms = reg["initial"]["rows"]
    if (figures["date"] != reg["date"] or reg["checksum"] != figures["registration"]
            or figures["initial"].keys() != firms.keys() or figures["horizons"].keys() != data["horizons"].keys()):
        raise ValueError("当初の銘柄または比較期間が一致しません")
    for label, company in firms.items():
        first = figures["initial"][label]
        if (company["code"], company["claim"]) != (first["code"], first["claim"]):
            raise ValueError("当初の主張または会社が一致しません")
    for period, item in figures["horizons"].items():
        other = data["horizons"][period]
        status = other["status"] if other["status"] != "no_dialogue" else "measured"
        if (status != item["status"] or any(item[x] != other[x] for x in ("first", "last"))
                or ("companies" in item) != (period in tests)):
            raise ValueError("比較状態が異なります")
        if "companies" not in item:
            continue
        if other["benchmark"] != item["benchmark"]["pct"] or item["companies"].keys() != firms.keys():
            raise ValueError("銘柄または比較ETFが一致しません")
        for k, row in item["companies"].items():
            value = other["companies"][k]
            difference = None if value is None else value-other["benchmark"]
            if (row["summary"] != tests[period][k] or row["code"] != firms[k]["code"]
                    or value != (row["move"]["pct"] if row["move"] else None) or difference != row["difference"]):
                raise ValueError("価格と見直し条件が当初の記録と異なります")
    return {k: numbers_table(figures, k) for k in firms}
