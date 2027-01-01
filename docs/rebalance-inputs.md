# ACE rebalance input guide

**Historical desk review · Pending independent review.** Use the [synthetic case builder](../src/tuna_farm/rebalance_demo.py) for the JSON structure and the [replay checks](../src/tuna_farm/rebalance.py) for validation. Keep three sources separate.

- [Public ACE evidence](../src/tuna_farm/rebalance_evidence.py) compares creation baskets and NAV around published dates. A date alone cannot establish a release time. Basket changes cannot establish fund trades or effective index weights.
- A `historical` case uses permitted, versioned desk records. Retain the original files and source mappings in approved private storage. Keep positions, orders, notes and credentials outside Git, public dashboards and external services.
- A `synthetic` case uses invented dates, weights, quotes, fills and returns. Never relabel a simulation as historical evidence.

## Build one UTF-8 JSON object

Set `schema` to `ace-rebalance-v1`. Give the decision a stable `case_id`, a `question`, a `horizon` and a `data_kind`. Copy `fund_id`, `isin`, `strategy`, `currency` and `benchmark_id` from the [pilot identity table](ace-pilot.md#pilot-scope). Preserve ticker strings, including leading zeros. Use KRW throughout.

Each object in `runs` needs the same `case_id`, a distinct `run_id`, a `context` and at least one analysis section. IDs start with an ASCII letter or digit and allow letters, digits, underscores and hyphens up to 96 characters.

- Repeat `data_kind`, `fund_id`, `strategy`, `currency` and `benchmark_id` in each context. Keep `mandate` and `hedge_policy` constant. Supply `phase`, `as_of`, `owner`, a different `reviewer` and a versioned `input_ref`.
- Use ISO 8601 timestamps with UTC offsets. Cutoffs increase strictly and historical cutoffs cannot be in the future. Optional `context.evidence` rows contain exactly `source_ref`, `observed_at` and `available_at`. Observation must precede or equal first availability, which must be at or before cutoff.
- Omit unavailable optional sections. Contradictory inputs invalidate the replay. Inspect warnings and `pending_checks` even when calculations succeed.

## Choose one workflow

**Manager proposal without an index event.** Submit one `monitor` run. Omit `announcement_at`, `effective_at` and `index`. A portfolio alone is sufficient. Add market, execution or performance evidence only when supported.

**Dated index event.** Repeat the same verified `announcement_at` and later `effective_at` in every context. Start with the forecast. Stop after any consecutive stage if later evidence is unavailable. Preserve the earlier runs unchanged. If the original forecast is missing, leave forecast accuracy unresolved.

| Phase | Cutoff and evidence |
|---|---|
| `forecast` | Before announcement. Include only `index.prior_drifted` and `index.forecast` alongside the valuation basis and optional opening portfolio. |
| `announcement` | From announcement until just before effectiveness. Add `announced` and any available `corrected` file. Keep trading and performance sections out of both early stages. |
| `implementation` | Carry forward all index versions. Add corrections when known and `effective` only after effectiveness and receipt. Freeze any `market` and `execution` plan before fills. Use `fills: []` and `fills_complete: false`. Omit returns and attribution. |
| `post` | At or after effectiveness. Add the effective file when available. Repeat the exact market and order plan. Only `fills` and `fills_complete` may change within execution. Every fill must follow the implementation cutoff. Add supported performance sections. |

## Reconcile the sections

Use the [underlying analysis fields](inputs.md). Every section except `index` needs `currency`. Include the matching `benchmark_id` in `portfolio`, `tracking` and `attribution`.

**Index and opening book.** Set `index.valuation_basis`. Each version contains only a distinct `source_ref`, `available_at` and a `weights` map. Preserve each version once seen. Use the same security IDs throughout, with explicit `CASH` and confirmed zeros. Every index vector must sum exactly to one. Never infer a missing weight. Forecast distance is half the sum of absolute differences between forecast and selected index weights.

Supply the opening `portfolio` with its source, observation and availability times. Its rows must match the full union and prior benchmark weights. Reconcile fund weights including cash. Freeze the book once supplied. Passive PMs document sampling in `rationale`. Active PMs supply reasons and, when supported, `target_weight` on every row including cash. Without explicit targets, proposal turnover remains unknown.

**Market and execution.** Hold the signed equity `trade_value` fixed across two quote cutoffs. Buys are positive, sales negative. Exclude cash. Use absolute trade value divided by gross absolute trade value for each basket weight. Exclude observations arriving after `current_at`. Check paired coverage and half-volume stress days. Sizing after the baseline makes the comparison retrospective.

Execution requires that market list. Reconcile signed order quantities times reference prices by security and in gross. Freeze the estimate, total net assets, reference terms and orders. When the fill feed is incomplete, set `fills_complete` to false and supply only verified fills. A complete feed can still show partially filled orders. Compare costs on matched quantities. Positive slippage is adverse.

**Performance.** Use aligned daily `nav_returns` and `index_returns` on the exact KRW price variant, with `basis` set to `price`, `frequency` to `daily` and the mandate’s `periods_per_year` between 2 and 366. Use one consistent KST valuation time. Post-review returns must start at or before effectiveness and end later. Verify the calendar independently. Optional attribution requires matching periods, basis and returns, starting weights and compatible security returns. Retain any residual.

## Preserve the decision

An optional top-level `note` links to the first run only. Use [journal fields](../src/tuna_farm/journal.py) with `kind` set to `note`, `origin` to `human`, a unique `id`, `owner`, `run_id`, cited `source_refs` from that run, `finding`, `hypothesis`, `counterargument` and `next_check`. Record independent reviews separately. A successful replay grants no trading authority.
