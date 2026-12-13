# SEO GEO Web

A 100% **local-first SEO & Generative Engine Optimization (GEO) Web Portal** and fail-closed grounded content engine running completely on `localhost` (`127.0.0.1:5173` -> `127.0.0.1:8000`) with zero cloud databases or external SaaS dependencies.

## Features

- **1-URL Auto-Pull (`ingest_url.py` / Hero Bar):** Paste any public website URL to automatically initialize an isolated brand workspace (`memory/knowledge/<slug>/`), detect region & language, crawl key trust/pricing pages (`/about`, `/contact`, `/pricing`, `/features`, `/solutions`, `/privacy-policy`, `/terms-of-service`), extract and promote sourced facts, run the E-E-A-T & sitemap audit, and generate a localized GEO brief.
- **5-Tab Local Workspace UI (`apps/seo-geo-web/`):**
  1. **Entity & Trust Setup:** Domain, region (`US`/`VN`), language (`en-US`/`vi-VN`), legal entity, jurisdiction, branded contact email, author profile, and `sameAs` links with live `ENTITY_GAPS` checks.
  2. **Site & E-E-A-T Audit:** 6-point Domain Entity & Trust Scorecard (`PASS`/`FAIL`) plus 4-bucket URL purge & consolidation breakdown (`KEEP_AND_REBUILD`, `REDIRECT_301`, `NOINDEX_PRUNE`, `TRUST_FIX`).
  3. **Grounded Fact Vault:** Active `verified-facts.md` ledger + raw-notes extraction (`extract_facts.py`) + 1-click **Verify & Promote** gated on concrete sources and `YYYY-MM-DD` dates.
  4. **SEO + GEO Content Studio:** Buying-intent GEO brief & JSON-LD (`Organization`, `Person`, `Article`, `FAQPage`) generator, Markdown editor with live `verify_grounded_draft.py` status (`PASS` vs `BLOCKED`), and local HTML preview (`local_mirror.py --render-only`).
  5. **Gate & Sync Preview:** Read-only inspection of `approvals/pending.md` and `wp_sync.py --dry-run` REST payload previews.
- **Python 3.12 Stdlib API & CLI (`apps/seo-geo-api/` & `skills/seo-geo/scripts/`):** Zero pip dependencies on the backend.

## Prerequisites

- **Python 3.12+** (standard library only; no `pip install` needed)
- **Node.js 20+** and **npm**

## Quickstart (Local Web Portal)

1. **Start the local Python API bridge (`127.0.0.1:8000`):**

   ```bash
   python apps/seo-geo-api/server.py --host 127.0.0.1 --port 8000
   ```

2. **Install dependencies and start the Vite frontend (`127.0.0.1:5173`):**

   ```bash
   cd apps/seo-geo-web
   npm install
   npm run dev
   ```

3. Open `http://127.0.0.1:5173` in your browser and paste any live `https://...` URL into the **Auto-Pull Site** bar at the top.

> **Windows PowerShell note:** If `npm.ps1` is blocked by execution policy, use `npm.cmd install` and `npm.cmd run dev`.

## CLI Usage

```bash
# Auto-ingest a live website in one command
python skills/seo-geo/scripts/ingest_url.py --url https://example.com

# Individual pipeline scripts
python skills/seo-geo/scripts/init_brand.py --brand acme --domain https://acme.com --region US --lang en-US
python skills/seo-geo/scripts/audit_site.py --domain https://acme.com
python skills/seo-geo/scripts/extract_facts.py --brand acme
python skills/seo-geo/scripts/probe_geo.py --brand acme --topic "Acme pricing and limits"
python skills/seo-geo/scripts/verify_grounded_draft.py --draft tasks/drafts/my-guide.md --facts memory/knowledge/acme/verified-facts.md
python skills/seo-geo/scripts/wp_sync.py --manifest tasks/wordpress-purge-manifest.json --dry-run
```

## Architecture & Fail-Closed Guardrails

- **Loopback-Only Binding & Strict CORS:** `server.py` rejects non-loopback hosts and allows only `http://localhost|127.0.0.1:5173..5180`.
- **Path-Traversal & SSRF Protection:** Brand slugs, draft filenames, and preview paths are strictly regex-validated and confined via `.resolve().relative_to()`. `ingest_url.py` rejects `localhost`, `.local`/`.internal`, and private/loopback IP literals.
- **Concurrency & Atomic Writes:** All CLI/API file mutations use exclusive `.tmp/*.lock` lockfiles (`os.O_CREAT | os.O_EXCL`) and atomic temp-file + `os.replace` writes.
- **Zero Ungrounded Claims:** `verify_grounded_draft.py` blocks unverified numbers (`%`, `$`, `n=`, multipliers), cross-file contradictions, and template placeholders before publishing.
- **Read-Only Sync Preview:** The web portal only runs `wp_sync.py --dry-run` and never executes live CMS mutations.

## Specifications

- [Engine Spec](docs/specs/seo-geo-engine.md)
- [Local Web Portal Spec](docs/specs/seo-geo-local-web.md)
- [SEO/GEO Skill Contract](skills/seo-geo/SKILL.md)
