# Tuna Farm technical meeting guide

**Discussion draft for the ETF team and Engineering**  
21 December 2026 KST. Local engine v0.2.0. All examples use synthetic data.

**Proposed decision**  
Choose one completed equity ETF rebalance for a read-only replay. Name the person who owns the source files and a second analyst who will reconstruct the result. Reserve another event for an independent test. Keep the pilot on synthetic data until the firm confirms data rights and approves the environment.

**Opening question**  
If an index provider corrects a weight, can we recover what the manager knew before the correction, rerun the affected estimates and explain why the decision changed?

> 지수 편입 비중이 정정됐을 때, 정정 전에 매니저가 어떤 자료를 보고 판단했는지 재현할 수 있을까요? 오늘은 한 건의 리밸런싱을 골라 누가 원본을 확인하고 누가 독립적으로 다시 계산할지 정하려고 합니다.

## Suggested 30-minute agenda

| Minutes | Slides | Discussion lead and objective |
|---|---|---|
| 0–5 | 1–3 | ETF lead recalls the original brief and confirms which decisions stay with the portfolio manager. |
| 5–11 | 4–5 | Engineering traces a dated input through the engine, dashboard and journal. Identify where the firm must enforce access. |
| 11–21 | 6–9 | A manager walks through the [offline demo](ETF-demo.html). Operations challenges one explanation and checks a correction. |
| 21–24 | 10 | Product Research explains how it keeps backtests, paper portfolios and actual fund outcomes separate. |
| 24–30 | 11–12 | Agree on the source files, pilot scope and reviewer. Record owners and dates in the decision log below. |

## What the team originally wanted

Project Ignite, now Tuna Farm, started with systematic, rule-driven decision support for ETF managers. The team wanted agents to gather permitted evidence, compare rulebooks and draft explanations. The desk would own the mandate, calculation definitions and exception handling. The manager would decide. The first test was whether another analyst could reconstruct a completed rebalance from the evidence available at each cutoff.

The four proposed workflows fit together on a day when an index notice changes.

| Workflow | What the desk should do with the notice | Current local scope |
|---|---|---|
| Morning briefing | Flag affected funds and distinguish the publication date from the effective session. | Analysts supply dated inputs. Automated notice collection and a morning digest remain proposals. |
| Portfolio monitoring | Compare holdings and cash with the index effective today. A future change alone creates no current drift. | Both equity mandates work. Operations still reconciles creation and redemption baskets separately outside the pilot. |
| Rebalance analysis | Preserve the forecast. Compare each notice with the effective file, then compare execution with a frozen estimate. | The engine compares supplied versions, market observations and fills. It cannot reconstruct every provider rule from raw historical universes. |
| Korean peers and US research | Check the benchmark variant, share class, hedge, tax, fees, distributions and valuation time before ranking funds. | The research lab accepts comparators. A recurring peer service and vendor feeds remain future work. |

OpenBB was a candidate for providing one interface to approved data and analytics. The team later chose **local FINOS Workspace** as the main dashboard. Trading-R1 introduced a way to capture managers’ reasoning, sources and reusable methods. The pilot reads a selected response. Running an external model or synchronizing a session would require a separate decision.

## Ten-minute demonstration

Open [ETF-demo.html](ETF-demo.html) in a browser. The Korean offline view contains three synthetic runs and two saved notes. It needs no login, Docker service or network feed. It has six menu items. The separate FINOS dashboard has four fund tabs and three research tabs. New offline notes download as JSON and do not update the journal.

| Time | Select in the offline view | What to show and ask |
|---|---|---|
| 2 min | **코리아 코어 100** (KR-P100), **포트폴리오** | K101 is 21.97% against 22.00% in the effective index. Cash is 0.12% against zero. What record would establish intentional sampling? Leave the cause open without it. |
| 2 min | **코리아 퀄리티 액티브** (KR-A100), **포트폴리오**, then **성과 기여도** | The fund holds 25% of its portfolio in K101. The manager proposes 24% against a 22% benchmark. The thesis anticipates better cash flow while the trim reduces concentration. The full proposed portfolio implies 2% one-way turnover. No target means no inferred trade. |
| 2 min | Keep KR-A100. Open **ETF 거래**, then **운용 기록** | The last ETF share price was 9.55 bp below contemporaneous NAV. The period attribution residual was −6.8 bp. Ask why those measures differ. Find the Trading-R1 note and distinguish its hypothesis from its evidence. |
| 2 min | **DEMO-ETF-KRW**, **리밸런싱** | This separate post-trade example shows CCC at 43% in the forecast, 46% in the announcement and 45% in both the correction and effective file. Compare liquidity for a fixed KRW 45 million purchase, then inspect the entire basket’s costs. |
| 2 min | Keep DEMO-ETF-KRW. Open **운용 기록** | The manager suspects concentrated demand around the announcement. The reviewer leaves the cause unresolved because there is no comparison group of stocks outside the additions. Ask Trading to compare daily and auction activity for that group. |

### Numbers to have ready

The KR-P100 and KR-A100 runs use 32 matched daily KRW total-return periods from 30 October to 15 December 2026, both at 15:30 KST. Both are unhedged, with no distributions. The analysis cutoff is 15 December at 18:00 KST. Each portfolio includes ten explicit rows including cash. The supplied weights reconcile to 100%. These are software examples and set no fund limits.

| Measure | KR-P100, passive post-event | KR-A100, active monitoring |
|---|---:|---:|
| Compounded NAV return | 3.51% | 4.75% |
| Synthetic KOREA 100 TR | 3.56% | 3.56% |
| Fund minus benchmark | −5 bp | +119 bp |
| Starting weight contribution | −0.622 bp | +125.8 bp |
| Unexplained residual | −4.378 bp | −6.8 bp |
| Annualized tracking error or realized active risk | 6.11 bp | 267.84 bp |

One bp is 0.01 percentage points. Compound the NAV and benchmark series separately. Annualize the sample standard deviation of daily return differences by multiplying by √252. Both runs warn that the residual needs independent evidence. For KR-A100, K101 started at 26% against 22%. The 9% security return contributed (26% − 22%) × 9% = 36 bp. Ask Operations to compare daily positions, fees and valuation records before attributing the residual.

The separate DEMO-202612 replay uses the same trade sizes at the 4 and 11 December 2026 market cutoffs, both at 16:00 KST. Matched coverage is 100% of basket weight and trade value. The basket became available on 11 December at 14:30 KST, so the earlier comparison is retrospective. At an assumed 10% participation rate, KRW 45 million divided by 10% of KRW 900 million gives 0.5 trading days. At KRW 300 million it gives 1.5 days. Across all matched fills, (KRW 48,000 − KRW 90,000) / KRW 100 million NAV × 10,000 = **−4.2 bp of NAV**. A negative cost gap means execution cost less than estimated. Evaluate fund returns separately.

## Technical reference

### How a result reaches a manager

~~~mermaid
sequenceDiagram
    participant Files as Approved local files
    participant Core as Tuna Farm Python engine
    participant API as Local HTTP connector
    participant UI as FINOS or OpenBB Python
    participant DB as SQLite journal
    Files->>Core: Dated JSON and evidence references
    Core->>Core: Check identifiers, cutoffs, cash and return basis
    Core->>Files: Write result.json and Korean review.md per run
    Core->>DB: Register run, digest, version and references
    Core->>API: Load selected results at startup
    UI->>API: Request fund and optional run
    API-->>UI: HTML for FINOS or JSON for Python
    UI->>API: Submit a manual note or selected turn IDs
    opt Trading-R1 selection
        API->>Files: Read one named local JSONL session
        Files-->>API: Selected completed answer and optional evidence metadata
    end
    API->>DB: Validate run references and append a pending draft
    DB-->>API: New or existing draft
    API-->>UI: Save receipt and run reference
    Note over DB: A different reviewer appends a separate record
~~~

| Component | Implementation and practical boundary |
|---|---|
| Workspace | FINOS v0.1.0-alpha.1 runs in Linux containers under Docker Desktop. The browser uses localhost port 3000, the API uses 8000 and Valkey 9.1.2 stays internal. A Docker volume holds account and dashboard data. Retest the version-specific SQLite connection workaround on upgrade. |
| Engine and connector | Python 3.12 standard library with a local `ThreadingHTTPServer`. The FINOS demo uses 7791. The OpenBB-only demo and other connections default to 7789. The connector loads selected runs at startup. Refreshing a widget does not acquire new market data. |
| Routes | `/widgets.json` and `/apps.json` advertise the dashboard. `/agents.json` is empty. `/finos/{view}` renders HTML from the data available at `/tuna-farm/{view}`. FINOS submits to `/tuna-farm/notes/{fund_id}`. Python submits to `/tuna-farm/notes`. |
| Optional Python integration | The OpenBB V5 extension `openbb-tuna-farm` 0.1.0 uses `openbb-core>=2.0.1,<2.1`. The `obb.tuna_farm` commands are `table`, `journal` and `submit`. Submissions use a `draft(...)` context. The core analysis runs independently. |
| Journal | The host stores `desk.sqlite` separately from FINOS accounts. Keep the permitted original input bundle and code version. A digest alone cannot recreate a run. The journal records a skill, template, material or script by version and permitted reference. |

**Case lifecycle.** Use `monitor` without event dates for routine review. For one index event, keep the same `case_id` and distinct `run_id` values for `forecast`, `announcement`, `implementation` and `post`. Preserve corrections as new file versions. The example compares versions inside one post-trade run. A historical test needs the archived inputs available at each stage.

**Draft contract.** The Trading-R1 v0.1.3 reader expects `fund_id`, `run_id`, `finding`, `hypothesis`, `counterargument`, `next_check` and `source_refs`. It checks one completed turn and the journal verifies that source IDs belong to the run. This cannot prove that the text is accurate or suitable for sharing. Keep the original session and raw tool payloads outside the journal. The separate `record_openbb` helper accepts a completed response from an existing integration. It makes no API call itself.

**Live dashboard option.** Use the [local FINOS setup](../../integrations/finos/README.md) and the root launcher `Tuna Farm.cmd`. Connect the local FINOS demo to `http://localhost:7791`. Expect one app with ten ETF widgets and six research widgets. In **분석 기록**, select KR-A100 and `demo-active-v1`. Leave manual fields empty and enter session `desk-review`, turn `t1`, evidence `e1`. Saving adds a synthetic draft to the local demo journal. An identical submission by the same owner adds no duplicate. Use the offline copy for a walkthrough with no writes.

## Questions for Engineering and the desk

**Why keep OpenBB optional?** Compare the same report through the current API and the extension. Keep the adapter where it saves client work while preserving values, identifiers, permissions and error behavior. FINOS can review the results even if the Python extension is absent.

**What would we automate next?** Start with approved internal records and licensed index files. Check availability and correction handling before scheduling a morning digest. Bloomberg prices, FX and liquidity, FactSet exposures and peers, and internal research references are candidate inputs. Confirm rights for unattended use, retention, exports and model input independently. None of these are live connections in this pilot.

**What stays outside the current pilot?** Shared production deployment, incoming market feeds, official creation and redemption reconciliation, provider rule reconstruction, earnings analysis and modeled portfolio risk attribution remain open. Local results and the database are plaintext. Manager keys identify authors but provide no fund-level read permissions. The pilot has no corporate single sign-on or retention enforcement. It cannot route orders or approve a methodology.

**How does the research lab fit?** An idea keeps its ID across experiments. The synthetic form compares 27 rule combinations for a chosen signal. Preserve failures and include scored rejects in overfitting checks such as the Deflated Sharpe Ratio. Freeze one method before opening the holdout. Compare subsequent paper results with the original case. Launch ranking stays open when comparable launch histories are missing.

## Decisions to record before leaving

| Decision | Proposed lead | Answer, named owner and due date |
|---|---|---|
| Which passive and active funds, exact benchmark variants and completed event will we use? Which event stays unseen? | Portfolio managers and Index Operations | Open |
| Who can release the rulebook, corrections, portfolio snapshots, NAV, quotes and fills as they existed at each cutoff? | Fund Operations, Trading and data owners | Open |
| Where may records reside, who can read each fund and how long may we retain them? | Engineering and Data Governance | Open |
| Who will independently reproduce the event and classify every unexplained amount? | Independent analyst and Risk | Open |

Compare against the existing desk process on review time, discrepancies, missed exceptions and unexplained exposure. Withhold any affected conclusion when evidence is missing. Reconsider expansion if a correction changes a frozen forecast, the second analyst cannot reproduce the numbers or the access controls remain unresolved.

## Evidence and verification

The 19 December 2026 Project Ignite mission discussion and the 21 December OpenBB planning roadmap, sections 1 and 4–6, establish the original intent. The subsequent Trading-R1 and ETF workflow discussions explain the choice of local FINOS and the single tool for both mandates. The following project records describe the current pilot.

- [Research proposal](../../docs/etf-research.md) and [implementation plan](../../docs/implementation-plan.md) cover the first replay, current scope and acceptance checks.
- [Input rules](../../docs/inputs.md), [review sheet](../../docs/basket-review.md) and [journal guide](../../docs/agent-journal.md) specify the calculations, evidence fields and independent review.
- [FINOS deployment](../../integrations/finos/compose.yaml), [connector](../../src/tuna_farm/openbb.py), [OpenBB extension](../../integrations/openbb-tuna-farm/README.md) and [session reader](../../src/tuna_farm/trading_r1.py) define the runtime and interface boundaries.
- [Passive](../../examples/passive.json), [active](../../examples/active.json) and [rebalance](../../examples/rebalance.json) inputs supply the examples. See the [research lab](../../docs/research-lab.md) and [launch review](../../docs/launch-research.md) for pre-launch experiments.

On 21 December 2026, 132 core tests passed with Python 3.12.10 and four extension tests passed with Python 3.12.13 and openbb-core 2.0.1. The extension emitted an upstream aiohttp deprecation warning. The synthetic connector advertised 16 widgets, seven tabs and one app. A missing cash row blocked the portfolio section while leaving the return comparison intact. A repeated Trading-R1 submission created no duplicate. A browser check of the offline copy served over localhost confirmed the fund selector, note, review and rebalance costs. This review did not start a fresh Docker stack, connect vendors, invoke a model or validate historical fund records.
