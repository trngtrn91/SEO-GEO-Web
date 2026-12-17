# Skill: Grounded SEO & GEO Engine (`skills/seo-geo/`)

## 1. Purpose & Core Operating Rules
- **Purpose:** Audit, consolidate, draft, verify, and publish search-, AI-, and conversion-effective web pages grounded strictly in verified brand facts and human editorial judgment—without triggering scaled-content spam penalties.
- **Boundary Rule (Python First, LLM Second, Human Last):** Use deterministic Python (`$0` token) for every testable pass/fail check. Use an LLM only for contextual synthesis and editorial/GEO/CRO judgment. Never let an LLM override a failed Python gate.
- **Anti-Hallucination & Repo Verification Rule:** A capability is NOT implemented merely because it appears in this skill or a spec. Inspect `skills/seo-geo/scripts/`, `skills/seo-geo/references/`, and `tests/` before relying on any script, reference, or workflow.
- **Detailed Specifications & References (Open Only When Needed):**
  - Specs live in `docs/specs/` (`seo-geo-engine.md`, `implementation-status.md`, `phase-0a-safe-fetch.md` .. `phase-0e-evidence-verifier-ci.md`, `phase-1a-crawler-discovery.md`, `phase-1b-seo-geo-gates.md`, `phase-1c-crawler-integration.md`, `geo-measurement-and-draft-approval.md`; `publishing-safety.md` is `PLANNED`).
  - Operational references live in `skills/seo-geo/references/`: `content-contract-template.yaml` (before drafting), `editorial-geo-cro-audit.md` + `issue-contract-lite.json` (1-pass independent review), `revision-editor-prompt.md` (conditional patch mode), and `wp-no-hosting-onboarding-sop.md` (WP-Admin-only sites).

## 2. Capability & Implementation Status Registry
Never describe `PLANNED` or `PARTIAL` capabilities as complete. Verify against the repo before running:
- **Repository & Test Inspection:** `IMPLEMENTED` — Inspect `skills/seo-geo/scripts/`, `skills/seo-geo/references/`, and `tests/` before execution.
- **Brand Onboarding & Fact Ledger:** `PARTIAL` — Single source of truth for `verified-facts.md` and optional `human-seed.md`; verify active path mapping in repo (`memory/knowledge/<brand-slug>/` vs. `data/brands/` — do not create duplicate stores). `extract_facts.py` stages candidates only; promotion requires explicit approval.
- **Site Audit & Crawl Discovery:** `PARTIAL` — `engine/crawler/*` is `PARTIAL` (bounded SSRF-hardened discovery wired into `audit_site.py` / `generate_purge_plan.py` for site/sampled-page technical & trust diagnostics, not per-article writing critique; full-site content audit is `PLANNED`).
- **GEO Preparation & Observation (`probe_geo.py`):** `PARTIAL` — Generates localized GEO/SERP briefs and logs point-in-time observations via `--record-observation` (8-field / 6-dimension `geo-visibility-history.jsonl`); automated multi-provider polling and GSC/GA4 telemetry imports remain `PLANNED`.
- **Deterministic Draft Verification (`verify_grounded_draft.py --gate-check`):** `PARTIAL` — Deterministic validator for typed numeric tokens, known contradictions, placeholders, and canonical/noindex conflicts, with SHA-256-bound human sign-off (`--prepare-approval`, `--approval-record` for `BLOCKED` -> `READY_FOR_HUMAN_APPROVAL` -> `APPROVED`). Not a universal semantic fact-checker; non-numeric claims require independent review + human sign-off.
- **Content Contract & Editorial/GEO/CRO Patch Loop (`references/`):** `PARTIAL` — Prompt-driven contract, 1-pass combined reviewer, and localized patch revision; verify files exist in repo before use (automated orchestration remains `PLANNED`).
- **Cryptographically Bound Publishing (`wp_sync.py`):** `PARTIAL` — Dry-run default; canonical manifest SHA-256 binding and live CMS sync require explicit approval before live runs.

## 3. Four-Layer Operating Sequence

### Layer 1 — Operating Rules & Boundaries
1. **Verify Repo State First:** Check which scripts, references, and schemas exist in the current worktree; mark unverified interfaces as `UNVERIFIED`.
2. **Single Brand Source of Truth:** Isolate facts, drafts, `human-seed.md`, proof assets, and credentials per brand (`--brand <slug>`, with optional `.env.<brand>` / `--env-file` for `wp_sync.py`). Never mix client data, leak confidential insights without permission, or invent numbers, prices, ROI, tests, or customer outcomes.
3. **Human Approval & Dry-Run Default:** Default all publishing/CMS mutations to `--dry-run`. Live changes require an explicit human approval decision bound to the target site and canonical manifest hash.

### Layer 2 — Intelligence & Audit (Advisory Signals)
1. **Domain Trust & Entity Completeness Checklist (Contextual):**
   - Evaluate `/about`, `/contact` (branded email), `/privacy-policy`, `/terms-of-service`, author bio URLs, `Organization`/`Person` JSON-LD, and genuine `sameAs` profiles based on business type and jurisdiction.
   - Treat these as internal entity/trust hygiene signals—not official Google AI citation requirements and not automatic publishing blocks unless legally required.
2. **Intent & Consolidation Analysis (Advisory):**
   - Evaluate target query intent, search performance (GSC/GA4 when available), and whether existing pages should be improved or consolidated before creating new URLs.
   - Treat mixed-intent headings (e.g., `"What is"` / `"Là gì"` on a commercial page) as a **review signal**, not an automatic split rule; separate a Pillar and Spoke only when distinct reader value exists.

### Layer 3 — Execution, Content Contract & Lean Review Loop
1. **Ground-Truth Fact Ledger & Human Seed:**
   - Keep raw notes separate from verified facts (`verified-facts.md`: `Fact ID | Claim | Source | Verified Date`). Tag unsourced claims `[Needs confirmation]`.
   - When available, load per-brand `human-seed.md` (lived friction, founder POV, raw proof with `insight_type`, `usage_permission`, `captured_at`). If absent, disclose scope honestly (e.g., `documentation-verified`) and never invent hands-on experience.
2. **Content Contract (Required Before Drafting):**
   - Complete `references/content-contract-template.yaml` locking `search_intent`, `funnel_stage` (`TOFU`/`MOFU`/`BOFU`/`retention`), `reader_job`, `proof_assets`, `primary_cta`, `primary_conversion_event`, `geo_question_set`, and `author` (use explicit `N/A` where non-commercial).
3. **Intent-Based Page Archetypes & Grounded Drafting (1 Writer Call):**
   - Choose archetype by reader task: **Commercial Landing Page**, **Educational Article**, **Comparison Page**, or **Product / Service Detail Page**.
   - *Editorial, GEO & CRO Guidelines:* Answer the main question early where helpful (word-count targets like 40–60 words are testable heuristics, not rigid laws). Treat human quality as evidence-backed specificity, judgment, and intellectual honesty—never AI-detector tricks. Match proof and CTA to funnel stage without turning TOFU guides into hard pitches. Use HTML tables and JSON-LD only when accurate and matching visible content (Google requires no special schema.org markup for AI Search features).
   - *WordPress Publishing Checks:* When a theme hides post headers, render an explicit `<h1>` in body HTML, keep tables `<=4` columns (`overflow-x: auto`) with zero raw Markdown backticks, and pass an explicit ISO-8601 timezone offset when refreshing `"date"` (keeping the canonical slug).
   - *WAF Fallback for 301s:* If Hostinger/CDN WAF blocks `rankmath/v1/updateRedirection` (`403`), export Rank Math CSV rules for admin import and set consolidated old posts to `draft`.
   - *No-Hosting Onboarding:* For WP-Admin-only brands, follow `references/wp-no-hosting-onboarding-sop.md` (6 stages: auth → audit → trust → hygiene → WPCode 301s + REST → cache/GSC).
4. **Lean Sequential QA & Conditional Patch Loop (Target: 2–3 LLM Calls Total):**
   - **Step A — Python Deterministic QA (`$0` token):** Run `verify_grounded_draft.py --gate-check` first; fix all deterministic numeric, placeholder, citation-leak, and canonical/noindex failures before any LLM review.
   - **Step B — One Independent Combined Review (Fresh Context, Diagnose Only):** Run 1 pass using `references/editorial-geo-cro-audit.md` covering Editorial + GEO Answerability + CRO fit, emitting `references/issue-contract-lite.json`. Do not rewrite during review.
   - **Step C — Conditional Patch & Python Regression:** Skip if no actionable `P0`/`P1`/`P2` issues exist. Otherwise patch only flagged passages via `references/revision-editor-prompt.md` (max 2 passes; preserve clean verified text/citations; mark missing real-world proof as `[NEEDS_AUTHOR_INPUT: ...]`), then re-run `verify_grounded_draft.py --gate-check` as regression check before human approval.

### Layer 4 — Fail-Closed Gate & Three Separate Scoreboards
1. **Fail-Closed Pre-Publish Gate (Independent Dimensions — No Blended Score):**
   - **Hard Machine Blocks (`BLOCKED` if ANY fail):**
     * `critical_failures > 0` (broken build/schema, invalid canonical/noindex conflict, missing target manifest)
     * `unverified_claims > 0` or `conflicting_claims > 0` against the verified fact ledger
     * `unresolved_placeholders > 0` (`[Needs confirmation]`, `[NEEDS_AUTHOR_INPUT: ...]`, `[Your ...]`, `TBD`) or leaked internal repo paths
   - **Explicit Human Sign-Off Required (`READY_FOR_HUMAN_APPROVAL` -> `APPROVED`):**
     * Strong SEO never overrides an unresolved `P0`/`P1` factual, intent, editorial, or CRO failure.
     * Reviewer signs off in `approvals/pending.md` (bound to manifest SHA-256 hash) covering non-numeric semantic accuracy, brand voice, live publish permission, and the **5-Point Human & E-E-A-T Check** (`>=4/5`, zero critical `[★]` fails): (1) natural brand voice, (2) `[★]` transparent verification scope & real author, (3) `[★]` concrete example/proof (Information Gain), (4) honest trade-offs/limitations, (5) clear segment recommendation.
2. **Three Separate Measurement Scoreboards (Local-First CSV Before APIs):**
   - **SEO Scoreboard:** GSC clicks/impressions/CTR by query & URL, indexing state, cannibalization diagnostics.
   - **GEO Scoreboard:** GSC Generative AI performance report (first-party AI Overviews / AI Mode), linked GA4 AI Search report (kept separate from standard GA4 key events), and external prompt samples logged via `probe_geo.py --record-observation` (8 metadata fields + 6 dimensions: **Brand Mention**, **Website Citation**, **Citation Position**, **Competitor Presence**, **Entity Accuracy**, **Answer Context**—always labeled as sampled diagnostics, never market-wide share).
   - **CRO Scoreboard:** Landing-page sessions, primary CTA click/form completion, tested GA4 key events, and CRM qualified leads/revenue only when attribution exists.
   - **Cadence Defaults:** 30-day GEO/freshness checks and 90-day consolidation reviews using real GSC/GA4 performance and link equity before pruning or redirecting URLs.

## 4. Hard Blocks (Never Override)
- Claiming any `PLANNED` or `UNVERIFIED` module or reference file is implemented without inspecting code, files, and tests.
- Allowing publishing when `critical_failures > 0`, `unverified_claims > 0`, `conflicting_claims > 0`, or `unresolved_placeholders > 0` (including unresolved `[NEEDS_AUTHOR_INPUT]` markers).
- Fabricating first-hand experience, hands-on tests, customer quotes, or expert attribution not backed by `verified-facts.md` or `human-seed.md`.
- Optimizing drafts for AI-detector scores, treating a blended score as publication proof, or skipping post-patch `verify_grounded_draft.py --gate-check` regression.
- Treating a non-empty field as proof of human approval without an explicit reviewer record.
- Using Google Indexing API as a general-purpose submission tool for standard pages.