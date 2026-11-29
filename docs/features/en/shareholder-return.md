# Shareholder Return

**Places the "promise (policy)" next to the "actual execution (fact)" to see whether shareholder return was delivered.** Bundles dividends, treasury shares, and value-up (corporate-value-improvement) plans.

## What it answers

- **Dividends**: DPS and total payout, payout ratio (dividend ÷ net income), dividend yield on record-date price, and the multi-year trend — confirmed, actually-paid facts, not future promises.
- **Treasury shares**: matches the buy → dispose → cancel cycle. **The purchase itself is what counts** — cash already left the company at the point of purchase, so whether it's later formally cancelled is just bookkeeping and doesn't change the substance of the return (holding without cancelling already counts). Instead it distinguishes a **freshly-purchased** buyback from one that's just processing shares acquired years earlier (i.e., whether new cash was actually committed).
- **Value-up**: cross-references the plan's promises against actual treasury-share cancellation to separate **"lip-service value-up" from real return.**
- The dedicated `shareholder_commitment` feature tracks promise-vs-delivery in one shot, and even computes the **book-value gain/loss of cancellations against their purchase price, in KRW** (dividends shown separately, since their book-value effect runs the opposite direction).
- The **value-up tracker** shows dated targets and reported results for each metric. Open each notice, progress update, correction or related fair disclosure to inspect the filing and available attachments.
- Source: DART dividend-decision, business-report dividend section, treasury-share, and value-up filings. Detail → [dividend](../../../wiki/tools/dividend_disclosure.md) · [treasury_share](../../../wiki/tools/treasury_share.md) · [value_up](../../../wiki/tools/value_up.md).

## Ask it like this

> "Show KT&G's dividend and treasury-cancellation history"
>
> "Did this company actually keep its value-up plan?"

## See also

- [Ownership Map](ownership.md) — what treasury shares mean in the ownership structure
- [Proxy Voting Support](proxy-voting.md) — voting judgment on dividend/treasury items


The tracker shows the issuer’s funding policy alongside annual actuals or consensus inputs, verified execution, outstanding resolutions and the remaining amount. Choose company guidance, historical dividend and buyback amounts, or consensus dividend per share. A historical allocation scenario requires two amounts reported for the same prior period and a comparable funding target. The app refreshes every ten minutes while visible in hosts that support tool calls.

For a multi-year policy, switch between a funding waterfall and annual progress. Compare executed and committed amounts against an issuer’s annual target or an annual benchmark derived from the policy. The view identifies consensus inputs, equal allocations and partial funding estimates.

The progress chart pairs vertical bars for executed returns and total commitments. Switch the horizontal axis between fiscal years and quarters, and the vertical axis between KRW and percentage of the selected annual benchmark. Quarterly views support individual quarters and fiscal year-to-date amounts.

For a multi-year policy, select the policy-to-date view to compare cumulative execution and commitments with the full-period funding benchmark. With missing funding inputs, the chart still shows cumulative amounts in KRW.

For a payout range, the tracker shows both endpoints alongside fiscal-year rates reported by the issuer. The table distinguishes the actual payout rate from attainment against the lower endpoint. Conversion to KRW requires a funding input with the same accounting scope and adjustments. Simultaneous consolidated and separate targets are shown on a common scale.
