"""公表済み短信PDFの後日照合。研究資料の再評価・通信・モデル呼び出しは行わない。"""
from __future__ import annotations

import argparse
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import unicodedata

from earnings_study import read
import light_links
import light_packet
from light_roster import read_snapshot
from light_windows import root_dir
from swing.forward import JST, digest
from swing.record_store import save_once
import team_forward
import team_inputs
import team_notes


def compact(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def japanese(day):
    d = date.fromisoformat(day)
    return f"{d.year}年{d.month}月{d.day}日"


def amounts(lines, name, *, blank=False):
    matches = [line[len(name):].split() for line in lines
               if line.startswith(name + " ") and len(line[len(name):].split()) == 8]
    if len(matches) != 1:
        raise ValueError("短信の実績行が一意に特定できません")
    values = matches[0]
    if blank and any(token != "-" for token in values):
        raise ValueError("前年欄が空欄ではありません")
    result = []
    for i, token in enumerate(values):
        if token == "-":
            n = None
        elif i % 2:
            if not re.fullmatch(r"△?\d+(?:\.\d+)?", token):
                raise ValueError("短信の増減率の欄が不正です")
            continue
        elif re.fullmatch(r"△?(?:\d{1,3}(?:,\d{3})+|\d+)", token):
            n = int(token.replace(",", "").replace("△", "-")) * 1_000_000
        else:
            raise ValueError("短信の金額の欄が不正です")
        if i in (0, 2):
            result.append(n)
    return result


def compare(first, second, row):
    """日本基準の中間・第3四半期、売上と営業利益が先頭の百万円単位の表だけに限定する。"""
    current = row["current"]
    fiscal = date.fromisoformat(current["CurFYEn"])
    term = current["CurPerType"]
    basis = current["DocType"]
    if (term not in ("2Q", "3Q") or basis not in
            (term + "FinancialStatements_" + k + "_JP" for k in ("Consolidated", "NonConsolidated"))
            or not re.fullmatch("[0-9A-Z]{4}0", row["code"]) or row["comparison"] not in ("matched", "no_period")):
        raise ValueError("対象外の決算様式または比較状態です")
    consolidated = "_Consolidated_" in basis
    half = term == "2Q"
    fy = f"{fiscal.year}年{fiscal.month}月期"
    period = "第2四半期(中間期)" if half else "第3四半期"
    kind = "連結" if consolidated else "非連結"
    title = f"{fy}{period}決算短信〔日本基準〕({kind})"
    period_line = (fy + period + ("の連結業績" if consolidated else "の業績")
                   + "(" + japanese(current["CurPerSt"]) + "~" + japanese(current["CurPerEn"]) + ")")
    page = compact(first)
    if (not page.startswith(title + japanese(current["DiscDate"]) + "上場会社名")
            or "コード番号" + row["code"][:4] + "URL" not in page or period_line not in page
            or not re.search(r"\(百万円未満(?:切捨て|四捨五入)\)", page)
            or not re.search(r"経営成績\(累計\).{0,30}(売上高|営業収益)営業利益経常利益", page)):
        raise ValueError("短信の会社・期・公表日・集計基準・表の見出しを照合できません")
    lines = [" ".join(line.split()) for line in unicodedata.normalize("NFKC", first).splitlines()]
    suffix = "中間期" if half else "第3四半期"
    now = amounts(lines, fy + suffix)
    before = amounts(lines, f"{fiscal.year - 1}年{fiscal.month}月期" + suffix, blank=row["comparison"] == "no_period")
    previous = row.get("previous")
    if (row["comparison"] == "matched") != bool(previous):
        raise ValueError("前年の比較状態を確認してください")
    expected = [previous[k] for k in ("Sales", "OP")] if previous else [None, None]
    if now != [current["Sales"], current["OP"]] or before != expected:
        raise ValueError("当期または前年同期の売上・営業利益が固定資料と一致しません")
    scope = None
    if consolidated:
        change = re.findall("連結範囲の重要な変更:([有無])", compact(second))
        if len(change) != 1 or (change[0] == "有") != ("SigChgInC" in current["flags"]):
            raise ValueError("連結範囲の変更欄を確認してください")
        scope = change[0] == "有"
    return dict(period=[current["CurPerSt"], current["CurPerEn"]], basis=kind, comparison=row["comparison"],
                current=now, previous=before, scope_changed=scope, filing=current["DiscDate"],
                number=current["DiscNo"], code=row["code"])


def verify_source(meta, row, cutoff, clock, raw):
    cur = row["current"]
    no, code = cur["DiscNo"], row["code"]
    url = meta["url"]
    day = cur["DiscDate"].replace("-", "")
    if (not re.fullmatch("[0-9]{14}", no) or not re.fullmatch("[0-9A-Z]{5}", code)
            or not (url == f"https://www2.jpx.co.jp/disc/{code}/1401{no}.pdf"
                    or url == f"https://finance-frontend-pc-dist.west.edge.storage-yahoo.jp/disclosure/{day}/{no}.pdf"
                    or re.fullmatch(r"https://[a-z0-9.-]+\.co\.jp/ja/ir/news/auto_" + no + "/pdfFile.pdf", url))):
        raise ValueError("公表先と開示番号を確認してください")
    if not team_forward.stamp(cutoff) < team_forward.stamp(meta["received"]) <= clock:
        raise ValueError("後日入手時刻の順序が不正です")
    if not raw.startswith(b"%PDF-") or sha256(raw).hexdigest() != meta["sha256"]:
        raise ValueError("保存したPDFの指紋が一致しません")


def inspect(root, path, sources, clock):
    from pypdf import PdfReader

    frozen = team_inputs.load(path)
    report = frozen["report"]
    notes = team_notes.restore(root, report)
    day, cutoff = report["day"], report["cutoff"]
    packet, _ = read_snapshot(light_packet.path_for(root, day, cutoff) / (day + ".json"), day)
    links = light_links.read(root, day, cutoff, packet["links_sha256"])
    folder = team_inputs.private_folder(sources)
    manifest = read(folder / (day + ".json"))
    if manifest["date"] != day or set(manifest["sources"]) != set(notes) or not notes:
        raise ValueError("対象日または会社の対応が不正です")
    rows = {}
    for label, note in notes.items():
        if not re.fullmatch("S[0-9]{2}", label) or len(note["ticker"]) != 4:
            raise ValueError("対象の記号または銘柄コードを確認してください")
        row, = [r for r in links["entries"] if r["code"] == note["ticker"] + "0"]
        if row["status"] != "linked" or row["current"]["DiscDate"] > day:
            raise ValueError("当時の実績開示が不明です")
        meta = manifest["sources"][label]
        raw = (folder / (label + ".pdf")).read_bytes()
        verify_source(meta, row, cutoff, clock, raw)
        pdf = PdfReader(BytesIO(raw))
        result = compare(pdf.pages[0].extract_text(), pdf.pages[1].extract_text(), row)
        rows[label] = dict(result, url=meta["url"], received=meta["received"], pdf_sha256=meta["sha256"],
                           pages=len(pdf.pages), notes=note["notes"])
    return dict(date=day, stage="filing_review", version=1, source=digest(frozen), cutoff=cutoff,
                manifest=digest(manifest), rows=rows, model_calls=0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("input", "sources", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args(argv)
    item = inspect(root_dir(), args.input, args.sources, datetime.now(JST))
    out = team_inputs.private_folder(args.out)
    save_once(out / "filings", item["date"], dict(item, checksum=digest(item)), indent=2)
    print(item["date"], "初回後の資料点検のみ。モデル依頼と発注なし")
    for label, row in item["rows"].items():
        prior = "前年欄なし" if row["comparison"] == "no_period" else "前年欄も一致"
        print(label, *row["period"], row["basis"], prior, "連結範囲変更の影響額未確認" if row["scope_changed"] else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
