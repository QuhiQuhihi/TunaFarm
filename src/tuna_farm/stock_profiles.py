"""Offline SVD card text only. Industry metadata never enters ranking or weights.

Short Korean summaries below use the linked SEC annual filings, all available
by the conservative display cutoff of 2026-07-01. The remaining US coverage
uses a dated public SEC SIC snapshot (source and license in stock_sic.csv).
No lookup ever sends the analyst's selections outside this process.
"""

import csv
import sqlite3
from contextlib import closing
from datetime import date
from functools import lru_cache
from pathlib import Path

from . import timing_data

_FILING_CUTOFF = "2026-07-01"
_SIC_DATE = "2026-09-30"
_EDGAR = "https://www.sec.gov/Archives/edgar/data/"
_FILINGS = {
    ("PANW", "US6974351057"): (_EDGAR + "1327567/000132756725000027/panw-20250731.htm",
        "기업의 네트워크와 클라우드에서 보안 위협을 탐지하고 차단한다."),
    ("NET", "US18915M1071"): (_EDGAR + "1477333/000147733326000016/cloud-20251231.htm",
        "웹사이트와 앱의 트래픽을 분산하고 악성 요청을 차단한다."),
    ("CSCO", "US17275R1023"): (_EDGAR + "858877/000085887725000111/csco-20250726.htm",
        "기업과 데이터센터에서 쓰는 네트워크 스위치와 보안 장비를 공급한다."),
    ("CRWD", "US22788C1053"): (_EDGAR + "1535527/000153552726000010/crwd-20260131.htm",
        "PC·서버와 클라우드에서 침입을 탐지하고 대응하는 보안 플랫폼을 제공한다."),
    ("FTNT", "US34959E1091"): (_EDGAR + "1262039/000126203926000007/ftnt-20251231.htm",
        "기업 네트워크의 트래픽을 검사하고 위협을 차단하는 방화벽을 만든다."),
    ("OKTA", "US6792951054"): (_EDGAR + "1660134/000166013426000020/okta-20260131.htm",
        "기업 임직원과 고객의 로그인 인증과 앱 접근 권한을 관리한다."),
    ("RBRK", "US7811541090"): (_EDGAR + "1943896/000194389626000013/rbrk-20260131.htm",
        "기업 데이터를 보호하고 사이버 공격 이후 데이터와 계정의 복구를 지원한다."),
    ("RDWR", "IL0010834765"): (_EDGAR + "1094366/000117891326001923/zk2634899.htm",
        "대량의 트래픽으로 서비스를 마비시키는 디도스 공격을 차단한다."),
    ("ZS", "US98980G1022"): (_EDGAR + "1713683/000171368325000158/zs-20250731.htm",
        "사용자와 기기를 확인한 뒤 업무용 앱 접속을 허용하는 클라우드 보안 서비스를 제공한다."),
    ("S", "US81730H1095"): (_EDGAR + "1583708/000158370826000020/s-20260131.htm",
        "PC·서버와 클라우드 환경에서 악성 활동을 탐지하고 대응하는 소프트웨어를 공급한다."),
    ("SAIL", "US78781J1097"): (_EDGAR + "2030781/000203078126000003/sail-20260131.htm",
        "기업 내 사람과 기기의 계정을 통합하고 시스템별 접근 권한을 관리한다."),
    ("TENB", "US88025T1025"): (_EDGAR + "1660280/000166028026000005/tenb-20251231.htm",
        "기업 시스템의 보안 취약점을 찾아 관리하는 소프트웨어를 제공한다."),
    ("NTCT", "US64115T1043"): (_EDGAR + "1078075/000107807526000050/ntct-20260331.htm",
        "기업과 통신사의 네트워크 성능을 분석해 장애 원인과 보안 위협을 찾는다."),
    ("DDOG", "US23804L1035"): (_EDGAR + "1561550/000162828026008819/ddog-20251231.htm",
        "클라우드 인프라와 앱의 성능, 장애, 보안 이벤트를 한곳에서 모니터링한다."),
    ("ATEN", "US0021211018"): (_EDGAR + "1580808/000158080826000014/aten-20251231.htm",
        "기업과 통신사의 네트워크 트래픽을 분산하고 공격을 차단하는 장비를 공급한다."),
    ("AVGO", "US11135F1012"): (_EDGAR + "1730168/000173016825000121/avgo-20251102.htm",
        "데이터센터와 통신망에 쓰이는 반도체와 기업용 인프라 소프트웨어를 공급한다."),
    ("NVDA", "US67066G1040"): (_EDGAR + "1045810/000104581026000021/nvda-20260125.htm",
        "AI 연산과 그래픽 처리에 쓰이는 GPU와 관련 컴퓨팅 플랫폼을 개발한다."),
    ("MRVL", "US5738741041"): (_EDGAR + "1835632/000183563226000011/mrvl-20260131.htm",
        "데이터센터와 통신망에서 데이터를 처리하고 전송하는 반도체를 설계한다."),
    ("ALAB", "US04626A1034"): (_EDGAR + "1736297/000173629726000010/alab-20251231.htm",
        "AI 서버와 클라우드 장비의 부품을 고속으로 연결하는 반도체를 설계한다."),
    ("COHR", "US19247G1076"): (_EDGAR + "820318/000082031825000014/iivi-20250630.htm",
        "데이터센터와 통신망에서 빛으로 데이터를 주고받는 광송수신 모듈을 만든다."),
    ("ONTO", "US6833441057"): (_EDGAR + "704532/000119312526066937/onto-20260103.htm",
        "반도체 웨이퍼의 미세 구조를 측정하고 결함을 검사하는 장비를 만든다."),
    ("MTSI", "US55405Y1001"): (_EDGAR + "1493594/000149359425000054/mtsi-20251003.htm",
        "데이터센터와 통신망의 고속 신호 전송에 쓰이는 반도체와 광부품을 만든다."),
    ("LRCX", "US5128073062"): (_EDGAR + "707549/000070754925000075/lrcx-20250629.htm",
        "반도체 웨이퍼에 박막을 입히고 회로를 식각하거나 세정하는 장비를 만든다."),
    ("MPWR", "US6098391054"): (_EDGAR + "1280452/000143774926006113/mpwr20251231_10k.htm",
        "전자기기의 전압을 변환하고 조절하는 전력관리 반도체를 설계한다."),
    ("PENG", "US7069151055"): (_EDGAR + "1616533/000161653325000061/peng-20250829.htm",
        "고성능 컴퓨팅 시스템과 메모리 제품을 공급한다."),
    ("AMAT", "US0382221051"): (_EDGAR + "6951/000162828025056742/amat-20251026.htm",
        "반도체 웨이퍼 위에 소재를 쌓고 가공하는 제조 장비를 공급한다."),
    ("ENTG", "US29362U1043"): (_EDGAR + "1101302/000110130226000012/entg-20251231.htm",
        "반도체 제조용 소재와 공정 중 불순물을 걸러내는 필터를 공급한다."),
    ("COHU", "US1925761066"): (_EDGAR + "21535/000143774926004339/cohu20251227_10k.htm",
        "반도체의 성능을 시험하고 결함을 검사하는 장비를 공급한다."),
    ("CRDO", "KYG254571055"): (_EDGAR + "1807794/000162828025033813/crdo-20250503.htm",
        "데이터센터에서 서버와 스위치를 고속으로 연결하는 반도체와 케이블을 공급한다."),
    ("ETN", "IE00B8KQN827"): (_EDGAR + "1551182/000155118226000007/etn-20251231.htm",
        "전기를 배분하고 전력 설비를 보호하는 장비를 공급한다."),
    ("VRT", "US92537N1081"): (_EDGAR + "1674101/000167410126000008/vrt-20251231.htm",
        "데이터센터의 전력 공급과 서버 냉각에 필요한 설비를 공급한다."),
    ("CLS", "CA15101Q2071"): (_EDGAR + "1030894/000103089426000011/cls-20251231.htm",
        "고객사 설계에 맞춰 전자장비와 부품을 생산하고 조립한다."),
    ("FN", "KYG3323L1005"): (_EDGAR + "1408710/000140871025000039/fn-20250627.htm",
        "광통신 부품과 모듈의 정밀 조립과 패키징을 위탁 생산한다."),
}

# SEC four-digit codes and US SIC major groups.
# https://www.sec.gov/search-filings/standard-industrial-classification-sic-code-list
# https://www.osha.gov/data/sic-manual
_INDUSTRY = {
    2833: "의약 원료", 2834: "의약품 제조", 2836: "생물학적 제제", 3571: "컴퓨터 제조",
    3577: "컴퓨터 주변기기", 3661: "통신 장비", 3674: "반도체 및 관련 소자", 3841: "수술·의료 기기",
    4911: "전력 공급", 6311: "생명보험", 6331: "손해보험", 6770: "기업 인수 목적 회사",
    6798: "부동산투자회사", 7370: "컴퓨터 서비스", 7371: "소프트웨어 개발 서비스",
    7372: "패키지 소프트웨어", 7373: "컴퓨터 시스템 통합", 7374: "데이터 처리 서비스",
}
_GROUP = {
    1: "작물 재배", 2: "축산", 7: "농업 서비스", 9: "어업·수렵",
    10: "금속 광업", 12: "석탄 채굴", 13: "석유·가스 채굴", 14: "비금속 광업",
    15: "건축", 16: "토목 건설", 17: "전문 건설",
    20: "식음료 제조", 21: "담배 제조", 22: "섬유", 23: "의류 제조", 24: "목재 가공",
    25: "가구 제조", 26: "제지", 27: "출판·인쇄", 28: "화학제품", 29: "석유 정제·석탄 제품",
    30: "고무·플라스틱", 31: "가죽 제품", 32: "유리·비금속 제품", 33: "기초 금속",
    34: "금속 가공", 35: "산업기계·컴퓨터", 36: "전기·전자 장비", 37: "운송 장비",
    38: "측정·의료·광학 기기", 39: "기타 제조", 40: "철도 운송", 41: "여객 운송",
    42: "육상 화물 운송·창고", 44: "해운", 45: "항공 운송", 46: "파이프라인 운송",
    47: "운송 지원", 48: "통신·방송", 49: "전기·가스·수도·환경 서비스",
    50: "내구재 도매", 51: "비내구재 도매", 52: "건축·원예용품 소매", 53: "종합 소매",
    54: "식품 소매", 55: "자동차·연료 소매", 56: "의류 소매", 57: "가구·가전 소매",
    58: "외식", 59: "기타 소매", 60: "예금 취급 금융기관", 61: "여신 금융", 62: "증권·상품 중개",
    63: "보험", 64: "보험 중개", 65: "부동산", 67: "지주·투자회사", 70: "숙박",
    72: "개인 서비스", 73: "기업 지원 서비스", 75: "자동차 정비·대여", 76: "수리 서비스",
    78: "영화", 79: "오락·여가", 80: "의료 서비스", 81: "법률 서비스", 82: "교육 서비스",
    83: "사회 서비스", 87: "엔지니어링·경영 지원", 89: "기타 서비스",
}


@lru_cache(maxsize=1)
def _codes():
    with Path(__file__).with_name("stock_sic.csv").open(encoding="ascii") as f:
        records = csv.DictReader(line for line in f if not line.startswith("#"))
        return {(int(r["cik"]), r["symbol"]): int(r["sic"]) for r in records}


@lru_cache(maxsize=4)
def _industries(path, stamp, as_of):
    # Match the exact same stock throughout the interval from the SEC snapshot
    # to the analysis date. A reused ticker or conflicting identifier is unsafe.
    codes = _codes()
    result = {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute("""
            SELECT i.symbol, i.isin, l.cik
              FROM identifier_periods i JOIN periods l USING(listing_id)
             WHERE i.symbol=l.symbol AND i.isin=l.isin AND i.mic=l.mic
               AND i.asset_type='Stock' AND l.asset_type='Stock'
               AND i.currency='USD' AND l.country='US'
               AND i.first_session<=? AND i.last_session>=?
        """, (_SIC_DATE, as_of))
        for ticker, isin, cik in rows:
            key = ticker, isin
            if key in result or not str(cik).isascii() or not str(cik).isdigit():
                result[key] = ""
                continue
            sic = codes.get((int(cik), ticker), 0)
            result[key] = _INDUSTRY.get(sic) or _GROUP.get(sic // 100, "")
    if timing_data._stamp(path) != stamp:
        raise ValueError
    return result


def describe(symbol, isin, as_of):
    """Return a plain Korean introduction, or an empty string if not verified."""
    if not all(isinstance(x, str) and x for x in (symbol, isin, as_of)):
        return ""
    try:
        if date.fromisoformat(as_of).isoformat() != as_of or as_of < _FILING_CUTOFF:
            return ""
        key = symbol, isin
        if key in _FILINGS:
            return _FILINGS[key][1]
        if as_of >= _SIC_DATE:
            from . import timing_stocks
            path, stamp = timing_stocks._source([as_of], None, None)
            sector = _industries(path, stamp, as_of).get(key)
            if sector:
                return f"미국 SEC 업종 · {sector}"
    except (OSError, ValueError, TypeError, KeyError, ImportError, sqlite3.Error, csv.Error):
        pass  # Optional evidence cannot interrupt a valid price-based analysis.
    return ""
