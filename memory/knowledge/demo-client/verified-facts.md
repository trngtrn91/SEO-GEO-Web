# Verified Facts Ledger — `Demo Client`

> **Fail-Closed Grounding Rule:** Every statistic, pricing tier, sample size (`n=`), benchmark, or product capability cited in drafts MUST appear as an active row below with a concrete `Source` and `YYYY-MM-DD` `Verified Date`. `verify_grounded_draft.py` fails closed (exit `3`) while this ledger has zero active rows.

## Active Verified Facts

| Fact ID | Category / Key | Verified Claim & Exact Value | Source (URL / File / Test Log) | Verified Date | Freshness Window (Days) |
|---|---|---|---|---|---:|

<!--
Row example (move outside comment only after founder verification):
| DEM-01 | Starter plan pricing | Starter plan costs $49/month | https://example.com/pricing + memory/raw/demo-client/pricing.png | 2026-12-13 | 30 |
-->

## Pending Founder Verification Queue
- Drop raw notes, pricing exports, and screenshots into `memory/raw/demo-client/`.
- Extract candidates via `python skills/seo-geo/scripts/extract_facts.py --brand demo-client` and confirm `[Needs confirmation]` rows before promoting.
