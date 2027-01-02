# 시장 지형도 계산 재현

미국 주식의 2024년 3월 말부터 2026년 9월 말까지 완료된 11개 분기말과 그 사이 20개 월말을 다시 계산한다. 기준일은 미국 시장 최종 관측일이다. 달러 수정종가를 사용한 사후 연구이며, 가칭이나 계승률만으로 경제적 테마 또는 상품성을 판단할 수 없다.

## 실행 조건

- 저장소 루트에서 PowerShell과 Python 3.12를 사용한다. Git에 [기준 커밋 97143aa](https://github.com/QuhiQuhihi/TunaFarm/commit/97143aaf81e9877aa166960a0715788972926e5f) 객체가 있어야 한다. 소스 파일만 받은 배포본에는 이력이 없다.
- [reference.py](reference.py)는 `git --no-replace-objects archive`로 해당 커밋의 `src/tuna_farm`을 임시 ZIP에 담고 그 안의 `timing_data`, `timing_stocks`, `theme_neighbors`를 불러온다. 현재 작업 트리나 브랜치를 바꾸지 않는다. 세 모듈의 실제 경로도 대조한다.
- 읽기 권한이 있는 미국 시세 SQLite 폴더를 `TUNA_FARM_DELIVERY`에 지정한다. 생략하면 기준 커밋의 기본 경로를 쓴다. [시세 등록 안내](../../README.md#출시-타이밍)를 참고한다. 읽은 자료판이 `8009bc3eafb0d070d24a34a224e109eeaa6261cfb89c64d42140498bf1037bab`과 다르면 재현을 중단한다.
- [config.py](config.py)의 기본 출력 경로는 사용자 홈 아래 `.tuna-farm/market-atlas`다. 다른 경로는 작업 전에 `TUNA_ATLAS_DATA`로 지정한다. 저장소 밖의 개인 폴더를 쓴다. 종목 식별자, 잔차 행렬, 분석 결과와 생성한 화면 파일은 Git이나 공개 배포물에 넣지 않는다.

## 의존성 준비

아래 명령은 첫 설치 때 Python 패키지를 받는다. 패키지와 허가된 시세가 준비되면 계산은 로컬에서 끝난다. 시세나 사용자 기록을 외부로 보내지 않는다.

```powershell
git rev-parse --verify '97143aaf81e9877aa166960a0715788972926e5f^{commit}'
$venv = Join-Path $HOME '.tuna-farm/atlas-venv'
python -m venv $venv
$python = Join-Path $venv 'Scripts/python.exe'
& $python -m pip install --only-binary=:all: 'numpy==2.6.0' 'scipy==1.18.1'
```

Dynamic Tree Cut은 [PyPI 0.1.1 원본 배포 파일](https://files.pythonhosted.org/packages/e2/f9/07241f0d25fe0e00a2e545142241a9cf81482b4054789e0cd590b0016623/dynamicTreeCut-0.1.1.tar.gz)을 쓴다. 다음 예시는 파일을 받거나 기존 사본을 확인한다. 다른 버전이나 변조된 파일은 사용하지 않는다.

```powershell
$data = if ($env:TUNA_ATLAS_DATA) { $env:TUNA_ATLAS_DATA } else { Join-Path $HOME '.tuna-farm/market-atlas' }
New-Item -ItemType Directory -Path $data -Force | Out-Null
$archive = Join-Path $data 'dynamicTreeCut-0.1.1.tar.gz'
$url = 'https://files.pythonhosted.org/packages/e2/f9/07241f0d25fe0e00a2e545142241a9cf81482b4054789e0cd590b0016623/dynamicTreeCut-0.1.1.tar.gz'
if (-not (Test-Path -LiteralPath $archive)) {
    Invoke-WebRequest -Uri $url -OutFile $archive
}
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne '8ad78e78867a17c9c5fb448e8481adf99db403d0a879a36d7d288fd4953e602b') {
    throw 'dynamicTreeCut 파일의 SHA-256을 확인하세요.'
}
```

[quarterly.py](quarterly.py)는 실행 직전에 압축 파일의 SHA-256을 다시 확인한다. `R_func.py`와 `dynamicTreeCut.py` 두 파일의 본문을 줄바꿈 하나로 연결한 값도 별도로 검증한다. 설치 스크립트를 실행하거나 배포 파일을 디스크에 풀지 않는다. NumPy 2 호환, 동률 순위와 도수 계산, 배열 인덱싱, 선택적 디버그 파일 접근 비활성화 등 원 실험과 같은 수정을 메모리에서만 적용한다. 설정은 hybrid, 최소 10종목, `deepSplit=4`, `pamStage=True`, `pamRespectsDendro=True`다.

## 생성과 확인

각 단계에서 오류가 발생하면 해당 결과와 이후 단계의 화면 갱신을 보류한다. 입력 자료판과 계산 환경부터 확인한다.

```powershell
& $python -B research/market_atlas/quarterly.py
if ($LASTEXITCODE) { throw '분기 계산 실패' }
& $python -B research/market_atlas/quarterly.py --recheck
if ($LASTEXITCODE) { throw '후속 분기 검증 실패' }
& $python -B research/market_atlas/monthly.py
if ($LASTEXITCODE) { throw '월간 계산 실패' }
& $python -B research/market_atlas/projection.py
if ($LASTEXITCODE) { throw '지도 투영 실패' }
& $python -B -m unittest discover -s tests -p test_market_atlas_calculation.py -v
```

| 생성 파일 | 내용 |
|---|---|
| `quarterly.json`, `residuals.npz` | 분기별 군집과 종목, 주요 연결, 계승 ID, 후속 검증 및 정규화한 잔차·Ward 트리 |
| `monthly.json`, `mres.npz` | 두 분기말 사이 군집 구성과 잔차. 분기 ID를 새로 발급하지 않는다 |
| `geometry.json` | 월별 투영 좌표, 원래 거리로 구한 이웃 세 곳과 거리 순위의 스피어만 상관 |

`--recheck`는 저장한 분기 구성과 잔차에서 후속 검증과 집계를 다시 계산해 기존 결과와 비교한다. 원 시세부터 다시 확인하려면 첫 명령부터 실행한다. 합성 자료 테스트는 시세나 Git 이력이 없어도 실행할 수 있다.

## 판정 시점과 검산

- 매 기준일에 관측 가능한 253개 종가로 252개 일간 수익률을 만든다. 첫 공통요인을 제거한 뒤 종목별 잔차를 표본 표준편차의 ±3배로 제한하고 다시 중심화·정규화한다. 거리 `sqrt((1−ρ)/2)`로 만든 하나의 Ward 트리에서 80개와 180개를 자른다. 동적 군집은 같은 시점의 종목 중복으로 연결한다.
- 시점별 군집 번호는 별도다. 직전·현재 양쪽에서 유일한 최다 중복이고 양쪽 모두 60% 이상이며 공통 2종목 이상일 때 ID를 잇는다. 출발 군집의 주요 분할이나 도착 군집의 주요 합류가 있으면 이 연결의 ID 계승을 보류한다. 주요 연결은 공통 5종목 이상, 같은 종목 비율 양쪽 각각 25% 이상, 양쪽 군집의 내부 평균 잔차상관 각각 0.20 이상이다.
- 순수 신규는 5종목 이상, 내부 평균 잔차상관 0.20 이상, 전원 직전 관측, 이전 소속 3곳 이상, 단일 출처 최대 40%를 모두 충족한 경우다. 주요 분할 또는 합류로 설명되는 이동은 제외한다.
- 형성일에 종목 구성과 평균 교차 잔차상관이 가장 높은 이웃을 고정한다. 다음 분기의 새 수익률만으로 내부 상관과 이웃 간 상관을 대조한다. 양쪽 80% 이상 관측과 ID 계승이 필요하다. 분할 시 형제 군집 각각보다 내부 상관이 높아야 한다. 합류 시 출처가 다른 종목 간 상관이 각 출처 쌍에서 양수이며 이웃과의 상관보다 높아야 한다. 복합이면 두 조건을 모두 확인한다.
- 다음 분기 확인 결과는 `validation.asof`부터, 이후 한 분기 더 필요한 `twice`와 `outcome`은 두 번째 후속 분기말부터만 해석한다. 관측이 부족한 결과는 미확정이다. 저장 파일에는 여러 시점이 함께 있으므로 과거 화면에서 후속 분기의 ID·구성·판정과 전 기간 통계를 미리 표시하지 않는다.
- 지도에는 군집별 잔차 평균을 단위 길이로 바꾼 뒤 구한 상관거리를 사용한다. 형성일 검증용 이웃은 종목 쌍의 평균 교차상관으로 선정하므로 지도상 가장 가까운 점과 다를 수 있다. 2차원 투영은 인접한 점에 더 큰 가중치를 주고 직전 월의 좌표에 정렬한다. 방향과 면적만으로 수익률·위험을 해석하지 않는다.

| 11개 분기말 재현 기준 | 고정 180개 | 동적 군집 |
|---|---:|---:|
| 구조 변화 | 199건 | 304건 |
| 다음 분기까지 확인할 수 있는 변화 | 173건 | 263건 |
| 독립성 검증 통과 | 49건 | 51건 |
| 통과 후 두 분기 연속 계승 | 24/37건 | 20/43건 |

동적 후보 가운데 형성일의 고정 지도에 일치하는 군집이 없었던 21건 중 19건은 두 번째 후속 분기를 확인할 수 있었다. 이 중 10건이 두 분기 연속 이어졌다. 양방향 70% 이상이거나 기존 80% 이상을 유지하면서 다음 분기에 고정 지도와 일치하는 조건을 추가하면 우선 검토 18건, 두 분기 관측 가능 16건, 유지 10건이다. 같은 표본을 보며 정한 탐색용 조건이다. 새로운 기간에서의 검증은 남아 있다.
