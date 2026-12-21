# Tuna Farm implementation plan

**Research draft · 21 December 2026 · Pending human review**

The local pilot covers one long-only equity ETF in one reporting currency per run. A passive manager can investigate drift from the effective index. An active manager can compare holdings with the benchmark and test a proposed allocation. Both can review NAV performance, check how ETF shares traded and record a decision even when no rebalance is scheduled.

[Tuna Farm ETF in FINOS Workspace](../README.md) links four tabs through the fund selector. Each analysis produces a Korean research draft and a JSON result. See the [input guide](inputs.md) for the required data and the [review sheet](basket-review.md) for a portfolio decision. The examples use synthetic data. The pilot has no live feeds, external model calls or authority to approve fund limits.

## Research before launch

Three more tabs follow an index idea through design, validation and paper trading. They use experiment IDs. Keep the idea ID across experiments and record the inputs, candidate rules, owner and cutoff for each one. If the product launches, link the experiment to the ETF case and retain both IDs.

| Order | Deliverable | Acceptance check |
|---|---|---|
| 1 | [Idea and experiment history](research-lab.md) | Save the hypothesis and alternatives, register every method before calculation, then append starts, failures, rejections, decisions and reviews. Recover interrupted trials and refuse conflicting replays. |
| 2 | [Methodology and constraints](index-engine.md) | Turn a structured investment idea into versioned, executable selection, weighting and maintenance rules. Test the stated AUM and stressed liquidity. Record which constraints each infeasible design violates. Only documented limits can support a capacity conclusion. |
| 3 | [Backtest and selection diagnostics](research-statistics.md) | Replay the known universe against parent, peer and simple alternatives. Include scored rejects in the comparison family. Account for every attempt, including failures and unfinished trials. Show PSR, DSR, effective trials, PBO, assumptions and withheld estimates. Freeze the choice before inspecting holdout results. |
| 4 | Prospective paper portfolio | Append dated observations with the same frozen method. Separate historical validation, forward index, net paper portfolio and actual fund records. Preserve missing observations and failed steps. |
| 5 | Launch review | Match the comparison period, currency and return basis. Assess replication capacity, investor outcomes and commercial demand separately. Record holds, reasons, alternatives and reviewer actions. |
| 6 | [Launch timing estimates](launch-research.md) | Compare now with delayed scenarios using only mature, available peer outcomes. Check chronological errors against a baseline before showing estimates. Withhold unsupported rankings. |
| 7 | Post-launch review | Link a dated ETF run and subsequent outcomes to the frozen recommendation. Compare with the original hypothesis and keep contrary evidence and follow-up reviews. |

The local pilot uses deterministic templates and dated files. The demo replays synthetic periods. Production research needs an approved point-in-time universe including delistings and corporate actions, continuity checks against market calendars, licensed feeds, reviewed limits and costs, and a complete history of launched and closed products. A pre-launch selection model also needs the full set of considered and deferred ideas. Preserve contemporaneous recommendations before measuring performance. Validate on unseen vintages before operational use. Portfolio and product decisions remain with human reviewers.

## ETF review priorities

| Priority | Deliverable | Current status and acceptance check |
|---|---|---|
| 1 | FINOS Workspace and ETF journal | Verify ten ETF widgets and six product research widgets on the local dashboard. Add manager drafts and selected Trading-R1 turns, switch funds, check owner filters and reload prior cases. |
| 1 | Shared portfolio review | Use `monitor` with no event dates. Verify both mandates on supplied holdings, benchmark weights and cash. Distinguish passive drift from active positions and optional targets. |
| 2 | Performance and ETF trading | Reconcile single-period contributions and residuals. Check matched NAV performance and secondary-market quotes separately. Compare estimated flows with any official records. |
| 3 | Rebalance review | Reproduce index changes, market conditions and post-trade costs on a completed event. Flag any missing evidence by affected weight or value. |
| 4 | Manager resources and cases | Collect alongside the first review. Link the version used, contemporaneous interpretation, counterargument and independent follow-up to the same research case. |
| 5 | Issuer research and portfolio risk | Planned. Explain earnings and risk contributions where they could change the decision. |
| 6 | Historical validation and team deployment | Replay unseen cases, measure misses, and resolve access, retention and review responsibilities before shared use. |

### What the pilot must demonstrate

1. **Passive monitoring.** Explain an index mismatch from positions, cash and issuer exposures. Check whether NAV tracking and an investor's traded price tell different stories.
2. **Active monitoring.** Inspect overweight and underweight positions, compare the proposed allocation with actual holdings, and check whether return contributions support the manager's account. Withhold unsupported causes.
3. **Rebalance.** Replay a completed review from the frozen forecast to actual fills. A second analyst should reproduce the numbers, identify unsupported conclusions and retrieve each manager's original note. Historical validation with approved data remains outstanding.

## Records needed for the pilot

Select a passive and an active equity ETF with comparable dated positions and returns. Include a completed index review with an archived rulebook, official results, additions, deletions and market observations at both cutoffs. Reserve another event for independent testing. Apply each fund's reporting currency and hedge policy.

The team still needs to select the funds and benchmarks, set the review date and confirm data rights, fund size and approved tolerances. The repository contains no historical fund files. Use the synthetic cases to test the calculations while the team gathers the records.

| Proposed owner | Records needed | What remains unresolved if missing |
|---|---|---|
| Portfolio managers | Mandate, holdings, cash, documented sampling decisions or active theses, optional dated targets | Keep intent unresolved without evidence. Omit proposed turnover if no full target exists. |
| ETF research and index operations | Fund and share class IDs, exact benchmark variant, dated rules, selection universe, prior constituents, notices, corrections and effective weights | Rule reconstruction and forecast accuracy. With only official snapshots, limit the result to observed changes. |
| Equity research | Dated filings, earnings releases, split history, prices and any permitted historical consensus snapshots | Withhold unsupported valuations, surprises or revisions. Continue with supported reported earnings. |
| Risk and fund operations | Holdings, cash, corporate actions, classifications, matched returns, official NAV and benchmark series | Identify which risk, tracking or fund-level comparisons lack support. Index changes can still be examined. |
| Capital markets | Time-aligned per-share NAV, ETF price, bid, ask, traded value, comparable shares outstanding and official flow records | Withhold unavailable quote metrics. Treat estimated flows as unconfirmed until reconciled. |
| Trading and data governance | Approved input locations and uses, fund size, flows, transfer records, liquidity, cost assumptions and any permitted fills | Restrict access to authorized records. Label modeled trades and costs as estimates. Withhold claims about realized execution. |

## 1. Review the portfolio at a known cutoff

Use a stable case ID and a new run ID for each dated analysis. The run includes a version, input digest, source references and failed checks. Keep the original dated input bundle separately. Its digest alone cannot reproduce a run.

- Record the mandate, horizon, currency, hedge policy, return conventions, valuation times, cutoff and time zone for each run. Save the code version, parameters and input versions.
- Give each record a stable ID. Store its permitted source reference, page or row, observation time, first availability, effective time and retrieval time. Link corrections to prior versions. Exclude evidence with unknown or late availability from the forecast.
- Link each result to its input IDs, formula, units, denominator, coverage and check results. Keep facts, estimates and hypotheses distinct. Preserve failed checks on reruns.
- Resolve security and issuer mappings as of the event. Check for duplicates, stale prices, missing rows and conflicting versions. Reconcile weights including cash to the stated total before normalization. Require evidence of nonmembership before assigning zero.
- Withhold an affected conclusion when a material check fails or cannot finish. Record the missing evidence, affected weight, owner and next action. Continue independent calculations.

Keep licensed inputs, restricted outputs, credentials and unpublished orders outside Git in approved storage. Treat local HTML exports and journal entries as research records. Use read-only sources. Exclude external synchronization, order routing, official file changes and automatic distribution.

### Compare the portfolio with the benchmark

Supply the union of fund, benchmark and proposed holdings with explicit weights and a cash row, even at zero. Verify each vector totals one. Active share is half the sum of absolute fund-minus-benchmark weight differences. Overlap sums the smaller weight in each pair. Both include cash. Combine share classes for issuer concentration, excluding cash from the issuer ranking. Sector totals include the cash sector.

- **Passive.** Investigate drift against the effective index. Confirm sampling, cash flows, corporate actions and valuation timing before assigning a cause.
- **Active.** Review each tilt against the manager's rationale. If a complete target is supplied, calculate target minus actual weight per row and half the sum of absolute gaps for one-way turnover. This is a scenario before flows, fees and execution constraints. Preserve the distinction between a benchmark, a proposed target and a live position.

## 2. Explain returns and ETF trading

Use the appropriate dates and denominators for each analysis. When performance and attribution are supplied together, match their periods, return basis and reported totals.

| Question | Calculation and interpretation |
|---|---|
| How did the fund perform? | Compound aligned NAV and benchmark returns separately. Subtract benchmark from NAV. Annualize the sample standard deviation of periodic differences. Interpret these as tracking measures for passive mandates and excess return and realized active risk for active mandates. |
| Which positions contributed? | For one common period multiply each starting fund-minus-benchmark weight by that security's total return. Include an explicit `CASH` row and return. Aggregate by sector. Reconcile to reported excess return and keep the unexplained amount. Current holdings cannot substitute for starting positions. |
| How did ETF shares trade? | Compare market price with contemporaneous per-share NAV, and quoted spread with the bid-ask midpoint. Check quote age, trading hours and daily value. A spread alone cannot establish executable cost at a given size. |
| What changed net assets? | Value the change in shares outstanding at ending NAV per share. Add starting shares times the change in NAV per share. Retain the residual. Confirm share splits and distributions separately. The first term estimates net flows. Official creations and redemptions require independent records. |

## 3. Replay the rebalance and evaluate execution

For a manager's proposed reallocation without a dated index event, use `monitor` with active targets and the available market or execution records. For a dated index review, open a separate case and supply the announcement and effective times. Keep manager choices separate from index requirements.

1. **Freeze the forecast.** Preserve the point-in-time projection before opening the official file. Reconstructing eligibility, buffer, cap and discretion rules from historical universes remains separate work.
2. **Compare index files.** Input drifted prior and target weights on one valuation basis. Preserve announced, corrected and effective versions. Explain each difference with the applicable clause, price move, corporate action or provider notice. Keep unresolved reasons visible.
3. **Measure the change in market conditions.** Compare paired prices, spreads, daily value, annualized volatility and closing auction value at two dated cutoffs. Use fixed trade notionals and participation. Report weighted and traded-value coverage, blocked estimates and a halved-volume scenario.
4. **Reconcile fund records.** Operations supplies a frozen trade list after cash, flows, transfers and corporate actions. Reconcile creation and redemption baskets separately. These reconciliations remain outside the pilot. Index turnover alone cannot establish actual trades.
5. **Evaluate fills and tracking.** Compare estimated and realized costs on the same filled quantity. Show unfilled balances only with a complete feed, explicit fees, signed slippage and residual. Compute tracking difference and annualized tracking error independently. Investigate material misses with a reviewer.

## 4. Build the case and resource library

Register each run in the local SQLite journal. Register a skill, material, template or script by owner, scope, approved location and version. Use a new ID for each version. Link the exact resource to a case note, preserve contrary evidence and record what would change the decision. Add a separate review against the note, resource or run. Keep a retrospective under its own run ID.

The [FINOS journal form](agent-journal.md) saves a manual draft or imports one completed structured Trading-R1 turn from a manager's configured inbox. It checks the fund, run and cited evidence before saving. The same journal supports a Python client and an optional structured OpenAI response hook. A draft cannot change calculated results or grant approvals. Team deployment and live model invocation remain separate work.

## 5. Plan issuer and portfolio risk analysis

### Explain earnings and valuation

Screen the entire basket. Create separate rankings by portfolio weight, absolute active weight and potential impact of missing data. Combine the top names from each list using a configurable count per list. Add large risk contributors when the risk model is available. Show why each issuer qualified and what share of the basket the notes cover. Combine share classes for issuer ranking while preserving security-level calculations.

1. Extract revenue, operating margin and diluted earnings per share (EPS) from dated disclosures. Compare with the same fiscal quarter a year earlier. Record reporting currency, fiscal period, one-off items and any guidance change. Separate reported and adjusted results.
2. Match trailing 12-month EPS and price on the same currency and split basis. Calculate earnings yield as EPS divided by price. Retain losses in the yield and mark price-to-earnings multiples undefined when EPS is nonpositive.
3. Where archived estimates exist, compare actual EPS with the last comparable consensus available before release. Measure revisions between two dated snapshots for the same forecast period. Calculate forward price-to-earnings using positive forecast EPS and label the fiscal year. Leave unavailable estimates unknown.
4. Report each security's weight times earnings yield, the sum of covered weights and the covered weighted average. Show unknown weight separately. Compare the fund with its exact index. Hold prices and earnings fixed to isolate the effect of the rebalance, then update prices and earnings in that order.

Compare the issuer's valuation with its own dated history and sector peers on a common earnings basis. End each note with the basket implication and a competing explanation. Did a higher earnings yield come from stronger earnings or a lower share price? Apply earnings to eligibility only when the governing rules require it.

### Attribute portfolio risk

Estimate a common sample covariance matrix from aligned daily total returns available at the risk cutoff. For the pilot, use 252 observations and multiply daily covariance by 252 to annualize. Record gaps, common dates, calendar and currency. Test a shorter window. Flag unstable estimates and missing histories, including new listings. Withhold whole-basket risk if the model cannot cover material exposures.

Use portfolio weights for total risk and fund weights minus benchmark weights for active risk. For either weight vector `x` and covariance matrix `Σ`, calculate volatility as `sqrt(xᵀΣx)`. Each security contributes `xᵢ × (Σx)ᵢ / volatility`. Preserve negative contributions and reconcile the sum to volatility. At zero risk, report zero volatility and leave relative shares undefined.

Aggregate contributions by issuer and sector. Show concentration, industry and factor tilts where dated data permit. Compare pre- and post-rebalance risk using the same covariance matrix. Keep modeled active risk separate from realized tracking error. For the latter, use annualized sample volatility of matched NAV and benchmark return differences. Calculate tracking difference from separately compounded returns, fund minus benchmark.

## 6. Improve the process after each review

When an assumption fails, preserve the permitted evidence and add a test. Record whether the issue came from inputs, a calculation, a rule interpretation or a decision. Version the fix, then replay the event and the independent holdout before expanding its use.

### Test before using historical results

These synthetic examples define expected behavior across the roadmap. Earnings and modeled portfolio risk are future checks. They set no fund limits.

| Test input | Expected result |
|---|---|
| Fund weights 70% equity and 30% cash, benchmark 90% equity and 10% cash | Report 20% active share, 80% overlap and a 20 percentage point cash overweight. |
| The same active fund proposes 80% equity and 20% cash | Show a 10 percentage point increase in equity and 10% one-way turnover. Without a target leave turnover unknown. |
| Equity returns 5% and cash earns zero with the same starting weights. The reported fund lags by 105 bp. | Attribute −100 bp to weights and retain a −5 bp residual. |
| Shares outstanding rise from 100 to 110 and NAV per share rises from 10 to 12 | Explain the 320 asset increase with 120 of estimated flows and 200 of NAV change in the same currency. |
| March cutoff, March results first published in April | Exclude the results from the forecast. Permit them in a dated retrospective. |
| A 40% holding yields 10%, a 20% holding yields −5%, and 40% lacks earnings data | Report 60% coverage, 3 percentage points of known contribution and 5% covered earnings yield. Leave full-basket yield unresolved. |
| Fund weights 60% and 40%, benchmark 50% each, uncorrelated annual volatilities 20% and 15% | Active volatility is 2.50%. Contributions are 1.60 and 0.90 percentage points. |
| A USD 10 million basket moves from 98% and 2% to 96% and 4% without flows | Buy and sell USD 200,000 each. One-way turnover is 2%. At 10 basis points per side, cost is USD 400, or 0.4 basis points of NAV. |
| Only the 98% target row arrives, with no confirmed cash or deletion | Flag the 2% gap. Withhold trades and turnover. |
| Return series have equal lengths but different dates or incompatible dividend conventions | Block the affected tracking comparison and identify the mismatch. |

## Complete the pilot

Run the [research workflow](etf-research.md#a-research-workflow-for-llm-agents) first with deterministic calculations and a template. Compare the held-out review with an independent analyst's reconstruction. Record unsupported claims, missed exceptions, unexplained weight and end-to-end review time. Add optional evidence-linked drafting only after the calculations pass independent checks.

The [README](../README.md) covers setup, execution, test commands and remaining limitations. Keep the [project instructions](../AGENTS.md) current as the pilot changes.
