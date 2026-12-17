"""月初の優先先で、入口と出口の仮定を変えた結果を本人用の画面にまとめる。"""
from __future__ import annotations

from decimal import Decimal as D
from html import escape as esc

from swing.forward import digest
from team_elements import table
from team_monthly_cash_view import yen
import team_priority_exits as exits

BUY = dict(opening="翌始値", limit="上限に達したら配分", through="日中に同値だけなら見送り")
RULES = (("期間保有", "hold_close"), ("固定", "fixed_trigger"), ("追従・安値先", "low_first_trigger"),
         ("追従・高値先", "high_first_trigger"))
WHY = dict(outside="終値で枠を超過", opening="配分価格で枠を超過", locked_up="張り付きと仮定",
           not_reached="上限まで下がらず", touch="上限と同値まで", entry_gap="開始時点で到達", gap="始値で到達",
           stop="日中に到達", time="5日目終値", split="分割等", locked="終値で売却できず")


def signed(value):
    return yen(value, signed=True)


def amount(r):
    if r["state"] != "complete":
        return "未確定"
    return f'{signed(r["net"])}<small>{r["active"]}回配分</small>'


def alternatives(name):
    return name.replace("_trigger", "_close")


def summary_table(runs, entry):
    body = []
    for name, key in RULES:
        pair = runs[entry+"_"+key]
        late = runs[entry+"_"+alternatives(key)]
        line = [name]
        for arm in ("single", "lead"):
            line.extend([amount(pair[arm]), amount(late[arm]) if key != "hold_close" else "—"])
        body.append(line)
    return table(["売却の仮定", "単独", "単独・終値", "統括", "統括・終値"], body)


def main_points(batch, arm):
    details = batch[exits.BASIS][arm]
    if details["state"] != "complete":
        return "期間保有の仮定で未確定"
    marks = details["flags"]
    return (f'翌始値で{details["active"]}回配分。うち当初の損切りまでの100株の想定損失が'
            f'仮上限を超えたのは{marks.get("wide", 0)}回、始値で損切り位置以下は{marks.get("at_stop", 0)}回。')


def overview(record, original):
    if not record:
        return ""
    if (record.get("checksum") != digest({k: v for k, v in record.items() if k != "checksum"})
            or record["basis"] != digest(original) or record["plan"] != exits.PLAN
            or record["primary"] != original["primary"] or record["date"] != original["date"]):
        raise ValueError("入口・出口の試算と元の選択が合いません")
    runs = record["runs"][record["primary"]]
    blocks = []
    for buy, description in BUY.items():
        accounts = runs[buy+"_hold_close"]
        text = []
        for role, title in (("single", "単独"), ("lead", "統括")):
            item = accounts[role]
            if item["state"] == "complete":
                blocked = item["counts"]
                denied = sum(n for reason, n in blocked.items()
                             if reason in ("not_reached", "touch", "locked_up", "outside", "opening"))
                text.append(f"{title}は選択後の未配分{denied}回")
        caption = "、".join(text)
        blocks.append(f'<h3>{description}</h3><small>{caption}</small>'+summary_table(runs, buy))
    return f"""<section class="box" id="exits"><h2>買う価格と売る条件を変えたら</h2>
    <p>同じ月の同じ優先先で、配分の条件と売却の仮定を分けて比べました。
    最初の比較は翌始値から5営業日目終値までの期間保有です。片道0.05%を含みます。</p>
    <div class="grid"><div class="pane"><h3>単独の優先</h3>{main_points(runs, "single")}</div>
    <div class="pane"><h3>統括の優先</h3>{main_points(runs, "lead")}</div></div>
    <p>固定では初めの損切り位置を維持。追従では保有後の高値から仮の幅を引いた位置まで引き上げます。
    日足から分からない高値と安値の順番を両方試しています。</p>
    <p>「単独」「統括」は条件に達したときに仮の損切り位置で売れた場合。すでに下回って始まった日は始値です。
    「終値」は同じ日に終値で評価した場合。到達しなければ5日目終値です。</p>
    {"".join(blocks)}
    <small>上限を使う場合は候補日の仮の価格を翌日だけ使用。始値が上限より高い場合、
    買う前の可能性のある当日の高値を追従に使いません。「同値だけなら見送り」は安値が上限に並んだだけなら
    配分しない試算です。売却後は翌月まで現金で保持します。</small>
    <aside class="notice">この表は結果を見た後での条件の比較です。指値に達しても取引できるとは限らず、
    売却価格や時刻も日足だけでは確定しません。最も良い数字の条件を採用していません。</aside></section>"""


def outcome(account, day, label):
    if account["state"] != "complete" and day >= account["stopped"]:
        return "未確定", "—", WHY[account["detail"]["reason"]]
    leg = account["history"][day]
    if leg["label"] != label:
        raise ValueError("仮配分の銘柄が異なります")
    if leg["state"] == "skipped":
        return "配分なし", "—", WHY[leg["reason"]]
    if leg["state"] != "filled":
        raise ValueError("優先された会社の明細がありません")
    buy = small(leg["fill"])+("（日中）" if leg["intraday"] else "（始値）")
    sale = small(leg["price"])+f'<small>{esc(leg["last"])}　{WHY[leg["reason"]]}</small>'
    return buy, signed(leg["net"]), sale


def prices(controls):
    keys = ("limit", "stop", "width", "opening", "low")
    return " ／ ".join(title+" "+controls[k] for title, k in
                      zip(("仮の上限", "初期位置", "追従幅", "翌始値", "翌安値"), keys, strict=True))


def differs(runs, day, arm):
    for _, mode in RULES:
        for key in {mode, alternatives(mode)}:
            if outcome_values(runs["through_"+key][arm], day) != outcome_values(runs["limit_"+key][arm], day):
                return True
    return False


def outcome_values(account, day):
    leg = account["history"].get(day, {})
    return leg.get("state"), leg.get("reason"), leg.get("net")


def blocks(day, row, checks, record, market):
    if not record:
        return ""
    runs = record["runs"][record["primary"]]
    sections = []
    for arm, role in (("single", "単独"), ("lead", "統括")):
        if not row["groups"][arm]:
            continue
        label, = row["groups"][arm]
        company = checks[label]
        code, gate = company["code"], company["screen"]
        bar = market[row["sessions"][0]][code]
        if (row["codes"][label] != code or gate["status"] != "passed" or bar.code != code
                or bar.date != row["sessions"][0]):
            raise ValueError("優先の会社と当初の価格を確認してください")
        inputs = {k: small(gate[k]) for k in ("limit", "stop", "width")}
        context = prices(dict(inputs, opening=small(bar.o), low=small(bar.l)))
        first = runs[exits.BASIS][arm]
        start = first["history"].get(day, {})
        caution = ""
        if start.get("at_stop"):
            caution = "翌始値が初めの損切り位置以下。損切りを使う比較では開始時点で条件に達しました。"
        elif start.get("wide"):
            caution = (f'翌始値から初めの損切りまでの100株の想定損失（費用前）は{yen(start["entry_risk"])}で、'
                       f'検査時点の仮上限{yen(exits.CAP)}を超えます。')
        facts = []
        for entry, name in BUY.items():
            if entry == "through" and not (bar.o > gate["limit"] == bar.l or differs(runs, day, arm)):
                continue
            for title, mode in RULES:
                batch = runs[entry+"_"+mode][arm]
                buy, net, sale = outcome(batch, day, label)
                later = runs[entry+"_"+alternatives(mode)][arm]
                end = "—" if mode == "hold_close" else outcome(later, day, label)[1]
                facts.append([name+"・"+title, buy, sale, net, end])
        label_text = esc(company["name"])
        sections.append(f"""<details class="exit-check"><summary>{role}　{label_text}　入口・出口の比較</summary>
        <p>{context}</p><p>{caution}</p>
        {table(["仮の配分と売却", "配分価格", "売却価格と日付", "仮の損益", "当日終値の損益"], facts)}
        <small>損益には片道0.05%を含みます。右端は条件に達した日の終値で評価した場合です。
        到達しなければどちらも5日目の終値です。日中の同値だけで配分しない比較は、
        始値が上限より高く安値が上限と同じ月、または結果が異なる月に示します。</small></details>""")
    return "".join(sections)


def small(value):
    return format(D(str(value)), ",.2f").rstrip("0").rstrip(".")+"円"
