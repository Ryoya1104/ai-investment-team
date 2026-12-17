"""次の確認先、条件ごとの見直し、役どうしで異なる見方を分けて数える。"""
from __future__ import annotations

from collections import Counter
from html import escape as esc

from team_elements import table, tag
import team_reply_conditions as trial

DRIVERS = {(False, False): "どちらでも変わらず", (True, False): "指摘側だけ",
           (False, True): "支え側だけ", (True, True): "どちらでも変化"}
VARIED = "順序間で変動"
BOTH = "両方の同時反転でのみ変化"


def changes(values):
    if len(set(values)) == 1:
        return DRIVERS[False, False]
    origin, left, right, _ = values
    if origin == left == right:
        return BOTH
    return DRIVERS[left != origin, right != origin]


def gap(a, b):
    if a == b:
        return "同じ"
    if {a, b} == {"中立", "判定困難"}:
        return "中立と判定困難"
    if "判定困難" in (a, b):
        return "方向の判断と判定困難"
    if "中立" in (a, b):
        return "方向の判断と中立"
    return "方向が反対"


def evaluate(result, key):
    periods = {}
    for role in trial.ACTORS:
        answers = [result["rounds"][o]["answer"][role][key] for o in trial.ORDERS]
        orders = [[item[x] for x in trial.SCENES] for item in answers]
        tests = [v["次の確認"] for v in answers]
        drivers = [changes(x) for x in orders]
        periods[role] = dict(rows=orders, watch=tests, drivers=drivers,
                             stable=drivers[0] if orders[0] == orders[1] else VARIED,
                             next=tests[0] if tests[0] == tests[1] else VARIED)
    differences = {}
    for i, title in enumerate(trial.SCENES):
        roles = [[seq[i] for seq in v["rows"]] for v in periods.values()]
        value = VARIED if any(x != y for x, y in roles) else gap(roles[0][0], roles[1][0])
        differences[title] = value
    return dict(periods=periods, differences=differences)


def details(comparison):
    rows = []
    for k, value in comparison["periods"].items():
        main = value["stable"]
        if main == VARIED:
            main += "<small>"+" ／ ".join(value["drivers"])+"</small>"
        following = value["next"]
        if following == VARIED:
            following += "<small>"+esc(" ／ ".join(value["watch"]))+"</small>"
        rows.append([trial.ACTORS[k], main, following])
    lines = table(["担当", "片方だけ変えたときに評価が変わる側", "次の確認"], rows)
    summary = "".join(tag(k+"　"+v, "hold" if v != "同じ" else "soft")
                      for k, v in comparison["differences"].items())
    return "<h3>変化した条件と次に確認したい指標</h3>"+lines+'<div class="chips">'+summary+'</div>'


def overview(report, panel):
    if not panel:
        return ""
    counts = Counter()
    for key in panel:
        counts.update(evaluate(report, key)["differences"].values())
    items = "".join(tag(f"{name}　{n}件", "hold" if name != "同じ" else "soft")
                    for name, n in counts.items())
    return f"""<section id="differences" class="box"><h2>どこで意見が分かれたか</h2>
    <div class="chips">{items}</div>
    <p>相手の発言を読んだ後の両役の回答を比較。順序間で揺れる仮定は別に数えます。
    指摘側は弱点を示す指標、支え側は反論で挙げた指標です。基準は当初の関係が続くという仮定です。</p>
    <p>片方だけ反転させて評価が変わるかと、先に見たい指標は別に尋ねています。
    変わる側の表示は4通りの評価が通常順と逆順で全て一致した場合のみ確定します。
    次の確認の違いだけで誤りとは判断しません。順序間に差があれば通常順、逆順の順に併記します。</p></section>"""
