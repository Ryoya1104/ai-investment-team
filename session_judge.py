"""同一内容の観測を一度だけ匿名審査。価格・社名・日付・成績をプロンプトに含めない。"""
import argparse
import json
from pathlib import Path

import paper_book
import paper_trio
from session_prices import checked, lock
from swing.forward import digest
from team_inputs import private_folder
import team_session

BATCH = 96


def compressed(job):
    """通常の分類の入力を共通辞書と各事例に分解。選択可能な根拠は元のスキーマで制限。"""
    intro, raw = job["prompt"].split("\n", 1)
    records = json.loads(raw)
    codes, lines = {}, []
    for label, row in records.items():
        words = []
        for field in ("比較", "不足"):
            for k, v in row[field].items():
                key = (field, k, v)
                if key not in codes:
                    codes[key] = str(len(codes)+1)
                words.append(codes[key])
        earlier = ["".join([role, "=", row[role]["評価"], row[role]["根拠"]])
                   for role in ("分析","反証") if role in row]
        if row["仮条件"] != "仮条件内":
            raise ValueError("審査対象が不正です")
        lines.append(label+":"+",".join(words)+" "+" ".join(earlier))
    legend = "\n".join(f"{n}={k} {v}" for (_, k, v), n in codes.items())
    prompt = (intro+"全社が仮条件内。下の辞書の番号を各事例の記載順に読み、"
              "各社の回答は指定形式の選択肢から選ぶ。日付順ではない。番号は評価点ではない。"
              "\n辞書\n"+legend+"\n事例\n"+"\n".join(lines))
    return dict(job,prompt=prompt)


def batches(pool):
    pairs = sorted(pool["cases"].items())
    if any(digest(value)!=k for k,value in pairs):
        raise ValueError("候補の資料が一致しません")
    for offset in range(0,len(pairs),BATCH):
        yield pairs[offset:offset+BATCH]


def one(work, group, end, number, live):
    keys = {f"S{i:02d}":k for i,(k,_) in enumerate(group,1)}
    cases = {label:case for label,(_,case) in zip(keys,group)}
    out = work/"answers"/f"{number:03d}"
    meta = dict(kind="all_sessions_v1", cutoff=end, source_sha256=digest([keys, paper_trio.HEADER, paper_trio.GUIDE]))
    settings = runner = None
    if live:
        from paper_daily import connect
        settings,runner = connect()
    plan = team_session.plan_for(out,meta,cases,paper_book.RULES["model"],settings)
    if plan["model"] != paper_book.RULES["model"]:
        raise ValueError("モデル指定に差があります")
    call = team_session.Session(out,plan,3 if live else 0,runner)
    rows = paper_trio.classify(cases,lambda job:call(compressed(job)))
    result = dict(rows={keys[k]:r for k,r in rows.items()},logs=call.logs,plan=digest(plan))
    if len(call.logs)!=3 or len(list((out/"calls").glob("*/started")))!=3:
        raise ValueError("依頼回数の不一致")
    lock(out/"classified.json",result)
    return result, call.fresh


def review(work, start, stop, live):
    pool=checked(work/"pool.json")
    groups=list(batches(pool))
    for number,g in enumerate(groups):
        if not start<=number<stop:
            continue
        result,n=one(work,g,pool["calendar"][-1],number,live)
        print(number, len(g), n, sum(r["input_tokens"] for r in result["logs"]),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--start",type=int,default=0)
    parser.add_argument("--stop",type=int,default=10000)
    parser.add_argument("--run",action="store_true")
    args=parser.parse_args()
    review(private_folder(args.out),args.start,args.stop,args.run)
