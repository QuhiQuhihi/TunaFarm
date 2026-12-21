# ETF portfolio and basket review

**Research draft · Pending human review**\
Link the [analysis output](../README.md) and [research journal](agent-journal.md) for the ETF under review. Mark missing evidence as unknown. Use N/A only when a question does not apply and explain why.

## Decision

**[Advance, revise, reject or unresolved]** · [Question and reason in one sentence]\
[Strongest counterargument and the evidence that would change the answer]

| Review context | Record before comparing returns |
|---|---|
| Case and timing | [Case and run IDs, monitor or event phase, cutoff with time zone, analyst, reviewer, deadline] |
| Mandate | [Passive or active, investor use, objective, binding tests, source of limits, intended AUM and order size] |
| Comparators | [Fund and share class, exact benchmark variant, applicable parent, peer or simple alternative] |
| Measurement | [Horizon, live or simulated, currency, hedging, tax, distributions, fees, closing time] |

## Portfolio review

| Question | Evidence and interpretation |
|---|---|
| Do positions reconcile? | [Source and date, union of identifiers, fund and benchmark totals including cash, explicit zeroes, missing weight and coverage] |
| Where does exposure differ? | [Security and sector differences in percentage points, issuer concentration across share classes, active share, overlap and cash] |
| Passive mandate | [Effective index and material drift, intended sampling, flows, corporate actions and unexplained gaps] |
| Active mandate | [Overweights and underweights, manager's rationale, conflicting evidence, optional target minus actual weights and expected one-way turnover] |
| What explains results? | [Matched NAV and benchmark returns, excess return, annualized tracking error or active risk, frequency and observation count. Reconcile single-period contributions from starting weights and retain residuals.] |
| How did ETF shares trade? | [Aligned NAV and market price, premium or discount, quoted spread, traded value and data age] |
| What changed fund size? | [Shares outstanding, NAV effect, estimated net flow and residual. Identify separately confirmed creations and redemptions.] |
| What did the manager conclude? | [Finding, hypothesis, counterargument, source references, resource versions and next check] |

## Index design and peer comparison

| Measure and unit | Candidate | Parent | Peer or baseline | Implication and source |
|---|---:|---:|---:|---|
| Target exposure and drift | [ ] | [ ] | [ ] | [ ] |
| Coverage and unknown weight | [ ] | [ ] | [ ] | [ ] |
| Overlap and concentration | [ ] | [ ] | [ ] | [ ] |
| Main risk and stress loss | [ ] | [ ] | [ ] | [ ] |
| Turnover and trading cost | [ ] | [ ] | [ ] | [ ] |
| Capacity bottleneck | [ ] | [ ] | [ ] | [ ] |
| Net return and attribution | [ ] | [ ] | [ ] | [ ] |
| NAV tracking difference and error | [ ] | [ ] | [ ] | [ ] |
| Spread and depth at order size | [ ] | [ ] | [ ] | [ ] |

## Rebalance review

Use a separate dated run for each stage under the same event case. Skip this section for routine monitoring.

| Review question | Record |
|---|---|
| What prompted the rebalance? | [Versioned forecast, announcement and effective times, corrections and rule evidence, or a dated manager proposal. Separate index changes from proposed active changes.] |
| How did market conditions change? | [Two cutoffs, fixed trade list, price, spread, volatility, daily and auction value changes, participation and stress days, missing coverage] |
| What changed the decision? | [Original manager note, evidence available at each cutoff, revised hypothesis and remaining alternatives] |
| What happened after implementation? | [Reference price, frozen estimate, observed fills, residual positions, slippage, fees and matched cost difference in NAV bp. Report tracking separately.] |
| What needs to change? | [Unresolved cause, owner, due date, independent review, resource revision or additional test] |

## Decision record

- **Rule test** · [One change, exposure gained or lost, cost, sensitivity, pass or fail against approved limits]
- **Attribution** · [Index effect, fund effect, residual and separate investor costs. State which causes are confirmed.]
- **Exception** · [Missing or disputed evidence, affected weight or risk, impact on decision, reviewer and due date]
- **Reproduction** · [Source sections, snapshot identifiers, known-at dates, calculation version, run reference and checks]
- **Next action** · [Owner, action, deadline and actual review status. Leave formal approvals to the authorized process.]
