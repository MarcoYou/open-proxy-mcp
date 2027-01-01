# Ownership Map

**Who holds how much of the company** — largest shareholder and related parties, 5%+ bulk holders, and treasury shares, on one page. The point is the **real size of control**: whether the largest shareholder controls comfortably, or the vote is tight against an external force.

## Compare ownership before and after a share transfer

Ask “How will Wemade’s ownership change under its share transfer agreement?” Select a shareholder in the comparison widget to highlight that holder in both donuts. The second donut shows the ownership expected under the disclosed contract.

## What it answers

- Separates the **largest shareholder's solo stake** from the **self + related-party combined stake** (different aggregation bases — mixing them misleads). The largest shareholder is the row the filing itself marks as the principal (a related party or officer holding more does not become the largest shareholder). With a past `as_of_date`, only 5% reports received by that date and the annual report filed by then are used.
- Decomposes total issued shares to **100%** — largest+related / treasury / other minority (registry basis). It states which periodic report and balance-sheet date the denominator (total issued shares) comes from, and shows both counts and the gap when it differs from the latest listed share count.
- Identifies external **5%+ holders** (institutions, foreigners, activists). Registry stakes and 5% reports use different bases and are **never simply summed**.
- Tracks **ownership changes** (largest-shareholder changes + 5% reports) in time order — where contests and activism surface first.
- Marks each party as **incumbent-owner camp vs external** by whether the same name is in the largest-shareholder registry (homonyms / shifting interests possible).
- Source: DART largest-shareholder status, total-shares, and 5% bulk-holding filings. Detail → [ownership_structure](../../../wiki/tools/ownership_structure.md).

## Search by investor

Ask by investor instead of by company, and you get the listed companies where that investor filed a 5% ownership report. It works for institutions such as the National Pension Service, foreign funds and individuals.

- **Stake, change from the previous report**: The reporter and related parties combined. Changes under 1 percentage point since the last report are not included.
- **Purpose**: What the investor declared: influencing management, general investment or simple investment. Some investors declare simple investment and still publish open letters.
- **Stakes that fell below 5%**: No further report is required, so the remaining stake is unknown.
- **Companies whose share count rose sharply after the report**: Investors need not report again when dilution alone lowers their stake. The answer shows the reported stake and the stake recalculated on today’s share count.

**To see activist investors only**, ask “Which stocks do activist investors hold?” The declared purpose does not identify activists, so OpenProxy uses a list checked against press coverage.

- **Korean investors**: shareholder activism is a core strategy, used at two or more companies, and active within the past two years. Managers that sent one or two letters are left out.
- **Foreign investors**: any fund that campaigned at one or more Korean listed companies and was covered by the press. Older cases such as Sovereign at SK in 2003 are included, with the year of the last campaign.
- Private equity firms seeking control and retail shareholder platforms are left out.
- Investors that campaign with less than 5% do not appear in ownership reports. Their public actions over the past year are listed separately, with the article.

## Ask it like this

> "Show me SK Hynix's ownership structure and largest shareholder"
>
> "Any recent ownership changes at Korea Zinc?"
>
> "Which stocks does Align Partners hold above 5%?"
>
> "Which companies do several activist investors hold together?"

## See also

- [Control-Contest Signals](control-contest.md) — whether ownership changes are contest signals
- [Shareholder Return](shareholder-return.md) — treasury shares (non-voting stake) in detail
