# Official fund records

Use `review_records(base, records)` from [fund_records.py](../src/tuna_farm/fund_records.py) to attach permitted fund accounting, index operations and investment records to the matching [ACE disclosure](../src/tuna_farm/ace_disclosure.py). The public creation basket stays separate. Each run covers one fund, one share class and one valuation. Keep input and output in the authorized local data directory, outside Git. A record reference identifies evidence. It cannot confer data rights or establish source approval.

## Input envelope

The following example uses a real pilot identifier with **illustrative values and dates**. The top-level identity fields must match the base exactly.

~~~json
{
  "schema": "fund-records-v1",
  "fund_id": "469150",
  "isin": "KR7469150007",
  "strategy": "passive",
  "currency": "KRW",
  "benchmark_id": "FNG-AITOP3-KRW",
  "snapshot_date": "2026-12-23",
  "cash": {
    "source_ref": "example-cash",
    "version": "v1",
    "observed_at": "2026-12-23T15:30:00+09:00",
    "effective_at": "2026-12-23T15:30:00+09:00",
    "available_at": "2026-12-23T18:30:00+09:00",
    "amount": 1000
  }
}
~~~

The [pilot table](ace-pilot.md#pilot-scope) lists the ten current identities. Confirm the exact benchmark, currency conversion and return convention for the selected mandate before supplying levels. The base provides the review cutoff `as_of` and the NAV series. The example time is for testing only. Use the actual valuation and availability times. Follow the [private import steps](ace-pilot.md#attach-team-files) for a registered run.

Every section uses the five provenance fields shown under `cash`. Use opaque IDs of 1–96 letters, digits, underscores or hyphens starting with a letter or digit for `source_ref` and `version`. Keep URLs, file paths, manager credentials and raw conversations out of these fields. Use ISO 8601 timestamps with UTC offsets. The section records a closing observation and must be effective at that valuation instant on the selected Korean date. All sections share that instant. Each file must be available by the review cutoff. Use a new version and cutoff for subsequent corrections.

## Optional sections

Omit unavailable sections. Do not insert dummy rows. The [synthetic tests](../tests/test_fund_records.py) provide complete passive and active payloads with independent starting weights. Each section accepts only its stated fields plus the five provenance fields.

| Section | Additional fields | Required checks |
|---|---|---|
| `holdings` | `net_assets`, `shares_outstanding`, `rows` with `security_id`, `name`, `issuer_id`, `sector`, `market_value` | Use positive net assets in KRW, whole outstanding units and nonnegative KRW market values for securities only. Reconcile net assets to the same share class's reported NAV × outstanding units exactly. |
| `cash` | `amount` | Explicit nonnegative KRW balance, including a verified zero. No residual is assigned to cash. The simple model does not support financing, leverage or separate liabilities. |
| `benchmark` | `rows` with `security_id`, `benchmark_weight` | Use official effective weights as fractions of one, including an explicit `CASH` row. Include confirmed nonmembers with zero weight. No rescaling of rounded or incomplete weights. |
| `manager` | `rows` with `security_id`, `rationale` and optional `target_weight` | Passive entries identify documented sampling reasons. Remaining nonzero differences are unexplained. Active entries describe manager rationale. Only supply target weights with manager evidence for the complete union including cash, summing to one. Without explicit targets proposed turnover stays unknown. |
| `tracking` | `basis`, `frequency`, `periods_per_year`, `calendar`, `rows` | Require the exact price series, valuation dates and action records below. |
| `attribution` | `start_at`, `end_at`, `basis`, `no_distributions`, `rows` | Require opening weights and aligned security returns. Do not reuse the closing holdings. |

Use stable security IDs across both portfolios. For a verified benchmark-only security include a zero `market_value` in the fund file. Unknown IDs and absent weights are unresolved. The current reader has no rounding or accounting tolerance for net assets. If the issuer's rounded NAV cannot reproduce the official asset total, operations must resolve that discrepancy before using the comparison.

## Daily returns and attribution

Set `basis` to `price` and `frequency` to `daily`. Supply the approved annualization convention in `periods_per_year`. The daily reader checks the range 2 through 366 and requires a fixed KST valuation time across sessions. A variable schedule needs separate validation. The `calendar` array holds one object per official valuation, with timestamp `at` and positive `benchmark_level`. It must include all NAV dates from the selected start through the snapshot, in order. Confirm the expected session calendar independently. If both sources omitted the same date, their agreement alone cannot establish completeness.

For every adjacent pair, supply a row with `start_at`, `end_at`, `nav_return`, `benchmark_return`, `split_ratio` (new units per old unit, 1 when verified unchanged), and `distribution` (cash per unit on the aligned ex-date, 0 when verified absent). The source must support the corporate actions. Never substitute a record date for an ex-date. Returns use decimal fractions. The comparisons check

- NAV price return = ending NAV × split ratio ÷ starting NAV − 1.
- Benchmark price return = ending KRW benchmark level ÷ starting KRW benchmark level − 1.

The price basis excludes cash reinvestment. A payout can affect the observed NAV change. Do not interpret this difference as investor total return. The return reconciliation allows absolute numerical error of 1e−12 for floating-point arithmetic. This is a software check, independent of risk limits. The existing [tracking calculation](../src/tuna_farm/analysis.py) compounds aligned daily returns and annualizes sample volatility of daily differences. A single interval leaves annual risk unknown.

Attribution covers the complete tracking period. Each row has `security_id`, `name`, `sector`, starting `fund_weight`, starting `benchmark_weight` and `total_return`, including explicit `CASH`. The existing [attribution engine](../src/tuna_farm/attribution.py) uses security total returns. Set `no_distributions` to true only when the evidence establishes that no fund or underlying distributions cause price and total returns to differ over the period. Otherwise attribution stays unresolved. The result retains the residual. Independent review is required to explain it.

## Reading the result

The output preserves accepted `holdings`, `benchmark`, `cash`, `net_assets`, `shares_outstanding`, `sources`, `issues` and the engine sections `positions`, `tracking`, `attribution`. An unavailable engine section is null. `missing_fund_weight` measures the fraction of net assets lacking recorded holdings or explicit cash. `missing_benchmark_weight` measures the fraction absent from the benchmark file. These are unknown if the denominator or file is unavailable. `unresolved_ids` lists unmatched identifiers even if totals reconcile. `sampling` and `unexplained_drift_ids` keep passive intent distinct from measured differences.

The `manager` list preserves separately supplied rationale and explicit targets. The `actions` list records each supplied distribution or split against the end of its return interval.

Missing sections and undercoverage preserve other valid evidence. A contradictory, stale or malformed submission raises `ValueError`. Preserve the prior verified run and resolve the affected record. A successful validation establishes arithmetic and input consistency only.
