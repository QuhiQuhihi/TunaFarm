# FINOS Workspace 로컬 환경

[Tuna Farm Research](../../Tuna%20Farm%20Research.cmd)에서 신상품 제안을 연구하고, [Tuna Farm Review](../../Tuna%20Farm%20Review.cmd)에서 출시한 ACE ETF를 점검하고 판단을 기록합니다.

## 통합 리서치 연결

**첫 설치**에는 Windows PC, Python 3.12, Docker Desktop과 Docker Compose v2.24 이상이 필요합니다. Linux 컨테이너를 선택하세요. 처음 실행하면 Docker Hub에서 공개 이미지를 내려받습니다.

1. [시세 검증](../../docs/history.md#run-the-checks), [ACE 공시 등록](../../docs/ace-pilot.md#run-the-public-pilot), [리밸런싱 자료 등록](../../docs/rebalance.md#로컬-파일럿-준비하기)을 마칩니다. 이 단계에서는 각 자료를 등록하는 명령만 실행합니다.
2. [Tuna Farm Research.cmd](../../Tuna%20Farm%20Research.cmd)를 실행합니다. **Connections → Connect Backend**에서 이름은 `Tuna Farm Research`, 주소는 `http://localhost:7798`로 설정합니다.
3. **Add Authentication**에서 `X-API-KEY` 헤더에 `%LOCALAPPDATA%\Tuna Farm\Research\workspace\workspace-manager.key`의 값을 입력합니다. 이 키는 개인별로 관리합니다. URL이나 명령줄, Git에 넣지 마세요.
4. **My Dashboards**에 없는 화면만 **Add → Apps**에서 한 번씩 추가합니다.
5. 각 대시보드 주소에서 앱 UUID만 복사합니다. 신상품 개발은 `runs/research/finos-app.id`, 출시 상품 관리는 `runs/research/finos-review.id`에 저장합니다.

## 통합 조회와 OpenBB 연결

[통합 리서치 연결](#통합-리서치-연결) 하나로 공시, 리밸런싱 사례와 시세를 조회합니다. [출시 상품 관리](../../Tuna%20Farm%20Review.cmd)를 열고 아래 탭을 고르세요.

| 자료 | 출시 상품 관리 탭 | 확인할 내용 |
|---|---|---|
| <a id="ace-공시-연결"></a>[ACE 공시](../../docs/ace-pilot.md#run-the-public-pilot) | 상품 분석 | 공시일, 보유 내역, 설정 바스켓과 NAV |
| <a id="리밸런싱-연결"></a>[리밸런싱](../../docs/rebalance.md#start-with-the-decision) | 리밸런싱 | 선택한 ETF, 검토 단계와 모의 사례 |
| <a id="과거-시세-연결"></a>[과거 시세](../../docs/history.md#finos-workspace) | 시장·전략 비교, 종목 이슈 | 거래량과 자료 품질, 종목별 상세 시세 |

연결만 확인하려면 FINOS의 **Connections**에서 **Tuna Farm Research**(`http://localhost:7798`)를 선택하고 **Test**를 누르세요.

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

- 웹은 `127.0.0.1:3000`, API는 `127.0.0.1:8000`에서만 접속할 수 있습니다. Valkey 포트는 호스트에 공개하지 않습니다. AI Copilot, MCP 보조 화면, HTML 위젯의 JavaScript 실행과 추가 사용자 등록은 꺼져 있습니다.
- [Compose 설정](compose.yaml)은 [FINOS Workspace v0.1.0-alpha.1](https://github.com/finos-labs/finos-workspace/releases/tag/v0.1.0-alpha.1)의 웹·백엔드 이미지와 Valkey 이미지를 다이제스트로 고정합니다. 구성은 [공식 빠른 시작 가이드](https://workspace.finos.org/quick-start)와 [SQLite 예제](https://github.com/finos-labs/finos-workspace/blob/v0.1.0-alpha.1/backend-api/docker-compose-local-dev-sqlite.yml)를 따릅니다.
- 이 버전은 [SQLite 연결을 하나로 제한](https://github.com/finos-labs/finos-workspace/blob/v0.1.0-alpha.1/backend-api/backend/utilities/config.py#L98-L148)합니다. 로그인 후 새로고침하면 `/app/session`이 두 번째 연결을 기다리며 멈추는 현상이 있었습니다. 로컬 API 컨테이너는 시작할 때 설정 파일의 해시를 확인한 뒤 최대 3개의 추가 연결을 허용합니다. 변경은 컨테이너 내부에만 적용하며 원본 이미지와 DB 구조는 유지합니다. 버전을 바꾸면 이 설정을 다시 검증하세요.
