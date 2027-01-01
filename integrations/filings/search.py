"""Interactive, read-only search of the local filing release."""

from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from tuna_farm.display_names import display_name
from tuna_farm.issuer_metrics import ISSUERS

METRICS = {"operating_income": "영업이익", "revenue": "매출액", "net_income": "순이익",
           "gross_profit": "매출총이익", "eps_basic": "기본 주당이익", "eps_diluted": "희석 주당이익",
           "assets": "기말 자산총계", "operating_cash_flow": "영업활동현금흐름",
           "ppe_cash_paid": "유형자산 취득 지출(미국)", "any":"본문 우선"}
SCOPES = {"body":"본문", "accounting":"감사·주석", "audit":"감사인 의견",
          "notes":"재무제표 주석", "boilerplate":"반복 법정 문구"}
PERIODS = {"": "전체", "annual": "연간", "quarter": "단일 분기",
           "six_month": "6개월 누계", "nine_month": "9개월 누계", "instant":"기말"}


def choose(label, options):
    print(label, "  ".join(f"{i} {v}" for i, v in enumerate(options.values(), 1)))
    while True:
        choice = input("번호 [1]  ").strip() or "1"
        if choice.isascii() and choice.isdecimal() and len(choice) <= 2 and 1 <= int(choice) <= len(options):
            return list(options)[int(choice) - 1]
        print("목록에서 번호를 선택하세요.")


def options(text):
    symbol = input("종목 코드 [전체]  ").strip().upper()
    if symbol and not re.fullmatch(r"[0-9][0-9A-Z]{5}|[A-Z][A-Z0-9.-]{0,12}", symbol):
        raise ValueError("국내 6자리 종목 코드나 미국 티커를 입력하세요.")
    kr = symbol[0].isdigit() if symbol else bool(re.search("[가-힣]", text))
    unit = "KRW" if kr else "USD"
    args = dict(text=text, symbol=symbol, metric="operating_income", unit=unit, limit="5")
    if not input(f"본문 · 영업이익 · {unit} · 사후 조회 · 최근 5건  [Enter 검색 / 1 조건 변경]  ").strip():
        return args
    scope = choose("검색 범위", SCOPES)
    metric = choose("항목", METRICS)
    unit = input(f"통화 KRW 또는 USD [{unit}]  ").strip().upper() or unit
    if unit not in ("KRW", "USD"):
        raise ValueError("통화는 KRW 또는 USD로 지정하세요.")
    if metric.startswith("eps_"):
        unit += "/shares"
    period = amount = ""
    if metric != "any":
        period = "instant" if metric == "assets" else choose(
            "보고 기간",{k:v for k,v in PERIODS.items() if k != "instant"})
        amount = input(f"최소 금액 ({unit}, 입력값 포함) [제한 없음]  ").strip()
    if amount and not re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", amount):
        raise ValueError("금액은 단위 없이 숫자로 입력하세요.")
    pit = choose("조회 방식", {"retro":"사후 조회 · 당일 포함","pit":"연구용 시점 조회 · 한국 시각 0시 전 보관본"})=="pit"
    through = input("기준일 YYYY-MM-DD  " if pit else "제출일 상한 YYYY-MM-DD [전체]  ").strip()
    if pit and not through:
        raise ValueError("연구용 시점 조회에는 기준일이 필요합니다.")
    if through:
        try:
            through = date.fromisoformat(through).isoformat()
        except ValueError:
            raise ValueError("제출일은 YYYY-MM-DD 형식으로 입력하세요.") from None
    limit = input("표시 건수 1~100 [5]  ").strip() or "5"
    if not re.fullmatch("[1-9][0-9]?|100", limit):
        raise ValueError("표시 건수는 1~100 사이로 지정하세요.")
    return dict(args, metric=metric, unit=unit, period=period, minimum=amount.replace(",", ""),
                through=through, limit=limit, scope=scope, point_in_time=pit)


def search(args):
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(HERE / "run.py"), "search"]
    cmd.extend(f"--{key}={value}" for key, value in args.items() if key!="point_in_time" and value)
    if args.get("point_in_time"):
        cmd.append("--point-in-time")
    result = subprocess.run(cmd, capture_output=True, check=True, timeout=90)
    return json.loads(result.stdout)


def clean(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def show(data, limit):
    hits = data["matches"]
    print(f"\n{clean(data['basis'])}  ·  {len(hits)}건 표시 (최대 {limit}건)")
    if data.get("withheld"):
        return
    if not hits:
        print("조건을 함께 충족한 공시가 없습니다. 검색 문구나 금액, 기간을 바꿔 보세요.")
    for n, hit in enumerate(hits, 1):
        row = hit["facts"][0]
        symbol = row["symbol"]
        known = ISSUERS.get(symbol)
        name = (known[3] if known and known[0] == row["issuer_id"]
                else display_name(row["issuer_name"], symbol + ".XNAS"))
        issuer = name if name == symbol else f"{name} ({symbol})"
        print(clean(f"{n}. {issuer}  ·  {row['form']}  ·  제출 {row['filed']}  ·  {row['accession']}"))
        if row.get("observed_at"):
            print("자료판 보관 확인", clean(row["observed_at"]))
        if hit.get("amendment"):
            print("정정 공시", clean(hit.get("version_note","")))
            if hit.get("original"):
                print("최초 제출본",clean(hit["original"]))
            if hit.get("previous"):
                print("직전 제출본" if hit.get("original") else "직전 후보",
                      clean(hit["previous_filed"]),clean(hit["previous"]))
        if info:=hit.get("accounting"):
            print(SCOPES[info["kind"]],clean(info["scope"]),clean(info["topic"]),clean(info["change"]))
            if info.get("previous_url"):
                print("이전 공시",clean(info["previous_filed"]),clean(info["previous_url"]))
                print(clean(info["previous_excerpt"]))
        for fact in hit["facts"]:
            if fact["amount"] is None:
                continue
            period = PERIODS.get(fact["period_kind"], fact["period_kind"])
            value = Decimal(fact["amount"])
            dates = fact['period_end'] if fact['period_kind']=='instant' else (
                f"{fact['period_start']} ~ {fact['period_end']}")
            print(clean(f"{dates}  {period}  "
                        f"{METRICS[fact['metric']]} {value:,f} {fact['unit']}"))
        print(clean(hit["title"]))
        print(clean(hit["excerpt"]) or "발췌문이 없어 본문 링크에서 확인해야 합니다.")
        print("본문", clean(hit["url"]))
        if row.get("fact_url") and row["fact_url"] != hit["url"]:
            print("재무 자료", clean(row["fact_url"]))
        if row.get("attribution"):
            print("자료 제공", clean(row["attribution"]))
            if row.get("mirror_url"):
                print("보관본 출처",clean(row["mirror_url"]))
        print()
    print("재무 항목을 지정하면 같은 접수번호의 당기 수치가 필요합니다. 누락 자료는 결과에서 제외됩니다.")


def main():
    print("Tuna Farm  |  공시 본문과 재무 수치 검색")
    print("검색 예시  클라우드 · 재고 · data center · cooling")
    while True:
        try:
            text = input("\n검색 문구 [빈칸으로 종료]  ").strip()
            if not text:
                return
            if len(text) > 256 or not text.isprintable():
                print("검색 문구는 256자 이내로 입력하세요.")
                continue
            args = options(text)
            print("로컬 공시 DB에서 검색 중입니다.", flush=True)
            show(search(args), args["limit"])
        except (EOFError, KeyboardInterrupt):
            return
        except (subprocess.SubprocessError, OSError, json.JSONDecodeError):
            print("공시 DB를 조회할 수 없습니다. Docker Desktop과 공시 서비스의 실행 상태를 확인하고 다시 검색하세요.")
        except ValueError as error:
            print(error)


if __name__ == "__main__":
    main()
