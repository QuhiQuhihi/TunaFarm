# FINOS Workspace 로컬 환경

[Tuna Farm Research](../../Tuna%20Farm%20Research.cmd)에서 신상품 제안을 연구하고, [Tuna Farm Review](../../Tuna%20Farm%20Review.cmd)에서 출시한 ACE ETF를 점검하고 판단을 기록합니다. 처음 실행할 때는 [통합 리서치 연결](#통합-리서치-연결)을 확인하세요.

## 통합 리서치 연결

두 대시보드의 **공시 검색**은 같은 연결에서 [한미 공시 DB](../filings/README.md)를 읽습니다. 첫 화면의 수집 현황에서 자료 기준일과 본문·재무가 함께 있는 기업 수를 확인합니다. 코드로 기업을 찾은 뒤 본문 문구와 보고 기간을 적용합니다. 발행사 공시와 개별 주식의 권리는 구분합니다.

**조회 방식**에서 제출일 기준 사후 조회는 기준일을 포함합니다. 연구용 시점 조회는 기준일 한국 시각 0시 전에 보관한 자료판과 그 전에 제출된 공시만 사용합니다. **검색 범위**에서 감사인 의견, 재무제표 주석, 반복 법정 문구를 따로 볼 수 있습니다. 독립 감사보고서와 제출 공지는 재무 항목을 **본문 우선**으로 두고 감사인 의견 또는 감사·주석에서 찾으세요. 정정 전 제출본은 최초 제출일과 결산기를 확인한 경우와 직전 후보를 구분합니다.

**기존 PC**에서는 저장된 대시보드를 다시 여세요. 로그인 정보는 `runs/checks/finos/test-login.json`에 있습니다. 이전 종목이 보이면 **Connections → Tuna Farm Research → Refresh backend**를 누르고 대시보드를 다시 여세요. **ACE ETF**에서 `ACE AI반도체TOP3+ · 469150`를 선택하면 연동된 탭에 반영됩니다. 패시브 4종과 액티브 6종은 [공시 목록](../../docs/ace-pilot.md#pilot-scope)에서 확인할 수 있습니다.

**첫 설치**에는 Windows PC, Python 3.12, Docker Desktop과 Docker Compose v2.24 이상이 필요합니다. Linux 컨테이너를 선택하세요. 처음 실행하면 Docker Hub에서 공개 이미지를 내려받습니다.

1. [시세 검증](../../docs/history.md#run-the-checks), [ACE 공시 등록](../../docs/ace-pilot.md#run-the-public-pilot), [리밸런싱 자료 등록](../../docs/rebalance.md#로컬-파일럿-준비하기)을 마칩니다. 이 단계에서는 각 자료를 등록하는 명령만 실행합니다.
2. [Tuna Farm Research.cmd](../../Tuna%20Farm%20Research.cmd)를 실행합니다. **Connections → Connect Backend**에서 이름은 `Tuna Farm Research`, 주소는 `http://localhost:7798`로 설정합니다.
3. **Add Authentication**에서 `X-API-KEY` 헤더에 `%LOCALAPPDATA%\Tuna Farm\Research\workspace\workspace-manager.key`의 값을 입력합니다. 이 키는 개인별로 관리합니다. URL이나 명령줄, Git에 넣지 마세요.
4. **Test**에서 공시가 등록된 팀 연결의 앱 2개와 위젯 32개를 확인합니다. 기본 배치 26개와 선택 조회 위젯 6개를 합한 수입니다. **My Dashboards**에 없는 화면만 **Add → Apps**에서 한 번씩 추가합니다.
5. 각 대시보드 주소에서 앱 UUID만 복사합니다. 신상품 개발은 `runs/research/finos-app.id`, 출시 상품 관리는 `runs/research/finos-review.id`에 저장합니다.

### 위젯 목록만 갱신하기

기존 팀 연결에서는 7798 서버를 새 코드로 다시 시작하고 **Connections → Tuna Farm Research → Refresh backend**를 누릅니다. **Widgets → Backend Widgets → Tuna Farm Research**에서 위젯 이름으로 찾습니다. 목록 갱신에는 아래의 대시보드 전환이나 앱 재등록이 필요 없습니다. 펀드가 없는 환경에서는 기본 15개와 테마·수집 조회 2개만 등록됩니다.

기존 신상품 개발 화면을 유지하려면 **VC 투자 동향**과 **시장 주도 요인과 국면 검증**을 직접 추가합니다. [시장 타이밍](../../docs/market-timing.md)은 7798 서버의 로컬 시세 폴더와 NumPy를 사용합니다.

### 기존 두 대시보드 전환

이 PC에는 이미 적용했습니다. 다음 절차는 같은 파일럿을 이전할 때만 사용합니다. 두 대시보드의 탭과 배치는 초기화됩니다. 저장하지 않은 입력을 마치고 열려 있는 예전 대시보드를 닫으세요. 공개 개인용 서버를 종료하고 다음 명령으로 비공개 화면을 실행합니다.

~~~powershell
$env:PYTHONPATH = 'src'
$env:PYTHONUTF8 = '1'
python -B -m tuna_farm research --local --workflow
~~~

다른 PowerShell 창에서 같은 환경 변수를 설정합니다. `python -B integrations/finos/workflow.py`로 대상과 구성을 확인합니다. `--apply`를 붙여 실행하면 기존 로컬 소유자의 두 화면만 백업하고 FINOS API로 갱신합니다. 저장 위치는 `%LOCALAPPDATA%\Tuna Farm\Research\backup`입니다. 주소와 기존 연구 원장은 유지됩니다. [팀 연결과 개인용 Agent](#팀-연결과-개인용-agent)의 접근 범위를 확인하세요.

### 팀 연결과 개인용 Agent

팀 연구에서는 모든 위젯의 Copilot 자료 조회를 막고 7799 포트의 개인용 Agent를 실행하지 않습니다. 이전 실습의 AI 패널이 보이면 접으세요. 기존 등록을 찾는 FINOS 요청이 연결 실패로 표시될 수 있습니다. 공시, 노션 목록, 실험과 보고서는 7798 연결에서 동작합니다.

## 위젯과 AI를 함께 쓰는 방식

이 절의 설정은 분리된 공개 개인 실습 전용입니다. 팀용 키나 원장과 함께 사용하지 마세요.

[FINOS의 설계 방향](https://www.finos.org/blog/the-agentic-desktop-announcing-finos-workspace)은 사용자가 작업 중인 화면과 데이터를 여러 도구가 함께 활용하는 것입니다. Tuna Farm에는 다음 세 가지를 적용합니다.

- **ETF와 검토 단계는 화면 안에서 연동됩니다.** Research에서 비교한 ETF를 Review에서도 검증하려면 같은 ETF를 고르세요. Review의 판단·검토·결과는 Agent에 보내지 않습니다.
- **같은 자료를 표와 AI에 제공합니다.** 공개 파일럿의 ETF 전략 비교만 `raw: true`로 설정합니다. [FINOS 원본 행 규격](https://workspace.finos.org/reference/protocols/raw-rows)에 따라 같은 요청에 `raw=true`를 붙이면 국내·해외 비교의 공개 상품 설명과 검증 조건, 판정이 세 행으로 반환됩니다. 편입 종목 연구는 공시 종목별 방향·구간·순위를 보여 줍니다. 출시 후 연구는 공개된 출시 취지와 규칙, 경쟁 상품, 변경 이력과 성과 방향을 한 행으로 전달합니다. 팀의 전망, 오차, 분석 근거 ID는 모델에서 제외합니다. 모의 운용·출시 검토는 공개 상품과 규칙, 관측 여부, 유동성 점검 여부, 기준 ETF의 좌수 방향을 전달합니다. 월 순유입, 목표 순자산, 개별 비중, 예측 수치는 로컬에서만 계산합니다. 지수 설계·백테스트는 공개 상품명, 운용 방식, 선택한 규칙과 자료 한계만 한 행으로 전달합니다. 모델에는 성과와 저장된 아이디어가 전달되지 않습니다. **ACE ETF 간 비교**는 공시 자료를 한두 행으로 보여 줍니다. 기존 내부 조회용 JSON에 포함된 검토 건수와 메모는 이 응답에 넣지 않습니다.
- **접근 범위를 제한합니다.** 신상품 초안과 판단 이력을 포함한 나머지 위젯은 `disableRetrievalForCopilot: true`입니다. 비공개 환경에서는 모든 위젯에 적용합니다. [위젯을 지정하는 기능](https://workspace.finos.org/features/agent/ask-the-agent-about-a-dashboard)은 질문의 범위를 좁힙니다. 접근 권한은 연결 키와 서버에서도 확인해야 합니다.

### 첫 질문과 계정 연결

1. **전략 연구**에서 기준 ACE ETF를 고르고 오른쪽 Agent 패널을 엽니다. 입력창 아래의 이름을 눌러 **Codex**, **Claude**, **agy** 중 하나를 고릅니다. 이전 대화가 보이면 패널 위쪽 **+**를 눌러 새 대화를 엽니다.
2. **계정 상태**를 누르거나 입력합니다. 로그인한 서비스와 로그인이 필요한 서비스를 표시합니다. 상태 확인에는 모델을 쓰지 않습니다.
3. 로그인이 필요하면 **계정 연결**을 누르거나 입력하세요. 이 PC에서 선택한 CLI가 공식 인증 절차를 엽니다. 인증은 해당 서비스에서 직접 완료한 다음 **계정 상태**를 다시 확인하세요. 이미 연결된 계정으로는 다시 로그인하지 않습니다. 인증 창이 열리지 않으면 아래 로그인 명령을 같은 Windows 사용자로 실행하세요. 인증 코드, 비밀번호와 API 키는 채팅에 넣지 않습니다.
4. 추천 질문으로 신상품 설계, 반론과 기각 조건을 요청합니다. 위젯에서 상품을 바꾼 다음 다시 질문하세요. 응답 첫머리의 상품명과 기준일이 현재 위젯과 일치하는지 대조합니다. 같은 계정의 모델을 쓸 수 없으면 자동으로 다른 서비스에 보내지 않습니다.

| Agent | 공식 도구 | 직접 로그인 |
|---|---|---|
| Codex | [Codex CLI](https://developers.openai.com/codex/noninteractive/) | `codex login` |
| Claude | [Claude Code](https://code.claude.com/docs/en/cli-reference) | `claude auth login --claudeai` |
| agy | [Google Antigravity CLI](https://antigravity.google/docs/install/?tab=cli) | `& "$env:LOCALAPPDATA\agy\bin\agy.exe" login` |

**질문에는 공개 자료만 입력하세요.** 선택한 서비스에 현재 질문과 공개 상품 자료를 보냅니다. 종목 연구에서는 허용된 회계기와 비교 자료일, EPS 변화 방향, 예상 PER 구간과 위험 기여 순위도 전달합니다. 이전 대화와 첨부 파일, 판단 이력은 모델에 전달하지 않습니다. 내부 기록 ID나 인증 정보 등 일부 형식은 전송 전에 차단하지만 일반 문장에 담긴 비공개 내용까지 판별할 수는 없습니다.

이 PC는 개인용 공개 파일럿입니다. 연결 키와 CLI 계정은 공유하지 마세요. 질문은 선택한 서비스의 이용 한도와 데이터 처리 조건을 따릅니다. FINOS 대화와 운용역 판단은 별도로 관리합니다.

상품을 바꾼 뒤 이름과 기준일을 확인하세요. Agent는 등록된 Research 화면과 최근에 표시한 ETF를 대조합니다. 선택을 확인할 수 없으면 [대시보드 등록](#통합-리서치-연결)을 확인한 뒤 **전략 연구**를 새로고침하세요. 계정 상태와 모델 설정은 화면 등록 전에도 확인할 수 있습니다.

두 공시의 기준일이 다르거나 상위 세 항목의 합계를 확인할 수 없으면 비중 비교를 보류합니다. AI 초안이 검토 기준에 맞지 않으면 해당 초안을 제외합니다. 확인한 수치와 검토 상태는 Tuna Farm이 계산하고 표시합니다. AI는 출시나 거래를 승인할 수 없습니다.

### 모델과 추론 강도

입력창 아래에서 서비스를 고른 뒤 **Agent settings**를 여세요. **모델 설정**을 입력하면 현재 선택값을 이 PC에서 확인합니다. 서비스마다 설정을 따로 적용하며 CLI의 개인 설정은 바꾸지 않습니다.

| 서비스 | 선택할 수 있는 모델 | 추론 강도 | Fast |
|---|---|---|---|
| Codex | GPT-6.3 Astra | 낮음부터 최대까지 5단계 | [선택 가능](https://developers.openai.com/codex/speed/) |
| Claude | Opus 5.5, Sonnet 5.5 | 낮음부터 최대까지 5단계 | [Opus 5.5 전용](https://code.claude.com/docs/en/fast-mode) |
| agy | Gemini Neon, Helium, Hydrogen | 낮음부터 매우 높음까지 4단계 | [별도 옵션 없음](https://antigravity.google/docs/cli/headless/#select-a-model-effort-or-agent) |
| agy | Gemini Carbon, Claude Opus 5.5, Sonnet 5.5 | 낮음부터 높음까지 3단계 | 별도 옵션 없음 |

**CLI 기본 모델**을 선택하면 해당 서비스가 모델을 정합니다. agy에서 강도를 바꾸려면 먼저 모델을 고르세요. 모델만 지정하면 보통으로 요청합니다. Fast는 처음에 꺼져 있습니다. 계정에 따라 사용량이나 비용이 늘어날 수 있습니다. 지원하지 않는 조합은 전송 전에 안내합니다.

이 PC에서 Codex CLI 0.177.4와 0.180.0-alpha.5.1, Claude Code 2.1.358, agy 1.6.4를 확인했습니다. Claude Code는 아래 명령으로 설치한 프로젝트 전용 실행 파일을 먼저 사용합니다. 없으면 사용자 홈의 `.local/bin/claude.exe`를 사용합니다.

~~~powershell
npm install --prefix ./runs/checks/claude-runtime --no-audit --no-fund --save-exact @anthropic-ai/claude-code@2.1.358
~~~

Codex는 설치된 실행 파일이 지원하면 `--effort`와 `--service-tier`를 사용합니다. 이전 버전에는 같은 설정을 `-c`로 전달합니다. **모델 설정**에 표시되는 Fast는 요청값입니다. 실제 처리 등급은 응답 시간만으로 판단할 수 없습니다.

### 새 PC에 Agent 등록하기

이 PC에는 등록을 마쳤습니다. 새 PC에서는 필요한 공식 CLI를 설치하고 개인용 리서치 서버를 `--local --agent`로 시작하세요. [FINOS의 사용자 지정 Agent](https://workspace.finos.org/tutorials/agents/build-your-own-agent)를 등록할 때 주소는 `http://localhost:7799`, 인증 헤더 이름은 `X-API-KEY`, 값은 `runs/research/finos-agent.key` 파일의 내용입니다. 위젯 연결의 관리자 키와 구분하세요. 연결 하나로 세 Agent가 등록됩니다. 위젯용 주소는 여전히 `http://localhost:7798`입니다.

웹 설정에서 `AI_COPILOT_ENABLED`를 켜고 별도 모델 API 키가 필요한 기본 Agent와 채팅 외 자동 AI 기능은 껐습니다. 이 버전의 기본 Agent 주소인 7777과 사용자 지정 Agent 주소를 분리해야 FINOS API가 인증을 중계합니다. [Agent 요청 규격](https://workspace.finos.org/reference/protocols/agent-query)에 따라 위젯의 현재 선택값으로 서버가 공개 자료를 다시 조회합니다. 위젯에서 보낸 임의의 URL이나 본문은 사용하지 않습니다.

AI 없이 쓰려면 개인용 리서치 서버를 종료한 뒤 아래 명령에서 `--agent`를 빼고 실행하세요. 비공개 환경이나 `--team-keys`와 함께 이 개인용 Agent를 켤 수 없습니다.

<a id="openbb와-기존-도구를-위한-선택-연결"></a>

## 통합 조회와 OpenBB 연결

[통합 리서치 연결](#통합-리서치-연결) 하나로 공시, 리밸런싱 사례와 시세를 조회합니다. [출시 상품 관리](../../Tuna%20Farm%20Review.cmd)를 열고 아래 탭을 고르세요.

| 자료 | 출시 상품 관리 탭 | 확인할 내용 |
|---|---|---|
| <a id="ace-공시-연결"></a>[ACE 공시](../../docs/ace-pilot.md#run-the-public-pilot) | 상품 분석 | 공시일, 보유 내역, 설정 바스켓과 NAV |
| <a id="리밸런싱-연결"></a>[리밸런싱](../../docs/rebalance.md#start-with-the-decision) | 리밸런싱 | 선택한 ETF, 검토 단계와 모의 사례 |
| <a id="과거-시세-연결"></a>[과거 시세](../../docs/history.md#finos-workspace) | 시장·전략 비교, 종목 이슈 | 거래량과 자료 품질, 종목별 상세 시세 |

연결만 확인하려면 FINOS의 **Connections**에서 **Tuna Farm Research**(`http://localhost:7798`)를 선택하고 **Test**를 누르세요.

[OpenBB Python 확장](../openbb-tuna-farm/README.md)도 같은 서버를 사용합니다. 공개 자료 조회용 `TUNA_FARM_RESEARCH_READER_KEY`에는 `runs/research/finos-reader.key`의 값을 설정하세요. FINOS 담당자 키와 구분하고, 화면과 대조할 때는 같은 공시 실행 ID(`run_id`)와 시세 검증 ID(`audit_id`)를 사용하세요.

## 시작과 종료

실행 파일은 Workspace와 통합 리서치 서버를 함께 시작합니다. 시세 검증 자료의 위치를 직접 지정하려면 저장소 루트의 PowerShell에서 다음 명령으로 실행하세요. 기본 경로 `runs/history`를 쓸 때는 `--history runs/history`를 생략해도 됩니다.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
python integrations/finos/local.py
python -B -m tuna_farm research --local --workflow --history runs/history --port 7798 --open
~~~

통합 리서치 서버는 실행한 창에서 Ctrl+C를 눌러 종료합니다. Workspace 컨테이너는 다음 명령으로 따로 중지합니다. 계정과 대시보드는 남습니다.

```powershell
docker compose -p tuna-farm-finos-check --project-directory runs/checks/finos -f integrations/finos/compose.yaml stop
```

## 보관과 복구

`runs/checks/finos/`에는 로그인 정보와 서비스 인증 정보가 평문으로 저장됩니다. Git이나 공유 폴더에 올리지 마세요. 계정과 대시보드를 담은 SQLite 파일은 Docker 볼륨 `tuna-farm-finos-check_storage`에 있습니다. 복구할 때는 설정 폴더와 볼륨을 함께 복원하세요. 둘 중 하나가 없으면 시작 스크립트가 기존 환경을 초기화하지 않고 중단합니다.

ETF 데모의 분석 결과와 매니저 메모는 별도로 `runs/openbb-demo/`에 저장됩니다. 데모에서는 로컬 관리자 계정 하나만 사용합니다. 실제 운용 자료와 팀 계정은 승인된 별도 환경에서 관리하세요.

## 네트워크와 버전별 설정

- 웹은 `127.0.0.1:3000`, API는 `127.0.0.1:8000`에서만 접속할 수 있습니다. Valkey 포트는 호스트에 공개하지 않습니다. 개인용 Agent는 127.0.0.1의 7799 포트를 사용합니다. MCP 보조 화면, HTML 위젯의 JavaScript 실행과 추가 사용자 등록은 꺼져 있습니다.
- [Compose 설정](compose.yaml)은 [FINOS Workspace v0.1.0-alpha.1](https://github.com/finos-labs/finos-workspace/releases/tag/v0.1.0-alpha.1)의 웹·백엔드 이미지와 Valkey 이미지를 다이제스트로 고정합니다. 구성은 [공식 빠른 시작 가이드](https://workspace.finos.org/quick-start)와 [SQLite 예제](https://github.com/finos-labs/finos-workspace/blob/v0.1.0-alpha.1/backend-api/docker-compose-local-dev-sqlite.yml)를 따릅니다.
- 이 버전은 [SQLite 연결을 하나로 제한](https://github.com/finos-labs/finos-workspace/blob/v0.1.0-alpha.1/backend-api/backend/utilities/config.py#L98-L148)합니다. 로그인 후 새로고침하면 `/app/session`이 두 번째 연결을 기다리며 멈추는 현상이 있었습니다. 로컬 API 컨테이너는 시작할 때 설정 파일의 해시를 확인한 뒤 최대 3개의 추가 연결을 허용합니다. 변경은 컨테이너 내부에만 적용하며 원본 이미지와 DB 구조는 유지합니다. 버전을 바꾸면 이 설정을 다시 검증하세요.
