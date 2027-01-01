"""Audit the pinned, local DartLab filing titles. Never fetch files or alter filings."""
from collections import Counter
from datetime import date
from hashlib import file_digest
import json
import re

import duckdb

if __package__:
    from .notice_filter import FORMS, exclusion_reason
else:
    from notice_filter import FORMS, exclusion_reason


CATALOG = "dart/searchCatalog/allFilings/allFilings.catalog_snapshot.parquet"
# KIND public HTML form codes and observed headings. The date is encoded in each
# official URL. These are external controls, not rows in the DART dataset.
KIND = {
    "99313": ("2008/12/15/000087/20081215000052", "사이드카(Side car) 발동"),
    "99404": ("2026/07/21/000207/20260721000591", "유가증권시장 매수 사이드카(Side car) 발동"),
    "99405": ("2026/02/06/000087/20260206000187", "유가증권시장 매도 사이드카(Side car) 발동"),
    "74025": ("2026/07/29/000402/20260729000881", "주식선물 2단계 가격제한폭 확대요건 도달(하락)"),
    "74026": ("2026/08/04/000114/20260804000190", "주식선물 2단계 가격제한폭 확대요건 도달(상승)"),
    "74027": ("2026/03/04/000528/20260304001182", "주식선물 3단계 가격제한폭 확대요건 도달(하락)"),
    "74028": ("2026/07/31/000180/20260731000243", "주식선물 3단계 가격제한폭 확대요건 도달(상승)"),
    "74029": ("2026/06/26/000407/20260626000885", "주식선물ㆍ주식옵션 2단계 가격제한폭 확대요건 도달(하락)"),
    "74030": ("2026/02/23/000120/20260223000268", "주식선물ㆍ주식옵션 2단계 가격제한폭 확대요건 도달(상승)"),
    "74031": ("2026/07/13/000329/20260713000807", "주식선물ㆍ주식옵션 3단계 가격제한폭 확대요건 도달(하락)"),
    "74032": ("2026/06/01/000481/20260601000801", "주식선물ㆍ주식옵션 3단계 가격제한폭 확대요건 도달(상승)"),
    "70873": ("2026/03/27/002114/20260327004545", "주식선물ㆍ옵션 투자유의 안내"),
    "70874": ("2023/05/10/000563/20230510001136", "주식선물 투자유의 안내"),
}


def controls():
    if KIND.keys() != FORMS.keys():
        raise ValueError("KIND 양식 근거 확인 필요")
    checks = []
    for form, (path, title) in KIND.items():
        reason = exclusion_reason(title, form)
        if reason != FORMS[form]:
            raise ValueError("KIND 양식 판정 불일치 " + form)
        checks.append(dict(form=form, title=title, reason=reason,
                           url=f"https://kind.krx.co.kr/external/{path}/{form}.htm"))
    return checks


def audit(path, start, end):
    """Group by unmodified reportName. Count each visible receipt once."""
    first, last = (date.fromisoformat(day).strftime("%Y%m%d") for day in (start, end))
    if first > last:
        raise ValueError("조회 기간 확인 필요")
    with duckdb.connect(config={"threads": 2}) as db:
        rows = db.execute("""
            SELECT reportName, count(*) FROM read_parquet(?)
            WHERE NOT deleted AND date BETWEEN ? AND ?
            GROUP BY reportName ORDER BY reportName
        """, [str(path), first, last]).fetchall()
        receipts = db.execute("""
            SELECT count(DISTINCT rceptNo) FROM read_parquet(?)
            WHERE NOT deleted AND date BETWEEN ? AND ?
        """, [str(path), first, last]).fetchone()[0]
    if not rows or receipts != sum(n for _, n in rows):
        raise ValueError("DART 목록 누락 또는 접수번호 중복 확인 필요")
    titles, exclusions = [], Counter()
    counts = Counter(sidecar=0, derivative_losses=0, amended_losses=0, amendments=0,
                     futures_mentions=0, market_limit_mentions=0)
    for title, n in rows:
        reason = exclusion_reason(title)
        compact = re.sub(r"\s+", "", title or "")
        loss = "파생상품거래손실발생" in compact
        amended = "정정" in compact
        if reason and (loss or amended):
            raise ValueError("기업 손실 또는 정정 공시가 제외됨")
        if reason:
            exclusions[reason] += n
        counts["sidecar"] += n * ("사이드카" in compact or "SIDECAR" in compact.upper())
        counts["derivative_losses"] += n * loss
        counts["amended_losses"] += n * (amended and loss)
        counts["amendments"] += n * amended
        counts["futures_mentions"] += n * ("선물" in compact)
        counts["market_limit_mentions"] += n * any(k in compact for k in ("거래한도", "가격제한폭", "미결제약정"))
        titles.append(dict(reportName=title, count=n, reason=reason))
    return dict(start=start, end=end, receipts=receipts, distinct_titles=len(rows),
                distinct_trimmed_titles=len({(t or "").strip() for t, _ in rows}),
                retained=receipts - exclusions.total(), excluded=exclusions.total(),
                by_reason=dict(exclusions), title_mentions=dict(counts), titles=titles)


def run(plan=None):
    import market_source as source

    if plan is None:
        plan = json.loads((source.ROOT / "plan.json").read_bytes())
    rev = plan["rev"]
    if not source.PIN.fullmatch(rev) or not (source.ROOT / (rev + ".json.gz")).is_file():
        raise FileNotFoundError("로컬 공시 목록의 자료판 필요")
    _, files = source.catalog(rev)
    spec = files[CATALOG]
    path = source.target("reference", spec)
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != spec["sha"]:
            raise ValueError("공시 제목 목록 지문 불일치")
    result = audit(path, plan["start"], plan["end"])
    result.update(rev=rev, checked_at=source.now(), catalog=spec, kind_examples=controls(),
                  scope="DartLab DART 공개 목록 제목. KIND 실물 표본은 별도 검증용이며 DART 건수에 포함하지 않음.",
                  form_notes={"70873": "미결제약정수량 및 호가한도수량 조정 항목",
                              "70874": "주식선물 기초자산 제외 안내"},
                  title_only_rules=["futures_trading_limit", "futures_open_interest"])
    source.save(source.ROOT / "notice-check.json", result)
    return {k: v for k, v in result.items() if k not in ("titles", "kind_examples")}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False))
