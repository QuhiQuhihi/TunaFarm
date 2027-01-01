# SEC 재무 수치 검증

두 공시에서 매출의 기간과 제품·서비스 구분이 맞는지 확인합니다. [Arelle](https://arelle.readthedocs.io/en/latest/)이 인라인 XBRL을 읽고 검증합니다. [XULE](https://github.com/xbrlus/xule/tree/30057)가 회사 전체와 특정 제품·서비스 항목을 각각 조회합니다. 검증 범위는 아래 두 제출본입니다. 전체 SEC 제출 규정 준수, 다른 기업의 계정 대응, DART 지원은 확인하지 않았습니다.

| 제출본 | 검증할 매출액 · 백만 미국 달러 |
|---|---|
| [애플 10-Q](https://www.sec.gov/Archives/edgar/data/320193/000032019325000057/aapl-20250329.htm) · 2025-05-02 제출 · 연결손익계산서와 주석 2 | 2024-12-29~2025-03-29 제품 68,714와 서비스 26,645의 합계는 95,359입니다. 2024-09-29부터 같은 종료일까지의 누계는 219,659입니다. |
| [마이크로소프트 10-K](https://www.sec.gov/Archives/edgar/data/789019/000095017024087843/msft-20240630.htm) · 2024-07-30 제출 · Part II Item 8 손익계산서 | 2023-07-01~2024-06-30 매출은 245,122입니다. |

두 보고서 모두 같은 전체 매출이 여러 번 표시됩니다. 같은 계정과 문맥으로 반복된 행은 모두 대조하되 한 번만 셉니다. 금액은 달러 단위로 비교합니다. 공시 최초 공개 시각은 확인하지 못했으므로 비워 둡니다.

## 실행

Windows PowerShell에서 Docker Desktop의 Linux 컨테이너와 Python 3.12를 사용합니다. 저장소 루트에서 첫 명령으로 미리 지정한 공개 표본·분류체계·플러그인을 내려받고 로컬 이미지를 만듭니다. 두 번째 명령부터는 저장된 이미지와 파일로 재실행할 수 있습니다.

~~~powershell
uv run --no-project --python 3.12 python -I -B integrations/filings/xule/run.py
uv run --no-project --offline --python 3.12 python -I -B integrations/filings/xule/run.py --offline
~~~

로컬 연구 DB에 같은 마이크로소프트 제출본이 있으면 해당 매출 한 건을 추가로 대조할 수 있습니다. 호스트에서 읽기 전용으로 조회합니다.

~~~powershell
$db = Join-Path $env:LOCALAPPDATA 'Tuna Farm\Research\workspace\feeds\current.sqlite'
uv run --no-project --offline --python 3.12 python -I -B integrations/filings/xule/run.py --offline --compare-msft $db
~~~

결과는 `%LOCALAPPDATA%\Tuna Farm\Filings\xule\runs\<실행 UTC>`에 남습니다. 종목별 `facts.csv`는 Arelle 추출 행 전체이고 `log.json`은 검증과 XULE 조회 기록입니다. `sales.xule`은 실행한 규칙입니다. 두 공시가 검증을 통과한 실행에만 `check.json`이 생깁니다. 오류가 있으면 그 실행의 로그와 원공시를 대조하세요.

## 자료와 재현 범위

- 제출본은 [EdgarTools 공개 보관본](https://github.com/dgunning/edgartools/tree/bda0aea1c9fa76334ffd08b490662339a6a7bb31/tests/fixtures)에서 받습니다. 값과 식별자를 SEC 원문과 대조했습니다. SEC 원본과 파일 전체의 바이트 일치 여부는 확인하지 않았습니다.
- 마이크로소프트 실행용 사본에서 XML 선언 앞 개행 한 바이트를 제거합니다. 스키마는 본문의 참조 경로에 맞춰 `msft-20240730.xsd`를 `msft-20240630.xsd`로 복사합니다. 내려받은 원본은 유지합니다.
- 입력 파일과 [SEC](https://www.sec.gov/data-research/structured-data/taxonomies-schemas/taxonomy-files-annual-updates)·[FASB](https://xbrl.fasb.org/) 분류체계의 SHA-256을 확인합니다. 빌드 시 Python 패키지의 간접 의존성은 달라질 수 있습니다. 실제 이미지 ID와 규칙 해시는 결과에서 확인합니다.
- 규칙 컴파일과 공시 검증에는 네트워크를 차단한 일회성 컨테이너를 사용합니다. FINOS 등록, 회사 전체 수집, 주기적 갱신은 이 실험에 포함하지 않습니다.
