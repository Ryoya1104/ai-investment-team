"""日次比較だけに使う公開IR・取引所の予定。未定・延期を日付に変換しない。"""
from datetime import date, datetime
import hashlib
from html.parser import HTMLParser
from io import BytesIO
import re
from time import monotonic
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
from urllib.robotparser import RobotFileParser
from zipfile import ZipFile

from swing.forward import JST

JPX = "https://www.jpx.co.jp/listing/event-schedules/financial-announcement/index.html"
SITES = {
    "21380": ("https://crooz.co.jp/ir/calendar/", "クルーズ"),
    "45520": ("https://www.jcrpharm.co.jp/ir/calendar/", "JCRファーマ"),
    "34150": ("https://tokyobase.co.jp/ir/schedule/", "TOKYO BASE"),
    "26670": ("https://www.imageone.co.jp/ir/news/", "イメージワン"),
}
AGENT = "AutovestResearch/1.0"
DATE = re.compile(r"(20\d\d)[年./](\d{1,2})[月./](\d{1,2})日?(?:\([月火水木金土日]\))?")
EVENT = re.compile(r"(20\d\d)年(\d{1,2})月期(第[123一二三]四半期|中間|通期|本決算)?決算発表(?:予定(?:日)?)?")
QUARTERS = {"第1四半期": "1Q", "第2四半期": "2Q", "第3四半期": "3Q", "中間": "2Q",
            "第一四半期": "1Q", "第二四半期": "2Q", "第三四半期": "3Q",
            "通期": "FY", "本決算": "FY", "本決算期": "FY", None: "FY"}


def compact(value):
    return "".join(unicodedata.normalize("NFKC", value).split())


class Page(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.skip = False
        self.lines = []
        self.books = []
        self.feed(data.decode("utf-8-sig"))
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip = True
        if tag == "a":
            url = urljoin(JPX, dict(attrs).get("href") or "")
            if re.fullmatch(re.escape(JPX.rsplit("/", 1)[0]) + r"/[a-zA-Z0-9_-]+/kessan[\w-]+\.xlsx", url):
                self.books.append(url)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self.skip = False

    def handle_data(self, text):
        if not self.skip and compact(text):
            self.lines.append(compact(text))


def issuer(data, code, today):
    page = Page(data)
    if compact(SITES[code][1]) not in "".join(page.lines[:12]):
        raise ValueError("会社の見出しを照合できません")
    dates, count = set(), 0
    for i, line in enumerate(page.lines):
        if "決算発表" in line and any(x in line for x in ("延期", "未定", "変更", "中止")):
            return "変更・未定の記載あり", []
        event = EVENT.fullmatch(line)
        when = DATE.fullmatch(page.lines[i-1]) if i else None
        if not event or not when:
            continue
        count += 1
        d = date(*map(int, when.groups()))
        if d >= today:
            year, month, quarter = event.groups()
            dates.add((d.isoformat(), f"{year}-{int(month):02}", QUARTERS[quarter]))
    state = "日付掲載" if dates else "次回日付なし" if count else "日付を抽出できず"
    return state, sorted(dates)


def exchange_rows(rows, today):
    header = False
    for row in rows:
        if len(row) < 8:
            continue
        if "決算発表予定日" in str(row[0]) and "コード" in str(row[1]) and "決算期末" in str(row[4]):
            header = True
            continue
        if not header or not isinstance(row[0], date) or not isinstance(row[4], date):
            continue
        code, kind = compact(str(row[1])), QUARTERS.get(compact(str(row[7])))
        when = row[0].isoformat()[:10]
        if kind and re.fullmatch(r"[0-9A-Z]{4}", code) and when >= today.isoformat():
            yield code+"0", (when, row[4].isoformat()[:7], kind)
    if not header:
        raise ValueError("JPX一覧の列が不明です")


def workbook(data, today):
    # ローカル実行のみ。数式・外部リンクを実行しない。
    from openpyxl import load_workbook
    with ZipFile(BytesIO(data)) as z:
        if sum(x.file_size for x in z.infolist()) > 32_000_000:
            raise ValueError("展開サイズ上限")
    book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        return list(exchange_rows(book.active.iter_rows(max_col=11, max_row=6000, values_only=True), today))
    finally:
        book.close()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def get(url, end):
    if monotonic() >= end:
        raise TimeoutError()
    req = Request(url, headers={"User-Agent": AGENT})
    with build_opener(NoRedirect).open(req, timeout=6) as response:
        if response.status != 200 or response.url != url:
            raise ValueError("応答元不一致")
        data = response.read(3_000_001)
        if len(data) > 3_000_000:
            raise ValueError("サイズ上限")
        return data


def fetcher():
    policies = {}
    end = monotonic()+45

    def fetch(url):
        domain = urlsplit(url).netloc
        if domain not in policies:
            robots = RobotFileParser()
            try:
                robots.parse(get("https://"+domain+"/robots.txt", end).decode("utf8").splitlines())
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                robots.parse([])
            policies[domain] = robots
        if not policies[domain].can_fetch(AGENT, url):
            raise PermissionError()
        return get(url, end)
    return fetch


def collect(codes, today, fetch=None):
    """取得先は登録された公開ページとJPX同一ディレクトリの予定一覧のみ。"""
    fetch = fetch or fetcher()
    result = {code: [] for code in codes}
    if not result:
        return result

    def evidence(url, status, data=b"", dates=()):
        return dict(url=url, status=status, dates=[list(d) for d in dates],
                    received=datetime.now(JST).isoformat(),
                    sha256=hashlib.sha256(data).hexdigest() if data else None)

    for code in sorted(result.keys() & SITES.keys()):
        url = SITES[code][0]
        try:
            data = fetch(url)
            status, dates = issuer(data, code, today)
            source = evidence(url, status, data, dates)
        except Exception:
            source = evidence(url, "取得・照合失敗")
        result[code].append(source)
    try:
        index = fetch(JPX)
        links = sorted(set(Page(index).books))
        if not links or len(links) > 6:
            raise ValueError("JPXの一覧を特定できません")
        matches = {code: [] for code in result}
        for url in links:
            data = fetch(url)
            for code, event in workbook(data, today):
                if code in matches:
                    matches[code].append(evidence(url, "日付掲載", data, [event]))
        for code, found in matches.items():
            result[code].extend(found or [evidence(JPX, "掲載を確認できず", index)])
    except Exception:
        for items in result.values():
            items.append(evidence(JPX, "取得・照合失敗"))
    return result
