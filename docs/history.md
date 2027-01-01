# US and Korean market history

**Phases 1 and 2 · 26 December 2026 · Local research · Pending review**

Use this reader to investigate reported trading activity on a particular exchange date. It keeps the external SQLite file in place. It writes private historical reports in `runs/history`, separate from the FINOS demo, portfolio journal and research lab. See [the measured exceptions](project-status.md#release-checks) for the current release.

## FINOS Workspace

Open [Tuna Farm Research](../Tuna%20Farm%20Research.cmd) to inspect the three market tabs. Research, Review and the optional OpenBB reader share one backend on port `7798`. On a new machine, [register the market release](#run-the-checks), prepare the [ACE snapshot](ace-pilot.md#run-the-public-pilot) and [matching replay](rebalance.md#prepare-the-local-pilot), then follow the [FINOS connection instructions](../integrations/finos/README.md#통합-리서치-연결). To launch from the repository root, use PowerShell.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
python integrations/finos/local.py
python -m tuna_farm research --local --open --tab market
~~~

With Research already running, `python -m tuna_farm history finos --local --open` checks the connection and opens **ETF 거래량**. The [audit and screen commands](#run-the-checks) work independently of FINOS and the ACE pilot.

| Tab | Desk workflow |
|---|---|
| 데이터 품질 | Check the release time, separate market dates, provider results and local checks. Use the exception selector to see missing sessions, unpriced intervals, incomplete adjustment pairs or withheld cash totals. Adjustments are grouped by listing. The coverage rate counts listing periods with at least one price. It does not measure portfolio weight or complete session coverage. |
| ETF 거래량 | Select Korea or the US. The default filter combines review and unresolved periods. Use the entire market for a general search. The high and low views rank valid mean ratios without an investment threshold. The zero filter includes any reported zero in the latest 20 sessions. Expand an identifier to see dates, volume, source IDs and flags on hover. Headline counts describe the full market before filtering. |
| 종목 상세 | Leave the listing blank to follow the selected ACE ETF, or enter a numeric listing ID or an exact symbol and venue. Select any historical exchange session to end the window. Inspect raw closes, volume, splits, cash events and source flags. Expand a source for its row key and reported adjustments. Gaps break the line. Amber marks identify reported zeros. |

Use the widget title controls. Press Enter after typing. Set the same audit ID on each tab for a frozen comparison. Leave the field blank to use the audit pinned to the ACE review. Market and security dates are independent. For example, select the zero filter, search for `215620.XKRX` and open listing `3011` in the inspector for 24 December 2026. Both views show eight zeros. Save the audit ID, listing ID and date with any follow-up in the approved desk process. The suggested reviewer is a role. No assignment, message or order is sent.

**Refresh and replay.** Run the audit below on a completed file, then refresh the widget. The server rechecks the registration and file identity on each request. A verified file and its calculations can be reused in memory. A changed file invalidates reuse. A failed refresh shows a warning with the failed audit ID while the previous verified bytes are still available. Keep the original file for a pinned replay. An inaccessible file or an invalid session produces a visible hold.

The [OpenBB Python extension](../integrations/openbb-tuna-farm/README.md) uses authenticated GET requests to `/tuna-farm/history/quality`, `/tuna-farm/history/market` and `/tuna-farm/history/security`. Set `TUNA_FARM_RESEARCH_READER_KEY` from `runs/research/finos-reader.key` in the Python session. For a direct comparison, supply the audit ID shown in FINOS. Without it, OpenBB uses the latest accepted release. No history endpoint writes to the DB or to a manager journal. Keep the key, FINOS account and saved connection settings private. Use of this local app does not establish team data permissions.

## Run the checks

In PowerShell, from the Tuna Farm repository, use Python 3.12. No additional package or model key is needed.

~~~powershell
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
python -m tuna_farm history audit --db "C:\workspace\tuna\stock_etf_history"
python -m tuna_farm history screen --date 2026-12-24 --listing-id 3011 3377 3870 3079
~~~

Use a finished, standalone SQLite file. A folder must contain exactly one `.sqlite` file. If a writer is active, wait for the source owner to finish the release. Leave SQLite journal, WAL and SHM files alone. The reader refuses snapshots with those files present. Never run the audit against a database being refreshed in place.

The audit prints paths to a Korean Markdown summary and a JSON record. Check its status before using the screen. A successful registration remains available in later terminals. A new or corrected file needs another audit. Use the same private `--out` folder for both commands if overriding the default.

~~~powershell
python -m tuna_farm history screen --date 2026-12-24 --identifier 005930.XKRX
python -m tuna_farm history screen --date 2026-12-24 --market KR
python -m tuna_farm history screen --date 2026-12-24 --market US --asset Stock
~~~

Use an exact identifier with venue or a listing ID. Korean symbol text retains leading zeros. `--market` selects every listing interval covering the session for the chosen source category. The default is `ETF`. `Stock` selects ordinary stock records. These populations can include products outside a fund mandate. The reader uses historical intervals, including former listings. It never joins two intervals to fill a gap. A duplicate identifier on the selected date requires identity review.

| Result | Meaning | Exit |
|---|---|---:|
| `ok` | Requested checks passed | 0 |
| `review` | Registration or comparison succeeded with qualifications. Read the warnings. | 0 |
| `failed` | Audit blocked registration. The previous accepted pointer stays in place. | 2 |
| `unresolved` | One or more listings lack a supported comparison. Read the saved report for all results. | 2 |
| Command error | Check the date, arguments, permissions, missing audit or changed file. | 1 |

The argument parser can also return 2 for invalid syntax. A market screen that returns 2 and prints report paths has saved the exceptions. Do not treat it as an empty universe.

## What the audit checks

- **Release and storage.** The [reader](../src/tuna_farm/history_source.py) checks required tables, fields, primary keys, flag bits, assembled state, timestamps and calendar bounds. It records file and schema SHA-256 digests, sources, release time, local retrieval time and market cutoffs. SQLite opens read-only with query-only mode. A changed file requires a fresh audit.
- **Source record.** Only `validation` names beginning with the end date and ` |` count toward the release. The reader requires current records, successful results and matching stored observed and expected values. It accepts equivalent decimal representations. This checks the stored evidence. It cannot certify that the provider ran every possible test or independently confirm the original exchange files.
- **Daily observations.** The [audit](../src/tuna_farm/history_audit.py) runs SQLite integrity and foreign-key checks and scans the full price table. It checks listing and date uniqueness, market sessions, currency, source, OHLC ranges, nonnegative volume, positive close, adjustment fields and quality flags. It reconciles listing summaries, price counts and final sessions. Missing internal dates are the local sessions strictly between the first and last observations without a row. Unpriced periods are counted separately.
- **ETF and stock events.** The reader checks master mappings, event coverage, date bounds, split ratios, component counts and daily totals by listing, ex-date and currency. It preserves conflicting totals as null. A split or insufficient split coverage prevents comparisons across potentially different units. Unknown cash history is a separate warning. Returns are outside this screen.
- **Follow-up.** In the audit JSON, `checks` gives error counts, `coverage` gives market and type totals, and `coverage_exceptions` identifies unpriced periods, exact internal gaps and incomplete adjustment pairs. Inspect `actions.etf.withheld_cash_days` and `actions.stock.withheld_cash_days` for conflicts. Check the source directory's `README.md`, `SOURCE_REVIEWS.md` and `flag_definitions` before resolving them.

Failures such as duplicate dates, missing required tables, unflagged invalid prices or unreconciled action totals block the release. A disclosed issue can leave unrelated observations usable. Reported zeros, absent adjusted prices, flagged identity discrepancies and internal gaps remain visible. Never sum overlapping warning counts as a total of unique rows.

## Read a dated screen

The date is an exchange-local session. Omitting it uses the last recorded session in each requested market. There is no implicit holiday fallback. The optional `--lookback` changes both window lengths. The default uses 21 dates for two 20-session calculations.

1. Count confirmed zero-volume days in the latest 20 sessions **including** the selected date. The last positive date is limited to this window. Read the valid-session count alongside both results.
2. Divide selected volume in shares or ETF units by the mean and separately the median of the preceding 20 sessions **excluding** the selected date. Keep confirmed zeros in the baseline. Require complete usable observations and split coverage. A zero denominator withholds that ratio.
3. For a market exception, rerun with its listing ID, date, lookback and the same `--audit-id`. In the JSON inspect `observations` for raw fields, source ID, flags, date, usability and reasons. Market scans keep a compact date-to-status map. The source key is the release digest plus listing ID and trade date. Verify cash events separately.

| Observation | Interpretation |
|---|---|
| `usable` | Positive reported volume with valid identity, price range and source. Check adjustment eligibility separately. |
| `reference` | Reported zero with a reference mark. No positive trade established. |
| `missing` | No price record on this expected session. No substitution. |
| `disputed` | A source, price, identity or volume issue blocks use. |

Data operations should check a missing or disputed observation against the exchange record. For confirmed zeros, capital markets can request quotes at the intended size. Volume alone cannot establish spreads, execution cost, flows or NAV tracking.

## Reproduce or refresh

The [registry](../src/tuna_farm/history.py) keeps audit and screen reports under distinct IDs. `state.json` tracks the current accepted audit and most recent attempt. A failed refresh retains the earlier pointer and produces a warning on reuse. If the original bytes were overwritten, the reader refuses the new file. Retain each permitted source release separately for replay. Use `--audit-id` with `--db` pointing to an identical archived file. The registry stores references and reports, without a second database copy.

`--date` selects the observation date in the revised history. `--as-of` takes an ISO timestamp with a time zone and rejects a release updated or first seen locally after that cutoff. It does not select an older release automatically. Historical availability of each correction is unknown. All results remain retrospective. No latest profile, fee or index label is used to establish a past mandate.

Keep source data and generated reports outside Git and unapproved services. The reader does not fetch updates, check the Parquet export, or change portfolio results. See [the delivery plan](implementation-plan.md#first-release) for the remaining pilot work.

## Regression tests

~~~powershell
python -m unittest discover -s tests -p "test_history*.py"
python -m unittest discover -s tests
~~~

Tests use temporary synthetic databases. They exercise corrections, rejected refreshes, read-only access, ticker reuse, missing sessions, market holidays, malformed records, coverage, splits, cash conflicts and the two volume windows. Reproduce the [four KRX examples](project-status.md#four-checks-for-the-first-release) separately with the dated release.
