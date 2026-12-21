# FINOS Workspace에서 ETF별 분석 기록 관리하기

로컬 파일럿 · 2026년 12월 21일 · 팀 검토 대기

[Tuna Farm ETF](../README.md)의 **분석 기록** 탭에서 ETF별로 매니저 메모와 검토 의견을 확인합니다. 각 메모에는 분석 기준 시각과 실제 저장 시각이 따로 표시됩니다. 과거 사례에 오늘 추가한 해석을 당시 예측과 구분할 수 있습니다.

## 메모 작성과 조회

1. ETF를 선택하고 **분석 기록 → 분석 기록 추가**를 엽니다. **기록할 ETF · 실행 ID**에서 분석 기준 시각을 확인하세요. 화면에서 선택한 ETF와 실행 ID가 가리키는 ETF가 다르면 저장할 수 없습니다.
2. 아래 두 방식 중 하나로 초안을 작성합니다.
3. **초안 저장**을 누릅니다. 저장한 메모가 보이지 않으면 **담당자** 필터를 비우세요. 이 필터는 조회에만 쓰며 작성자를 바꾸지 않습니다.
4. **근거 및 기록 ID**를 펼치면 인용한 근거와 사례 ID, 메모 ID를 볼 수 있습니다. 다른 담당자가 메모 ID를 `target_id`로 지정해 [검토 의견](../examples/review.json)을 등록하면 해당 메모에 가장 최근 검토 결과가 표시됩니다.

| 작성 방식 | 입력할 내용 | 비워 둘 항목 |
|---|---|---|
| 직접 작성 | 해당 실행의 근거 ID 한 개 이상과 관찰, 가설, 다른 설명, 다음 확인 사항 | Trading-R1 세션, 완료 턴, 근거 번호 |
| Trading-R1 가져오기 | 세션 ID와 완료 턴 ID. 같은 턴의 근거 번호는 선택 사항 | 직접 작성용 근거 ID와 본문 네 항목 |

직접 작성한 메모는 실행 ID, 담당자, 내용과 근거가 모두 같으면 한 번만 저장됩니다. Trading-R1 초안은 담당자, 세션 ID, 턴 ID가 같으면 한 건만 저장됩니다. 기존 기록은 덮어쓸 수 없으므로 수정 사항은 새 메모나 후속 검토로 남기세요.

현재 선택한 ETF와 펀드 ID(`fund_id`), 자료 구분(`data_kind`)이 모두 일치하면 같은 DB에 저장된 과거 메모도 보입니다. 이전 분석을 다시 실행할 필요는 없습니다. 자료 구분은 `synthetic`, `historical`, `live` 중 하나입니다. 같은 이름의 다른 펀드가 섞이지 않도록 펀드마다 고유한 ID를 유지하세요.

예를 들어 합성 데모에서 `KR-A100`의 메모를 확인하려면 저장소 루트에서 PowerShell로 다음 명령을 실행합니다.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
python -m tuna_farm list --db runs/openbb-demo/desk.sqlite --fund-id KR-A100 --kind note --data-kind synthetic
~~~

## 담당자별 키로 연결하기

기본 데모의 작성자는 항상 `demo-manager`입니다. 여러 매니저의 기록을 구분하려면 별도 커넥터를 실행하고 각자 본인 전용 FINOS 연결에 키를 설정합니다.

**키는 작성자와 개인별 세션 폴더를 결정합니다.** 같은 연결의 유효한 키가 있으면 그 연결에 포함된 ETF의 모든 담당자 기록을 읽을 수 있습니다. 열람 범위가 다른 팀은 DB와 연결을 분리하세요.

아래 예시는 합성 자료로 두 담당자의 연결을 시험합니다. 저장소 루트에서 새 PowerShell 창을 열고 `pm1`과 `pm2`에 서로 다른 테스트용 키를 입력하세요. 키는 앞뒤 공백 없이 인쇄 가능한 ASCII 문자 32자 이상으로 만듭니다. 실제 운영에서는 승인된 비밀 관리 도구로 키를 공급하세요.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
New-Item -ItemType Directory -Force runs/team-demo/sessions/pm1,runs/team-demo/sessions/pm2 | Out-Null
if (-not (Test-Path -LiteralPath runs/team-demo/sessions/pm1/desk-review.jsonl)) {
    Copy-Item examples/trading-r1/desk-review.jsonl runs/team-demo/sessions/pm1/
}
$keys = @{}
foreach ($id in "pm1", "pm2") {
    $secret = Read-Host "$id API key" -AsSecureString
    $keys[$id] = [System.Net.NetworkCredential]::new("", $secret).Password
}
$env:TUNA_FARM_OPENBB_KEYS = $keys | ConvertTo-Json -Compress
$keys = $secret = $null
try {
    python -m tuna_farm finos examples/passive.json examples/active.json --out runs/team-demo --sessions runs/team-demo/sessions --port 7790
} finally {
    $env:TUNA_FARM_OPENBB_KEYS = $null
}
~~~

1. **Connections → Connect Backend**에서 주소를 `http://localhost:7790`으로 지정합니다. **Add Authentication**에서 사용자 지정 헤더 `X-API-KEY`에 본인 키 하나만 입력합니다. 전체 키 목록이나 키가 든 연결을 공유하지 마세요.
2. `pm1`의 연결에서 `KR-A100`과 `demo-active-v1`을 선택합니다. 세션 `desk-review`, 완료 턴 `t1`, 근거 번호 `e1`을 입력해 초안을 가져옵니다. 이 예시에서는 `pm1` 폴더에만 세션 파일을 복사했습니다.
3. `pm2`의 연결에서 같은 ETF를 조회하면 `pm1`이 저장한 메모도 보입니다. `pm2`가 직접 메모를 작성하면 작성자는 `pm2`로 기록됩니다.

담당자 ID는 영문자나 숫자로 시작하는 1~96자 문자열입니다. 두 번째 글자부터는 밑줄이나 하이픈도 쓸 수 있습니다. 대소문자만 다른 ID는 함께 등록할 수 없습니다.

기존 이력을 이어가려면 `--db <기존 SQLite 경로>`를 지정하세요. 입력 자료가 바뀌면 새 실행 ID를 사용합니다. `--sessions`를 생략하면 메모를 직접 작성하는 방식만 사용할 수 있습니다.

## 일상 점검과 리밸런싱 구분하기

분석할 질문마다 `case_id`를 정하고, 각 분석에는 고유한 `run_id`를 부여합니다. 일상 점검이나 지수 변경 일정이 없는 액티브 ETF의 목표 비중 검토에는 `phase=monitor`를 사용하고 발표일과 효력일은 비워 둡니다. 지수 리밸런싱은 일상 점검과 별도 사례로 관리합니다. 같은 이벤트의 예상, 발표, 실행, 사후 평가는 사례 ID를 유지하고 실행 ID를 구분합니다.

| 검토 주제 | 메모에 구분해 적을 내용 |
|---|---|
| 패시브 ETF | 실제 보유 비중과 지수 비중의 차이, 의도한 표본 복제, 현금 유출입 등 추가로 확인할 원인 |
| 액티브 ETF | 벤치마크 대비 비중 차이, 매니저가 제안한 목표 비중, 투자 가설을 재검토할 근거 |
| 성과와 ETF 거래 | 종목별 기여도와 잔차, ETF 시장가격과 NAV의 차이, 추정 순유입과 실제 설정·환매 기록 |
| 리밸런싱 | 발표 당시 예상과 실행일의 시장 여건, 동일 체결량 기준의 예상 비용과 실현 비용, 다음 검토에서 바꿀 가정 |

[실행 결과](../README.md)와 같은 SQLite DB에 `record` 명령으로 [자료](../examples/resource.json), [매니저 메모](../examples/note.json), [검토 의견](../examples/review.json)을 등록합니다. 사용한 스킬, 자료, 양식, 코드는 담당자와 적용 범위, 버전, 보관 위치를 기록합니다. 버전이 바뀌면 새 자료 ID를 부여하고 메모에는 실제로 사용한 버전만 인용하세요.

`list`로 개별 기록을 조회하거나 `case`로 사례 전체를 모아 볼 수 있습니다. 이미 내보낸 검토서와 HTML에는 나중에 추가한 의견이 자동으로 반영되지 않습니다. 검토 결과는 연구 이력에 남으며 운용 승인과 주문 지시는 별도 절차를 따릅니다.

## Trading-R1에서 완료된 응답 가져오기

로컬 커넥터는 Trading-R1을 설치하거나 설정을 바꾸지 않습니다. [v0.1.3 매뉴얼의 Session sync](https://github.com/TauricResearch/Trading-R1/blob/v0.1.3/MANUAL.md#session-sync)에 따르면 Tauric 키가 있으면 기본 설정에서 대화와 도구 결과가 동기화됩니다. 제한 자료를 다루기 전에 세션 동기화와 모델 제공자 전송 설정을 각각 확인하세요. 학습이나 외부 전송에는 해당 용도로 승인된 요약만 사용합니다.

1. [스킬 설치 안내](https://github.com/TauricResearch/Trading-R1/blob/v0.1.3/MANUAL.md#adding-a-skill)에 따라 Trading-R1이 저장소의 [tuna-farm-etf-note](../skills/tuna-farm-etf-note/SKILL.md)를 읽도록 `skills` 경로를 설정합니다. 스킬에 `fund_id`, `run_id`, 분석 기준 시각, 운용 전략, 관찰 사실과 사용 가능한 근거 ID를 전달합니다.
2. 승인받은 세션 파일을 `--sessions`로 지정한 폴더 아래 `<담당자 ID>/<세션 ID>.jsonl`로 저장합니다. [로컬 판독기](../src/tuna_farm/trading_r1.py)는 [Trading-R1 v0.1.3 세션 형식](https://github.com/TauricResearch/Trading-R1/blob/v0.1.3/trading_r1/runtime/session/store.py)을 확인합니다. 버전이 다르거나 읽는 중에 파일이 바뀌면 가져오기를 중단합니다. 지정한 턴의 완료 기록도 정확히 하나여야 합니다.
3. 완료된 응답의 `trajectory.text`에는 `fund_id`, `run_id`, `finding`, `hypothesis`, `counterargument`, `next_check`, `source_refs` 일곱 필드로 구성된 JSON 객체가 있어야 합니다. 커넥터는 ETF와 실행 ID, 인용 근거를 등록된 자료와 대조합니다. 자유 형식의 대화는 자동 변환하지 않습니다.

근거 번호를 지정하면 같은 턴의 [EvidenceRecord](https://github.com/TauricResearch/Trading-R1/blob/v0.1.3/trading_r1/runtime/evidence.py#L4-L56)를 읽습니다. [합성 세션](../examples/trading-r1/desk-review.jsonl)의 `e1`은 다른 세션에서도 쓸 수 있는 번호이므로 세션 ID와 함께 기록합니다. Python에서 근거 메타데이터만 추리려면 다음 함수를 사용하세요.

~~~python
from tuna_farm.adapters import trading_r1_ref

evidence = trading_r1_ref(session_id, evidence_record.to_dict())
~~~

세션 ID와 근거 ID 외에는 `tool`, `inputs`, `run`, `recorded_at`만 보관합니다. `inputs`는 앞서 사용한 근거 ID 목록입니다. 세션 로그 전체나 도구의 입출력 원문은 복사하지 않습니다. 도구가 근거를 기록한 시각만으로 시장 관측 시각이나 최초 이용 가능 시각을 알 수 없으므로 실행 기록에서 원자료와 시점을 별도로 확인하세요.

## 기존 OpenBB 에이전트에서 메모 저장하기

팀이 직접 운영하는 [OpenBB Workspace 에이전트](https://docs.openbb.co/workspace/developers/agents-integration)가 있을 때만 이 절을 적용합니다. 이 에이전트는 `/agents.json`에서 기능을 알리고 `/query` 요청에 서버 전송 이벤트(SSE)로 응답합니다. 로컬 FINOS 데모는 에이전트를 실행하거나 대화를 자동으로 수집하지 않습니다.

1. 백엔드에서 선택한 실행에 대한 매니저의 접근 권한과 허용된 근거를 확인합니다. 실행의 출처 목록에 없는 근거는 거절하고 새 자료는 별도 실행으로 등록합니다. 실행 ID, 담당자, 요청 ID는 서버에서 정합니다. 모델이 이 값이나 검토 상태를 바꾸지 못하게 하세요.
2. 외부 분석이 허용된 경우에만 선별한 내용으로 OpenAI Responses API에 [구조화된 출력](https://developers.openai.com/api/docs/guides/structured-outputs)을 요청합니다. 질문, 도구 응답, 첨부 파일이나 주문 원장 전체를 그대로 보내지 마세요.
3. 사용자 텍스트로 끝나는 최초 요청과 완료된 최종 응답을 JSON 호환 딕셔너리로 변환해 [기록 함수](../src/tuna_farm/journal.py)에 한 번 전달합니다. 도구 호출로 요청이 여러 번 오가면 [OpenBB AI SDK 요청 흐름](https://docs.openbb.co/workspace/developers/openbb-ai-sdk)에 따라 백엔드에서 최초 요청과 최종 응답을 연결하세요. 중단되거나 거절된 응답은 저장하지 않습니다.
4. 저장에 실패하면 사용자에게 알립니다. 재시도할 때는 같은 ID와 응답을 사용합니다. 저장 후에는 다른 담당자가 원문과 수치를 대조하고 검토 의견을 남깁니다.

아래 예시는 응답 형식과 기록 함수만 정의합니다. API 요청을 실행하지 않습니다.

~~~python
from tuna_farm.adapters import NOTE_FORMAT
from tuna_farm.journal import record_openbb

response_options = {"text": {"format": NOTE_FORMAT}, "store": False}

def save_final_turn(db, request, response, *, run_id, turn_id, note_id, owner,
                    prompt_version, resource_ids=(), evidence=None):
    return record_openbb(
        db, request=request, response=response,
        run_id=run_id, turn_id=turn_id, note_id=note_id, owner=owner,
        prompt_version=prompt_version, resource_ids=resource_ids,
        trading_r1=evidence,
    )
~~~

처음 저장하면 `True`, 같은 기록을 다시 전달하면 `False`를 반환합니다. 기존 ID로 내용을 변경하거나 같은 응답을 다른 ID로 저장하면 오류가 납니다. [통합 테스트](../tests/test_rebalance.py)의 `test_openbb_final_turn_with_trading_r1_evidence`에서 외부 호출 없이 이 과정을 확인할 수 있습니다.

기록에는 실행과 사례 ID, 담당자, 기록 시각(UTC), 메모 네 항목과 인용 근거가 남습니다. 모델명, 프롬프트 버전, 요청·응답 ID도 저장하며, 사용한 스킬과 자료의 버전 ID나 Trading-R1 근거를 연결할 수 있습니다.

형식 검증만으로는 본문에 포함된 기밀이나 잘못된 수치를 걸러낼 수 없습니다. `store=False`를 지정해도 모든 보관을 막을 수 없으므로 [OpenAI 데이터 보관 정책](https://developers.openai.com/api/docs/guides/your-data)과 사내 데이터 이용 조건을 함께 확인하세요.

## 팀에서 사용하기 전에

커넥터는 로컬 PC에서만 접속할 수 있습니다. 여러 PC에서 서버의 SQLite 파일을 직접 열지 마세요. 명령행과 파일 접근 권한은 운영체제에서 관리합니다. 실행 ID와 담당자 이름만으로는 신원을 확인할 수 없습니다.

팀 배포 전에는 사내 인증과 접근 통제, 전송과 보관 방식, 백업 및 검토 책임자를 정하세요. SQLite 파일과 내보낸 HTML 모두 사내 보존·폐기 기한을 따릅니다.
