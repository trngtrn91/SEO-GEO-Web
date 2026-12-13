# Skill: Grounded SEO & GEO Engine (`seo-geo`)

## 1. Purpose & Trigger
Use this domain-agnostic engine for any `--brand <slug>` and `--domain <url>` when onboarding a brand, auditing AI-bloat/cannibalization, extracting founder-verified facts, drafting GEO+SEO content, or gating live CMS/indexing updates.

- **Spec:** `docs/specs/seo-geo-engine.md`
- **Hard Grounding Rule:** **NO draft may invent statistics, test sample sizes (`n=`), pricing, ROI figures, or tool claims not explicitly recorded in `memory/knowledge/<brand>/verified-facts.md`.**

## 2. Sequential 5-Step Multi-Brand Workflow
1. **Step 1 — Brand Onboarding & Entity Profile (`init_brand.py`):**
   - Run `python skills/seo-geo/scripts/init_brand.py --brand <slug> --domain <url> [--region US|VN] [--lang en-US|vi-VN]` to scaffold isolated `memory/knowledge/<slug>/` (`brand-kit.json` with `entity_profile`, `brand-voice.md`, `verified-facts.md`) and `memory/raw/<slug>/.gitkeep`.
2. **Step 2 — Domain Entity/Trust Audit & Purge Triage (`audit_site.py` + `generate_purge_plan.py`):**
   - Run `python skills/seo-geo/scripts/audit_site.py --domain <url> [--author-bio-path /about]` to generate `tasks/seo-audit-report.md` including the mandatory **Domain Entity & Trust Audit** scorecard (`/about`, `/contact`, branded domain email, clean legal pages, `sameAs` links, `Organization`+`Person` JSON-LD, named bylines).
   - Run `python skills/seo-geo/scripts/generate_purge_plan.py --domain <url>` to classify 100% of sitemap URLs into `KEEP_AND_REBUILD`, `TRUST_FIX`, `REDIRECT_301`, and `NOINDEX_PRUNE`.
3. **Step 3 — Founder Truth Extraction (`extract_facts.py`):**
   - Drop raw founder notes, pricing exports, and screenshots into `memory/raw/<slug>/`.
   - Run `python skills/seo-geo/scripts/extract_facts.py --brand <slug>` to stage candidate rows in `tasks/extracted-facts-<slug>.md`, flagging any unsourced claim as `[Needs confirmation]`. Promote only founder-verified rows into `memory/knowledge/<slug>/verified-facts.md`.
4. **Step 4 — GEO Brief, Entity Gate & Verification (`probe_geo.py` + `verify_grounded_draft.py`):**
   - Run `python skills/seo-geo/scripts/probe_geo.py --brand <slug> --topic "<buying-intent query>"` to generate `tasks/geo-brief-<slug>.md` with `ENTITY_GAPS` warnings (if `entity_profile` has `[Needs confirmation]` or empty `same_as`), regional prompts, Q&A blocks, table schema, and `Organization` + `Person` + `Article` + `FAQPage` JSON-LD skeleton.
   - Draft the pillar guide following `brand-voice.md` (named author, methodology note, comparison table, GEO Q&A, JSON-LD) and verify with `python skills/seo-geo/scripts/verify_grounded_draft.py --draft <PATH> --facts memory/knowledge/<slug>/verified-facts.md` (must exit `0`).
   - Optionally preview Before/After HTML locally via `python skills/seo-geo/scripts/local_mirror.py --domain <url> --draft <PATH>`.
5. **Step 5 — Human Approval Gate & Gated Sync (`approvals/pending.md` + `wp_sync.py`):**
   - Write `approvals/pending.md` (`Approval ID: gate-...`) and run `python scripts/send_approval_email.py` (poll via `scripts/check_approval_reply.py --once`); stop until `APPROVE`.
   - Preview REST payloads with `python skills/seo-geo/scripts/wp_sync.py --manifest tasks/wordpress-purge-manifest.json --dry-run`; run `--execute --approval-id <ID>` only after explicit `Status: APPROVED`.

## 3. Toolbox
- `skills/seo-geo/scripts/ingest_url.py` — 1-URL auto-ingest orchestrator (init brand, scrape entity/pricing, extract & promote facts, audit, purge plan, GEO brief).
- `skills/seo-geo/scripts/init_brand.py` — Multi-brand onboarding CLI with strict slug/path-traversal validation.
- `skills/seo-geo/scripts/audit_site.py` — Read-only sitemap/HTML triage auditor.
- `skills/seo-geo/scripts/generate_purge_plan.py` — Deterministic 4-bucket URL classifier & JSON manifest generator.
- `skills/seo-geo/scripts/extract_facts.py` — Candidate fact extractor flagging unsourced claims as `[Needs confirmation]`.
- `skills/seo-geo/scripts/probe_geo.py` — Regional GEO/SERP brief & `Article`/`FAQPage` JSON-LD skeleton generator.
- `skills/seo-geo/scripts/verify_grounded_draft.py` — Fail-closed numeric, contradiction, and placeholder verifier.
- `skills/seo-geo/scripts/local_mirror.py` — Local Before/After static mirror & preview server.
- `skills/seo-geo/scripts/wp_sync.py` — WordPress REST sync (defaults to `--dry-run`; `--execute` gated by `--approval-id`).

## 4. Always-Fix Errors
- Invented percentages, dollar/VND amounts, ratings, or `n=` sample sizes absent from `verified-facts.md`.
- Template placeholders (`[Your ...]`, `[Insert ...]`, `{{...}}`, `TBD`, `[Needs confirmation]`).
- Anonymous/generic bylines (`Admin`, `Editor`, `Team`, site name) or cross-brand knowledge contamination.
- Duplicate tool/topic clusters left without 301/canonical targets or thin `what-is-*` glossary bloat left `index`-able.
- Silent HTTP, verification, extraction, or sync errors; any credential or `.env` leakage.

## 5. Self-Check Criteria
- [ ] Brand scaffold (`brand-kit.json` + `entity_profile`, `brand-voice.md`, `verified-facts.md`) initialized cleanly in `memory/knowledge/<slug>/` without touching other brands.
- [ ] Mandatory Domain Entity & Trust Audit (`audit_site.py`) completed and `ENTITY_GAPS` in `tasks/geo-brief-<slug>.md` reviewed before drafting or publishing.
- [ ] `extract_facts.py` flagged any claim lacking a concrete source URL/file as `[Needs confirmation]` instead of promoting it silently.
- [ ] `probe_geo.py` generated localized prompts, comparison table schema, Q&A blocks, and valid JSON-LD in `tasks/geo-brief-<slug>.md`.
- [ ] `verify_grounded_draft.py` returned exit code `0` (`ungrounded=0 contradictions=0 placeholders=0`).
- [ ] `approvals/pending.md` is gated and `wp_sync.py` remains in `--dry-run` until explicit `Status: APPROVED`.
