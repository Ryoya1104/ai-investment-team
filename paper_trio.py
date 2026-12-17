"""最大3回の匿名審査。最初の回答は単独方式にも固定して使う。"""
import json

from swing.forward import digest
import team_exchange as ex
import team_session as session

ARMS = ("rule", "single", "lead")
ROLES = ("analysis", "challenge", "lead")
GUIDE = {
    "analysis": "分析。5営業日以内の上昇を支持する強い根拠があれば候補、弱点が勝れば見送り。",
    "challenge": "反証。分析の見落としを独立に探す。上昇仮説を崩す具体的な反証に限り重大、"
                 "留意にとどまる場合は懸念。反証がなければ該当なし。",
    "lead": "統括。元資料で分析と反証を照合し、5営業日以内に支持材料がリスクを上回る場合のみ候補。"
            "重大な反証のあるものは候補にできない。弱点が勝れば見送り。"
}
HEADER = ("日本株の模擬研究。翌営業日のみの仮指値、追従損切り、原則5営業日目の引けまで。"
          "各記号は互いに独立した事例。順番や他の事例に依存せず、与えられた観測だけで分類。"
          "外部知識・検索・ツール・売買指示は禁止。T・B・Rは同じ日足、F・Nは同じ決算群。"
          "重複を数えず、出来高や開示の有無だけで方向を決めない。資料不足なら保留。"
          "選択肢の後半は観測の記号。各社に1つずつ選んでJSONのみを返す。")


def task(role, cases, rows):
    records, schema = {}, {}
    for key, case in cases.items():
        if case["gate"] != "passed":
            raise ValueError("仮条件外の会社があります")
        records[key] = dict(**ex.pack(case), **rows[key])
        cons = ex.objections(case)
        if role == "challenge":
            options = ["該当なし"] + [f"{tag} {v}" for tag in ("重大", "懸念") for v in cons]
        else:
            block = rows[key].get("反証", {}).get("評価") == "重大"
            pros = [] if block else ex.positives(case)
            options = ["保留"] + ["候補 "+v for v in pros] + ["見送り "+v for v in cons]
        schema[key] = dict(type="string", enum=options)
        records[key]["選択肢"] = options
    return dict(name=role, prompt=HEADER+GUIDE[role]+"\n"+json.dumps(records, ensure_ascii=False,
                separators=(",", ":")), schema=ex.fields(schema))


def classify(cases, call):
    rows = {k: {} for k in cases}
    for role, title in zip(ROLES, ("分析", "反証", "統括")):
        request = task(role, cases, rows)
        try:
            raw = json.loads(call(request), object_pairs_hook=ex.unique)
        except (ValueError, RecursionError, TypeError) as exc:
            raise session.Pending(role) from exc
        if not isinstance(raw, dict) or raw.keys() != cases.keys():
            raise session.Pending(role)
        for k, choice in raw.items():
            if choice not in request["schema"]["properties"][k]["enum"]:
                raise session.Pending(role)
            tag, _, basis = choice.partition(" ")
            rows[k][title] = {"評価": tag, "根拠": basis or ex.SKIP}
    return rows


def pick(rows, keys, arm):
    if arm not in ARMS:
        raise ValueError("方式が不明です")
    for k in keys:
        if arm == "rule" or rows[k]["分析" if arm == "single" else "統括"]["評価"] == "候補":
            return k
    return ex.SKIP


def evaluate(out, plan, cases, limit=0, runner=None):
    if not cases or limit > len(ROLES) or digest(cases) != plan["cases_sha256"]:
        raise ValueError("資料または依頼上限が不正です")
    calls = session.Session(out, plan, limit, runner)
    try:
        rows = classify(cases, calls)
    except session.Pending as exc:
        return dict(state="held", stopped_at=str(exc), logs=calls.logs), calls.fresh
    report = dict(complete=True, rows=rows, **{a: pick(rows, cases, a) for a in ARMS})
    result = dict(date=plan["date"], plan=digest(plan), state="complete", comparison=report, logs=calls.logs)
    session.fixed(out/"review", plan["date"], dict(result, checksum=digest(result)), bool(limit))
    return result, calls.fresh


def allocate(arm, account, day, firms, rows, market):
    """候補を同じ順で評価。余力と保有枠はその方式の口座で確認する。"""
    import paper_book as book
    if account["active"]:
        return dict(account=account, order=None, reason="保有枠使用中")
    if not firms:
        return dict(account=account, order=None, reason="仮条件に該当なし")
    if rows is None and arm != "rule":
        return dict(account=account, order=None, reason="回答不足・新規なし")
    reason = "統括が見送り" if arm == "lead" else "見送り"
    for k, item in firms.items():
        if pick(rows, [k], arm) == ex.SKIP:
            continue
        gate = item["screen"]
        if book.funding_issue(account, gate["limit"], gate["stop"]):
            reason = "余力・想定損失の確認で見送り"
            continue
        order = book.simulated_order(day, account, item["code"], item["name"], gate, market[item["code"]][-1])
        return dict(account=account, order=order, reason="翌営業日限定の仮指値")
    return dict(account=account, order=None, reason=reason)


def advance(previous, day, market):
    import paper_book as book
    if not previous:
        return book.balance(book.RULES["capital"])
    position = previous["order"] or previous["account"]["active"]
    return book.settle(previous, day, market.get(position["code"], []) if position else [])


def metrics(states):
    import paper_book as book
    peak = initial = book.RULES["capital"]
    worst = 0
    closed = []
    for state in states:
        a = state["account"]
        peak = max(peak, a["equity"])
        worst = max(worst, 1-a["equity"]/peak)
        if "pnl" in a:
            closed.append(a["pnl"])
    return dict(net=round(states[-1]["account"]["equity"]-initial, 5) if states else 0,
                drawdown=round(100*worst, 3), trades=len(closed), wins=sum(v>0 for v in closed),
                submitted=sum(bool(s["order"]) for s in states))
