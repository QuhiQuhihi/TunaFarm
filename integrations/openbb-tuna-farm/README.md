# OpenBB Python에서 Tuna Farm ETF 사용하기

[OpenBB Python V5 라우터 확장](https://docs.openbb.co/python/extensions/openbb-core/)을 설치하면 `obb.tuna_farm`으로 FINOS와 같은 과거 시세 검증 결과, ETF 거래량과 종목별 관측치를 조회할 수 있습니다. 펀드별 분석 결과와 매니저 메모 조회, 초안 저장도 지원합니다. [Tuna Farm 로컬 커넥터](../../README.md)가 분석과 기록을 맡습니다.

## 설치와 테스트

저장소 루트에서 PowerShell과 `uv`를 사용합니다. 첫 설치에는 인터넷 연결이 필요합니다. 전용 가상환경이 이미 있으면 첫 줄을 건너뛰세요.

~~~powershell
uv venv --python 3.12.13 runs/checks/obb-verify
$python = "./runs/checks/obb-verify/Scripts/python.exe"
$env:PYTHONUTF8 = "1"
$wheel = uv run --locked --python 3.12.13 --script integrations/openbb-tuna-farm/build_openbb_core.py
if ($LASTEXITCODE -ne 0) { throw "OpenBB 패키지를 검증하지 못했습니다." }
uv pip install --python $python $wheel ./integrations/openbb-tuna-farm
if ($LASTEXITCODE -ne 0) { throw "OpenBB 설치에 실패했습니다." }
uv pip check --python $python
if ($LASTEXITCODE -ne 0) { throw "패키지 버전이 호환되지 않습니다." }
& $python -W error::DeprecationWarning -m unittest discover -s integrations/openbb-tuna-farm/tests -v
~~~

공식 [OpenBB Core 2.0.1](https://pypi.org/project/openbb-core/2.0.1/)은 `aiohttp.ClientSession`을 상속해 불러올 때 경고가 발생합니다. [로컬 빌드](build_openbb_core.py)는 임시 폴더에서 세션을 직접 생성해 사용하는 `2.0.1+tunafarm.1`을 만듭니다. `aiohttp`는 3.14.5로 고정합니다. 원본과 빌드 결과의 SHA-256을 확인하고, 재설치할 때는 `runs/checks/obb-wheels`에 저장한 파일을 다시 검증해 사용합니다.

테스트는 임시 홈 디렉터리에 별도 SQLite 파일을 만들고 임의의 로컬 포트에서 합성 자료와 테스트용 키를 사용합니다. 기존 분석 기록과 데모 서버에는 쓰지 않습니다. 확장을 업그레이드한 뒤에는 Python을 새로 시작하세요.

## Research에서 시세·펀드·리밸런싱 조회

0.5.0부터 아래 8개 명령은 [Tuna Farm Research](../../README.md)의 공개 자료를 조회합니다. 기본 주소는 `http://127.0.0.1:7798`입니다. 로컬 파일럿을 실행한 뒤 별도 PowerShell 창에서 조회 전용 키를 불러오고 Python을 시작하세요.

~~~powershell
$env:TUNA_FARM_RESEARCH_READER_KEY = (Get-Content -Raw -LiteralPath ./runs/research/finos-reader.key -ErrorAction Stop).Trim()
./runs/checks/obb-verify/Scripts/python.exe
~~~

담당자 키나 기존 서비스의 키를 대신 설정하지 마세요. 인증에 실패하면 다른 주소나 키로 재시도하지 않습니다.

## ACE 리밸런싱 점검

~~~python
from openbb import obb

obb.user.preferences.metadata = False
desk = obb.tuna_farm
evidence = desk.rebalance_evidence("446770").results
forecast = desk.rebalance_stage("446770").results
post = desk.rebalance_stage("446770", stage="post").results
assert forecast["case_id"] == post["case_id"]
assert forecast["run_id"] != post["run_id"]
assert forecast["data_kind"] == post["data_kind"]
~~~

`rebalance_evidence`의 `run_id`는 조회 기준이 된 ACE 자료의 실행 ID입니다. 과거 공시 자료는 사후 확인에 사용하세요. 이 자료만으로 실제 주문이나 체결을 확인할 수 없습니다.

`rebalance_stage`는 지정한 단계의 `case_id`, `run_id`, `data_kind`, `result`를 반환합니다. 같은 사건의 예측 `forecast`, 발표 `announcement`, 실행 `implementation`, 사후 점검 `post`를 구분합니다. 지수 이벤트가 없는 운용 점검에는 `monitor`를 사용하세요. 기본 단계는 `forecast`입니다. `synthetic`은 모의 분석입니다. 액티브 ETF의 목표 비중은 매니저가 명시한 경우에만 사용합니다.

## 읽기 전용 펀드 모니터

요약에서 확인한 `run_id`로 구성 종목과 기준가격을 같은 시점에 맞춥니다.

~~~python
from openbb import obb

obb.user.preferences.metadata = False
desk = obb.tuna_farm
summary = desk.fund_summary().results
run = summary["run_id"]
positions = desk.fund_positions(fund_id="483320", run_id=run).results
nav = desk.fund_nav(fund_id="446770", run_id=run).results
assert positions["run_id"] == nav["run_id"] == run
~~~

`summary["funds"]`에서 조회 가능한 펀드를 확인합니다. `run_id`를 생략하면 현재 등록된 실행을 읽습니다. 설정 바스켓과 실제 보유 내역을 구분하고 미확인 비중과 현금을 0으로 대체하지 마세요.

## FINOS와 같은 과거 시세 조회

[시세 검증 자료](../../docs/history.md)를 조회합니다. 데모 커넥터는 과거 시세를 제공하지 않습니다.

~~~python
from openbb import obb

obb.user.preferences.metadata = False
desk = obb.tuna_farm
quality = desk.history_quality(issue="gap").results
audit = quality["audit_id"]
market = desk.history_market(
    market="KR", date="2026-12-24", filter="attention", audit_id=audit
).results
security = desk.history_security(
    listing="3011", date="2026-12-24", audit_id=audit
).results
assert quality["snapshot_id"] == market["snapshot_id"] == security["snapshot_id"]
~~~

예시는 2026년 12월 24일 자료를 사용합니다. `date`를 생략하면 해당 시장의 마지막 거래일을 사용합니다. FINOS에서 본 자료를 재현하려면 첫 조회부터 화면에 표시된 `audit_id`를 지정하세요. 세 명령의 `.results`는 각각 하나의 사전입니다. `status`, `warnings`, `updated_utc`와 `snapshot_id`를 확인하고 빈 값은 미확인으로 유지하세요.

| 명령 | 조회 조건 |
|---|---|
| `history_quality` | `issue`는 거래일 누락 `gap`, 시세 미보유 `unpriced`, 수정 자료 누락 `adjustment`, 분배금 충돌 `etf_cash` 또는 배당금 충돌 `stock_cash`입니다. `page`는 1부터 시작합니다. |
| `history_market` | `market`은 `KR` 또는 `US`입니다. `filter`의 기본값은 `attention`이며 `all`, `unresolved`, `review`, `zero`, `high`, `low`, `ok`를 지원합니다. `search`와 `page`로 결과를 좁힐 수 있습니다. |
| `history_security` | `listing`에 상장 ID 또는 `005930.XKRX` 같은 거래소 포함 식별자를 문자열로 입력합니다. |

<details>
<summary>기존 서버의 포트와 조회 키</summary>

해당 명령에 기존 `port`를 명시하세요. 예를 들어 `desk.fund_summary(port=7794)`는 기존 펀드 조회 키만 사용합니다. 별도로 지정한 사용자 포트도 명령별 기존 키를 사용합니다.

| 조회 대상 | 기존 포트 | 키 환경 변수 |
|---|---|---|
| 과거 시세 | `7793` | `TUNA_FARM_OPENBB_KEY` |
| 펀드 모니터 | `7794` | `TUNA_FARM_FUNDS_KEY` |
| 리밸런싱 | `7796` | `TUNA_FARM_REBALANCE_KEY` |

</details>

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
with draft(
    fund_id="KR-A100",
    run_id="demo-active-v1",
    source_refs=["active-attribution-v1"],
    finding="초과수익률은 119bp다. 기초 비중 차이로 설명한 기여도는 125.8bp로, 잔차는 −6.8bp다.",
    hypothesis="기간 중 보유 비중 변화가 잔차에 영향을 줬을 수 있다.",
    counterargument="기준가격에 반영한 운용 비용도 잔차를 설명할 수 있다.",
    next_check="일별 보유 내역과 기준가격에 반영된 비용을 대조한다.",
):
    receipt = obb.tuna_farm.submit(port=port).results

with draft(
    fund_id="KR-A100",
    run_id="demo-active-v1",
    session_id="desk-review",
    turn_id="t1",
    evidence_id="e1",
):
    r1_receipt = obb.tuna_farm.submit(port=port).results
~~~

## 키와 기록 관리

확장은 `127.0.0.1`에만 연결하며 프록시나 리디렉션을 사용하지 않습니다. 분석표·저널·초안 저장 명령은 기존 포트 `7789`를 기본으로 사용하며 Research 포트 `7798`로는 전송할 수 없습니다. [담당자별 키를 쓰는 연결](../../docs/agent-journal.md)에서는 별도 Python 프로세스의 `TUNA_FARM_OPENBB_KEY`에 본인 키 하나만 설정하세요.

초안 본문과 Trading-R1 참조는 OpenBB 명령 인자로 전달하지 않습니다. 명령 로깅이나 출력 콜백이 켜진 세션에서는 확장이 요청을 차단합니다. Python 콘솔이나 노트북에는 입출력 기록이 남을 수 있습니다. 실제 자료는 승인된 전용 환경에서만 다루고, 민감한 본문이나 키를 화면과 노트북에 남기지 마세요.
