# Tuna Farm 기술 회의 진행 가이드

**ETF 운용팀과 Engineering의 논의용 초안 · 검토 대기**  
2026년 12월 21일 KST 기준. Tuna Farm v0.2.0. 시연에는 합성 데이터만 사용합니다.

**이번 회의에서 정할 사항**  
이미 끝난 주식형 ETF 리밸런싱 한 건을 골라 당시 자료로 다시 분석하는 **read-only replay**를 제안합니다. 원본을 확인할 담당자와 독립적으로 계산할 분석가를 정하고, 별도 검증용으로 다른 이벤트 한 건을 남겨 둡니다. 회사가 데이터 사용 권한과 실행 환경을 확인할 때까지는 합성 데이터로만 시연합니다.

**시작 멘트**

> 지수 제공사가 편입 비중을 정정하면, 정정 전에 매니저가 어떤 자료를 보고 판단했는지 재현할 수 있을까요? 정정으로 바뀐 예상 거래금액과 그사이 시장 여건이 달라져 바뀐 비용도 구분할 수 있어야 합니다. 오늘은 이 과정을 검증할 사례와 담당자를 정하겠습니다.

## 30분 진행 순서

| 경과 시간 | 슬라이드 | 진행자와 논의할 내용 |
|---|---|---|
| 0–4분 | 1–3 | ETF 팀장이 최초 구상과 현재 범위를 설명합니다. Agent에 맡길 업무와 PM이 판단할 사항을 구분합니다. |
| 4–12분 | 4–8 | Engineering이 입력 파일 한 건을 따라가며 계산, 저장, 조회와 메모 등록 경로를 설명합니다. 접근 권한을 어디에서 확인할지 짚습니다. |
| 12–22분 | 9–12 | PM이 [Offline demo](ETF-demo.html)를 시연합니다. 운용 기록에서는 8번 슬라이드를 다시 봅니다. Operations가 수익률 차이에 대한 다른 설명과 지수 정정 내역을 확인합니다. |
| 22–25분 | 13 | Product Research가 Backtest, Paper Trading, 실제 펀드 성과를 구분하는 방법을 설명합니다. |
| 25–30분 | 14–16 | ETF 운용팀과 Engineering이 필요한 원본, 검증 범위와 독립 검토자를 정합니다. 마지막 표에 담당자와 기한을 적습니다. |

## 1–3. Project Ignite에서 Tuna Farm까지

처음 목표는 매니저가 펀드별 운용 규칙과 검증 가능한 근거를 바탕으로 일관된 판단을 내리도록 돕는 것이었습니다. Agent가 허용된 근거를 찾고, 지수 방법론을 대조하고, 차이가 난 이유를 초안으로 정리하는 방안을 구상했습니다. ETF 운용팀은 펀드별 운용 지침인 Mandate와 계산 기준, 예외 처리 절차를 정합니다. 최종 판단은 Portfolio Manager(PM)가 내립니다.

최초 구상에는 네 가지 업무가 있었습니다. 지수 변경 공지가 도착한 날을 예로 들어 설명합니다.

| Workflow | 팀이 확인할 질문 | 현재 Pilot의 범위 |
|---|---|---|
| Morning Briefing | 어느 펀드가 영향을 받으며 공지 시점과 효력 시점은 언제인가? | 분석가가 시점이 명시된 파일을 제공합니다. 공지 자동 수집과 아침 보고서 작성은 향후 과제입니다. |
| Portfolio Monitoring | 오늘 보유한 종목과 현금이 현재 유효한 지수와 얼마나 다른가? | Passive와 Active 주식형 ETF를 모두 점검합니다. 미래의 지수 변경만으로 현재의 Drift를 판정하지 않습니다. 설정·환매 Basket은 Operations가 각각 별도로 대사합니다. |
| Rebalance Analysis | 예상, 발표, 정정, 최종 비중이 어떻게 달라졌고 실제 체결 비용은 추정치와 얼마나 달랐는가? | 입력한 지수 파일과 시장 관측치, 체결 내역을 비교합니다. 과거 Universe로 지수 제공사의 선정 규칙을 복원하는 기능은 아직 구현하지 않았습니다. |
| Peer Research | 국내 경쟁 ETF와 미국 참고 상품의 수익률을 같은 조건에서 비교할 수 있는가? | Research Lab에서 비교 대상을 지정할 수 있습니다. 정기적인 Peer 분석과 외부 Data Feed는 아직 없습니다. Benchmark 유형, Share Class, 환헤지, 세금, 보수, 분배금과 평가 시각부터 맞춥니다. |

**OpenBB**는 승인된 데이터와 분석을 여러 도구에서 공통으로 쓰기 위해 검토했습니다. 이후 팀은 **FINOS Workspace**를 주 화면으로 선택했습니다. 현재 OpenBB Python은 같은 결과를 조회하고 초안을 등록하는 선택형 Client입니다.

**Trading-R1**을 검토한 이유는 매니저별 분석 방법과 판단 근거를 다음 리밸런싱에서도 활용하기 위해서였습니다. 현재는 매니저가 고른 응답 한 건을 ETF 분석 기록에 붙입니다. 외부 모델 호출과 Session 동기화는 별도의 검토가 필요합니다.

## 4–8. 현재 Architecture와 Data Flow

### 4. FINOS 계정과 ETF 분석 기록은 어디에 있는가?

한 대의 Windows PC에서 Docker Desktop과 Python을 함께 실행합니다. FINOS는 계정과 Dashboard 구성을 Docker volume에 보관합니다. Tuna Farm은 계산 결과와 Journal을 Windows host에 보관합니다. 두 저장소는 별도로 백업하고 접근 권한을 관리해야 합니다.

~~~mermaid
flowchart TB
    U["Browser · PM / Analyst"]
    subgraph F["Docker Desktop"]
        Web["FINOS Web · 3000"]
        API["FINOS API · 8000"]
        Account[("Docker volume · SQLite<br/>계정과 Dashboard")]
        V["Valkey 9.1.2 · 내부 전용"]
        API <--> Account
        API <--> V
    end
    subgraph H["Windows host"]
        O["OpenBB Python<br/>선택 설치"]
        C["Local HTTP Connector<br/>FINOS demo 7791"]
        Memory["Desk.items<br/>불러온 분석 결과"]
        Journal[("desk.sqlite<br/>Run, Note, Review, Resource")]
        Engine["Python ETF Engine"]
        Reports["Run별 파일<br/>result.json / review.md"]
        O <-->|JSON| C
        C --> Memory
        C <--> Journal
        Engine --> Memory
        Engine --> Journal
        Engine --> Reports
    end
    U --> Web
    U <--> API
    API <-->|"host.docker.internal"| C
~~~

FINOS API가 Host에 있는 Connector를 호출할 때는 `localhost`를 `host.docker.internal`로 바꿉니다. 관리자는 FINOS의 계정과 Dashboard 설정을 복구할 때 Docker volume과 설정 폴더를 함께 확인합니다. 분석을 재현할 때는 해당 Run의 입력 원본과 코드 버전, 보고서, Journal을 확인합니다.

### 5. Tech Stack과 API

| 구성 요소 | 구현과 운영 시 확인할 사항 |
|---|---|
| FINOS Workspace | v0.1.0-alpha.1, Docker Compose v2.24 이상. Web과 API는 localhost에서만 열립니다. 버전을 올릴 때는 이 버전에 적용한 SQLite connection pool 설정을 재검증합니다. |
| Python Engine | Python 3.12 표준 라이브러리로 계산합니다. 한 Run은 하나의 Long-only 주식형 ETF와 하나의 보고 통화를 다룹니다. |
| HTTP Connector | `ThreadingHTTPServer`를 사용합니다. FINOS demo는 port `7791`, OpenBB 전용 demo와 그 외 연결은 기본값 `7789`를 사용합니다. OpenBB Python에서 FINOS demo에 연결할 때는 `port=7791`을 지정합니다. |
| Discovery | FINOS demo의 `/widgets.json`과 `/apps.json`에서 ETF Widget 10개, Research Widget 6개와 App 1개를 확인합니다. `/agents.json`은 빈 객체를 반환합니다. |
| OpenBB V5 | 선택형 Python extension `openbb-tuna-farm` 0.1.0은 `openbb-core>=2.0.1,<2.1`을 사용합니다. `obb.tuna_farm.table`과 `journal`로 조회하고, `draft(...)` 안에서 `submit`으로 초안을 보냅니다. |
| Journal | ETF Run의 원본 참조와 분석 이력을 저장합니다. 재사용할 Skill, Material, Template, Code는 버전별로 새 Resource ID를 부여하고 허용된 위치를 참조합니다. |

### 6. 입력 검증에 실패하면 어떤 결과를 보류하는가?

~~~mermaid
flowchart TD
    File["선택한 JSON 파일<br/>case_id, run_id, context"] --> Check{"공통 입력이 유효한가?"}
    Check -->|"아니요"| Stop["해당 입력 거부<br/>중복 키, 잘못된 시점 등"]
    Check -->|"예"| Run["입력한 항목별 계산<br/>portfolio, tracking, attribution, etf<br/>index, market, execution"]
    Run --> Valid{"항목별 검사 통과?"}
    Valid -->|"예"| Value["계산값과 warnings 보존"]
    Valid -->|"아니요"| Failed["해당 항목의 판단 보류<br/>checks_failed에 사유 기록"]
    Failed --> Result["Run별로 계산 결과와<br/>실패 내역 보존"]
    Value --> Result
    Result --> Write["register_run<br/>Case 일관성과 중복 확인"]
    Write --> Reports["Run별 result.json과<br/>한국어 review.md"]
    Write --> Store[("desk.sqlite<br/>입력 digest, 버전, 근거 ID")]
    Write --> Loaded["Desk.items<br/>Connector가 조회할 결과"]
~~~

이 흐름은 FINOS Connector가 시작될 때 적용됩니다. `analyze` 명령만 실행하고 `--db`를 생략하면 결과 파일만 생성합니다. `analyze`의 종료 코드가 2이면 일부 항목의 결론을 보류한 상태입니다. 코드가 0이어도 `warnings`를 확인합니다.

**설명할 예외**  
현금 비중이 0이어도 `CASH` 행을 명시합니다. 보유 내역이 없다는 사실을 확인한 경우에만 0을 넣습니다. KR-A100에서 현금 행을 빼면 Portfolio 검사는 실패하지만 별도 수익률 자료로 계산한 +119 bp는 유지됩니다.

**재현 조건**  
입력 파일의 관측 시각 `observed_at`, 최초 이용 가능 시각 `available_at`, 분석 기준 시각 `as_of`를 구분합니다. 뒤늦게 받은 자료를 과거 Forecast에 넣지 않습니다. 원본을 다시 불러올 수 있도록 승인된 입력 파일과 당시 코드 버전을 함께 보존합니다. `input_sha256`만으로는 원본을 복원할 수 없습니다.

### 7. FINOS와 OpenBB Python은 같은 수치를 어떻게 조회하는가?

~~~mermaid
sequenceDiagram
    participant F as FINOS Widget
    participant P as OpenBB Python
    participant C as HTTP Connector
    participant D as Desk.items
    participant J as SQLite Journal
    F->>C: GET /finos/holdings · fund_id
    C->>D: 해당 펀드의 Run 선택
    D-->>C: Holdings와 분석 기준 시각
    C-->>F: HTML
    P->>C: GET /tuna-farm/holdings · fund_id, run_id
    C->>D: 요청한 Run과 펀드 일치 확인
    D-->>C: 같은 Run의 Holdings
    C-->>P: JSON
    P->>C: GET /tuna-farm/journal · fund_id
    C->>J: fund_id와 data_kind로 이력 조회
    J-->>C: 각 메모와 최신 검토 의견
    C-->>P: JSON
~~~

FINOS의 `/finos/{view}`는 `/tuna-farm/{view}`와 같은 데이터를 HTML로 표시합니다. Connector 내부에서 같은 조회 함수를 호출하므로 HTTP 요청을 한 번 더 보내지 않습니다. 예를 들어 `GET /finos/holdings?fund_id=KR-A100`과 `GET /tuna-farm/holdings?fund_id=KR-A100`은 같은 보유 내역을 각각 HTML과 JSON으로 반환합니다.

일반 분석 표에서 `run_id`를 생략하면 불러온 결과 중 `as_of`가 가장 최근인 Run을 선택합니다. 동률이면 `run_id`를 사전순으로 정렬해 마지막 값을 씁니다. 비어 있는 항목을 과거 Run으로 채우지 않습니다. Journal에는 해당 펀드와 같은 `data_kind`의 과거 메모도 표시하며 `owner`와 `run_id`로 좁힐 수 있습니다. Widget을 새로고침해도 시세를 새로 수집하지 않습니다.

### 8. Trading-R1 초안은 누가 검증하고 어디에 기록하는가?

~~~mermaid
sequenceDiagram
    participant U as FINOS / OpenBB
    participant C as Connector
    participant R as Trading-R1 Reader
    participant J as SQLite Journal
    participant A as 독립 검토자
    U->>C: POST · 선택한 펀드와 Run
    C->>C: 작성자 식별 및 펀드와 Run 대조
    alt Trading-R1 응답 선택
        C->>R: session_id, turn_id, 선택한 evidence_id
        R->>R: 로컬 JSONL에서 완료된 Turn 한 건 확인
        R-->>C: 구조화된 초안과 선택한 근거의 Metadata
        C->>C: 응답의 fund_id와 run_id 재확인
    else 직접 작성
        C->>C: 네 가지 메모 항목과 source_refs 확인
    end
    C->>J: 해당 Run의 근거 목록과 source_refs 대조
    alt 근거 불일치 또는 기존 ID와 내용 충돌
        J-->>C: 저장 거부
        C-->>U: 오류 반환
    else 검증 통과
        J-->>C: 새 초안 추가 또는 동일 기록 확인
        C-->>U: id, run_id, added
        A->>J: CLI record 명령으로 별도 Review 추가
    end
~~~

FINOS는 `POST /tuna-farm/notes/{fund_id}`, OpenBB Python은 `POST /tuna-farm/notes`를 사용합니다. Trading-R1 v0.1.3 Reader가 기대하는 응답은 일곱 필드로 구성됩니다.

| 필드 | 의미와 확인 사항 |
|---|---|
| `fund_id`, `run_id` | 화면에서 선택한 ETF와 계산 결과가 일치해야 합니다. |
| `finding`, `hypothesis`, `counterargument`, `next_check` | 관찰한 사실, 원인 가설, 다른 설명, 다음 확인 사항을 각각 적습니다. |
| `source_refs` | 해당 Run에 등록된 근거 ID만 인용합니다. ID가 유효하더라도 해석은 사람이 원문과 대조합니다. |

Journal은 구조화된 초안과 선택한 근거의 Metadata를 보관합니다. Session 전체와 도구의 원본 입출력은 복사하지 않습니다. 같은 작성자가 같은 Session과 Turn을 동일한 내용으로 다시 보내면 `added=false`를 반환합니다. 독립 검토자는 원본을 수정하지 않고 별도 Review를 추가합니다. 기존 OpenBB Agent의 최종 응답을 기록할 때 쓰는 `record_openbb`도 직접 모델을 호출하지 않습니다.

**FINOS에서 직접 시연할 때**  
[로컬 설치 안내](../../integrations/finos/README.md)에 따라 저장소의 `Tuna Farm.cmd`를 실행하고 [FINOS Workspace](http://localhost:3000/app)에 접속합니다. Connector 주소는 `http://localhost:7791`입니다. **분석 기록**에서 KR-A100과 `demo-active-v1`을 고릅니다. 직접 작성란을 비우고 Session `desk-review`, Turn `t1`, Evidence `e1`을 입력한 뒤 **초안 저장**을 누릅니다. 이 작업은 로컬 demo DB에 초안을 추가합니다. 저장 없이 보여 주려면 아래 Offline demo를 사용합니다.

## 9–12. 10분 시연

브라우저에서 [ETF-demo.html](ETF-demo.html)을 엽니다. 합성 Run 3건과 메모 2건이 들어 있습니다. 로그인, Docker 실행이나 외부 시세 연결은 필요 없습니다. 메뉴는 6개이며, 새 메모를 작성하면 JSON 파일로 내려받습니다. 로컬 Journal에는 쓰지 않습니다. FINOS 기본 demo에는 펀드 2개와 ETF 탭 4개, 연구 탭 3개가 있습니다. 세 번째 사례인 DEMO-ETF-KRW는 이 Offline demo에서 보여 줍니다.

| 소요 시간 | 선택할 펀드와 메뉴 | 설명하고 물어볼 내용 |
|---|---|---|
| 2분 | **코리아 코어 100** (KR-P100)에서 **포트폴리오** | K101의 실제 비중은 21.97%, 유효 지수 비중은 22.00%입니다. 현금은 각각 0.12%, 0%입니다. 의도한 Sampling이라고 판단하려면 어떤 운용 기록이 필요할까요? |
| 2분 | **코리아 퀄리티 액티브** (KR-A100)에서 **포트폴리오**, **성과 기여도** 순서로 선택 | K101의 현재 비중은 25%, Benchmark는 22%, PM의 Target은 24%입니다. 현금흐름 개선 전망을 유지하면서 집중도를 낮추자는 제안입니다. 전체 제안의 One-way Turnover는 2%입니다. Target이 없으면 Benchmark만으로 매매량을 추정하지 않습니다. |
| 2분 | KR-A100의 **ETF 거래**와 **운용 기록** | 마지막 거래가격은 같은 시각 좌당 NAV보다 9.55 bp 낮습니다. 기간 Attribution의 Residual은 −6.8 bp입니다. 이 두 수치가 왜 다를까요? 8번 슬라이드로 돌아가 Trading-R1 메모의 근거와 가설을 구분합니다. |
| 2분 | **DEMO-ETF-KRW**에서 **리밸런싱** | 별도 사례입니다. CCC의 비중이 예상 43%, 발표 46%, 정정 45%, 최종 45%로 바뀝니다. 매수금액을 4,500만 원으로 고정해 거래 소요 기간을 비교한 뒤 전체 Basket의 체결 비용을 봅니다. |
| 2분 | DEMO-ETF-KRW의 **운용 기록** | PM은 발표 직후 매수 수요가 집중됐을 가능성을 제기합니다. 같은 업종 전체의 거래가 위축됐을 수도 있습니다. 검토자는 비편입 대조군이 없어 원인을 `unresolved`로 남겼습니다. Trading에 비편입 종목의 일 거래대금과 종가 동시호가 자료를 요청합니다. |

### 9–10. 성과를 설명할 때 확인할 수치

KR-P100과 KR-A100 모두 2026년 10월 30일부터 12월 15일까지 15:30 KST 종가를 기준으로 일별 32개 구간의 KRW Total Return을 비교합니다. 두 펀드 모두 환헤지를 하지 않으며 기간 중 분배금이 없습니다. 분석 기준 시각은 12월 15일 18:00 KST입니다. 현금을 포함한 10개 행을 대사했고 각 비중 합계는 100%입니다. 아래 수치는 소프트웨어 검증용이며 실제 운용 한도를 정하지 않습니다.

| 지표 | KR-P100 · Passive 사후 검토 | KR-A100 · Active 일상 점검 |
|---|---:|---:|
| 누적 NAV Return | 3.51% | 4.75% |
| 합성 지수 KOREA 100 TR | 3.56% | 3.56% |
| Tracking Difference 또는 Excess Return | −5 bp | +119 bp |
| 기초 비중으로 계산한 Contribution | −0.622 bp | +125.8 bp |
| 설명되지 않은 Residual | −4.378 bp | −6.8 bp |
| 연율화 Tracking Error 또는 Realized Active Risk | 6.11 bp | 267.84 bp |

**발표자가 짚을 계산**

- NAV와 Benchmark의 수익률을 각각 복리로 누적한 뒤 전자에서 후자를 뺍니다. 1 bp는 0.01%p입니다. 일별 수익률 차이의 표본표준편차에 √252를 곱해 연율화합니다.
- KR-A100에서 K101의 기초 비중은 26%, Benchmark 기초 비중은 22%입니다. 종목 수익률 9%를 적용하면 기여도는 (26% − 22%) × 9% = **36 bp**입니다. 현재 비중 25%를 대입하면 안 됩니다.
- 실제 Excess Return은 +119 bp, 기초 비중으로 설명한 합계는 +125.8 bp이므로 **−6.8 bp**가 남습니다. 두 펀드 모두 Residual의 원인을 확인해야 합니다. Operations가 일별 보유 내역, 기간 중 거래, 비용과 평가 시각을 대조합니다.

### 11. 정정 파일을 과거 Forecast와 분리하는 방법

이벤트가 없는 일상 점검은 `monitor`로 기록하고 발표일과 효력일을 넣지 않습니다. 지수 변경 한 건은 같은 `case_id`로 묶고 `forecast`, `announcement`, `implementation`, `post`마다 별도 `run_id`를 부여합니다. 정정본은 새 파일 버전으로 보존합니다. 아래 표는 합성 Case `DEMO-202612`의 **사후 Run 한 건**에서 파일 버전을 비교한 결과입니다. 과거 시점별 Replay를 검증하려면 각 시점에 실제로 이용할 수 있었던 원본을 따로 확보해야 합니다.

| 파일 버전 | 최초 이용 가능 시각 (2026년 KST) | CCC 비중 |
|---|---|---:|
| Forecast | 12월 3일 14:00 | 43% |
| Announced | 12월 4일 16:00 | 46% |
| Corrected | 12월 7일 10:00 | 45% |
| Effective | 12월 11일 15:35 | 45% |

효력 시각은 12월 11일 15:30 KST이고 파일은 5분 뒤부터 확인할 수 있습니다. 12월 3일의 예상 분석에는 발표본, 정정본, 최종본을 넣지 않습니다.

### 12. 시장 여건과 체결 비용을 따로 보는 방법

12월 4일과 11일 16:00 KST의 시장 여건을 같은 거래금액으로 비교합니다. 두 시점 모두 Basket 비중과 예상 매매금액 기준 Coverage가 100%입니다. Basket은 11일 14:30 KST에 확정했으므로 4일의 시장에 대입한 값은 **사후 비교치**입니다.

| 계산 | 합성 데이터와 결과 |
|---|---|
| CCC 매수 소요 기간 | Participation Rate를 10%로 가정합니다. 일 거래대금이 9억 원이면 4,500만 원 ÷ (9억 원 × 10%) = 0.5거래일입니다. 3억 원이면 1.5거래일입니다. |
| 전체 체결분의 비용 차이 | 실제 비용 48,000원에서 같은 체결 수량의 예상 비용 90,000원을 빼면 −42,000원입니다. NAV 1억 원으로 나누고 10,000을 곱하면 **−4.2 bp**입니다. |

음수는 예상보다 체결 비용이 적게 들었다는 뜻입니다. 펀드의 NAV 수익률과 ETF 투자자의 장내 거래가격은 별도로 평가합니다.

## 13. Research Lab과 출시 검토

같은 아이디어는 `idea_id`를 유지하고 실험마다 새 `experiment_id`를 부여합니다. 합성 예제는 선택한 Signal에 대해 규칙 조합 27개를 비교합니다. 목표 운용 규모에서 모지수, 투자 가능한 Peer, 단순 대안과 비교하고 유동성 악화 시 운용 가능성도 확인합니다.

실패한 실험은 사유를 기록하고, 수익률이 있는 탈락 후보도 Deflated Sharpe Ratio(DSR) 등 과적합 검증에 포함합니다. 방법론 하나를 고정한 뒤 선택 과정에서 쓰지 않은 Holdout을 확인합니다. 이후 Paper Trading 결과는 Backtest와 실제 펀드 성과에서 분리합니다. 합성 예제에는 비교 상품의 출시 이력이 없어 출시 시점 순위를 보류합니다.

## 14–16. 향후 Data Pipeline 제안과 회의 결정

### 14. 어떤 순서로 연결할 것인가?

아래는 **향후 제안**입니다. 현재 Pilot에는 외부 Data Feed나 자동 보고서 발송 기능이 없습니다. 먼저 사내 원본과 라이선스가 허용하는 지수 파일로 Replay를 검증하고, 이후 시세와 Peer 자료의 연결 범위를 정합니다.

~~~mermaid
flowchart TD
    Internal["사내 원본<br/>보유, 현금, NAV, 체결"]
    Index["지수 제공사<br/>방법론, 공지, 정정, 유효 비중"]
    Vendor["향후 후보<br/>Bloomberg / FactSet"]
    Rights{"용도별 사용 권한과<br/>저장 환경을 확인했는가?"}
    Internal --> Rights
    Index --> Rights
    Vendor -.-> Rights
    Rights -->|"미확인"| Hold["해당 데이터 사용 보류<br/>담당자에게 확인 요청"]
    Rights -->|"확인"| Archive["버전별 Snapshot 보존<br/>최초 입수 및 효력 시각"]
    Archive --> Check["ID, 통화, 평가 기준 및<br/>누락 비중 대사"]
    Check --> Engine["Tuna Farm · 독립적으로<br/>검증 가능한 항목 계산"]
    Engine --> Access["사용자와 펀드 및<br/>조회·반출 권한 재확인"]
    Access --> UI["FINOS / OpenBB<br/>계산 결과와 근거 조회"]
    Access -.-> Agent["별도 허용 시<br/>Agent가 근거를 인용해 초안 작성"]
    UI --> Manager["PM 판단 및 독립 검토"]
    Agent -.-> Manager
~~~

### 15. 원본별 확인 사항

| 자료 후보 | 제안 담당 | 먼저 확인할 내용 |
|---|---|---|
| 사내 보유 내역, 현금, NAV, 체결 | Fund Operations, Trading | 공식 원본, 마감 시각, 정정 이력, 기업행사, 체결 목록의 완전성 |
| 지수 파일 | Index Operations | 정확한 Benchmark 유형, 당시 방법론, 최초 입수 시각과 효력 시각 |
| Bloomberg | Market Data | 가격, FX, 유동성 자료의 필드별 권한, 평가 시각과 보관 조건 |
| FactSet | Research | 발행사별 Exposure, Fundamentals, Peer 분류와 과거 시점별 Coverage |

**Engineering과 논의할 질문**

- **OpenBB를 계속 선택형으로 둘 이유는 무엇인가?** 같은 보고서를 기존 API와 OpenBB extension에서 대조합니다. 수치, ID, 권한, 오류 처리가 일치하면서 Client 구현 부담이 줄어드는 곳에 적용합니다. FINOS에서는 Python extension 없이도 결과를 볼 수 있습니다.
- **자동화를 어디서 시작할 것인가?** 공지의 최초 이용 가능 시각과 정정 처리를 검증한 뒤 Morning Briefing 자동화를 검토합니다. 사내 연구 자료를 포함해 자동 실행, 보관, 반출, 모델 입력 권한을 용도별로 확인합니다.
- **팀 배포 전에 무엇이 남았는가?** 현재 DB와 보고서는 평문입니다. Manager Key는 작성자를 구분하지만 펀드별 조회 권한을 통제하지 않습니다. 사내 SSO와 보존·폐기 정책도 적용되지 않습니다. 제한 자료는 Git과 승인되지 않은 외부 서비스에 올리지 않습니다.
- **기능상 남은 과제는 무엇인가?** 실시간 시세, 설정·환매 Basket 대사, 지수 제공사 규칙 복원, Earnings 분석과 모델 기반 Portfolio Risk Attribution은 향후 과제입니다. 주문 전송과 방법론 승인은 연구 도구의 권한 밖입니다.

### 16. 회의를 마치기 전에 남길 결정

| 결정할 사항 | 제안 담당 | 결론 | 담당자 | 기한 |
|---|---|---|---|---|
| Passive와 Active ETF 각 1개, 정확한 Benchmark, 완료된 이벤트와 별도 검증용 이벤트는 무엇인가? | PM, Index Operations | 미정 |  |  |
| 시점별 방법론, 정정본, 보유 내역, NAV, 호가와 체결 자료를 누가 제공할 수 있는가? | Fund Operations, Trading, 데이터 담당자 | 미정 |  |  |
| 어디에 저장하고, 누가 펀드별로 조회하며, 언제 폐기할 것인가? | Engineering, Data Governance | 미정 |  |  |
| 누가 독립적으로 재계산하고 설명되지 않은 차이를 분류할 것인가? | 독립 분석가, Risk | 미정 |  |  |

**마무리 멘트**

> 현재 업무 방식과 비교해 검토 시간, 수치 차이, 놓친 예외와 설명되지 않은 비중을 기록하겠습니다. 뒤늦은 정정이 과거 Forecast를 바꾸거나, 독립 검토자가 계산을 재현하지 못하거나, 접근 권한 문제가 남으면 확대 적용을 보류하겠습니다.

## 근거와 검증 범위

최초 목표는 2026년 12월 19일 Project Ignite 논의와 12월 21일 OpenBB 로드맵 1절, 4–6절에 근거합니다. 이후 Trading-R1과 ETF 업무 논의에서 로컬 FINOS를 주 화면으로 정하고 Passive와 Active를 하나의 도구에서 검토하기로 했습니다. 현재 구현은 아래 자료에서 확인할 수 있습니다.

- [연구 제안서](../../docs/etf-research.md)와 [구현 계획](../../docs/implementation-plan.md)에서 첫 Replay의 목적과 검증 조건을 확인합니다.
- [입력 규칙](../../docs/inputs.md), [검토 양식](../../docs/basket-review.md), [Journal 안내](../../docs/agent-journal.md)에서 계산 기준과 독립 검토 절차를 확인합니다.
- [FINOS 배포 설정](../../integrations/finos/compose.yaml), [Connector](../../src/tuna_farm/openbb.py), [OpenBB extension](../../integrations/openbb-tuna-farm/README.md), [Trading-R1 Reader](../../src/tuna_farm/trading_r1.py)에서 연결 방식을 확인합니다.
- [Engine](../../src/tuna_farm/analysis.py), [Run 저장](../../src/tuna_farm/workspace.py), [Widget 조회](../../src/tuna_farm/widgets.py), [Journal](../../src/tuna_farm/journal.py)에서 검증과 저장 경로를 확인합니다.
- [Passive](../../examples/passive.json), [Active](../../examples/active.json), [리밸런싱](../../examples/rebalance.json) 예제가 시연 수치의 원본입니다. 출시 전 검증은 [Research Lab](../../docs/research-lab.md)과 [출시 검토](../../docs/launch-research.md)를 참고합니다.

**2026년 12월 21일 검증 기록**  
Python 3.12.10에서 Core Test 132개, Python 3.12.13과 openbb-core 2.0.1에서 Extension Test 4개가 통과했습니다. Extension에서 aiohttp 관련 Deprecation Warning이 한 건 발생했습니다. 합성 Connector에서 Widget 16개, 탭 7개, App 1개를 확인했습니다. 현금 행 누락 시 Portfolio 분석만 보류했고, Trading-R1 중복 제출 시 두 번째 메모가 생기지 않았습니다. Offline demo를 localhost에서 열어 펀드 전환, 메모, 독립 검토와 체결 비용 표시를 확인했습니다.

당시 검증에는 Docker 환경 신규 기동, 외부 Vendor 연결, 모델 호출과 실제 펀드 이력 검증이 포함되지 않았습니다.
