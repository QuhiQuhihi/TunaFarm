# FINOS Workspace 로컬 데모

Windows PC 한 대에서 합성 ETF 자료로 대시보드를 시험합니다. Python 3.12와 Docker Desktop, Docker Compose v2.24 이상이 필요합니다. Docker Desktop에서 Linux 컨테이너를 선택하세요. 처음 실행하면 Docker Hub에서 공개 이미지를 내려받습니다.

## 시작과 종료

대시보드와 ETF 커넥터를 함께 시작하려면 저장소 루트에서 [Tuna Farm.cmd](../../Tuna%20Farm.cmd)를 실행하세요. [FINOS Workspace](http://localhost:3000/app)에 로그인할 때는 `runs/checks/finos/test-login.json`에 있는 이메일과 비밀번호를 사용합니다. 처음 연결하는 방법은 [프로젝트 안내](../../README.md)를 참고하세요.

Workspace만 시작하려면 저장소 루트에서 PowerShell로 다음 명령을 실행합니다. 기존 계정과 대시보드를 그대로 사용하며, 서비스가 이미 실행 중이면 상태를 확인합니다.

```powershell
python integrations/finos/local.py
```

ETF 커넥터는 실행한 창에서 Ctrl+C를 눌러 종료합니다. Workspace 컨테이너는 다음 명령으로 따로 중지합니다. 계정과 대시보드는 남습니다.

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
