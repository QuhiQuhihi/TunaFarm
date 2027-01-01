# Tuna Farm

패시브·액티브 주식형 ETF의 보유 비중, 성과, 거래 여건을 비교하고 운용 판단을 기록하는 로컬 리서치 도구입니다. FINOS Workspace에서 펀드 한 개를 선택해 일상 점검과 리밸런싱을 진행합니다. 출시 전 지수 아이디어는 펀드와 별도로 실험 ID를 붙여 검증합니다.

**데모는 합성 자료만 사용합니다.** 분석 결과와 메모는 담당자가 검토할 초안입니다. 실제 주문을 전송하거나 운용 한도를 승인하지 않습니다.

[설치와 종료](integrations/finos/README.md) · [분석 입력과 계산 기준](docs/inputs.md) · [매니저별 기록과 Trading-R1](docs/agent-journal.md) · [지수 설계 실습](docs/research-lab.md) · [구현 계획](docs/implementation-plan.md)

## Explorer에서 ETF 연구와 상품 개발·관리

**Windows 설치**　Python 3.12 준비 후 [GitHub Releases](https://github.com/QuhiQuhihi/TunaFarm/releases)에서 Explorer ZIP 다운로드. 쓰기 가능한 폴더에 전체 압축 해제 후 실행. 처음 설치한 PC에서는 공시·시세 등록 전에도 신상품 제안 작성 가능. 개인 연구 기록과 시세 파일은 배포본에서 제외.

[Tuna Farm Explorer.cmd](Tuna%20Farm%20Explorer.cmd) 실행 후 기본 브라우저의 한 탭에서 **ETF 리서치**, **신상품 개발**, **출시 상품 관리** 이용 가능. FINOS 별도 실행 불필요.

- **실행과 종료**　작업 중 실행 창 유지. 창을 닫거나 Ctrl+C를 누르면 연결 종료. 로컬 조회·저장 요청 없이 8시간 경과 시 자동 종료. 재접속은 실행 파일로 시작.
- **접근 권한**　이 PC에서만 열리는 `127.0.0.1` 사용. 기본 포트는 `7808`, 사용 중이면 임시 포트 배정. 실행할 때마다 해당 탭에 새 권한 부여. 기본 작성자는 `local-analyst`. `TUNA_FARM_OPENBB_KEYS` 설정 시 실행 창에서 본인 관리자 키 입력. 독립 검토는 다른 작성자의 판단만 가능.
- **저장본**　`runs/explorer/index.html`을 직접 열면 ETF 조회만 가능. 최초 실행 시 [등록된 ACE 공개 자료](docs/ace-pilot.md)와 검증 시세로 저장본 생성. 공시 미등록 시 신상품 개발부터 시작. 로컬 시세와 연구 수치가 포함된 파일의 외부 공유 금지.
- **자료 갱신**　프로젝트 폴더의 PowerShell에서 `& ".\Tuna Farm Explorer.cmd" --refresh` 실행. 공시 또는 시세 검증 실패 시 기존 저장본 유지. ETF 이름 옆에서 기준일 확인.

### ETF 리서치

- **ETF 개요**에서 `/` 키로 상품·공시 종목 검색. 차트의 좌우 방향키로 날짜 이동, 표 버튼으로 같은 기간의 일별 수치 확인. 별표로 선택한 관심 ETF는 해당 브라우저에만 저장.
- **설정 바스켓** 타일에서 종목별 공시 비중, 위험 기여도, 같은 날 같은 코드를 공시한 ETF 확인. **위험 기여도**에서 계산에 포함된 비중과 제외 사유 확인. 공개 설정 바스켓과 실제 보유 내역의 별도 대조 필요.
- **ETF 비교**에서 비교 상품 선택 후 **적용**. **전략 비교**에서는 국내 경쟁 상품과의 원화 혼합 실험과 미국 참고 상품의 달러 관측을 구분. **연구 가설**은 검증 전 예시.

### 신상품 개발

- **아이디어 발굴**에서 조사 후보를 표나 카드로 비교. 선택한 자료의 기준일, 투자 가설, 반론과 다음 확인 사항 검토. **이 자료로 제안 작성**으로 출처를 연결하거나 **새 아이디어**에서 이름과 투자자에게 줄 이점부터 작성. ETF 코드 없이 저장 가능.
- **전략 연구**에서 제안 버전별 구성 규칙과 기각 조건, 수요 근거 확인. **새 버전 작성**으로 같은 아이디어 ID에 수정 이력 추가. 제안별 실험 등록·검증, 모의 운용, 독립 평가와 개발 판단 기록.

### 출시 상품 관리

- **변경 브리핑**에서 종가·NAV 추이와 같은 기간의 표 확인. 검토 상태별 건수 선택 시 해당 판단 목록 표시. **상품별 현황**에서 이름·코드로 ETF 검색, 표 머리글로 정렬, 상위 종목에서 관련 이슈로 이동.
- **판단과 보고서**에서 ETF·검토 단계·기준 시각 확인 후 보고서 초안, 운용 판단, 독립 검토와 사후 결과 기록. ETF 변경 시 공시 자료 단계부터 시작.

두 업무 모두 **상세 근거·원문**에서 원자료 확인 및 확대 가능. 저장 버튼을 누르면 FINOS 로컬 연구 화면과 같은 연구 원장(`%LOCALAPPDATA%\Tuna Farm\Research\workspace`)에 기록 추가. 다른 화면의 변경 사항은 **연구 기록 새로고침**으로 확인. HTML 저장본에서 비공개 기록 제외. 개인 Agent 미실행.

## FINOS에서 시작하기

Windows에서 Python 3.12와 Docker Desktop을 준비하고 Linux 컨테이너를 사용하세요. 첫 실행 때 [FINOS Workspace v0.1.0-alpha.1](https://github.com/finos-labs/finos-workspace/releases/tag/v0.1.0-alpha.1)의 공개 이미지를 내려받습니다. 모델 키는 필요 없습니다.

1. 저장소에서 [Tuna Farm.cmd](Tuna%20Farm.cmd)를 더블클릭합니다. [로컬 FINOS Workspace](http://localhost:3000/app)가 열리면 `runs/checks/finos/test-login.json`에 있는 데모 계정으로 로그인합니다.
2. **My Dashboards → Tuna Farm ETF**를 엽니다. 처음 연결할 때는 **Connections → Connect Backend**에서 이름을 `Tuna Farm`, 주소를 `http://localhost:7791`로 입력합니다. **Test**에서 위젯 16개와 앱 1개가 보이면 **Add → Apps → Tuna Farm ETF** 순으로 엽니다.
3. 위젯 제목 옆에서 `KR-P100` 또는 `KR-A100`을 선택합니다. 포트폴리오, 성과와 ETF 거래, 리밸런싱, 분석 기록 탭이 모두 선택한 ETF로 바뀝니다.

기존 연결 주소를 바꿨다면 **Apps**에서 새 템플릿을 여세요. [FINOS 연결 안내](https://workspace.finos.org/quick-start)에서 연결 절차를 확인할 수 있습니다.

## 데모에서 성과 차이 읽기

**성과와 ETF 거래** 탭에서 펀드의 순자산가치(NAV) 수익률과 지수 수익률을 비교합니다. 두 예제의 기준은 같은 가상 지수 `KOREA 100 TR`입니다. 2026년 10월 30일부터 12월 15일까지 일별 32개 구간을 원화 총수익률로 계산했습니다. 두 시계열 모두 한국 시각 15시 30분 종가를 썼고 기간 중 분배금은 없습니다.

| 합성 ETF | NAV 수익률 | 지수 수익률 | 펀드−지수 | 기초 비중으로 설명한 기여도 | 잔차 |
|---|---:|---:|---:|---:|---:|
| [패시브 KR-P100](examples/passive.json) | 3.51% | 3.56% | −5bp | −0.622bp | −4.378bp |
| [액티브 KR-A100](examples/active.json) | 4.75% | 3.56% | +119bp | +125.8bp | −6.8bp |

액티브 예제에서는 기초 비중으로 계산한 기여도가 실제 초과수익률보다 6.8bp 높습니다. 이 차이가 잔차입니다. 원인을 확인하려면 기간 중 매매, 비용, 평가 시각을 따로 대조해야 합니다. 1bp는 0.01%p입니다. [합성 자료 생성 코드](examples/build_funds.py)에서 가정과 입력을 확인할 수 있습니다.

| 탭 | 확인할 내용 |
|---|---|
| 포트폴리오 | 종목과 현금을 포함한 비중 차이, 중복 비중, 액티브 셰어와 업종 편중을 확인합니다. 패시브에서는 추종 편차를, 액티브에서는 매니저가 제안한 목표와 실제 보유 비중의 차이를 살핍니다. |
| 성과와 ETF 거래 | NAV 수익률과 종목별 기여도를 대조합니다. 투자자가 거래한 시장가격은 NAV와의 괴리율, 호가 스프레드로 따로 봅니다. 상장 좌수 변동으로 계산한 순유입액은 추정치입니다. |
| 리밸런싱 | 예상·발표·정정·효력 시점의 지수 비중이나 매니저 제안을 비교합니다. 같은 매매 금액으로 유동성을 평가하고 체결분의 예상 비용과 실현 비용을 대조합니다. |
| 분석 기록 | 근거와 함께 관찰, 가설, 다른 설명, 다음 확인 사항을 기록하고 독립 검토 의견을 확인합니다. |

지수 변경 일정이 없는 일상 점검에는 발표일과 효력일을 입력하지 않습니다. 매니저가 별도로 제안한 목표가 없으면 액티브 ETF의 비교지수 비중을 목표로 간주하지 않습니다.

화면에는 불러온 실행 중 분석 기준 시각이 가장 최근인 결과가 표시됩니다. 기준 시각이 같으면 실행 ID를 사전순으로 정렬해 마지막 결과를 표시합니다. **분석 기록**에서는 같은 펀드와 자료 구분에 해당하는 이전 메모까지 최근에 등록한 순서로 볼 수 있습니다.

### 분석 기록 남기기

**분석 기록 → 분석 기록 추가**에서 선택한 ETF에 맞는 실행 ID를 고릅니다. 아래 두 방법 중 하나로 작성하고 **초안 저장**을 누르세요. 담당자 필터를 비우면 모든 작성자의 메모가 보입니다.

| 작성 방법 | ETF와 실행 ID | 입력할 내용 |
|---|---|---|
| 직접 작성 | KR-P100 · `demo-passive-v1` | 근거 ID `passive-returns-v1`을 선택하고 관찰, 가설, 다른 설명, 다음 확인 사항을 작성합니다. 세션, 턴, 근거 번호는 비워 둡니다. |
| Trading-R1 가져오기 | KR-A100 · `demo-active-v1` | 세션 `desk-review`, 완료 턴 `t1`, 근거 번호 `e1`을 입력합니다. 직접 작성란은 비워 둡니다. |

직접 작성한 메모는 실행 ID, 담당자, 내용과 근거가 같으면 한 번만 저장합니다. Trading-R1 초안은 담당자와 세션 ID, 턴 ID로 중복을 확인합니다. 데모 담당자는 `demo-manager`입니다. 실제 펀드와 매니저별 키는 [별도 연결 설정](docs/agent-journal.md)을 따릅니다. FINOS에서 모델을 직접 호출하거나 대화 전체를 수집하지 않습니다.

## 새 지수 아이디어 검토

출시 전 연구를 다루는 세 탭은 ETF 선택과 무관합니다. 같은 아이디어를 다시 시험할 때는 아이디어 ID를 유지하고 새 실험 ID를 씁니다.

1. **지수 설계 → 아이디어 실험**에서 아이디어 ID와 실험 ID, 종목 선정 기준, 목표 운용 규모, 가설, 반론과 다음 확인 사항을 등록합니다. 수익성·가치·모멘텀 중 선택한 신호를 기준으로 27개 규칙을 비교합니다. 제목이나 가설에서 자동으로 종목을 추론하지 않습니다.
2. **백테스트와 검증**에서 탈락·실패 필터로 원인을 확인합니다. 탈락한 후보도 수익률이 있으면 PSR·DSR·PBO 비교에 남습니다. 같은 규칙으로 재실행해도 수익률이 같으면 한 번만 셉니다. 빈칸과 소표본 참고치는 통과를 의미하지 않습니다. 당시 결과와 현재 재산출 통계를 구분합니다.
3. **지수 설계 → 방법론 검토**에서 탈락 이유를 남기거나 계산을 통과한 방법론 하나를 고정합니다. 고정과 동시에 나머지 후보의 탈락 사유가 기록됩니다. 고정한 방법론의 검증을 중단해도 기록은 남습니다. 새로고침하면 다른 위젯에도 반영됩니다.
4. **모의 운용과 출시 → 합성 기간 진행**에서 미사용 기간 검증, 모의 운용, 출시 검토를 순서대로 실행합니다. 모의 운용 일수는 최초 설정 시점부터 누적해 입력합니다. 실험 ID `sample-momentum`은 선택 전이며 `sample-quality`와 `sample-value`는 모의 운용 중입니다. 출시 이력이 없는 예제에서는 시점 순위를 보류합니다.
5. **실험 이력과 탈락 사유**에서 다른 담당자의 독립 검토를 추가할 수 있습니다. 단일 계정 데모에서는 자기 검토를 거부합니다. 관찰 시점과 등록 시각(UTC)은 구분됩니다.

[재현할 수 있는 JSON 및 CLI 실습](docs/research-lab.md) · [방법론과 운용 제약](docs/index-engine.md) · [DSR과 순차 검증](docs/research-statistics.md) · [출시 추정과 사후 대조](docs/launch-research.md)

승인된 연구 자료를 연결하려면 [담당자별 키 설정](docs/agent-journal.md#담당자별-키로-연결하기)을 마친 뒤 ETF 입력 파일과 `--out`을 지정한 `finos` 명령에 `--lab-source <승인된 study JSON>`을 추가합니다. `--demo`와 함께 쓸 수 없습니다. 연구 파일과 ETF의 `data_kind`는 같아야 합니다. 등록한 파일만 사용합니다.

모의 운용에서는 `lab-watch`가 승인된 파일 폴더를 읽습니다. 출시 시나리오와 사후 실적은 `lab` 명령으로 등록합니다. 시세를 자동으로 수집하거나 외부 모델을 호출하지 않습니다. 같은 DB와 자료 구분을 쓰는 연구가 함께 보이므로 접근 범위별로 DB를 분리하세요.

## PowerShell에서 실행하기

아래 명령은 저장소 루트에서 실행합니다. 핵심 분석과 기록에는 Python 표준 라이브러리만 사용합니다. Windows에서 PowerShell과 Python 3.12.10으로 검증했습니다. 새 터미널을 열 때마다 다음 두 환경 변수를 설정하세요.

~~~powershell
python --version
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
~~~

### FINOS와 커넥터 시작하기

실행 파일을 더블클릭한 경우 이 단계는 건너뜁니다. 직접 실행할 때는 커넥터 창을 열어 두고 나머지 명령은 다른 터미널에서 실행하세요.

~~~powershell
python integrations/finos/local.py
python -m tuna_farm finos --demo --open
~~~

FINOS 데모 커넥터의 주소는 `127.0.0.1:7791`입니다. OpenBB 전용 데모와 일반 연결은 기본 포트 7789를 사용합니다. 포트는 `--port`로 변경할 수 있습니다. 데모 결과는 `runs/openbb-demo/<run_id>/`, 실행과 메모 및 연구 이력은 `runs/openbb-demo/desk.sqlite`에 남습니다. FINOS 계정과 대시보드는 별도의 Docker 볼륨에 있습니다. 커넥터 창에서 Ctrl+C를 누르면 데이터 공급이 멈춥니다. [Workspace 정지 방법](integrations/finos/README.md)도 확인하세요.

~~~powershell
python -m tuna_farm list --db runs/openbb-demo/desk.sqlite --fund-id KR-A100 --kind note --owner demo-manager
~~~

같은 커넥터의 JSON 데이터를 [OpenBB Python 확장](integrations/openbb-tuna-farm/README.md)에서 조회할 수 있습니다. 표 플러그인이 있는 OpenBB 전용 환경에서는 `python -m tuna_farm openbb --demo`를 실행합니다. FINOS에는 `finos` 명령을 사용합니다.

### 오프라인 열람본과 개별 보고서

Docker를 실행하지 않고도 아래 명령으로 HTML과 한국어 검토서를 만들 수 있습니다.

~~~powershell
python -m tuna_farm app examples/passive.json examples/active.json --out runs/desk --export runs/tuna-farm.html
python -m tuna_farm analyze examples/rebalance.json --out runs/legacy --db runs/legacy/demo.sqlite
Get-Content -Encoding utf8 runs/legacy/demo-post-v1/review.md
~~~

HTML에는 선택한 실행의 계산 결과와 지정 DB의 관련 메모·검토가 포함됩니다. FINOS 데모 기록까지 내보내려면 `--db runs/openbb-demo/desk.sqlite`를 추가하고 새 파일명을 사용합니다. 오프라인 열람본에서 작성한 메모는 JSON 파일로 내보냅니다. DB에 등록하려면 같은 실행이 있는 DB에 `record` 명령을 사용합니다.

실행 ID별로 한국어 검토서 `review.md`와 계산 결과·자료 참조·오류를 담은 `result.json`이 생깁니다. `analyze`에서 `--db`를 생략하면 파일만 생성합니다. 같은 ID로 다른 결과를 덮어쓰지 않습니다. 프로그램 버전이나 입력을 변경할 때는 새 `run_id`를 사용합니다.

[지수 변경 예제](examples/rebalance.json)의 편도 회전율은 45%입니다. CCC를 4,500만 원어치 거래하고 일 거래대금의 10%까지 참여한다고 가정합니다. 일 거래대금이 9억 원에서 3억 원으로 줄면 예상 거래 기간은 0.5일에서 1.5일로 늘어납니다. 전체 체결분의 예상 비용은 9만 원, 실현 비용은 4만 8천 원입니다. 실현 비용에서 예상 비용을 뺀 값은 NAV 대비 −4.2bp입니다. 이 수치는 소프트웨어 검증용입니다.

### 매니저 메모와 독립 검토 기록하기

앞에서 `analyze`로 만든 지수 변경 사례에 자료, 메모, 검토 의견을 순서대로 등록합니다. 독립 검토자는 원래 작성자와 달라야 합니다. 담당자 이름의 앞뒤 공백이나 영문 대소문자만 바꾸면 같은 사람으로 처리합니다.

~~~powershell
python -m tuna_farm record examples/resource.json --db runs/legacy/demo.sqlite
python -m tuna_farm record examples/note.json --db runs/legacy/demo.sqlite
python -m tuna_farm record examples/review.json --db runs/legacy/demo.sqlite
python -m tuna_farm list --case-id DEMO-202612 --db runs/legacy/demo.sqlite
python -m tuna_farm list --kind resource --owner demo-pm --db runs/legacy/demo.sqlite
python -m tuna_farm case DEMO-202612 --db runs/legacy/demo.sqlite --reports runs/legacy --out runs/legacy/demo-case-v1.md
~~~

마지막 명령은 등록된 모든 실행의 수치 요약, 매니저 메모, 활용한 스킬 버전과 검토 결과를 한국어 사례 기록으로 모읍니다. `--reports`에는 각 실행 폴더가 있는 위치를 지정합니다. 메모가 추가되면 새 파일명으로 보존합니다.

| 기록 | 작성 방법 |
|---|---|
| [자료](examples/resource.json) | 매니저가 `skill`, `material`, `template`, `code` 중 하나를 등록합니다. 적용 범위, 작성자, 버전, 허용된 위치 참조를 남깁니다. 버전마다 새 ID를 씁니다. |
| [사례](examples/rebalance.json) | 같은 펀드·지수·효력 시점에 `case_id`를 유지합니다. 발표 전 예상, 발표, 실행, 사후 평가별로 `run_id`를 따로 부여합니다. |
| [정성 분석](examples/note.json) | 관찰 사실, 가설, 반론, 다음 확인 사항, 해당 실행에서 확인 가능한 출처를 기록합니다. 사용한 자료의 ID를 연결합니다. |
| [독립 검토](examples/review.json) | 다른 담당자가 실행·분석·자료의 ID를 지정하고 검토 의견을 추가합니다. `checked`, `revise`, `unresolved`, `retired`는 연구 기록 상태입니다. |

자료만 먼저 등록해도 됩니다. 원본은 승인된 저장소에 유지합니다. 같은 ID로 다시 등록할 때는 내용이 같으면 건너뛰고 다르면 거부합니다. 사례 조회에는 실행·메모·검토 이력이 표시됩니다. 자료 목록은 별도로 조회합니다. SQLite 기록 시각은 UTC이며 실행 기준 시각과 구분합니다.

## 입력 자료와 검증

[분석 입력과 계산 기준](docs/inputs.md)에서 필수 필드와 단위, 시점별 자료 사용법을 확인하세요. [바스켓 검토 양식](docs/basket-review.md)과 [리서치 방법론](docs/etf-research.md)은 운용 판단의 근거와 한계를 기록할 때 사용합니다.

테스트는 저장소 루트에서 실행합니다. OpenBB 확장에는 [별도의 설치 및 테스트 절차](integrations/openbb-tuna-farm/README.md)가 있습니다.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
python -m unittest discover -s tests -v
~~~

`analyze`의 종료 코드가 0이면 분석을 마쳤습니다. 경고가 있는지 결과를 확인하세요. 1은 입력, 파일 또는 등록 오류를 뜻합니다. 2이면 일부 항목의 판단을 보류하고 나머지 결과와 실패 사유를 저장했습니다. 분석을 재현하려면 원본 입력과 당시 프로그램 버전을 함께 보존하세요.

## 실제 자료를 사용하기 전에

한 번에 한 펀드와 한 통화만 분석합니다. 연구용 규칙으로 종목을 선정하고 입력한 한도에 따라 시나리오를 비교할 수 있습니다. 실시간 시세 수집, 설정·환매 바스켓과 실보유 내역의 대사, 파생상품 분석은 지원하지 않습니다. 자료의 출처, 휴장일과 가격 조정, 수익률 기준, 주문 목록의 완전성은 담당자가 확인해야 합니다.

DB와 보고서, 데모 로그인 파일은 평문입니다. 매니저 키로 작성자를 구분해도 펀드별 접근 제어, 사내 SSO, 보존·폐기 정책은 적용되지 않습니다. 실제 자료는 예제와 분리된 승인 경로와 DB에 보관하세요. 민감한 원본, 라이선스 자료, 주문과 실제 결과를 Git이나 미승인 서비스에 올리지 마세요.
