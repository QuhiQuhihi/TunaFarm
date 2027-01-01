# 수집본에서 전략 검증까지

**자료 담당자는 최초 공개 시각과 당시 종목군을 확인한 뒤 실험 입력을 저장한다.** 연구원은 제안 버전과 실험 ID를 지정해 등록한다. 이 과정은 방법론을 고정하거나 미사용 구간을 열지 않는다. 일괄 등록으로 운용 판단, 검토 의견이나 승인을 만들 수 없다.

## 현재 상태와 합성 시험

저장소 루트에서 Python 3.12로 실행한다. 기본 폴더는 개인별 비공개 연구 공간이다. 다른 팀 원장을 사용하려면 명령 이름 앞에 `--workspace <폴더>`를 붙인다. Git 작업 폴더에 원본이나 키를 두지 않는다.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
$homeDir = Join-Path $env:LOCALAPPDATA "Tuna Farm\Research\workspace"
python -B -m tuna_farm.study_pipeline audit
python -B -m tuna_farm.study_pipeline demo
~~~

`audit`은 원본을 읽기만 한다. `demo`는 임시 폴더에서 합성 주식 12개와 20개 구간으로 후보 27개를 검증한다. 26개를 계산하고, 4개 발행사에 최대 20%씩만 투자할 수 있는 한 후보는 완전투자가 불가능해 수익률을 만들지 않는다. 합성 비용과 규모는 시험용 가정이다. 예제 입력 전체는 `python -B -m tuna_farm.study_pipeline sample`로 확인할 수 있다.

| 판정 | 처리 |
|---|---|
| `ok` | 현재 반영본의 무결성과 점검 항목이 일치한다. 개별 자료의 이용 권한이나 비교 적합성은 담당자가 대조한다. |
| `review` | 이전 정상본 사용, 수집 지연, 노션 미연결, 관측 누락, 기준일 미확인, 공시 중복과 값 차이 등을 확인한다. 원본과 누락 상태를 함께 보관한다. |
| `blocked` | 해시나 DB 무결성 오류, 반영 중 버전 변경, 보관 실패 등으로 새 보관본을 신뢰할 수 없다. 기존 보관본은 유지한다. |

[수집 작업](theme-feeds.md)이 새 조회본을 반영하면 자동으로 점검하고 보관한다. 수집을 다시 하지 않고 현재 반영본을 보관하려면 `python -B -m tuna_farm.study_pipeline sync`를 실행한다. `research_inputs/quality.json`은 마지막 보관 점검 결과다. 현재 상태는 `audit`으로 다시 확인한다. 기본 36시간 경고는 갱신 시각을 기준으로 한다. 시장별 최근 거래일은 별도로 표시한다. 같은 제출본의 다른 계정이 같은 지표로 묶일 수 있어 중복·상충 건수는 조사 대상이다.

`research_inputs/feeds.sqlite`에 반영본 해시별로 시장 지도와 재무 항목을 보관한다. 같은 내용의 행 묶음은 한 번만 저장한다. 수집일, 접수 시각, 제출일로 공개 시각을 추정하지 않는다. 바스켓 요청일은 공시 기준일로 쓰지 않는다.

## 1. 보관본에서 검토 서식 만들기

~~~powershell
$audit = python -B -m tuna_farm.study_pipeline sync | ConvertFrom-Json
if (-not $audit.version) { throw "보관본을 확인하세요." }
$draft = python -B -m tuna_farm.study_pipeline template $audit.version T01 KR --save | ConvertFrom-Json
if (-not $draft.saved) { throw "시장과 테마 번호를 확인하세요." }
$template = Join-Path $homeDir ("research_inputs\templates\" + $draft.file)
$template
~~~

`template`은 선택한 시장의 후보와 공시 식별자를 채운다. `KR`은 원화, `US`는 달러로 각각 검증한다. 공시가 여러 번 정정됐으면 접수번호와 원본 버전을 함께 확인한다. 첫 서식은 보존하고 별도 사본을 편집한다. 업종, 시장 지도의 최초 이용 시각, 효력 시각, 출처와 승인 근거는 확인 전까지 비워 둔다. 후보가 없는 시장에서는 서식을 만들지 않는다.

입력 문서는 `data`와 `spec` 두 부분으로 구성한다. 자료 담당자는 승인된 거래일 목록, 당시 자료의 누락과 정정 이력, 기업행동 반영, 분배금·세금·수수료 기준, 통화와 헤지 정책을 확인한다. 도구는 이 자료의 시점과 식별자를 대조한다. 원본 발급 주체나 승인의 진위는 자동 인증하지 않는다.

| 입력 | 기재할 내용 |
|---|---|
| `data.schema`, `approval_ref` | `equity-panel-v1`과 권한·기준 확인 문서의 버전 ID. 합성 예제는 `synthetic`, 실제 과거 자료는 `historical`로 분리한다. |
| `identity` | [연구실 출처](development-lab.md)의 독립 주식 종목군, 모지수 제공사와 타사 ETF 운용사. 자사 ETF나 설정 바스켓을 종목군으로 쓰지 않는다. |
| `benchmark_id`, `peer_id`, `rf_id` | 모지수, 투자 가능한 비교 ETF, 무위험 누적지수의 서로 다른 식별자. 개별 주식과도 달라야 한다. |
| `currency`, `hedge_policy`, `basis` | 전체 자료에 적용한 단일 통화와 헤지 정책. 총수익률은 `total_return`, 세후 총수익률은 `net_total_return`으로 지정한다. 단순 종가는 받지 않는다. |
| `calendar`, `periods_per_year` | 준비 기간을 포함한 전체 거래일별 자료 마감 시각을 오름차순 배열로 넣는다. 시간대가 포함된 ISO 8601 형식과 문서상 연간 구간 수를 쓴다. 미사용 구간은 입력에 포함하지 않는다. |
| `universes` | 버전마다 당시의 전체 명단과 `effective_at`, `available_at`, `source_ref`를 넣는다. 보관본은 `feed_version`, `theme`, `market`, 종목별 `sectors`를 쓴다. 독립 자료를 직접 제공할 때는 이 네 항목 대신 `members`에 종목 ID, 발행사 ID, 업종과 역할을 넣는다. `candidate`만 검증하고 `comparison`은 제외 이력에 보존한다. |
| `spec` | `start_at`부터 `as_of`까지 검증한다. 마지막 마감과 `as_of`가 같아야 한다. `adv_days`, `momentum_days`는 거래일 수다. `aum`은 기준 통화 금액, `participation`은 소수, `cost_bps`는 편도 bp다. `signal`을 고르면 [기본 후보](index-engine.md) 27개를 생성한다. 별도 후보는 `methods`에, 한도는 근거가 있을 때만 `limits`와 `limits_ref`에 넣는다. |

### 시세와 실적

각 목록은 JSON 배열이나 UTF-8 CSV 한 가지 방식으로 제공한다. CSV 사용 시 해당 속성을 JSON에서 뺀다. 공개 시각과 근거를 아직 채우지 않은 서식은 그대로 두고 `--publications`로 보완할 수 있다. 빈 수치와 실제 0은 다르게 처리한다.

- **시세** `prices`에는 `security_id,at,observed_at,available_at,currency,level,source_ref,traded_value,market_cap`을 넣는다. `at`은 거래일별 마감 시각, `observed_at`은 그날의 실제 평가 시각이다. 종목·지표별 최초 입수 가능 시각을 `available_at`에 넣는다. 양수인 `level`은 동일 기준 누적지수 값이다. 개별 주식의 일별 거래대금과 발행사 시가총액은 기준 통화 금액이다. 비교 지표 3개는 마지막 두 열을 비워 둔다.
- **보관본의 공시 시각 보완** `publications`에는 `issuer_id,accession,source_version,available_at,source_ref`를 넣는다. 원문과 대조한 공개 시각 및 근거 ID를 함께 입력한다. 둘 다 빈 서식 행은 미확인으로 남는다. 해당 분기 또는 더 최근의 미확인 공시가 판단을 바꿀 수 있으면 계산을 보류한다. 보관한 원본에는 쓰지 않는다.
- **독립 자료의 단일 분기 실적** `quarters`에는 `issuer_id,currency,period_start,period_end,available_at,source_ref,revenue,operating_income,net_income`을 넣는다. 회계기 시작과 끝은 `YYYY-MM-DD`다. 같은 제출본·회계 범위의 매출, 영업이익, 순이익 원금을 사용한다. 연결과 별도, 누계와 단일 분기를 섞지 않는다. 미국 공시는 뉴욕 현지 날짜로 대조하므로 시스템 시간대 자료나 `tzdata`가 필요하다.

### 계산과 보류

시작 평가 시각에 이용할 수 있었던 유효 종목군과 분기 실적만 쓴다. 같은 효력일의 정정은 정정 공개 시각부터 적용한다. 시세가 있다는 이유로 편입을 추정하지 않는다. 현재 엔진은 이전 후보가 명단에서 빠진 구간의 처분 가격과 회전율을 확인할 수 없으므로 그 실험을 보류한다. 과거 명단에 없던 신규 편입은 필요한 관측 이력이 있을 때만 계산한다.

| 항목 | 이 입력 버전의 산식 |
|---|---|
| 수익성 `quality` | 최근 확인된 단일 분기 영업이익 ÷ 같은 분기 매출. 매출은 양수여야 한다. |
| 가치 `value` | 같은 분기 순이익 ÷ 직전 거래일 발행사 시가총액. 연율화하지 않는다. |
| 모멘텀 `momentum` | 직전 거래일 총수익 지수 ÷ 그보다 지정 거래일 수만큼 이전의 지수 − 1 |
| 유동성 `adv` | 직전 거래일까지 지정 기간 일별 거래대금의 산술평균. 0은 포함하되 결측치로 채우지 않는다. |
| 구간 수익률 | 종료 평가 지수 ÷ 시작 평가 지수 − 1. 주식·모지수·비교 ETF·무위험 지수의 평가 시각을 맞춘다. |

세 팩터는 모두 노출 분석에 필요하다. 준비 기간은 최소 `max(adv_days, momentum_days + 1)`거래일이다. 실적, 업종, 거래대금, 비교 지표 등을 확인하지 못하면 해당 실험을 보류한다. `observed_at`은 실적 자료의 연령을 보수적으로 계산하기 위해 회계기 말일의 시작으로 표시한다. 실제 공시 시각은 별도 필드로 유지한다.

## 2. 입력 검증과 저장

~~~powershell
$plan = Join-Path $homeDir "plan.json"
$prices = Join-Path $homeDir "prices.csv"
python -B -m tuna_farm.study_pipeline prepare $plan --prices $prices
python -B -m tuna_farm.study_pipeline prepare $plan --prices $prices --save
~~~

실적과 공개 근거도 CSV라면 `--quarters`와 `--publications`를 추가한다. 첫 명령은 파일을 쓰지 않는다. 저장하면 입력 자료는 `research_inputs/datasets`, 계산한 구간과 출처는 `study_inputs/study-<SHA-256>.json`에 남는다. 기존 파일과 내용이 다르면 덮어쓰지 않는다. 해당 자료 이름은 FINOS의 **전략 검증 → 실험 등록**에서도 사용할 수 있다.

## 3. 같은 연구 서버에 여러 실험 등록

비공개 `jobs.json`에 등록할 실험을 배열로 넣는다. 다음 값은 형식 예시다. 실제 제안의 ID와 버전, 새 실험 ID, 저장 결과의 `source`로 바꾼다.

~~~json
[
  {"idea_id":"idea-example","version":1,"experiment_id":"trial-01","source":"study-<SHA-256>"}
]
~~~

~~~powershell
$jobs = Join-Path $homeDir "jobs.json"
python -B -m tuna_farm.study_pipeline batch $jobs
python -B -m tuna_farm.study_pipeline batch $jobs --save
~~~

첫 명령은 목록과 파일의 해시·구조를 로컬에서 확인한다. 두 번째 명령만 7798의 팀 연구 서버에서 제안 버전과 담당자 권한을 확인하고 기존 실험 등록 경로로 전송한다. 로컬 단일 작성자는 해당 작업 공간의 담당자 키를 쓴다. 팀 연결은 본인의 `TUNA_FARM_RESEARCH_MANAGER_KEY`를 별도로 지정한다. 키를 파일 목록이나 명령 인자에 쓰지 않는다.

중복 실험 ID는 모두 보류하고 다른 실험은 계속 처리한다. 동일한 담당자·실험·입력으로 재시도하면 원래 기록을 유지한다. 응답이 끊기면 기존 실험 ID부터 대조한다. `registered`는 실패 이력까지 포함한 등록 건수다. 설계 실패, 계산 실패, 제약에 따른 탈락과 실제 계산 건수를 구분한다. 실패한 후보에는 수익률을 부여하지 않는다. 일부 또는 전체 등록 보류와 실험 전체 실패의 종료 코드는 2다. 특정 후보만 실패한 경우에는 후보별 결과를 확인한다.

방법론 고정, 미사용 구간 평가와 모의 운용은 [기존 연구 절차](development-lab.md)에서 별도로 진행한다. 검토 중인 연구 결과를 실제 성과나 출시 결정으로 해석하지 않는다.
