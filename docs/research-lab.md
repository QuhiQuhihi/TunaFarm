# 지수 연구 기록과 모의 운용 CLI

연구 초안 · 검토 대기 · [FINOS Workspace](../README.md) · [후보 생성과 계산](index-engine.md) · [통계 해석](research-statistics.md) · [출시 시점 검토](launch-research.md)

이 실습에서는 **출시 시점 판단을 보류합니다.** 발행사 6곳에 같은 비중으로 투자하는 합성 전략은 후보 선정에 쓰지 않은 검증 구간에서 모지수를 앞섰습니다. 하지만 이후 35개 모의 운용 구간에서는 모지수에 3.87%p 뒤졌습니다. 수요를 추정할 유사 상품의 출시 이력도 없습니다. 운용 담당자는 비용과 팩터 노출을, 상품 담당자는 청산 상품까지 포함한 비교 표본을 확인해야 합니다.

저장소 루트에서 PowerShell을 열고 아래 명령을 **같은 세션에서 순서대로** 실행하세요. Python 표준 라이브러리와 [합성 자료 생성기](../src/tuna_farm/lab_demo.py)만 사용하므로 실제 운용 DB나 인증 정보, 모델 키, 시세 연결이 필요 없습니다. 공급자 파일을 수정하거나 주문을 전송하지 않으며 자동 승인과 외부 배포도 지원하지 않습니다.

## 1. 실습 공간 준비

실행할 때마다 `runs/checks/guide-…` 아래에 요청 JSON, 모의 운용 입력 폴더, SQLite 기록과 보고서를 새로 만듭니다. 이후 명령에서 `@scope`는 여기서 정한 DB 경로와 자료 구분을 함께 전달합니다.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
$env:GUIDE = "runs/checks/guide-$([guid]::NewGuid().ToString('N'))"
$db = "$env:GUIDE/lab.sqlite"
$scope = @("--db", $db, "--data-kind", "synthetic")
New-Item -ItemType Directory -Path "$env:GUIDE/inbox" | Out-Null
Write-Output $env:GUIDE
~~~

미리 준비한 사례를 보려면 아래 명령도 실행하세요. `samples.sqlite`에 `sample-quality`, `sample-value`, `sample-momentum`이 생깁니다. 다음 단계에서 쓰는 `lab.sqlite`와는 별개입니다.

~~~powershell
python -B -m tuna_farm lab-demo --db "$env:GUIDE/samples.sqlite" | Out-Null
$demo = python -B -m tuna_farm lab-log --db "$env:GUIDE/samples.sqlite" --data-kind synthetic | ConvertFrom-Json
$demo | Format-Table experiment_id, owner | Out-Host
~~~

## 2. 아이디어와 학습 자료 등록

`lab`은 UTF-8 형식의 JSON 요청을 한 번에 하나씩 처리합니다. `study`는 가설, 반론, 다음 점검 사항과 학습 구간을 먼저 등록한 뒤 후보별 계산 결과를 기록합니다. 예제의 학습 기간은 2026년 3월 2일 16시부터 6월 30일 16시까지입니다. 한국 시각 기준으로 주말을 포함한 120개 일별 구간을 쓰고 연간 관측 횟수는 365회로 가정합니다.

**이 예제에서는 종료 코드 2가 정상입니다.** 후보 27개 중 하나는 발행사 4곳에 각각 최대 20%만 투자할 수 있어 100%를 채울 수 없습니다. 이 후보의 계산이 실패해도 다른 후보는 계속 계산합니다.

~~~powershell
@'
from pathlib import Path
from tuna_farm import lab_demo as d
import json, os

root = Path(os.environ["GUIDE"])
study = d.study("guide-01", "Quality", "quality", idea_id="guide-quality")
study["idea"]["family_id"] = "guide-quality"
(root / "study.json").write_text(json.dumps(study), encoding="utf-8")
'@ | python -B -

python -B -m tuna_farm lab "$env:GUIDE/study.json" @scope --owner guide-pm
Write-Output $LASTEXITCODE
$s = python -B -m tuna_farm lab-log @scope --experiment-id guide-01 | ConvertFrom-Json
$s.metrics | Select-Object attempted, failed, rejected, unique_scored, n_effective, pbo
$s.methods.'quality-6-equal-c30-b0-r1-a0'.summary
~~~

첫 실행에서 한도를 지킨 후보는 23개(`scored`), 한도를 넘어 탈락한 후보는 3개(`rejected`), 계산에 실패한 후보는 1개(`failed`)입니다. 탈락한 후보를 포함해 수익률을 계산한 26개를 모두 통계에 반영합니다.

유효 시행 수는 약 3.49입니다. 기본 DSR은 보류합니다. `dsr_small_n`은 소표본 참고치이고, `dsr_independent`는 각 시행이 독립이라고 가정한 값입니다. PBO 약 21.43%는 학습 자료를 나눠 검증했을 때 선택 구간 1위가 검증 구간에서 중간 순위 아래로 밀린 비율입니다.

### 직접 준비할 입력

| 항목 | 작성 기준 |
|---|---|
| `experiment_id`, `idea.idea_id`, `idea.family_id` | 각각 실험, 아이디어, 같은 선택 과정에서 비교한 아이디어 집단을 식별합니다. 비교군 ID의 기본값은 아이디어 ID입니다. ID는 영문이나 숫자로 시작하는 1~96자이며 영문, 숫자, 밑줄, 하이픈을 쓸 수 있습니다. |
| `idea` | `theme`, `hypothesis`, `counterargument`, `next_check`, `signal`과 함께 `benchmark_id`, `peer_id`, `currency`, `hedge_policy`, `basis`, `as_of`, `periods_per_year`, `data_kind`, `input_ref`, `aum`을 기록합니다. `signal`은 `quality`, `value`, `momentum` 중 하나입니다. |
| 비용과 제약 | `participation`은 거래대금 참여율, `cost_bps`는 편도 매매비용률입니다. 기본 가정은 각각 0.1과 10bp입니다. `limits`로 한도를 지정하면 근거 자료의 버전을 식별할 `limits_ref`도 넣습니다. 합성 수치는 실습용입니다. |
| `periods` | [구간과 종목별 필드](index-engine.md)를 따릅니다. 수익률과 비중은 소수로, 금액과 일평균 거래대금은 같은 통화 단위로 입력합니다. 시각은 UTC 오프셋을 포함한 ISO 8601 형식으로 적고 당시 이용할 수 있던 자료만 씁니다. |
| `methods` | 생략하면 후보 27개를 생성합니다. 직접 입력할 때는 규칙과 고유한 `method_id`를 갖춘 후보를 1~500개 넣습니다. 성과가 좋았던 후보만 추리면 선택 편향을 평가할 수 없습니다. |

사용을 허가받은 원본과 그 버전, 가정, 자료 이용 권한을 별도로 보존합니다. DB와 조회 결과에는 수익률, 보유 비중, 연구 메모가 포함될 수 있습니다. 실제 자료는 승인된 저장소에서만 다루고 Git이나 외부 서비스에 올리지 마세요.

### 비교군과 재실행

`--data-kind`는 아이디어에 적은 자료 구분과 일치해야 합니다. `synthetic`, `historical`, `live` 중 하나를 지정합니다. [연구 기록](../src/tuna_farm/lab_log.py)은 같은 DB 안에서도 자료 구분별로 조회·집계합니다. 다른 DB나 자료 구분에 기록한 실험은 자동으로 찾지 못합니다. `--owner`는 기록에 남길 담당자 ID입니다. 접근 권한은 따로 관리해야 합니다.

같은 자료 구분에서는 한 아이디어의 `family_id`를 바꿀 수 없습니다. 같은 선택 과정에서 비교한 아이디어를 한 비교군에 넣으세요. 구간별 입력 전체, 연간 관측 횟수, 수익률 기준, 통화, 헤지 정책, 모지수와 비교 ETF의 ID가 일치해야 합니다. 비교 기준이 다르거나 방법론 생성에 실패한 경우, 미완료 실험이 남은 경우에는 `metrics.blocked`와 `reason`을 확인합니다.

같은 규칙으로 같은 순초과수익률을 얻은 시행은 한 번만 셉니다. 계산에 실패하면 이력만 남기며 수익률을 임의로 채우지 않습니다. 계산을 마친 뒤 탈락한 시행은 통계에 포함합니다.

| 통계 | 비교군을 집계한 시점 |
|---|---|
| `statistics.metrics` | 처음 계산했을 때 |
| `freeze.metrics` | 방법론을 고정했을 때 |
| `metrics` | 지금 조회할 때 |
| `recalculated.metrics` | `recalculate`로 가장 최근에 다시 계산해 저장했을 때 |

같은 담당자가 같은 입력을 다시 처리해도 기록은 중복되지 않습니다. 연구 입력을 바꾸려면 새 `experiment_id`를 사용합니다. 이후 작업은 `request_id`로 식별합니다. 생략하면 요청 내용으로 ID를 생성합니다. 같은 ID로 입력이나 담당자를 바꿀 수 없습니다.

## 3. 탈락 사유를 기록하고 방법론 고정하기

예제에서는 기존 종목을 두 순위 더 유지하는 안을 제외합니다. 대신 사전에 정한 대로 발행사 6곳에 동일비중을 적용하고 버퍼를 0으로 고정합니다. `reject`와 `freeze`는 방법론을 고정하기 전 `scored` 상태인 후보에만 쓸 수 있습니다. 실제 연구에서는 판단 당시의 근거를 기록하세요.

~~~powershell
@'
from pathlib import Path
import json, os

for action, buffer, reason in [
    ("reject", 2, "Extra retention may dilute the quality exposure."),
    ("freeze", 0, "Predefined six-issuer equal weights without retention."),
]:
    req = dict(action=action, experiment_id="guide-01", request_id=action+"-1",
               method_id=f"quality-6-equal-c30-b{buffer}-r1-a0", reason=reason)
    Path(os.environ["GUIDE"], action+".json").write_text(json.dumps(req), encoding="utf-8")
'@ | python -B -

python -B -m tuna_farm lab "$env:GUIDE/reject.json" @scope --owner guide-pm
python -B -m tuna_farm lab "$env:GUIDE/freeze.json" @scope --owner guide-pm
~~~

`freeze`는 선택 이유와 당시 비교군 통계를 보존하고 나머지 `scored` 후보를 탈락으로 기록합니다. 고정한 방법론은 바꿀 수 없습니다.

새 가설은 별도 실험으로 등록합니다. 한 번 결과를 확인한 구간은 다시 미사용 구간으로 볼 수 없습니다. 같은 비교군의 앞선 검증 구간과 겹치면 `oos.reused`에 해당 실험 ID를 남기고 출시 시점의 순위를 보류합니다.

- 검증을 중단하려면 `action=retire`에 `experiment_id`, 고정한 `method_id`, 중단 사유 `reason`을 넣습니다. 출시 후보에서 제외한 뒤에도 수익률과 탈락 사유를 조회할 수 있습니다.
- 통계 버전이나 비교군이 달라졌다면 `action=recalculate`에 `experiment_id`, 새 `request_id`, `reason`을 넣습니다. 처음 계산한 통계와 방법론을 고정할 당시의 통계를 유지하면서 새 결과를 별도로 보존합니다.

## 4. 후보 선정에 쓰지 않은 구간에서 검증하기

표본 외 검증(`oos`)은 학습 종료 시점의 보유 상태에서 이어갑니다. 이 예제에서는 24개 구간을 검증합니다. 한 실험에서 검증 결과를 한 번 기록하면 다른 구간을 다시 선택할 수 없습니다.

~~~powershell
@'
from pathlib import Path
from tuna_farm import lab_demo as d
import json, os

oos = d.sample_step("guide-01", "oos", d.TRAIN, d.OOS)
Path(os.environ["GUIDE"], "oos.json").write_text(json.dumps(oos), encoding="utf-8")
'@ | python -B -

python -B -m tuna_farm lab "$env:GUIDE/oos.json" @scope --owner guide-pm
$s = python -B -m tuna_farm lab-log @scope --experiment-id guide-01 | ConvertFrom-Json
$s.oos.summary
$s.oos.violations
~~~

비용을 차감한 누적 수익률은 약 +1.19%, 모지수의 누적 수익률은 −3.34%입니다. `violations`에 위반 내역이 남으면 모의 운용을 시작할 수 없습니다. 기존 보유 종목 누락, 기간의 중복이나 공백, 직전 구간 결과의 공개 지연도 확인하세요.

## 5. 모의 운용 자료를 순서대로 추가하기

`forward`는 새 모의 포트폴리오를 설정하므로 첫 구간에 최초 매입과 거래비용을 반영합니다. 다음 구간부터는 직전 모의 포트폴리오를 이어갑니다. 아래 예제에서는 합성 자료 35개 구간을 10개와 25개로 나눠 처리합니다.

~~~powershell
@'
from pathlib import Path
from tuna_farm import lab_demo as d
import json, os

start = d.TRAIN + d.OOS
for i, count in enumerate([10, 25], 1):
    req = d.sample_step("guide-01", "forward", start, count)
    req["request_id"] = f"paper-{i}"
    Path(os.environ["GUIDE"], "inbox", f"{i:03}.json").write_text(
        json.dumps(req), encoding="utf-8")
    start += count
'@ | python -B -

python -B -m tuna_farm lab-watch "$env:GUIDE/inbox" @scope --owner guide-pm --interval 0
$s = python -B -m tuna_farm lab-log @scope --experiment-id guide-01 | ConvertFrom-Json
$s.forward.summary | Select-Object n, from, to, net, benchmark, peer, simple, stress_days
$s.forward.violations
~~~

`lab-watch`는 지정한 폴더 바로 아래의 `*.json`을 파일명순으로 읽습니다. 작성이 끝난 `forward` 요청만 넣고 파일명 앞에 일련번호를 붙이세요. 명령을 실행해도 입력 파일은 이동하거나 삭제되지 않습니다. 어느 실험에서 오류가 나면 그 회차에는 같은 실험의 후속 파일을 처리하지 않습니다.

`--interval 0`은 폴더를 한 번 확인하고 종료합니다. 양의 정수로 확인 간격을 초 단위로 지정할 수 있습니다. 반복 실행은 Ctrl+C로 종료합니다. 시세를 직접 가져오지 않으므로 자료 공급자가 완성된 입력 파일을 제공해야 합니다.

| 자료 구분 | 모의 운용 조건 |
|---|---|
| `live` | 담당자가 표본 외 검증 결과와 제약을 확인한 뒤 직접 시작합니다. 첫 구간은 표본 외 검증 종료 시각과 그 결과를 DB에 기록한 시각 중 더 늦은 시각부터 시작할 수 있습니다. 과거 자료를 뒤늦게 넣어 전진 검증 기록을 채울 수 없습니다. |
| `historical` | 과거의 표본 외 검증 이후 구간을 재현할 수 있습니다. 출시 시점 판단은 `hold`로 보류합니다. |
| `synthetic` | 합성 자료를 재생할 때만 씁니다. |

`historical`과 `live`에서는 미래의 기준 시각을 허용하지 않습니다.

아래 명령으로 같은 두 입력을 다시 처리하면 `replayed`로 표시됩니다. 같은 DB를 `historical`로 조회하면 빈 목록이 나옵니다.

~~~powershell
python -B -m tuna_farm lab-watch "$env:GUIDE/inbox" @scope --owner guide-pm --interval 0
python -B -m tuna_farm lab-log --db $db --data-kind historical --experiment-id guide-01
~~~

## 6. 출시 시나리오를 비교하고 독립 검토 의견 남기기

`assess`에는 검토 기준 시각, 당시 시장 관측값, 출시 연기에 따른 가정, 비교 상품의 출시 이력과 버전 참조를 넣습니다. 예제에서는 즉시 출시와 3개월 연기를 비교합니다. 근거가 부족할 때 어떤 결과가 나오는지 확인하도록 `history=[]`로 둡니다.

~~~powershell
@'
from pathlib import Path
from tuna_farm import lab_demo as d
import json, os

cutoff = d.close(d.TRAIN + d.OOS + 35)
req = dict(action="assess", experiment_id="guide-01", request_id="assess-1",
           as_of=cutoff, market=d.market(cutoff), history=[], history_ref="empty-demo")
Path(os.environ["GUIDE"], "assess.json").write_text(json.dumps(req), encoding="utf-8")
'@ | python -B -

python -B -m tuna_farm lab "$env:GUIDE/assess.json" @scope --owner guide-pm
$s = python -B -m tuna_farm lab-log @scope --experiment-id guide-01 | ConvertFrom-Json
$s.assessment.decision | Select-Object status, timing, reason, review_status
$s.assessment.decision.portfolio
~~~

두 입력 파일의 35개 구간을 시간순으로 이어서 복리로 계산하면 비용 차감 후 누적 수익률은 −13.40%, 모지수는 −9.53%입니다.

`status=assessment`는 평가 요청을 기록했다는 뜻입니다. 출시 시점 판단은 `decision.status`, `reason`, `timing`과 [시나리오별 검증 결과](launch-research.md)에서 확인합니다. 이 예제에서는 비교 상품의 출시 이력이 없어 `decision.status`가 `watch`이고 `timing`은 비어 있습니다. `review_status`는 `pending`으로, 담당자의 검토를 기다리는 상태입니다.

실험 담당자와 다른 사람이 `review`를 등록하면 직전 기록 번호가 `target_seq`에 자동으로 들어갑니다. 검토 의견은 별도 기록으로 남습니다.

~~~powershell
@'
from pathlib import Path
import json, os

req = dict(action="review", experiment_id="guide-01", request_id="review-1",
           reason="Missing launch history. Check closed peers and available dates.")
Path(os.environ["GUIDE"], "review.json").write_text(json.dumps(req), encoding="utf-8")
'@ | python -B -

python -B -m tuna_farm lab "$env:GUIDE/review.json" @scope --owner guide-reviewer
$events = python -B -m tuna_farm lab-log @scope --experiment-id guide-01 --events | ConvertFrom-Json
$events | Select-Object -Last 5 -Property seq, event, actor, recorded_at, target_seq
~~~

`live`에서 한도 검토를 반영하려면 독립 검토자가 적용 범위와 버전을 확인하고 `review`에 최초 아이디어와 일치하는 `limits_ref`와 근거 `reason`을 남겨야 합니다. DB에 기록된 검토 시각은 평가 기준 시각 `as_of`보다 늦을 수 없습니다. 위 예제처럼 의견만 남기면 한도를 확인한 것으로 집계하지 않습니다. 합성 예제는 실습을 위해 한도 검토를 마쳤다고 가정합니다.

검토 의견과 근거 자료를 등록해도 출시나 매매가 승인되지는 않습니다. 새 자료나 검토를 반영할 때는 새 요청 ID로 다시 평가하고 이전 판단을 보존합니다.

## 7. 출시 후 실적을 최초 평가와 대조하기

이제 2026년 9월 1일에 가상 ETF를 출시했다고 가정합니다. `analyze`로 3개월 NAV 수익률과 모지수 수익률을 같은 DB에 먼저 등록합니다. 이어서 `outcome`으로 이 실행을 최초 평가 `assess-1`의 `now` 시나리오와 연결합니다.

~~~powershell
@'
from pathlib import Path
from tuna_farm import lab_demo as d
import json, os

root = Path(os.environ["GUIDE"])
start, end = "2026-09-01T16:00:00+09:00", "2026-12-01T16:00:00+09:00"
period = dict(start_at=start, end_at=end, available_at=end)
basis = dict(currency="KRW", benchmark_id="DEMO-PARENT-TR")
context = dict(**basis, fund_id="GUIDE-ETF", data_kind="synthetic", strategy="active",
               phase="monitor", mandate="Synthetic quality study", hedge_policy="none",
               owner="guide-pm", reviewer="guide-reviewer", as_of=end, input_ref="demo-3m")
tracking = dict(**basis, periods_per_year=4, frequency="quarterly", basis="total return",
                source_ref="demo-3m", nav_returns=[{**period, "return": .03}],
                index_returns=[{**period, "return": .04}])
run = dict(case_id="guide-case", run_id="guide-3m", context=context, tracking=tracking)
(root / "monitor.json").write_text(json.dumps(run), encoding="utf-8")

record = dict(source="demo-3m", observed_at=end, available_at=end, closed=False,
              excess_return=.03-.04)
actual = dict(launch_id="GUIDE-ETF", idea_id="guide-quality", launched_at=start,
              currency="KRW", market=d.market(start), outcomes={"3": record})
req = dict(action="outcome", experiment_id="guide-01", request_id="outcome-3m",
           assessment_id="assess-1", timing="now", run_id="guide-3m", as_of=end,
           actual=actual, finding="NAV lagged by one percentage point.",
           counterargument="Only one quarter observed.", next_check="Check 6m data.")
(root / "outcome.json").write_text(json.dumps(req), encoding="utf-8")
'@ | python -B -

python -B -m tuna_farm analyze "$env:GUIDE/monitor.json" --out "$env:GUIDE/reports" --db $db
python -B -m tuna_farm lab "$env:GUIDE/outcome.json" @scope --owner guide-pm
$s = python -B -m tuna_farm lab-log @scope --experiment-id guide-01 | ConvertFrom-Json
$s.outcome.comparison.results.'3' | ConvertTo-Json -Depth 5
~~~

NAV 수익률은 3%, 모지수는 4%로 차이는 −1%p입니다. 관측 구간이 하나뿐이어서 연환산 액티브 위험을 계산할 수 없다는 경고가 남습니다. 최초 평가에서 예측치를 제시하지 않았으므로 `actual_minus_forecast`가 비어 있습니다. 빈 값은 오차가 0이라는 뜻이 아닙니다.

| `outcome` 항목 | 연결 기준 |
|---|---|
| `assessment_id`, `timing` | 저장한 `assess`의 요청 ID와 당시 시나리오 ID입니다. 기본 시나리오는 `now`이며 3개월 연기안은 `delay_3m`입니다. |
| `run_id`, `as_of` | 운용 실행 ID와 사후 평가 기준 시각입니다. DB, 자료 구분, 상품, 통화가 일치해야 합니다. 출시 시각부터 사후 평가 기준 시각까지의 실행 중 실패한 분석 항목이 없는 건을 연결합니다. |
| `actual` | `idea_id`, 상품 ID `launch_id`, `launched_at`, `currency`, `market.cohort`, `outcomes`를 제공합니다. 당시 검토의 아이디어·통화·비교군과 맞춰야 합니다. |
| `actual.outcomes` | `"3"`, `"6"`, `"12"` 중 결과를 공표한 기간마다 `source`, `available_at`, `closed`를 기록합니다. `observed_at`은 출시 시각에 해당 개월 수를 더한 시각입니다. `net_flow`, `aum`, `excess_return`, `risk`, `max_drawdown` 중 확인한 값만 넣습니다. 청산 상품은 순자산이 0임을 확인해 명시합니다. |
| `finding`, `counterargument`, `next_check` | 관찰 결과, 다른 설명, 다음 확인 사항을 남깁니다. 당시 예측치가 있는 지표만 실현값에서 예측값을 빼며, 과거 예측을 수정하지 않습니다. |

## 오류가 날 때

`lab-log`는 집계 결과를 보여 줍니다. `--events`를 붙이면 UTC 기준의 기록 순서와 당시 사유를 확인할 수 있습니다. 관측 기준 시각과 DB 기록 시각을 구분하세요. PowerShell이 날짜를 현지 시각으로 변환할 수 있으므로 UTC 오프셋은 원본 JSON에서도 확인합니다.

- `lab`이 종료 코드 2를 반환하면 일부 후보의 계산에 실패했거나 요청 실패를 기록한 경우입니다. 입력·실행 오류는 종료 코드 1과 오류 문구로 확인합니다. `lab-watch`도 한 번만 실행했을 때 실패가 있으면 2를 반환합니다.
- `design_failed`, 후보별 `failed`, `oos_failed`, `forward_failed`, `assess_failed`, `outcome_failed`가 보이면 기록된 사유를 확인하세요. 실패한 요청을 그대로 다시 보내면 원래 결과가 돌아옵니다. 수정한 요청에는 새 ID를 사용하세요.
- 모의 운용 입력 오류는 원본을 보존하고 승인된 정정본부터 이후 구간까지 시간순으로 다시 준비합니다. 실패 파일이 계속 읽히면 정정본과 후속 입력만 담은 새 폴더에서 재개합니다. 누락된 보유 종목이나 수익률을 0으로 채우지 않습니다.

[CLI 정의](../src/tuna_farm/__main__.py) · [요청 처리](../src/tuna_farm/lab.py) · [입력 폴더 처리](../src/tuna_farm/lab_commands.py) · [운용 검토 양식](basket-review.md)
