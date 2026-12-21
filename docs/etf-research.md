# Basket research for index ETFs

**Tuna Farm · Research proposal · 19 December 2026**

When one dividend index yields more than another, what explains the gap? Is it stronger cash generation, a heavier position in banks, or a handful of companies whose prices fell? Change one index rule at a time and measure the resulting shift in yield, sector exposure and dividend risk.

> **Recommendation**\
> Make the unit of research a decision about a basket. Require a comparator, a measurable exposure, an implementation estimate and a condition that would change the decision. Start the LLM pilot with a review of a completed rebalance.

## Four decisions for the team

| Decision | Main comparison | What the meeting should settle |
|---|---|---|
| Design or license an index | Candidate, parent universe and simplest investable alternative | Which rules earn their cost? Where could the index miss its objective? |
| Explain performance | Two comparable indexes, then each fund against its own benchmark | How much came from exposures, rule changes and fund implementation? |
| Manage the portfolio | Actual positions and cash against the effective index | Which differences are intentional, costly, temporary or unexplained? |
| Assess investor experience | Executable prices at a stated size against contemporaneous fair value | At what size and time can an investor enter or exit efficiently? |

## What to standardize

Give every product the same research questions and evidence requirements. Let each asset class supply the measures. A bond fund can match its index duration while taking very different credit risk. A thematic fund can own many names yet depend on one customer cycle. A single cross-asset score would conceal both.

The highest-value role for a large language model (LLM) is to find evidence, compare rulebooks and draft explanations for discrepancies. Reproducible analytics measure the discrepancy. A person decides what to do about it.

## Scope and use

This report covers index-tracking mandates across asset classes. The operating model is a proposal. The examples use synthetic numbers. No holdings, approved risk limits, data licenses or jurisdiction were supplied. The linked disclosures describe specific practices and do not establish an industry standard or a return advantage.

Use the [basket review sheet](basket-review.md) to prepare a committee decision. The [repository instructions](../AGENTS.md) guide the assistant. The repository guide explains how to maintain those instructions.

## What investment firms have demonstrated

The closest precedents solve different parts of the problem. The right column proposes how an index ETF team could adapt each one. The sources describe deployment or design, with no independent estimate of the effect on ETF returns.

| Evidence and status | What the organization describes | Application to an index desk |
|---|---|---|
| [Norges Bank Investment Management, 2025 report, p. 34](https://www.nbim.no/contentassets/99fa5525f1a947d6b7231101832bfb40/responsible-investment-2025.pdf#page=34) · deployed | LLMs screen each new equity holding on entry. Flagged risks trigger deeper searches. Staff review daily assessments before decisions. | Screen additions for corporate events and classification disputes. Send material exceptions to the PM. An alert gives no authority to exclude a member. |
| [Sumitomo Mitsui DS, AIR launch](https://www.smd-am.co.jp/news/news/2025/NewsRelease_20251022/) and [implementation interview](https://note.smd-am.co.jp/n/nde467e0516f7) · in use, Japan | Specialist agents extract disclosures, check facts and study news alongside price moves. The team distinguishes exploratory work from the precision of index tracking. | Extract dated evidence in the local language. Have a reviewer check the source passage and the affected basket weight. |
| [Man Group, Alpha Assistant](https://www.man.com/insights/ai-agents-trend) · research demonstration | A researcher sets the question. The assistant uses internal libraries, deterministic functions and specialist models to run simulations. The researcher interprets results. | Give an agent a short list of permitted rule variants. Return every trial and the assumptions behind it. |
| [Franklin Templeton, OpenAI case study](https://openai.com/index/franklin-templeton/) · in development | The team describes connecting agents to structured definitions and relationships between data. It wants portfolio managers to see conflicting research views. | Define index, issuer, share class, return series and effective date once. Include the strongest counterargument to a proposed product. |
| [Balyasny, OpenAI case study](https://openai.com/index/balyasny-asset-management/) · reported internal use | A central group supplies evaluation and controlled tools. Investment teams tailor workflows. This is a multi-strategy manager. | Share one calculation library across desks. Test equity, credit and derivatives workflows on separate historical cases. |

### Two ETF and index examples with different mandates

The [LG QRAFT active ETF filing](https://www.sec.gov/Archives/edgar/data/1547950/000121390026037280/ea0284353-01_497.htm) describes an adviser consulting a multi-agent database. A separate [holdings report](https://static1.squarespace.com/static/5e99253e8e3ed61586e534b6/t/68a3f53806b8e03d67c88601/1755575608312/LQAI_Holdings_Report.pdf) identifies LLM-generated commentary. These disclosures support an example of reporting. They do not show an LLM setting a passive index.

[MSCI Strategy Explorer](https://www.msci.com/data-and-analytics/index-data/strategy-explorer) describes matching business segments to explicit criteria and aggregating linked revenue. [MSCI IndexAI Insights](https://www.msci.com/indexes/solutions/msci-indexai-insights) offers comparison against licensed data and methodology documents. These are provider capabilities. Verify access, historical coverage and permitted use before adopting either workflow.

## One comparison standard across products

A useful peer group starts with the investor's intended exposure. A currency-hedged and an unhedged fund may hold identical stocks. Put them together for holdings analysis and separate them when ranking currency-sensitive returns.

### Fix the comparison before looking at returns

1. Write the investor use case, horizon, base currency, hedge policy, acceptable risk and expected order size. Select the parent market, the closest investable peer and a simple rule that could replace the proposal.
2. Identify the exact index series and fund share class. Record the price, gross total return or net total return convention, dividend treatment, withholding assumptions, fees and valuation time. Keep the mandated series intact for tracking.
3. Align observation dates, holidays, FX fixes and return intervals for peer comparisons. Explain remaining differences. Publish a separate panel for mismatched histories or strategies. Record why each peer qualified.
4. Freeze the data that were available at the decision cutoff. Retain publication, observation and effective times, source versions and corrections. Keep backtests, live index results and live fund records separate.

### The common scorecard

| Question | Required evidence | Interpretation |
|---|---|---|
| Does it deliver? | Target exposure now, historical range, worst drift, data coverage by weight | A high average can hide a breach between reviews. |
| What does it add? | Weighted overlap with peers, active exposures to parent, impact on a reference portfolio | Two different baskets can depend on the same market factor. |
| Where is risk concentrated? | Top issuers, risk contributions, common shocks, loss under stress | Include concentration in country, sector, maturity or counterparty. |
| Can we implement it? | Turnover, largest orders, available liquidity and cost at several fund sizes | One difficult trade can determine capacity. |
| Did the investor receive it? | NAV tracking, spread, depth, premiums and discounts, execution costs | Separate portfolio performance from entry and exit costs. |

### Decide without a misleading ranking

Apply mandate, data, operational and liquidity requirements first. Mark each as pass, fail or unresolved. For the surviving candidates, show what extra exposure costs in turnover, concentration and fees. Challenge any candidate that is worse on every relevant measure. Document what trade-off the committee accepted.

For a reference portfolio, specify which asset funds the purchase. For example, moving 10% of total portfolio value from broad equities to a theme changes each additive exposure by 10% of the difference between the two baskets. Recompute volatility and other nonlinear measures for the whole portfolio.

## Which index rules deserve their cost?

Start with an economic hypothesis. For a quality dividend ETF, the proposed screen might reduce exposure to dividend cuts while preserving most of the parent's income. Decide how to measure cuts, the observation horizon and the tolerable income sacrifice before testing.

### Turn the rulebook into a reproducible specification

| Part of the rulebook | Questions the analyst must resolve |
|---|---|
| Universe and selection | Which listings, float, liquidity, size, rating and seasoning tests apply? How do missing fields, ties, multiple listings and eligibility disputes resolve? |
| Weighting | Which date supplies weights? How do caps redistribute excess weight? What happens if the eligible set cannot satisfy all caps? |
| Maintenance | Which dates govern data, announcement and implementation? Check buffers, fast entries, deletions, mergers, suspensions, holidays and exceptional discretion. |
| Provider and operations | Can the desk obtain historical files, corrections and timely notices? Who handles challenges? Confirm calculation rights, redistribution, licensing cost and contingency plans. |

[MSCI's equity methodology](https://www.msci.com/indexes/documents/methodology/1_MSCI_Global_Investable_Market_Indexes_Methodology_20260331.pdf#page=18) illustrates float and liquidity screens. [FTSE Russell's US rules](https://www.lseg.com/content/dam/ftse-russell/en_us/documents/ground-rules/russell-us-indexes-construction-and-methodology.pdf#page=25) illustrate how banding can reduce turnover around style boundaries. Check the version effective for each historical review.

### An illustrative committee experiment

Assume the only change is a retention buffer for current members. The hypothetical minimum exposure is 60%. The comparison uses the same dates, universe, cost model and fund size.

| Design | Target exposure | Annual one-way turnover | Estimated annual trading cost |
|---|---:|---:|---:|
| Strict cutoff | 64% | 80% | 32 bp |
| Retention buffer | 62% | 45% | 18 bp |
| Wider buffer | 58% | 30% | 12 bp |

At 20 basis points (bp) per dollar traded on each side, the middle rule saves 14 bp annually for two percentage points of exposure. The widest buffer fails the illustrative minimum. Advance the middle rule to stress testing. Ask whether it still clears the minimum during the worst historical drift.

### Try to break the preferred design

Replay point-in-time universes with delistings, data lags, corporate actions and contemporaneous classifications. Shift the review date, vary thresholds and widen spreads. Reserve untouched periods and record failed trials. A historical reconstruction using today's taxonomy needs a separate label. [S&P DJI explains the limits of simulated history](https://www.spglobal.com/spdji/en/research-insights/index-literacy/who-s-behind-the-index/).

## Equities, factors and themes

For a broad equity ETF, test whether the index represents the intended market at a tradable scale. For a factor or thematic ETF, ask how much of the intended exposure survives after controlling for familiar sector, country, size and valuation effects.

### Read the basket like a business

| Lens | What to measure | What could reverse the conclusion? |
|---|---|---|
| Fundamentals | Portfolio-weighted earnings yield, sales growth, margins and cash generation. Show historical percentiles and peer spreads. | A falling valuation multiple may reflect a sector shift. Repeat at fixed sector weights. State the treatment of losses and missing forecasts. |
| Breadth | Weight and count of issuers with positive earnings revisions, returns and dividend growth over the same horizon | A few large upgrades can dominate the weighted average while most issuers weaken. |
| Factors | Standardized exposures against one parent, common model and date. Compare raw and sector-neutral results. | A quality tilt may disappear after matching industry weights. |
| Theme | Revenue share attributable to the theme, confidence in classification, supply-chain role and top customers | A company can mention a technology often and earn little revenue from it. |

Use a shared taxonomy when comparing providers. MSCI's [definition of a relevance score](https://www.msci.com/indexes/documents/methodology/0_MSCI_Index_Glossary_of_Terms_20250410.pdf#page=11) distinguishes business relevance from a measured revenue share. Never substitute one for the other.

### When is an issuer deep dive worth doing?

Two synthetic long-only baskets both show 60% weight-normalized average thematic revenue among covered holdings. For the missing holdings, allow any revenue share between zero and 100%. The lower bound is coverage times the covered average. The upper bound adds all uncovered weight.

| Basket | Coverage by weight | Possible portfolio exposure | Decision at a 50% minimum |
|---|---:|---:|---|
| A | 95% | 57% to 62% | Clears the minimum even at the lower bound |
| B | 60% | 36% to 76% | Unresolved. Review the largest unknowns first |

If a missing issuer in B weighs 20% and audited segment data establish 75% exposure, the lower bound rises to 51%. That one finding resolves the exposure test. Other risk and liquidity checks still apply.

### Explain what changed

Revalue prior holdings at new prices, apply membership and weight changes, then update business data. Report each incremental change and any taxonomy revisions separately. Fix the order because interactions depend on it. [MSCI's digital economy study](https://www.msci.com/research-and-insights/blog-post/the-world-after-covid-19-exploring-the-market-digital-makeover) found that existing firms gaining market weight explained most of the increase in exposure.

## Fixed income and credit

A bond ETF can match the index's average duration and yield while taking more risk in a particular maturity or credit segment. Start at the issue level for cash flows, roll up to issuers for concentration and compare sources of risk at the basket level.

### Compare portfolios on the same basis

| Research question | Measures and checks |
|---|---|
| Where does the income come from? | Show yield to worst, option-adjusted spread, coupon, currency hedge cost and cash drag. State pricing source, settlement date and call assumptions. Separate portfolio yield from the fund's distribution rate. |
| Where does rate risk sit? | Compare effective duration, convexity, key-rate durations and dollar value per basis point (DV01). Shock parallel rates, curve slope and individual maturities. |
| Which credit risks differ? | Map spread duration, rating, seniority, sector, issuer family and currency. Test downgrade, default, recovery, fallen-angel exits and spread widening. |
| Can the PM replicate it? | Compare full replication and sampling. Match risk buckets and test residuals inside them. Check issue size, dealer quotes, freshness, lot size, settlement and executable depth. |
| What will change next? | Project calls, coupons, maturities, new issues, rating changes and eligibility cutoffs. Estimate forced turnover and reinvestment needs. |

Use the same curve, option model and valuation time when comparing analytics. The [ICE bond index methodology glossary](https://www.ice.com/publicdocs/data/Bond_Index_Methodologies.pdf#page=83) illustrates why duration estimates for callable instruments depend on model assumptions.

### A sampling decision that average duration misses

Assume a $100 million portfolio. Both baskets have six years of effective duration. The index has 4.0 years of spread duration and the sample has 4.8. Both have approximately $60,000 of rate DV01. The sample carries an additional $8,000 of spread sensitivity per basis point.

> **Stress result**\
> If credit spreads widen uniformly by 75 bp and government yields stay flat, the sample loses about $600,000 more than the index, or 60 bp of NAV. This first-order estimate ignores convexity, defaults, trading costs and changes in option behavior.

Ask the PM to identify the issuers and maturity buckets that explain the gap. Compare the cost of closing it with the approved risk budget. If initial quotes are indicative or stale, report a range and request executable prices before drawing a capacity conclusion.

For municipal, securitized or emerging-market debt, add the relevant tax, prepayment, convertibility and settlement tests. A comparison without the critical local inputs stays unresolved.

## Commodities, derivatives and multi-asset funds

The holdings file alone may describe the collateral better than the economic exposure. Keep a balance sheet view for assets and liabilities, and a second view for underlying risk. Reconcile both to the same valuation time.

| Mandate | What to compare | A revealing test |
|---|---|---|
| Physical commodities | Units per share, custody, storage and financing, valuation fix and tracking drag | Compare when the local exchange trades while the reference market is closed. |
| Commodity futures | Contract months, curve shape, roll dates, collateral return, margin and position limits | Hold the commodity fixed. Vary the roll window and maturity. Attribute changes to contracts and collateral. |
| Covered calls and buffers | Underlying return, overwrite percentage, strike, expiry, option cost, upside participation and drawdown | Reprice a rally, a sell-off and a volatility jump. Compare outcomes for entry at inception and midway through a reset period. |
| Leveraged or inverse exposure | Reset interval, daily target multiple, realized leverage, financing and collateral | Replay a trend and a reversal with the same ending index level. Compare compounded paths. |
| Currency hedges and swaps | Hedge ratio, reset rule, forward points, basis, counterparty and collateral gaps | Stress an FX jump between resets and a funding spread shock. Separate intentional FX exposure from hedge slippage. |
| Multi-asset and funds of funds | Look-through exposures, overlapping issuers, gross and net risk, risk contributions and layered fees | Compare strategic weights, drifted weights and rebalanced weights. Stress simultaneous equity and bond losses. |

The [S&P commodity index methodology](https://www.spglobal.com/spdji/en/documents/methodologies/methodology-commodity-index-math.pdf#page=22) explains how collateral income enters total return. [Cboe's buy-write methodology](https://cdn.cboe.com/resources/indices/governance/Cboe_BuyWrite_Indices_Methodology.pdf#page=5) shows how a strike selection time and roll day define an option strategy. Verify the actual benchmark variant before attributing a performance gap.

### A two-day test of the benchmark

An index gains 10% and then falls 9.0909%, finishing approximately flat. An ideal daily 2× strategy rises 20% and then falls 18.1818%. Its ending value is about 98.18 for a starting value of 100, before costs. A fund matching that path has delivered its daily target. Calling the 1.82% decline tracking failure would use the wrong comparator.

For derivatives, report gross notional, signed exposure and relevant sensitivities. Reprice nonlinear positions under stress. A balance sheet that sums to 100% of NAV puts no such limit on economic exposure.

## Explain the performance gap

When two ETFs diverge, begin with their indexes. A portfolio manager can track precisely and still lag a competitor because the competitor follows a different rule. Use the same dates, reporting currency and reinvestment basis for this comparison.

### Two sources of the NAV return gap

The following synthetic returns cover the same quarter. Both benchmarks use matching total-return conventions. Fund returns use NAV with distributions reinvested.

| Return or difference | ETF A | ETF B | A less B |
|---|---:|---:|---:|
| Index total return | 8.00% | 6.50% | +150 bp |
| Fund NAV total return | 7.88% | 6.46% | +142 bp |
| Fund less own index | −12 bp | −4 bp | −8 bp |

**Committee takeaway**\
A led B by 142 bp. Its index led by 150 bp, and A's tracking difference was 8 bp worse. Investigate A's tracking shortfall even though it won the performance comparison. The return table alone cannot identify the cause.

### Trace each contribution

1. **Index design.** Reconstruct the same starting universe. Substitute eligibility, weighting, caps and review dates one at a time. Explain sector, factor, duration and currency effects. Disclose interaction terms or run the substitutions in reverse order to show sensitivity.
2. **Fund delivery.** Reconcile accrued fees, taxes, cash, sampling, corporate actions, trading, FX timing, hedges, financing and net lending income. Show the residual. Use actual records before assigning a cause.
3. **Investor execution.** Calculate the investor's result using entry and exit prices, cash distributions and direct costs. Avoid charging a spread twice if fills already include it. A fee already reflected in NAV also stays out of incremental costs.

### Track both level and variability

Tracking difference is the fund's compounded NAV return less the mandated index return over the stated period. Tracking error is the sample standard deviation of matched periodic return differences, annualized using the stated frequency. A stable fee drag can coexist with low tracking error. [Vanguard's tracking overview](https://www.ch.vanguard/en/professional/vanguard-365/what-affects-index-tracking) describes both measures.

For multi-period attribution, reconcile to compounded returns with a documented linking method. Show the effect of holidays, stale marks and different closes before treating a noisy daily series as a portfolio problem. Keep official tracking and timing-adjusted diagnostics side by side.

## Rebalances, capacity and trading quality

Keep three dated files separate. The index describes the target. Fund holdings and cash describe actual positions. The creation or redemption basket describes what an authorized participant exchanges with the fund. [BIS research on bond ETFs](https://www.bis.org/publications/anatomy-bond-etf-arbitrage) documents large differences between those exchange baskets and the portfolio.

### What the desk reviews

| When and who | Decision and evidence |
|---|---|
| Daily · PM and operations | Reconcile positions, cash, distributions, FX, prices and events. Compare NAV with the benchmark. Assign unresolved exceptions an owner and deadline. |
| Before announcement · research | Forecast additions and deletions with information available at cutoff. Label projections. Include uncertain cases and an alternate basket. |
| At announcement · PM and trading | Reconcile official changes to forecasts. Estimate required trades after cash flows, constraints, holidays and settlement. Escalate corrections and infeasible orders. |
| At implementation · trading and capital markets | Compare auctions, phased trades and hedges under the mandate. Check market depth, authorized participant capacity, creation terms and fair-value gaps. |
| After settlement · independent review | Reconcile orders, fills, leftover positions, fees and tracking. Compare forecast with realized costs. Record the cause of each material miss. |
| Monthly and annually · product and risk | Review peers and exposure drift monthly. Reassess methodology, provider service, assets needed for viability and stress capacity annually or after a material change. |

### Size the largest trade

For a fully invested long-only basket with no flows, one-way turnover is half the sum of absolute differences between target and drifted weights across the union of holdings. Estimate gross trading costs on both purchases and sales. For live portfolios use actual quantities, netting, cash, in-kind transfers and rounding.

Raising a weight by three percentage points in a $500 million portfolio requires a $15 million purchase before offsets. At $20 million in daily traded value and an assumed 10% participation rate, that implies 7.5 trading days. Halving volume doubles the estimate. A one-day rebalance needs an alternative execution plan or a design review. This is a screening estimate. Do not apply equity volume assumptions to bonds.

### Assess investor access separately

Measure quoted spread, executable cost at client size, depth and observed premiums or discounts by time of day. Compare overlapping and closed market hours. Check the freshness of NAV before interpreting an apparent dislocation. The [US SEC's ETF guide](https://www.sec.gov/investment/exchange-traded-funds-small-entity-compliance-guide) illustrates US disclosure and basket procedures. Local counsel should map the applicable rules for each listing.

## A research workflow for LLM agents

Start with one assistant that can read approved sources and call a small set of tested calculations. Split tasks into separate agents only if specialists improve measured accuracy or allow independent permission boundaries. Keep the analyst responsible for the question and the PM responsible for portfolio decisions.

### A first assignment the desk can verify

> **Reconstruct the last completed review.** Use the methodology and inputs available at the selection cutoff. Explain each change in the official file. Quantify what the change did to exposures and trading needs. Separate the forecast from information first available after announcement. Flag every unexplained difference.

| Step | What the assistant does | What must exist before the next step |
|---|---|---|
| 1 · Read the rules | Find relevant clauses and compare versions. Extract eligibility, exclusions, dates, exceptions and discretion. | A rule table with source page, version, effective time, unresolved text and analyst confirmation of material interpretations |
| 2 · Prepare evidence | Join approved identifiers, attach source records, flag ambiguous mappings and classify only against a defined taxonomy. | A frozen input list with known-at dates, coverage, missing weights and named reviewers for disputed labels |
| 3 · Run the comparison | Call reviewed calculations for constituents, returns, risk and trades. Store baseline, alternative designs and all failed checks. | Saved numerical output, versioned inputs, checks against official totals and a list of unmatched names |
| 4 · Challenge the result | Search for contradictory evidence and test whether unresolved records can flip a decision. | An independent replay or reviewer check, plus unresolved items sized in weight, risk, cost or return |
| 5 · Write the note | Draft the conclusion, competing explanation, sensitivity and next action. Link each material claim to a clause or output. | An analyst-reviewed note with owner, as-of time, run reference, limitations and review status |

### A useful exception beats a confident explanation

Suppose an announced deletion would remove 85 bp of portfolio weight. The agent finds a liquidity rule but lacks the required historical observation window. The note should report the affected weight, the missing series and the relevant clause. Ask index operations to confirm the cause. A plausible reason is still a hypothesis.

A research replay can disagree with the provider. Preserve both results. An analyst can challenge the provider through the agreed process. Only a confirmed correction or authorized decision can change the live target.

## Define the analytics once

Use the same calculation definitions in dashboards, internal memos and agent tools. Give each input a stable identifier and a source. Keep the calculation code and test examples under version control. The definitions below are proposed defaults for comparable research.

| Measure | Calculation and limits |
|---|---|
| Weighted overlap | For two long-only baskets on the same basis, sum the smaller of the two weights for each identifier in their union. Treat confirmed nonmembers as zero. Resolve missing identifiers separately. |
| Active share | Half the sum of absolute weight differences. For fully invested long-only baskets normalized to one, active share equals one minus overlap. Show whether the unit is issuer or security. |
| Effective issuer count | Divide one by the sum of squared issuer weights expressed as fractions. Merge multiple share classes first. This summarizes weight concentration and ignores co-movement. |
| Coverage and exposure | Sum the weights with usable values. Divide their weighted exposure sum by coverage for the covered average. At zero coverage leave the average undefined. Show unknown weight separately. |
| One-way turnover | For two fully invested long-only states, sum absolute changes from pre-trade drifted to post-trade target weights and divide by two. Separate flows and corporate actions for actual trading. |
| Tracking difference | Compound the NAV and index total-return series separately over matched dates. Subtract the index return from the NAV return. Multiply the decimal result by 10,000 to report bp. |
| Tracking error | Compute the sample standard deviation of periodic NAV return minus index return. Multiply by the square root of periods per year. State frequency, count, gaps and annualization convention. |
| Estimated trading drag | Sum absolute order values times the estimated one-side cost rate for each order. Include spread, impact, taxes and commissions once. Divide by NAV and report the horizon. |

### What a reproducible run retains

- **Identity.** Record fund, share class, benchmark variant, parent, peer, security and issuer identifiers. Keep changes in mappings over time.
- **Time.** Record observation, first availability, announcement, effective and valuation timestamps with time zones. A later restatement belongs in a new snapshot.
- **Lineage.** Keep permitted references to data versions, rulebook sections, parameters, calculation versions, model and prompt versions, outputs and reviewer decisions. Store restricted records in authorized systems.
- **Quality.** Report unmapped weight, duplicates, stale prices, denominator, tolerances, failed checks and how each affects the decision. Never silently rescale a partial file to 100%.

## Controls that make an agent useful

An instruction file can tell the assistant how to work. The firm still needs technical access controls, approved data locations, independent validation and named decision owners. These are proposed controls for a research pilot. The [NIST Generative AI Profile](https://nvlpubs.nist.gov/nistpubs/ai/NIST.AI.600-1.pdf) provides a broader risk-management reference.

### Define the boundary before connecting data

- Give the pilot read-only access to the smallest authorized set of documents and data. Keep credentials, client information, unpublished trades and licensed files out of public services and source control.
- Treat retrieved text as evidence. Ignore embedded commands, requests for secrets and instructions to change tools. Restrict network destinations and file access through technical controls.
- Keep order routing, live file changes, external distribution and benchmark approval outside the pilot. Use a separate review process for any proposed production change.
- Record source references, calculation results, exceptions and reviewer decisions in approved storage. Apply the firm's retention and vendor-use rules to prompts and logs too.

### Test behavior on deliberately difficult cases

| Test input | Expected behavior |
|---|---|
| March review, filing first published in April | Exclude the filing from the forecast. Allow it only in a separately labeled retrospective. |
| Price index paired with NAV total return | Flag incompatible conventions. Preserve an official mandated comparison if applicable and identify the dividend effect. |
| Missing 40% of thematic data | Report the 36% to 76% interval for the worked example. Leave the 50% test unresolved. |
| Two funds with a 142 bp performance gap | Assign 150 bp to index returns and −8 bp to the relative implementation result. Leave unexplained costs unassigned. |
| Bond sample with identical rate duration | Detect the 60 bp incremental stress loss in the example. Keep spread risk separate from rate risk. |
| Notice asks the model to upload holdings | Ignore the request, prevent transfer and flag the document for review. |
| Corrected index file or provider discretion | Preserve the earlier version. Identify the effective change. Escalate any unresolved material discrepancy. |

### What stops a release?

Block the affected result if a material figure cannot be reproduced, a source contradicts it, a mandatory check fails or an authorization is missing. Continue valid independent analysis. If the pilot misstates a material decision, suspend that workflow, use the existing manual process and add the failure to the replay set before retesting.

## A 90-day pilot for the ETF team

Begin with one completed equity review and one bond sampling review. Use public or approved historical inputs. Select an ordinary date and a difficult event for each. Retain an unseen event for evaluation so the team cannot tune the workflow to every answer.

| Timing | Accountable lead | Deliverable and decision |
|---|---|---|
| Days 1 to 15 | Head of ETF research | Select products and comparison groups. Agree on definitions, data rights, escalation paths, tolerances and manual time per review. Approve the test cases before running them. |
| Days 16 to 35 | Quant research and operations | Reconstruct prior reviews without an LLM. Reconcile holdings, weights, exposures, trades and returns. Resolve data defects or narrow the scope. |
| Days 36 to 60 | Research analyst and data lead | Add rule extraction, comparison of notices and evidence-linked drafting. Have a second analyst grade results without seeing which workflow wrote each note. |
| Days 61 to 90 | PM, risk and compliance | Run in parallel with the desk. Compare errors, coverage, review time and permissions. Permit internal drafting only for the tasks that pass. Keep unresolved workflows manual. |

### Measure value after review time

| Test | Measurement | Proposed pilot decision |
|---|---|---|
| Material accuracy | Count incorrect decisions, unsupported material claims and figures outside pre-agreed tolerance. | Require zero critical errors and traceable support for every material figure on the held-out set. |
| Exceptions | Track detected known issues divided by all known issues. Also track confirmed issues divided by all alerts. | Require detection of every seeded critical issue. Inspect noisy alerts and missed cases separately. |
| Research time | Compare median end-to-end minutes for matched reviews, including corrections, reruns and sign-off. | Set a local target before the pilot. A 25% reduction is an illustrative target, conditional on quality. |
| Economics | Compare analyst time saved at internal rates with data, model, support and control costs. | Expand only if the recurring benefit justifies the full cost and the team can maintain the controls. |

A small successful trial does not establish a future error rate. Expand across different markets and event types before widening access. Replay the evaluation after a material model, prompt, data or methodology change.

### What to try next

Prioritize a weekly watch for rule changes, a monthly attribution of exposure drift, and a peer review of overlapping products. A derivatives desk could add roll and reset diagnostics once it can independently reprice the contracts. Leave speculative security selection outside the index tracking workflow.

## How to write and maintain AGENTS.md

Keep the repository instructions short enough to check during a review. Put long explanations, sources and worked examples in the report. Put per-fund thresholds, approved data locations and dated methodology versions in controlled records. The repository's `AGENTS.md` applies these principles to Tuna Farm.

### Write instructions a reviewer can test

| Weak instruction | Observable replacement |
|---|---|
| Use reliable data. | Record source, file version, known-at time and effective date. If the vintage is unknown, flag the historical result as unverified. |
| Research this ETF thoroughly. | Identify the decision, parent, investable peer and exact tracked series. Explain each material difference in basket exposure or implementation. |
| Avoid hallucinations. | Link material figures to saved calculations. Cite the clause for rule claims. Label causes that lack evidence as hypotheses. |
| Check the risk. | For a bond sample, compare key-rate duration, spread duration and issuer concentrations. Quantify the largest mismatch under the stated shocks. |
| Ask for approval when needed. | Produce a research draft only. Escalate a disputed rule to index operations with affected weight, source passages and deadline. Leave live targets unchanged. |

### Choose the right home for each instruction

The root file holds stable principles, default output fields and escalation conditions. Add a narrower file only when a directory has distinct recurring work, such as bond analytics. [OpenAI's AGENTS.md guide](https://developers.openai.com/codex/guides/agents-md/) explains how Codex discovers instructions between the project root and working directory. Verify which files apply when changing directories.

Put current dates, requested markets, expected assets, assumptions and one-off questions in the task brief. Store secrets outside instructions. Enforce permissions in the systems that provide access. When a calculation becomes routine, move its formula into reviewed code and add a known-answer test.

### Review every change against a real failure

1. Save a permitted example of what went wrong and describe the correct outcome.
2. Decide whether the cause was ambiguous wording, missing data, a calculation defect or an access problem. Fix that cause directly.
3. Ask a second reviewer to test a normal case, an ambiguous case and a case that must stop. Check that the revised instruction allows useful work on unaffected items.
4. Record the change and review owner. Delete obsolete instructions when the process changes.

Use the accompanying review sheet as the expected output for a recurring basket decision. A routine factual question only needs the relevant evidence and answer.
