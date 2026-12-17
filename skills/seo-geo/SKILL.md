# Skill: Grounded SEO & GEO Engine (`skills/seo-geo/`)

## 1. Purpose & Core Operating Rules
- **Purpose:** Audit, consolidate, draft, verify, and publish search-, AI-, and conversion-effective web pages grounded strictly in verified brand facts and human editorial judgment—designed to reduce the risk of publishing scaled, low-value, ungrounded content.
- **Boundary Rule (Python First, LLM Second, Human Last):** Use deterministic Python (`$0` token) for every testable pass/fail check. Use an LLM only for contextual synthesis and editorial/GEO/CRO judgment. Never let an LLM override a failed Python gate.
- **Anti-Hallucination & Repo Verification Rule:** A capability is NOT implemented merely because it appears in this skill or a spec. Inspect the active repo tree and tests before relying on any script, reference, or workflow.
- **Public vs. Local-Only References (Open Only When Needed):**
  - `PUBLIC` specs (`docs/specs/`): `seo-geo-engine.md`, `seo-geo-local-web.md`.
  - `PUBLIC` operational references (`skills/seo-geo/references/`): `content-contract-template.yaml` (before drafting), `editorial-geo-cro-audit.md` + `issue-contract-lite.json` (1-pass independent review), `revision-editor-prompt.md` (conditional patch mode).
  - `LOCAL_ONLY` (not in clean public clone; do not rely on unless present in workspace): `docs/specs/implementation-status.md`, `phase-0a-safe-fetch.md` .. `phase-0e-evidence-verifier-ci.md`, `phase-1a-crawler-discovery.md`, `phase-1b-seo-geo-gates.md`, `phase-1c-crawler-integration.md`, `geo-measurement-and-draft-approval.md`, `skills/seo-geo/references/wp-no-hosting-onboarding-sop.md`, and `tests/`. `docs/specs/publishing-safety.md` is `PLANNED`.

## 2. Capability & Implementation Status Registry
Never describe `PLANNED`, `LOCAL_ONLY`, or `PARTIAL` capabilities as publicly complete. Verify against the active workspace before running:
- **Repository & Test Inspection:** `PUBLIC` (`scripts/`, `references/`) / `LOCAL_ONLY` (`tests/`) — Inspect active paths before execution.
- **Brand Onboarding & Fact Ledger:** `PARTIAL` (`PUBLIC`) — Single source of truth for `verified-facts.md` and optional `human-seed.md`; verify active path mapping (`memory/knowledge/<brand-slug>/` vs. `data/brands/` — never create duplicate stores). `extract_facts.py` stages candidates only; promotion requires explicit approval.
- **Site Audit & Crawl Discovery:** `PARTIAL` (`PUBLIC`: `audit_site.py` / `generate_purge_plan.py`; `LOCAL_ONLY`: `engine/crawler/*` is `PARTIAL` — bounded SSRF-hardened discovery wired into site/sampled-page technical & trust diagnostics, not per-article writing critique; full-site content audit is `PLANNED`).
- **GEO Preparation & Observation (`probe_geo.py`):** `PARTIAL` (`PUBLIC`: localized GEO/SERP brief generator; `LOCAL_ONLY`: `--record-observation` logging 8-field / 6-dimension `geo-visibility-history.jsonl`; automated multi-provider polling and GSC/GA4 telemetry imports remain `PLANNED`).
- **Deterministic Draft Verification (`verify_grounded_draft.py`):** `PARTIAL` (`PUBLIC`: deterministic validator for typed numeric tokens, known ledger contradictions, and placeholders; `LOCAL_ONLY`: `--gate-check`, canonical/noindex conflict checks, and SHA-256-bound approval flags `--prepare-approval` / `--approval-record`). Not a universal semantic fact-checker; non-numeric claims require independent review + human sign-off.
- **Content Contract & Editorial/GEO/CRO Patch Loop (`references/`):** `PARTIAL` (`PUBLIC`) — Prompt-driven contract, 1-pass combined reviewer, and structured patch revision; automated patch application and orchestration remain `PLANNED`.
- **Cryptographically Bound Publishing (`wp_sync.py`):** `PARTIAL` (`PUBLIC`: dry-run default; `LOCAL_ONLY`: canonical manifest SHA-256 binding and live CMS sync controls require verification and explicit approval before live runs).

## 3. Four-Layer Operating Sequence

### Layer 1 — Operating Rules & Boundaries
1. **Verify Repo State First:** Check which scripts, references, and schemas exist in the current worktree; mark unverified or missing local-only interfaces as `UNVERIFIED` / `LOCAL_ONLY`.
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
   - Complete `references/content-contract-template.yaml` locking `page_archetype`, `target_url`, `search_intent`, `funnel_stage`, `reader_job`, `serp_research` (or explicit `N/A`), `proof_assets`, `primary_cta`, `conversion_measurement`, `geo_question_set`, and `author`.
3. **Intent-Based Page Archetypes & Grounded Drafting (1 Writer Call):**
   - Match the contract's `page_archetype`: `landing_page`, `educational_article`, `comparison`, or `product_service_detail`.
   - *Editorial, GEO & CRO Guidelines:* Answer the main question early where helpful (word-count targets like 40–60 words are testable heuristics, not laws). Treat human quality as evidence-backed specificity, judgment, and intellectual honesty—never AI-detector tricks. Match proof and CTA to funnel stage without turning TOFU guides into hard pitches. Use HTML tables and JSON-LD only when accurate and matching visible content (Google requires no special schema.org markup for AI Search features).
   - *WordPress Publishing Checks:* When a theme hides post headers, render an explicit `<h1>` in body HTML, keep tables `<=4` columns (`overflow-x: auto`) with zero raw Markdown backticks, and pass an explicit ISO-8601 timezone offset when refreshing `"date"` (keeping the canonical slug).
   - *WAF Fallback for 301s:* If Hostinger/CDN WAF blocks `rankmath/v1/updateRedirection` (`403`), export Rank Math CSV rules for admin import and set consolidated old posts to `draft`.
   - *No-Hosting Onboarding (`LOCAL_ONLY`):* When `references/wp-no-hosting-onboarding-sop.md` is present, follow its 6-stage WP-Admin-only workflow.
4. **Lean Sequential QA & Conditional Patch Loop (Default Budget: 2–3 LLM Calls Max):**
   - **Step A — Python Deterministic QA (`$0` token):** Run `verify_grounded_draft.py --gate-check` first; resolve all machine-detectable defects before spending LLM tokens.
   - **Step B — One Independent Combined Review (Fresh Context, Diagnose Only — 1 LLM Call):** Audit Editorial + GEO Answerability + Pre-Publish CRO Fit via `references/editorial-geo-cro-audit.md`, emitting `references/issue-contract-lite.json` bound to `draft_sha256` with exact `anchor_quote` spans. Reviewer emits only `llm_judgment` / `human_input` issues and never rewrites.
   - **Step C — Conditional Patch & Python Regression (0 or 1 Default LLM Call):** Skip if `gate_decision` is `PASS`, `BLOCK`, or `NEEDS_AUTHOR_INPUT`. For `REVISE`, generate localized patch operations via `references/revision-editor-prompt.md` (**max 1 automatic patch pass**; a 2nd pass is an explicit exception only after human review/input), verify `draft_sha256` + unique anchor + `git diff` scope, then re-run `verify_grounded_draft.py --gate-check` (`$0` token).

### Layer 4 — Canonical State Machine, Fail-Closed Gate & Three Scoreboards
1. **Canonical Workflow State Machine (Never Mix Author Input with Publish Approval):**
   - `BLOCK` -> `BLOCKED` (unresolved `P0` or Python hard block; must fix; never enters publish approval).
   - `NEEDS_AUTHOR_INPUT` -> `WAITING_FOR_AUTHOR_INPUT` (missing human proof/facts/terms; ask exact question, update `human-seed.md` or verified ledger after validation, then rerun gates; never enters `approvals/pending.md` as publish-ready).
   - `REVISE` -> `REVISION_REQUIRED` (actionable `P1`/`P2`; run 1 patch + Python regression; rerun reviewer only if material claims/meaning changed).
   - `PASS` -> `READY_FOR_HUMAN_APPROVAL` (ONLY this state—with zero open `P0`/`P1` and green Python gate—may open a publish approval record in `approvals/pending.md`).
   - `APPROVED` -> Publishing may proceed only while bound to the exact target URL and manifest SHA-256 hash.
2. **Fail-Closed Pre-Publish Gate (Split Machine vs. Semantic Signals — No Blended Score):**
   - **Hard Machine Blocks (`BLOCKED` — strictly checks Python deterministically proves):**
     * `critical_failures > 0` (broken build/schema, invalid canonical/noindex conflict, missing target manifest)
     * `machine_ungrounded_typed_claims` (`unverified_claims > 0` for extracted typed/numeric tokens only) or `machine_detected_conflicts` (`conflicting_claims > 0` against verified ledger)
     * `machine_placeholders` (`unresolved_placeholders > 0`: `[Needs confirmation]`, `[NEEDS_AUTHOR_INPUT: ...]`, `[Your ...]`, `TBD`) or leaked internal repo paths
   - **Semantic Review & Explicit Human Sign-Off (`READY_FOR_HUMAN_APPROVAL` -> `APPROVED`):**
     * `semantic_review_status` (`PASS` | `FAIL` | `NEEDS_HUMAN_REVIEW`) is supplied by the independent reviewer + human sign-off, never inferred by Python. Strong SEO never overrides an unresolved `P0`/`P1` failure.
     * Reviewer signs off in `approvals/pending.md` using the **5-Point Internal Editorial Approval Checklist** (internal tool—not a Google E-E-A-T score; `>=4/5`, zero critical `[★]` fails; `N/A` allowed only with short reason): (1) natural brand voice, (2) `[★]` transparent verification scope & real author, (3) `[★]` evidence appropriate to page archetype & claim risk (hands-on proof for reviews/case studies; verified specs/terms for product pages; primary sources & useful examples for explainers), (4) honest trade-offs/limitations, (5) clear segment recommendation & stage-fit next step.
3. **Three Separate Measurement Scoreboards (Local-First CSV Before APIs):**
   - **SEO Scoreboard:** GSC clicks/impressions/CTR by query & URL, indexing state, cannibalization diagnostics.
   - **GEO Scoreboard (3 Distinct Data Lanes — Never Double-Count):**
     * `google_search_ai_visibility`: GSC Generative AI performance report (AI Overviews / AI Mode clicks, impressions, CTR, available query-group insights). Label any linked GA4 *Generative AI pages* view as GSC-derived—never add its totals to GSC.
     * `ai_assistant_referral_traffic`: GA4 source/medium or custom channel group for identifiable external assistant referrals (ChatGPT, Gemini, Copilot, Claude, Perplexity)—sessions, engagement, conversions.
     * `sampled_prompt_visibility`: Bounded external prompt samples (`probe_geo.py --record-observation`: 8 metadata fields / 6 dimensions), always labeled as bounded diagnostics, never market-wide share.
   - **CRO Scoreboard (Separate from Pre-Publish Copy-Fit Review):** Landing-page sessions, CTA clicks, form completion, verified GA4 key events, and CRM qualified leads/revenue only when attribution exists (mark `NOT_MEASURED` when analytics are unavailable).
   - **Cadence Defaults:** 30-day GEO/freshness checks and 90-day consolidation reviews using real GSC/GA4 performance and link equity before pruning or redirecting URLs.

## 4. Hard Blocks (Never Override)
- Claiming any `PLANNED`, `LOCAL_ONLY`, or `UNVERIFIED` module/reference is publicly implemented without inspecting code, files, and tests.
- Allowing publishing when `critical_failures > 0`, `unverified_claims > 0`, `conflicting_claims > 0`, `unresolved_placeholders > 0` (including `[NEEDS_AUTHOR_INPUT]` markers), or any unresolved `P0`/`P1` issue exists.
- Routing `WAITING_FOR_AUTHOR_INPUT` or unresolved `P0`/`P1` items into `READY_FOR_HUMAN_APPROVAL` as if ready to publish.
- Fabricating first-hand experience, hands-on tests, customer quotes, or expert attribution not backed by `verified-facts.md` or `human-seed.md`.
- Optimizing drafts for AI-detector scores, treating a blended score as publication proof, applying patches with mismatched `draft_sha256`/anchors, or skipping post-patch `verify_grounded_draft.py --gate-check` regression.
- Treating a non-empty field as proof of human approval without an explicit reviewer record, or using Google Indexing API as a general-purpose submission tool for standard pages.