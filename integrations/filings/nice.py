"""Verify NICE earnings releases against the local SEC 6-K exhibit and submission records.

Use Python 3.12 and pypdf==7.4.2. The dated PDFs come from NiCE's public archives
https://www.nice.com/company/investors/financial-performance and SEC filings page.
The 2021 Q4 document contains the cover and exhibit. Only the earnings release
is indexed. Each release is an issuer copy, not a download from the SEC.
"""

import argparse
import gzip
import io
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from . import us
else:
    import us

BASE = "https://resources.nice.com/wp-content/uploads/"
PDFS = {
    "2021-12-31": ("2024/06/6-K-Feb-22.pdf",
                   "bec349ba1ff0f68d95a0f2a9f42a284b06b5f24bafd384eda79611afb3262762"),
    "2022-03-31": ("2024/04/Q1-2022-PR-Eng-FINAL.pdf",
                   "c23ecad0f4d58f80ad2a76761464c77a64e91184dd0943b5741ff87dff76f507"),
    "2022-06-30": ("2024/04/Q2-2022-PR-Eng-FINAL.pdf",
                   "bf67e694f3ba91efff8d8c5a7fb84f158b01905ce220b91bbfd1a4d7f3e4dfc8"),
    "2022-09-30": ("2024/04/Q3-2022-PR-Eng-FINAL.pdf",
                   "a4470b8fe82eabee25590f3db3817586194b6cd1b55d416a03e085d3e58745cf"),
    "2022-12-31": ("2024/04/Q4-2022-PR-Eng-FINAL.pdf",
                   "57607a6cda3712669c36995fdc6feaba3cf4beeef336116365ef480905bfeb23"),
    "2023-03-31": ("2024/04/Q1-2023-PR-Eng-FINAL-v2.pdf",
                   "30ea0d62f86863b7969d4c755db7c7a49cce2850fda503ef12314492ea97f3c6"),
    "2023-06-30": ("2024/04/Q2-2023-PR-Eng-FINAL-v2.pdf",
                   "856da8c60d1622cbaea43f54bd59a956bf5fa02e77639c01556e19982d761ac9"),
    "2023-09-30": ("2024/04/Q3-2023-PR-Eng-FINAL.pdf",
                   "0c1c2bf44a09a946ed9581794cd19dd0a7b1c6cedd3bc167aaa086f4306c725d"),
    "2023-12-31": ("2024/04/Q4-2023-PR-Eng-FINAL.pdf",
                   "9fe72b7cf7e9460939ee31b3a9c3489a89b89ea7fc9e3f1dde4601052e7aa55b"),
    "2024-03-31": ("2024/08/Q1-2024-PR-Eng-FINAL.pdf",
                   "c9dc9921e812873687cee94c0f095213bd1d8f080f9421f9e7476bd932b9c908"),
    "2024-06-30": ("2024/09/Q2-2024-PR-Eng-FINAL.pdf",
                   "c163b43b31c1184254e72a5bf4f3dfa3ed656482bfc56c556115d7634e47d826"),
    "2024-09-30": ("2024/11/Q3-2024-Press-Release-Eng-FINAL.pdf",
                   "df4960a209a78174d625042dc3ee9885d50670e8ff001f5884995f373687d640"),
    "2024-12-31": ("2025/02/Q4-2024-PR-Eng-FINAL.pdf",
                   "2e7cbdec1ad9871737908fe9e740956b88ac1853884341a97ebcd51185ff5965"),
    "2025-03-31": ("2025/05/Q1-2025-PR-Eng-FINAL.pdf",
                   "d47cb45628e45b46e50f46564f8328d7f1f65035ed145a716fff09aa77718dd6"),
    "2025-06-30": ("2025/08/Q2-2025-PR-Eng-FINAL.pdf",
                   "ea3e829f678c3a65c47c1059a00e04d783262da05b019ca9453da990e90b9659"),
    "2025-09-30": ("2025/11/Q3-2025-PR-Eng-FINAL.pdf",
                   "cc253bce1f395c478c727b212dfd5f6860eaebd4812524b55d8f75d96b06e63e"),
    "2025-12-31": ("2026/02/Q4-2025-PR-Eng-FINAL.pdf",
                   "13f84e3b561b32ab98a0f681527d3443ebd02fb2be5c93f59cf2b7b244f07690"),
    "2026-03-31": ("2026/05/Q1-2026-PR-Eng-FINAL.pdf",
                   "0ce13c952b2884dc2e6a76038f5fa623dfef15c0855ff0b6f0a453fb1280275c"),
    "2026-06-30": ("2026/08/Q2-2026-PR-Eng-FINAL.pdf",
                   "3d6e142db7548a97cd3d01466c7d5f86d969d1ff0ea18cde4897334b6d08d167"),
    "2026-09-30": ("2026/11/Q3-2026-PR-Eng-FINAL.pdf",
                   "b77ec2ebad794cd256da60c06f36b6cc76ea1fda36123e3dd4c0a4d0ac85b753"),
}
_LABELS = {
    "revenue": "Total revenue", "gross_profit": "Gross profit",
    "operating_income": "Operating income", "net_income": "Net income",
    "eps_basic": "Basic", "eps_diluted": "Diluted",
}
_MONTHS = ("", "January", "February", "March", "April", "May", "June",
           "July", "August", "September", "October", "November", "December")


def _written(iso):
    day = date.fromisoformat(iso)
    return f"{_MONTHS[day.month]} {day.day}, {day.year}"


def verified_sections(pages, end, release_date, expected):
    """Require issuer, release date, period, units and both available quarter columns."""
    start = 3 if end == "2021-12-31" else 0
    if len(pages) <= start or _written(release_date) not in pages[start]:
        raise ValueError("발표일 확인 필요")
    if not all(token in pages[start].upper() for token in ("NASDAQ", "NICE", "QUARTER")):
        raise ValueError("실적 발표 본문 확인 필요")
    header = "NICE LTD. AND SUBSIDIARIES\nCONSOLIDATED STATEMENTS OF INCOME\n"
    matches = [p for p in pages[start:] if p.startswith(header)]
    if len(matches) != 1:
        raise ValueError("나이스 연결 손익계산서 누락 또는 중복")
    table = matches[0].splitlines()
    year = date.fromisoformat(end).year
    month_day = _written(end).rsplit(" ", 1)[0]
    repeats = 1 if end.endswith("-03-31") else 2
    if (len(table) < 7 or table[2] != "U.S. dollars in thousands (except per share amounts)"
            or table[3] not in ("Quarter ended", "Quarter ended Year to date", "Quarter ended Year ended")
            or table[4] != " ".join([month_day] * repeats)
            or table[5] != " ".join([str(year), str(year - 1)] * repeats)):
        raise ValueError("분기·누적 열, 결산일 또는 통화 단위 확인 필요")
    columns = {"current"} if end == "2021-12-31" else {"current", "prior_year"}
    if set(expected) != columns or any(
            values.keys() != _LABELS.keys() for values in expected.values()):
        raise ValueError("SEC 대조 계정 누락")
    for key, label in _LABELS.items():
        eps = key.startswith("eps_")
        # EPS and weighted average share counts share row labels. Keep only per-share rows.
        rows = [line[len(label):].replace("$", "").split() for line in table
                if line.startswith(label + " ") and (not eps or "$" in line)]
        if len(rows) != 1 or len(rows[0]) != 2 * repeats:
            raise ValueError("손익계산서 행 확인 필요")
        for i, column in enumerate(("current", "prior_year")):
            if column not in expected:
                continue
            amount = rows[0][i]
            if not re.fullmatch(r"\d+\.\d{2}" if eps else r"\d{1,3}(,\d{3})*", amount):
                raise ValueError("금액 또는 주당이익 형식 확인 필요")
            value = Decimal(amount.replace(",", "")) * (1 if eps else 1000)
            if value != Decimal(str(expected[column][key])):
                raise ValueError(f"기존 SEC 수치와 불일치 {column} {key}")
    return [dict(title=f"나이스 실적발표문 · {end} 종료 분기 · PDF {i + 1}쪽",
                 section_id=str(i + 1), text=pages[i])
            for i in range(start, len(pages)) if pages[i]]


def references(feeds):
    """Only allow exhibits with a corresponding local SEC submission and GAAP reference."""
    filings = us.targets(feeds)["NICE"]
    with closing(sqlite3.connect((feeds / "current.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute("""SELECT accession, filed, issuer_id, source_url, metric, unit, value,
                             period_end, original_fields FROM fact WHERE source='SEC 6-K' AND symbol='NICE'
                             AND filed BETWEEN '2022-01-03' AND '2026-12-24' ORDER BY filed""").fetchall()
    docs = {}
    for acc, filed, cik, source, metric, unit, amount, period, original in rows:
        filing = filings[acc]
        row = json.loads(original)
        column = row["column"]
        exhibit = f"{us.SEC}1003935/{acc.replace('-', '')}/exhibit_99-1.htm"
        if (filing.get("form") != "6-K" or cik != filing["issuer_id"] or cik != "0001003935"
                or filing["filed"] != filed or row["release_date"] != filed
                or source != exhibit or row["source_url"] != exhibit or row["accession"] != acc
                or row["exhibit"] != "99.1" or row["basis"] != "US GAAP" or row["end"] != period
                or row["metric"] != metric or row["value"] != amount
                or unit != ("USD/shares" if metric.startswith("eps_") else "USD")):
            raise ValueError("기존 공시와 실적발표 근거 불일치")
        end = date.fromisoformat(period)
        if column == "prior_year":
            end = end.replace(year=end.year + 1)
        doc = docs.setdefault(acc, dict(filing, primary_source_url=filing["source_url"],
                                         source_url=exhibit, period_end=end.isoformat(), facts={}))
        values = doc["facts"].setdefault(column, {})
        if metric in values or end.isoformat() != doc["period_end"]:
            raise ValueError("중복 또는 결산 기간 충돌")
        values[metric] = amount
    return docs


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def publish(folder, doc, *, offline=True):
    import pypdf

    end = doc["period_end"]
    rel, sha = PDFS[end]
    url = BASE + rel
    path = folder / "raw" / (sha + ".gz")
    if not path.exists() and not offline:
        time.sleep(.6)
        req = Request(url, headers={"User-Agent": "TunaFarm/0.2 ETF research"})
        with build_opener(_NoRedirect()).open(req, timeout=20) as response:
            raw = response.read(12_000_001)
            if response.status != 200 or len(raw) > 12_000_000 or us.digest(raw) != sha:
                raise ValueError("발표문 PDF 지문 확인 필요")
        us.save(path, gzip.compress(raw, mtime=0))
    raw = us.unpack(path, sha)
    pdf = pypdf.PdfReader(io.BytesIO(raw))
    pages = ["\n".join(" ".join(s.split()) for s in page.extract_text().splitlines() if s.strip())
             for page in pdf.pages]
    sections = verified_sections(pages, end, doc["filed"], doc["facts"])
    item = {k: v for k, v in doc.items() if k != "facts"}
    item.update(raw_kind="issuer_release_pdf", mirror_url=url, sha256=sha, sections=sections,
                retrieved_at=datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(),
                attribution="NiCE Ltd. · 6-K 첨부 99.1과 대조한 발행사 실적발표문 PDF")
    output = folder / (item["accession"] + ".json")
    if output.is_symlink():
        raise ValueError("발표문 보관 경로 확인 필요")
    if output.exists():
        if json.loads(output.read_bytes()) != item:
            raise ValueError("기존 발표문과 내용 불일치")
    else:
        us.save(output, us.encode(item))
    return len(sections)


def run(feeds, folder, *, offline=True):
    if any(p.is_symlink() or p.is_junction() for p in (folder.parent, folder, folder / "raw")):
        raise ValueError("보관 경로 확인 필요")
    (folder / "raw").mkdir(parents=True, exist_ok=True)
    docs = references(feeds)
    saved = count = 0
    for acc, doc in docs.items():
        try:
            count += publish(folder, doc, offline=offline)
        except (KeyError, ValueError, FileNotFoundError) as exc:
            print(acc, type(exc).__name__, str(exc) if isinstance(exc, ValueError) else "", flush=True)
            continue
        saved += 1
    return dict(targets=len(docs), verified=saved, sections=count)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Download missing issuer PDFs")
    args = parser.parse_args()
    base = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm"
    result = run(base / "Research/workspace/feeds", base / "Filings/us", offline=not args.fetch)
    print(result)
    raise SystemExit(int(result["targets"] == 0 or result["verified"] < result["targets"]))
