# Spec: Grounded SEO & GEO Engine (`seo-geo-engine`)

## 1. Goal, Scope & Allowed Files
Build a fail-closed, grounded SEO & Generative Engine Optimization (GEO) pipeline that eliminates thin/duplicate AI content, grounds every numeric and product claim in verified founder truth, and gates all live site mutations behind human approval.

- **Stage 1 Allowed Files (This Scaffold & Read-Only Triage):**
  - `docs/specs/seo-geo-engine.md`
  - `skills/seo-geo/SKILL.md`
  - `skills/seo-geo/scripts/audit_site.py`
  - `skills/seo-geo/scripts/verify_grounded_draft.py`
  - `memory/knowledge/growthhacksuite/verified-facts.md`
  - `memory/knowledge/growthhacksuite/brand-voice.md`
  - `memory/raw/growthhacksuite/.gitkeep`
  - `tasks/seo-audit-report.md`
  - `AGENTS.md` (1-line pointer under `## 5. Pointers`)
  - `approvals/pending.md`
- **Stage 2 Allowed Files (Purge Mapping, Dry-Run Sync, Grounded Facts & Local Lab):**
  - `skills/seo-geo/scripts/generate_purge_plan.py`
  - `skills/seo-geo/scripts/wp_sync.py`
  - `skills/seo-geo/scripts/local_mirror.py`
  - `skills/seo-geo/scripts/verify_grounded_draft.py`
  - `tasks/wordpress-purge-plan.md`
  - `tasks/wordpress-purge-manifest.json`
  - `tasks/drafts/hunter-io-complete-guide.md`
  - `.tmp/local-mirror/` (gitignored local sandbox)
  - `approvals/decision.json`
  - `approvals/pending.md`
- **Stage 3 Allowed Files (Multi-Brand & Entity Trust Gate):**
  - `skills/seo-geo/scripts/init_brand.py`
  - `skills/seo-geo/scripts/audit_site.py`
  - `skills/seo-geo/scripts/extract_facts.py`
  - `skills/seo-geo/scripts/probe_geo.py`
  - `skills/seo-geo/SKILL.md`
  - `memory/knowledge/growthhacksuite/brand-kit.json`
  - `tasks/seo-audit-report.md` & `tasks/geo-brief-growthhacksuite.md`
  - `memory/knowledge/demo-client/` & `memory/raw/demo-client/` (test brand isolation)
  - `tasks/extracted-facts-demo-client.md` & `tasks/geo-brief-demo-client.md`
  - `approvals/pending.md`
- **Out of Scope in Stages 1–3:** Live WordPress/Wix/GSC mutations without `APPROVE`, automated publishing, `git init`, third-party package installs.

## 2. Frozen Boundaries
- Never modify live WordPress/Wix/GSC content or merge to `main` without explicit `APPROVE` in `approvals/pending.md` / `approvals/decision.json`.
- Never invent statistics, test sample sizes (`n=`), pricing, or tool claims absent from `memory/knowledge/<brand>/verified-facts.md`.
- Never commit `.env`, WordPress App Passwords, Wix tokens, GSC/Indexing API keys, or `.tmp/`.
- Python 3.12 stdlib only; spec, skill, and map docs strictly `<200` lines; work in an isolated Git worktree whenever `.git` is present (never silently `git init`).

## 3. 4-Stage Pipeline & Contracts

### Stage 1: Site Purge & Domain Entity Trust Audit (Read-Only)
- Consolidate duplicate keyword/tool clusters via 301 redirects and canonical tags, `noindex` thin generic glossary posts (`what-is-*`), prune unused CMS/ecommerce boilerplate pages (`/shop`, `/checkout`, `/my-account`), flag template placeholders, and score the 6-point **Domain Entity & Trust Audit** (`/about`, `/contact`, `/privacy-policy`, `/terms-of-service` HTTP 200, branded domain email, zero trust placeholders, `sameAs` authority links, `Organization`+`Person` JSON-LD, named human post bylines).
- **CLI (`skills/seo-geo/scripts/audit_site.py`):**
  `python skills/seo-geo/scripts/audit_site.py --domain <URL> [--author-bio-path PATH] [--out tasks/seo-audit-report.md] [--json-out PATH] [--sample-pages 25] [--timeout 15] [--max-sitemaps 50]`
- **Contract:** Read-only `GET` requests using custom User-Agent; discovers URLs via `robots.txt` + sitemaps (with homepage fallback); outputs Markdown + embedded JSON summary to `tasks/seo-audit-report.md` atomically; exits `0` on success, `2` on CLI error, `4` on lock contention, `5` on empty/failed site discovery.

### Stage 2: Founder Truth Extraction & Purge Mapping
- **Purge Mapping CLI (`skills/seo-geo/scripts/generate_purge_plan.py`):**
  `python skills/seo-geo/scripts/generate_purge_plan.py --domain <URL> [--plan-out tasks/wordpress-purge-plan.md] [--manifest-out tasks/wordpress-purge-manifest.json]`
  Classifies 100% of discovered URLs into `KEEP_AND_REBUILD`, `REDIRECT_301`, `NOINDEX_PRUNE`, and `TRUST_FIX`; validates zero dropped URLs, zero redirect loops, and valid canonical targets; exits `0` on success, `2` CLI error, `4` lock contention, `5` discovery error, `6` validation error.
- **Dry-Run WordPress Sync CLI (`skills/seo-geo/scripts/wp_sync.py`):**
  `python skills/seo-geo/scripts/wp_sync.py --manifest tasks/wordpress-purge-manifest.json [--dry-run | --execute --approval-id <ID>]`
  Reads `WP_SITE_URL`, `WP_USERNAME`, `WP_APP_PASSWORD` from `.env`/`os.environ`; defaults to `--dry-run` (zero HTTP mutations); `--execute` fails closed unless `approvals/pending.md` records `Status: APPROVED` for `--approval-id` and all required inputs/credentials are present.
- Raw founder notes, pricing screenshots, test logs, and exports drop into `memory/raw/<brand>/`.
- Extract verified facts into `memory/knowledge/<brand>/verified-facts.md` with mandatory columns:
  `Fact ID | Category / Key | Verified Claim & Exact Value | Source (URL / File / Test Log) | Verified Date | Freshness Window (Days)`
- Rows missing a concrete `Source` or `YYYY-MM-DD` `Verified Date`, or containing template tokens (`<...>`, `TBD`, `TODO`, `[Needs confirmation]`, `EXAMPLE-`), are rejected as unverified.

### Stage 3: Multi-Brand Onboarding, Extraction, GEO Probing & Verification
- **Brand Onboarding CLI (`skills/seo-geo/scripts/init_brand.py`):**
  `python skills/seo-geo/scripts/init_brand.py --brand <slug> --domain <url> [--region US|VN] [--lang en-US|vi-VN]`
  Idempotently creates `memory/knowledge/<slug>/{brand-kit.json,brand-voice.md,verified-facts.md}` (including `entity_profile`) and `memory/raw/<slug>/.gitkeep`; fails closed (`exit 2`) on invalid slug or path traversal.
- **Founder Truth Extractor (`skills/seo-geo/scripts/extract_facts.py`):**
  `python skills/seo-geo/scripts/extract_facts.py --brand <slug> [--input memory/raw/<slug>/notes.md]`
  Scans raw notes into `tasks/extracted-facts-<slug>.md`, tagging unsourced claims as `[Needs confirmation]` (never silently promotes to `verified-facts.md`).
- **GEO & SERP Gap Prober (`skills/seo-geo/scripts/probe_geo.py`):**
  `python skills/seo-geo/scripts/probe_geo.py --brand <slug> --topic "<buying-intent query>"`
  Reads `brand-kit.json` (`entity_profile`) and emits `ENTITY_GAPS` warnings, localized prompts, Q&A blocks, table schema, internal links, and `Organization` + `Person` + `Article` + `FAQPage` JSON-LD skeleton to `tasks/geo-brief-<slug>.md`.
- Every draft must follow `memory/knowledge/<brand>/brand-voice.md` and include: named author byline, methodology/verification note, structured comparison table, direct Q&A blocks, and JSON-LD `FAQPage` + `Article` schema.
- **CLI (`skills/seo-geo/scripts/verify_grounded_draft.py`):**
  `python skills/seo-geo/scripts/verify_grounded_draft.py --draft <PATH> --facts <PATH> [--extra-verified <PATH> ...] [--json]`
- **Contract:** Deterministic verifier extracts typed numeric tokens (`percent`, `currency`, `sample_size`, `multiplier`, `number`) and placeholder tokens from the draft, verifies every numeric claim against active rows in `verified-facts.md`, checks cross-file contradictions across `--facts` and `--extra-verified`, and conducts fresh-context adversarial review before gating. Exits `0` on PASS, `1` on ungrounded claim/contradiction/placeholder, `2` on CLI error, `3` on missing/empty/malformed inputs or zero active verified facts.

### Stage 4: Human Approval Gate & Publishing (Gated)
- Write `approvals/pending.md` (`Approval ID: gate-...`) and trigger `python scripts/send_approval_email.py` (poll via `python scripts/check_approval_reply.py --once`).
- Only after `APPROVE`: publish idempotently by post slug to WordPress/Wix, ping Google Indexing API, and record `slug`, `published_at`, and `next_review_at` (`+30` days) in a 30-day freshness tracker.

## 4. Edge Cases, Stop Conditions & UI States
- **UI States:** N/A (CLI + Markdown workflow).
- **Edge Cases:** Absent `.git` repo (must not run `git init`; document in `Assumed`); `robots.txt` blocking default Python UA; recursive/cyclic or `.xml.gz` sitemaps; partial HTTP fetch errors; empty `verified-facts.md` (fail closed exit `3`); typed numeric mismatches (`50` vs `50%` vs `$50` vs `n=50`); cross-file stat contradictions; unresolved placeholders (`[Your ...]`); SMTP/API timeouts.

## 5. Chaos & Failure Modes (5 Mandatory Checks)

| # | Chaos Check | Failure Mode | Guardrail / Mitigation |
|---|---|---|---|
| 1 | **Interruptions & Drops** | Network timeout, rate limit, or mid-run abort corrupts audit report or half-publishes post. | Enforce `--timeout`, write reports via temp file + `os.replace`, release `.tmp/*.lock` in `finally`, and resume idempotently. |
| 2 | **Stale Data & Fail-Closed** | Unverified stats, expired pricing, or empty `verified-facts.md` ships to live site. | `verify_grounded_draft.py` fails closed (exit `1`/`3`) on missing/stale/contradictory claims; 30-day freshness tracker flags aged claims. |
| 3 | **Concurrency & Idempotency** | Parallel runs collide or re-publishing creates duplicate WordPress/Wix posts. | Exclusive `os.O_CREAT | os.O_EXCL` `.tmp/*.lock` lockfiles; Stage 4 publish upserts strictly by canonical post slug. |
| 4 | **Config & Path Hygiene** | Relative CWD breaks paths or leaks WordPress/Wix/GSC/SMTP secrets. | Anchor paths from `Path(__file__).resolve()`; read secrets strictly from `.env`/`os.environ`; never print or commit keys. |
| 5 | **Zero Silent Failures** | Blocked sitemap, skipped HTTP error, unverified stat, or failed Indexing API ping is ignored. | Surface every fetch/parse/verification/API error to `stderr` and reports with explicit non-zero exit codes. |

## 6. Thin Vertical Slices & Verification
- **Slice 1 (Active):** Spec, `skills/seo-geo/` skill & deterministic scripts, `growthhacksuite` dogfood knowledge templates, `AGENTS.md` pointer, read-only audit of `growthhacksuite.com`, verifier unit checks, and `approvals/pending.md` gate.
- **Slices 2–4 (Gated behind `APPROVE`):** Founder truth intake (`memory/raw/growthhacksuite/`), live 301/`noindex`/byline purge, grounded draft generation, and slug-idempotent publish + Google Indexing API ping.
