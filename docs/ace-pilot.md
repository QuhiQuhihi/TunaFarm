# Korea-listed ACE ETF pilot

**Pending desk review · 26 December 2026 KST**. The public `monitor` covers four passive and six active ACE ETFs. Use it to check NAV history, market premiums and source dates. Fund operations still needs to supply the books before either desk can assess holdings drift, cash, tracking or attribution.

## Pilot scope

Open the issuer page for each fund below. Keep the KRX codes as text, including leading zeros and letters. Use KRW as the reporting currency. The passive desk follows the effective index. The active desk compares holdings with a benchmark and records manager targets separately.

| ACE product and KRX code | ISIN | Mandate | Issuer index and local key | Usable NAVs / KRX sessions | Creation rows |
|---|---|---|---|---:|---:|
| [ACE AI반도체TOP3+](https://www.aceetf.co.kr/fund/K55101E67600) · `469150` | KR7469150007 | Passive | FnGuide AI반도체TOP3+ 지수 (`FNG-AITOP3-KRW`) | 777 / 778 | 20 |
| [ACE 글로벌반도체TOP4 Plus](https://www.aceetf.co.kr/fund/K55101DY2753) · `446770` | KR7446770000 | Passive | Solactive Global Semiconductor TOP4 Plus Index (`SOL-GST4-KRW`) | 1,003 / 1,004 | 10 |
| [ACE 미국AI TOP6 Plus](https://www.aceetf.co.kr/fund/K55101F08650) · `0279G0` | KR70279G0000 | Passive | Akros U.S. AI TOP6 Plus 지수 (Price Return) (`AUSAIT6-KRW`) | 17 / 17 | 10 |
| [ACE 미국CPU반도체TOP3+](https://www.aceetf.co.kr/fund/K55101EZ3056) · `0252V0` | KR70252V0002 | Passive | FnGuide 미국 CPU 반도체 TOP3+ 지수 (Price Return)(원화환산) (`FNG-CPU3-KRW`) | 47 / 47 | 10 |
| [ACE 구글밸류체인액티브](https://www.aceetf.co.kr/fund/K55101EB6099) · `483340` | KR7483340006 | Active | KEDI Global AI Cloud Index (`KEDI-AICLOUD-KRW`) | 618 / 619 | 31 |
| [ACE 엔비디아밸류체인액티브](https://www.aceetf.co.kr/fund/K55101EB6172) · `483320` | KR7483320008 | Active | KEDI Global AI Semiconductor Index (`KEDI-AISEMI-KRW`) | 618 / 619 | 21 |
| [ACE 마이크로소프트밸류체인액티브](https://www.aceetf.co.kr/fund/K55101EB6081) · `483330` | KR7483330007 | Active | KEDI Global Generative AI Index (`KEDI-GENAI-KRW`) | 618 / 619 | 33 |
| [ACE 미국대형성장주액티브](https://www.aceetf.co.kr/fund/K55101EP9634) · `0127P0` | KR70127P0003 | Active | Morningstar US Large Cap Growth PR USD INDEX(원화환산) (`MSTAR-USLCG-KRW`) | 275 / 275 | 120 |
| [ACE 라이프자산주주가치액티브](https://www.aceetf.co.kr/fund/K55101EE7904) · `494330` | KR7494330004 | Active | FnGuide 기업가치 지수 (`FNG-CORPVALUE-KRW`) | 536 / 536 | 26 |
| [ACE K바이오코스닥액티브](https://www.aceetf.co.kr/fund/K55101EW2317) · `0221Z0` | KR70221Z0006 | Active | KRX K-AI 바이오테크코스닥 지수 (시장가격) (`KRX-KAIBIO-KRW`) | 107 / 107 | 18 |

The run `20261225T222646175755Zc5249f8fe2dcacbe` uses an information cutoff of 26 December 2026 at 07:26:46.177267 KST. ACE observations end on **23 December 2026**. The local [market release](history.md) extends to 24 December. All 4,616 available issuer market closes matched the corresponding unflagged KRX observations. This check compares ETF share prices. It does not verify the assets behind NAV.

The captured NAV series are missing **13 September 2024** for ACE AI반도체TOP3+ (`469150`), ACE 글로벌반도체TOP4 Plus (`446770`), ACE 구글밸류체인액티브 (`483340`), ACE 엔비디아밸류체인액티브 (`483320`) and ACE 마이크로소프트밸류체인액티브 (`483330`). Charts leave a gap and tracking across that session remains blocked. The two newest passive funds, ACE 미국AI TOP6 Plus (`0279G0`) and ACE 미국CPU반도체TOP3+ (`0252V0`), have only 17 and 47 observations respectively. Preserve the observed dates when comparing funds.

The issuer supplied 30 distribution records and 299 creation rows across ten funds. Each basket represents 50,000 units. The API includes an extra 원화현금 (`010010`) row beyond the page count for ACE 구글밸류체인액티브 (`483340`), ACE 엔비디아밸류체인액티브 (`483320`) and ACE 마이크로소프트밸류체인액티브 (`483330`). Reported weights total 103.12%, 106.69% and 99.83% respectively. Keep the futures contract `A50710` in ACE 엔비디아밸류체인액티브 (`483320`) separate from the underlying shares. Neither the cash row nor the residual establishes the fund's accounting cash.

The [rebalance review](rebalance.md#public-event-evidence) shows which notices have supporting creation files. The issuer's Portfolio Deposit Files describe creation baskets. Preserve reported rounding and leave cash, holdings, flows and trades unresolved. Confirm benchmark levels, closing constituent weights, currency conversion, hedge policy and return conventions independently. A local benchmark key identifies a series without establishing those details.

## Run the public pilot

Use PowerShell in `C:\workspace\TunaFarm` with Python 3.12. Register the [read-only SQLite release](history.md#run-the-checks) first. To reopen the installed dashboard, run [Tuna Farm Research.cmd](../Tuna%20Farm%20Research.cmd) and open **상품 분석**. See the [FINOS setup](../integrations/finos/README.md#통합-리서치-연결). Reopening the app does not refresh data.

Revalidate the saved capture in a separate folder to leave the dashboard unchanged. The original cutoff requires the same market release. Each import creates a new run ID.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
python -m tuna_farm funds import --source runs/ace-ai/funds/captures/ace-ai --out runs/checks/ace-ai-replay --cutoff 2026-12-25T22:26:46.177267+00:00
$LASTEXITCODE
~~~

To register the saved capture in a new workspace, run the following commands. For a fresh issuer download after updating market history, replace `--source runs/ace-ai/funds/captures/ace-ai` with `--fetch`.

~~~powershell
python -m tuna_farm funds import --source runs/ace-ai/funds/captures/ace-ai --out runs/ace-ai/funds
$LASTEXITCODE
~~~

Use the new run ID to [prepare the matching replay](rebalance.md#prepare-the-local-pilot). Research and the [OpenBB reader](../integrations/openbb-tuna-farm/README.md#읽기-전용-펀드-모니터) share port `7798`. Once Research is running, `python -m tuna_farm funds finos --local --open` checks the connection and opens **상품 분석**. Supply the same `run_id` in both clients to compare a dated snapshot.

The [issuer adapter](../src/tuna_farm/ace_disclosure.py) fetches public ACE product, NAV, distribution, basket and performance chart responses under `runs/ace-ai/funds/captures/<run_id>/<ticker>`. It requests a maximum of 2,000 NAV observations per fund and rejects incomplete pages. No accounting data is transmitted. Keep all source files, keys, reports and browser captures outside Git.

- **Exit 2** saves a validated run with one or more unresolved portfolio reviews. This is the expected public-only outcome.
- **Exit 1** signals an import failure. Resolve the reported source or validation issue. A failed refresh keeps the previous verified report and flags it as stale.
- **Exit 0** means all selected funds have both positions and a period comparison ready for human review. Review warnings and attribution separately. This status grants no approval.

The issuer chart shows rounded cumulative figures. The first plotted value may already be nonzero. No performance series is reconstructed from those percentages. The NAV view uses reported per-unit `fundPrice`. The market premium in bp is `10,000 × (verified market close / NAV − 1)`. The issuer distribution dates are record dates. A separate ex-date and split record is required for return reconciliation.

### Verify a prospectus

The refresh command does not download or interpret new prospectuses. In the permitted local filings directory use one folder per ticker, with `prospectus.pdf` and `filing.json`. Compare the original document to the transcription and record a new dated version on change. The local copies under `runs/funds/filings` belong to the archived pilot. Use a separate verified filing set for the current funds. The JSON requires the fund ID, ISIN, issuer fund ID, currency, document date, retrieval timestamp, SHA-256 of the original bytes, hedge policy and page. The current reader supports documented `unhedged_intent` only. The optional accounting block uses whole KRW and a statement date and page. See [the validation code](../src/tuna_farm/fund_monitor.py) and [synthetic example](../tests/test_fund_monitor.py). Matching bytes and arithmetic do not independently verify transcription or document validity.

## Attach team files

Use an approved environment with an isolated data folder and permissions. The public OpenBB reader cannot access private account reports. Each authorized manager can read the selected private workspace. Keep distinct entitlements in separate services and folders.

1. Fund operations supplies a [fund-records-v1](fund-records.md) JSON file for each available ticker named, for example, `483340.json`. Match the issuer capture's valuation date, share class, official units, net assets and cash. Use the approved precision policy. The current reader requires exact NAV reconciliation and a simple securities-plus-cash book.
2. Index operations supplies effective constituents, explicit zeroes, daily KRW price levels and aligned closing observations. Confirm the return convention, corporate actions and annualization basis independently. A price comparison excludes cash reinvestment.
3. The passive PM documents sampling reasons. The active PM records rationale and any explicit targets separately. Starting weights and compatible security returns are necessary for attribution. Keep the manager's investment thesis, counterevidence, next check and independent review in the [review sheet](basket-review.md).
4. Set `TUNA_DESK_INPUT` to the approved records folder, `TUNA_HISTORY_HOME` to the verified market reports and `TUNA_DESK_OUTPUT` to a separate private output folder. Use the same market and issuer evidence as the review.

~~~powershell
python -m tuna_farm funds import --source runs/ace-ai/funds/captures/ace-ai --history "$env:TUNA_HISTORY_HOME" --records "$env:TUNA_DESK_INPUT" --out "$env:TUNA_DESK_OUTPUT"
$LASTEXITCODE
~~~

Use a new output folder and `--tickers 469150 483340` to review one passive and one active fund. [Register the matching historical cases and start a private Research server](rebalance.md#operate-a-private-review) with manager keys. A refresh cannot silently discard a previously registered mandate, historical NAV date, statement, portfolio section or active target set. No missing weight is filled with zero. Until approved books arrive, only the [synthetic tests](../tests/test_fund_finos.py) demonstrate the complete holdings and contribution views.

## Archived pilot

The original three funds remain under `runs/funds`. The balance sheets, prospectuses and [earlier desk checks](validation.md) in this section apply only to the archive. The benchmark keys refer to the original KRW-converted price indices.

| ACE product and source | ISIN | Mandate | Local benchmark key | Usable NAVs / KRX sessions | Creation rows |
|---|---|---|---|---:|---:|
| [ACE 미국SMR원자력TOP10](https://www.aceetf.co.kr/fund/K55101ER4245) · `0155M0` | KR70155M0001 | Passive | SOLSN10P-KRW | 218 / 218 | 10 |
| [ACE 차이나AI빅테크TOP2+액티브](https://www.aceetf.co.kr/fund/K55101EM0842) · `0087F0` | KR70087F0003 | Active | SOLCNT2P-KRW | 344 / 344 | 23 |
| [ACE 글로벌브랜드TOP10](https://www.aceetf.co.kr/fund/K55101DU3912) · `435040` | KR7435040001 | Passive | BGSILTP-KRW | 1,098 / 1,099 | 10 |

The archived run `20261225T161918609946Z` has an information cutoff of 26 December 2026 at 01:19:18.610946 KST. The latest common issuer observation was **23 December 2026**. The local [market release](history.md) extends to 24 December. No price or NAV was carried forward. All 1,660 available issuer market prices matched unflagged closes for the corresponding observations. This checks ETF share prices independently of NAV. The issuer's missing NAV on 13 September 2024 for ACE 글로벌브랜드TOP10 (`435040`) breaks the chart and blocks tracking across that session.

Use the linked ACE product pages to locate the dated investment prospectuses. The investment strategy and currency sections describe the following mandates and an intention to leave foreign currency exposure unhedged. Confirm actual hedging and any subsequent amendments separately.

- **ACE 미국SMR원자력TOP10** (`0155M0`) follows the Solactive US SMR Nuclear TOP 10 Index. See 30 January 2026, pp. 22–27. The fund listed on 3 February 2026. No 2025 accounting balance was assigned.
- **ACE 차이나AI빅테크TOP2+액티브** (`0087F0`) seeks excess return against the Solactive China AI Big Tech TOP2+ Index. See 28 July 2026, pp. 22–26. The illustration on p. 24 supplies neither manager targets nor actual positions.
- **ACE 글로벌브랜드TOP10** (`435040`) follows the Bloomberg Global Select Industry Leaders TOP10 Index. See 22 December 2026, pp. 22–24 and 27. This second passive example adds a longer history and a dated cash disclosure.

The November 2026 ACE monthly reports, p. 1, warn that Portfolio Deposit File (PDF) components can differ from fund holdings. The daily creation disclosures are per 50,000 units. Their displayed weights sum to 100.00%, 100.02% and 100.01% in table order. Preserve the rounding. No creation, redemption, cash, flow or holding is inferred from a residual. Benchmark methodologies and constituent announcements do not establish closing weights. Use permitted official files for the selected valuation.

### Historical balance sheets

These are **31 December 2025** KRW amounts transcribed from the summary financial statements in the issuer prospectuses above. Both are audit-exempt. Cash and deposits can include margin. Derivative carrying amounts do not measure exposure.

| Fund and source | Cash and deposits within assets | Total assets | Liabilities | Net assets | Difference |
|---|---:|---:|---:|---:|---:|
| ACE 차이나AI빅테크TOP2+액티브 · `0087F0`, p. 56 | 300,847,057 | 14,840,788,932 | 28,937,306 | 14,811,851,626 | 0 |
| ACE 글로벌브랜드TOP10 · `435040`, p. 52 | 555,977,174 | 12,964,069,588 | 37,303,107 | 12,926,766,481 | 0 |

Both statements pass the asset component sum and assets less liabilities less net assets checks. Use these figures only for the dated statements. Accounting cash for the monitored day remains unknown.

To rebuild the archived selection from its saved files, specify all three tickers explicitly. The import adds a run to `runs/funds`. Use a separate output folder for a disposable replay. The original report remains accessible by its run ID.

~~~powershell
python -m tuna_farm funds import --source runs/funds/captures/ace-pilot --filings runs/funds/filings --out runs/funds --tickers 0155M0 0087F0 435040
~~~
