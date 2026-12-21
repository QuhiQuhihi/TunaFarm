# OpenBB Python에서 Tuna Farm ETF 사용하기

[OpenBB Python V5 라우터 확장](https://docs.openbb.co/python/extensions/openbb-core/)을 설치하면 `obb.tuna_farm`로 패시브·액티브 ETF의 분석 결과와 매니저 메모를 조회하고 새 초안을 저장할 수 있습니다. [Tuna Farm 로컬 커넥터](../../README.md)가 분석과 기록을 맡습니다. Workspace 계정이나 외부 데이터 공급자는 필요 없습니다.

## 설치와 테스트

저장소 루트에서 PowerShell과 `uv`를 사용합니다. 아래 명령은 Python 3.12.13과 `openbb-core` 2.0.1로 검증했습니다. 가상환경이 이미 있으면 첫 줄은 건너뛰세요.

~~~powershell
uv venv --python 3.12 runs/checks/obb-verify
uv pip install --python runs/checks/obb-verify/Scripts/python.exe ./integrations/openbb-tuna-farm
$env:PYTHONUTF8 = "1"
./runs/checks/obb-verify/Scripts/python.exe -m unittest discover -s integrations/openbb-tuna-farm/tests -v
~~~

테스트는 임시 홈 디렉터리에 별도 SQLite 파일을 만들고 임의의 로컬 포트에서 합성 자료와 테스트용 키를 사용합니다. 기존 분석 기록과 데모 서버에는 쓰지 않습니다.

## 데모 커넥터에 연결하기

[FINOS 데모](../finos/README.md)를 실행 중이면 해당 커넥터를 그대로 사용할 수 있습니다. 이 경우 아래 Python 예시에서 `port = 7791`로 바꾸세요.

OpenBB 전용 데모를 사용하려면 저장소 루트에서 다음 명령을 실행하고 창을 열어 두세요. 기본 포트는 `7789`입니다.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
python -m tuna_farm openbb --demo
~~~

새 PowerShell 창에서 저장소 루트로 이동해 가상환경의 Python을 실행합니다. 데모에서는 `TUNA_FARM_OPENBB_KEY`를 비워 두세요.

~~~powershell
$env:PYTHONUTF8 = "1"
./runs/checks/obb-verify/Scripts/python.exe
~~~

## 분석 결과와 메모 조회

~~~python
from openbb import obb
from openbb_tuna_farm import draft

port = 7789
obb.user.preferences.metadata = False
summary = obb.tuna_farm.table("KR-A100", port=port).results
positions = obb.tuna_farm.table("KR-A100", view="holdings", port=port).results
changes = obb.tuna_farm.table("KR-P100", view="rebalance", port=port).results
notes = obb.tuna_farm.journal("KR-A100", owner="demo-manager", port=port).results
~~~

`table`은 커넥터에 불러온 실행 중 분석 기준 시각이 가장 최근인 실행의 요약표를 반환합니다. `view`에는 기본값 `summary` 외에 `holdings`, `sectors`, `performance`, `attribution`, `etf`, `rebalance`, `market`, `execution`을 지정할 수 있습니다.

`journal`은 같은 ETF와 자료 구분에 속한 과거 메모도 조회합니다. `owner`를 생략하면 모든 담당자의 메모가 보입니다. 두 명령 모두 `run_id`로 특정 실행을 선택할 수 있습니다.

## 검토할 초안 저장

다음 코드는 데모 DB에 직접 작성한 메모 한 건과 Trading-R1의 완료된 응답 한 건을 저장합니다. `submit`은 `with draft(...)` 블록 안에서만 작동합니다. 반환값의 `added`가 `True`이면 새로 저장한 메모이고, `False`이면 이미 같은 메모가 있습니다.

~~~python
with draft(fund_id="KR-A100", run_id="demo-active-v1",
           source_refs=["active-attribution-v1"],
           finding="초과수익률은 119bp다. 기초 비중 차이로 설명한 기여도는 125.8bp로, 잔차는 −6.8bp다.",
           hypothesis="기간 중 보유 비중 변화가 잔차에 영향을 줬을 수 있다.",
           counterargument="기준가격에 반영한 운용 비용도 잔차를 설명할 수 있다.",
           next_check="일별 보유 내역과 기준가격에 반영된 비용을 대조한다."):
    receipt = obb.tuna_farm.submit(port=port).results

with draft(fund_id="KR-A100", run_id="demo-active-v1",
           session_id="desk-review", turn_id="t1", evidence_id="e1"):
    r1_receipt = obb.tuna_farm.submit(port=port).results
~~~

## 키와 기록 관리

확장은 `127.0.0.1`에만 연결하며 프록시나 리디렉션을 사용하지 않습니다. [담당자별 키를 쓰는 연결](../../docs/agent-journal.md)에서는 승인된 방법으로 Python 프로세스의 `TUNA_FARM_OPENBB_KEY` 환경 변수에 본인 키 하나만 설정하세요. `port`는 해당 커넥터의 포트에 맞춥니다.

초안 본문과 Trading-R1 참조는 OpenBB 명령 인자로 전달하지 않습니다. 명령 로깅이나 출력 콜백이 켜진 세션에서는 확장이 요청을 차단합니다. Python 콘솔이나 노트북에는 입출력 기록이 남을 수 있습니다. 실제 자료는 승인된 전용 환경에서만 다루고, 민감한 본문이나 키를 화면과 노트북에 남기지 마세요.
