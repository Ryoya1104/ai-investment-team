"""J-Quants API V2 の最小限の取り込み（無料版を想定）。

- 認証：x-api-key ヘッダー。キーはリポジトリに入れない。次のどちらかで渡す。
  1) クラウド環境の「ネットワークのシークレット」（api.jquants.com への通信に x-api-key を自動で付ける。推奨）
  2) 環境変数 JQUANTS_API_KEY（この場合はプログラムがヘッダーに入れる）
- 無料版の呼び出しは1分に5回まで。呼び出しの間隔をあける。
- 取ったデータは local-data/jquants/ に日付ごとに保存し、2回目からは読み直さない。
  J-Quantsの規約は個人の私的利用のみ。local-data/ は .gitignore 済みで、GitHubに入れない。
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE_URL = "https://api.jquants.com/v2"
FREE_INTERVAL_SEC = 12.5  # 1分5回より少し余裕を持たせる


class JQuantsClient:
    def __init__(self, api_key: str | None = None, cache_dir: str | Path = "local-data/jquants",
                 interval_sec: float = FREE_INTERVAL_SEC, opener=None):
        self.api_key = api_key or os.environ.get("JQUANTS_API_KEY", "")
        self.cache_dir = Path(cache_dir)
        self.interval_sec = interval_sec
        self._last_call = 0.0
        self._open = opener or urllib.request.urlopen

    def _get(self, path: str, params: dict) -> list[dict]:
        """pagination_key をたどって data を全部集める。"""
        rows: list[dict] = []
        query = dict(params)
        while True:
            wait = self.interval_sec - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            url = f"{BASE_URL}{path}?{urllib.parse.urlencode(query)}"
            headers = {"x-api-key": self.api_key} if self.api_key else {}  # ないときは通信の途中で付けてもらう
            req = urllib.request.Request(url, headers=headers)
            for attempt in range(4):
                try:
                    with self._open(req, timeout=60) as resp:
                        body = json.loads(resp.read().decode("utf-8"))
                    break
                except urllib.error.HTTPError as e:
                    if e.code == 429 and attempt < 3:  # 呼び出しすぎ
                        time.sleep(60)
                        continue
                    if e.code in (401, 403):
                        raise RuntimeError(
                            "J-Quants のAPIキーが届いていません（ネットワークのシークレットか、"
                            "環境変数 JQUANTS_API_KEY を確認してください）") from e
                    raise
            self._last_call = time.monotonic()
            rows.extend(body.get("data", []))
            key = body.get("pagination_key")
            if not key:
                return rows
            query["pagination_key"] = key

    def _cached(self, kind: str, name: str, path: str, params: dict) -> list[dict]:
        f = self.cache_dir / kind / f"{name}.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
        rows = self._get(path, params)
        if not rows:
            return rows  # 空の答えは保存しない（あとで取り直せるように）
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return rows

    def daily_bars(self, date: str) -> list[dict]:
        """その日の全銘柄の日足（上場廃止になった銘柄も、その日に上場していれば含まれる）。"""
        return self._cached("bars", date, "/equities/bars/daily", {"date": date})

    def master(self, date: str) -> list[dict]:
        """その日の上場銘柄一覧（市場区分・業種）。"""
        return self._cached("master", date, "/equities/master", {"date": date})

    def fins_summary(self, date: str) -> list[dict]:
        """その日に開示された決算のまとめ（数値はすべて文字列で来る）。"""
        return self._cached("fins", date, "/fins/summary", {"date": date})

    def calendar(self, date_from: str, date_to: str) -> list[dict]:
        """取引カレンダー（HolDiv："0" 休場、"1" 営業日、"2" 半日立会、"3" 休場（祝日取引あり））。"""
        return self._cached("calendar", f"{date_from}_{date_to}", "/markets/calendar",
                            {"from": date_from, "to": date_to})


def business_days(calendar_rows: list[dict]) -> list[str]:
    """株を売買できる日（営業日と半日立会の日）。祝日取引の日はデリバティブだけなので除く。"""
    return sorted(str(r["Date"])[:10] for r in calendar_rows if str(r.get("HolDiv")) in ("1", "2"))
