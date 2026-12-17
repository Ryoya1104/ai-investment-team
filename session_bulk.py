"""本人のLight契約の履歴を月次検証と分離して保存。利用先は端末内のみ。"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError

from light_windows import load_client
from swing.jquants import BASE_URL
from team_inputs import private_folder

RANGES = {"equities/bars/daily": ("202408", "202410"), "equities/master": ("202408", "202410"),
          "fins/earnings-date": ("202401", "20261217"), "fins/summary": ("202301", "20261217")}


def collect(out):
    client = load_client()
    out.mkdir(parents=True, exist_ok=True)
    cache = out/"catalog.json"
    if not cache.exists():
        rows = client._get("/markets/calendar", {"from": "2024-08-01", "to": "2024-10-31"})
        ref = {"calendar": rows, "files": {}}
        for endpoint, (start, end) in RANGES.items():
            entries = client._get("/bulk/list", {"endpoint": "/"+endpoint})
            for r in entries:
                key = r["Key"]
                m = re.fullmatch(re.escape(endpoint)+r"/(?:historical/\d{4}|live)/[\w-]+_(\d{6}|\d{8})\.csv\.gz", key)
                if m and start <= m[1] <= end:
                    ref["files"][key] = r.get("Size")
        with cache.open("x", encoding="utf8") as f:
            json.dump(ref, f)
    ref = json.loads(cache.read_text(encoding="utf8"))
    for i, (key, size) in enumerate(ref["files"].items(), 1):
        path = out/key.split("/")[-1]
        if path.exists():
            continue
        for n in range(4):
            try:
                time.sleep(1.16)
                url = BASE_URL+"/bulk/get?"+urllib.parse.urlencode({"key":key})
                req = urllib.request.Request(url, headers={"x-api-key":client.api_key})
                with client.counted_open(req, timeout=35) as response:
                    link = json.load(response)["url"]
                target = urllib.parse.urlsplit(link)
                if target.scheme != "https" or not target.hostname.endswith((".r2.cloudflarestorage.com",".amazonaws.com")):
                    raise ValueError("配布元を確認してください")
                with client.opener.open(link, timeout=60) as response:
                    payload = response.read(80_000_000)
                if size and len(payload) != int(size):
                    raise ValueError("受信量が一致しません")
                gzip.decompress(payload)
                break
            except Exception as error:
                if n==3:
                    raise RuntimeError(f"{path.name} {type(error).__name__} {getattr(error,'code','')}") from None
                time.sleep(60 if isinstance(error,HTTPError) and error.code==429 else 2**n)
        path.with_suffix(".part").write_bytes(payload)
        path.with_suffix(".part").replace(path)
        if i%10 == 0 or i==1:
            print(i, len(ref["files"]), path.name, flush=True)
    hashes = {k:hashlib.sha256((out/k.split("/")[-1]).read_bytes()).hexdigest() for k in ref["files"]}
    target = out/"hashes.json"
    if target.exists() and json.loads(target.read_text()) != hashes:
        raise ValueError("取得済み資料が一致しません")
    if not target.exists():
        target.write_text(json.dumps(hashes), encoding="ascii")
    print("checked",len(hashes))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    collect(private_folder(args.out)/"bulk")
