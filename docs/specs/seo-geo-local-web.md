# Spec: Local-First SEO & GEO Web Portal (`seo-geo-local-web`)

## 1. Goal, Scope & Allowed Files
Build a 100% local-first SEO & GEO Web Portal (`apps/seo-geo-web/` + Python API bridge `apps/seo-geo-api/server.py`) running strictly on loopback (`127.0.0.1:5173` -> `127.0.0.1:8000`) with zero cloud services or external databases. All reads and writes go directly to local workspace files (`memory/knowledge/<slug>/`, `memory/raw/<slug>/`, `tasks/`, `approvals/pending.md`, `.tmp/local-mirror/`) via `skills/seo-geo/scripts/*.py`.

- **Allowed Files:**
  - `docs/specs/seo-geo-local-web.md`
  - `skills/seo-geo/SKILL.md`
  - `skills/seo-geo/scripts/ingest_url.py`
  - `apps/seo-geo-api/server.py`
  - `apps/seo-geo-web/**`
  - `approvals/pending.md`
  - Runtime workspace outputs under `memory/knowledge/<slug>/`, `memory/raw/<slug>/`, `tasks/`, and `.tmp/`.
- **Out of Scope:** Cloud deployments, external databases, live WordPress/Wix/GSC mutations (`wp_sync.py --execute`), `git init`.

## 2. Frozen Boundaries
- **Loopback-Only Binding:** API binds strictly to `127.0.0.1:8000` (rejects non-loopback hosts); Vite dev server binds to `127.0.0.1:5173` (falling back to `5174+` only if `5173` is already occupied on the host).
- **Explicit CORS Allowlist:** Allow only `http://localhost:5173..5180` and `http://127.0.0.1:5173..5180`; never emit `Access-Control-Allow-Origin: *`.
- **Zero Secret Leakage:** Never read, print, or serialize `.env` secrets (`WP_APP_PASSWORD`, SMTP keys, tokens) in any API payload or UI state.
- **Fail-Closed Validation:** Reject path traversal or invalid brand slugs/filenames (`HTTP 400`); reject unverified/unsourced fact promotions (`HTTP 422`); keep `wp_sync.py` strictly `--dry-run`.
- **Python Stdlib API:** `apps/seo-geo-api/server.py` uses Python 3.12 standard library only.

## 3. API Contracts (`http://127.0.0.1:8000`)

| Endpoint | Method | Backing Script / Files | Outputs & Error Codes |
|---|---|---|---|
| `/api/health` | `GET` | Process + `REPO_ROOT` check | `{ ok, service, repo_root, python, timestamp }` |
| `/api/brands` | `GET` | `memory/knowledge/*/brand-kit.json`, `probe_geo.py` | Brand list (`default_brand: "growthhacksuite"`), `entity_gaps`, counts |
| `/api/ingest-url` | `POST` | `ingest_url.py` (orchestrates all 5 stages) | Accepts `{ url, brand?, sample_pages? }`; returns `{ ok, ingest, brand, brands }` (`400`/`409`/`502`/`504`) |
| `/api/brands/init` | `POST` | `init_brand.py` + `brand-kit.json` | Creates/updates brand + `entity_profile` (`400` bad slug/domain, `409` lock) |
| `/api/brands/<slug>/audit` | `GET` | `tasks/seo-audit-report*.md/.json`, `wordpress-purge-manifest*.json` | Entity Trust Scorecard + 4 URL purge buckets (`404` unknown brand) |
| `/api/brands/<slug>/audit` | `POST` | `audit_site.py` + `generate_purge_plan.py` | Fresh scorecard + purge buckets (`504` timeout, `409` lock, explicit `purge_error`) |
| `/api/brands/<slug>/facts` | `GET` | `verified-facts.md`, `tasks/extracted-facts-<slug>.md`, `memory/raw/<slug>/` | Active rows, staged candidates, raw file list |
| `/api/brands/<slug>/facts/extract` | `POST` | `memory/raw/<slug>/*.md` + `extract_facts.py --json` | Saves notes (optional) & stages candidates (`422` zero claims) |
| `/api/brands/<slug>/facts/promote` | `POST` | `verified-facts.md`, `verify_grounded_draft.py` | Validates source + `YYYY-MM-DD` date, appends atomically (`422` invalid) |
| `/api/brands/<slug>/geo-brief` | `GET/POST` | `tasks/geo-brief-<slug>.md`, `probe_geo.py` | Returns/generates GEO brief, `entity_gaps`, and JSON-LD skeleton |
| `/api/brands/<slug>/verify-draft` | `POST` | `verify_grounded_draft.py --json` | Returns `PASS` / `BLOCKED` / `ERROR` + exact line/claim diagnostics |
| `/api/brands/<slug>/drafts` | `GET/POST` | `tasks/drafts/*.md` | Lists or atomically saves Markdown drafts (`400` invalid filename) |
| `/api/brands/<slug>/drafts/<file>` | `GET` | `tasks/drafts/<file>` | Reads draft Markdown (`400` bad name, `404` missing) |
| `/api/brands/<slug>/preview` | `POST` | `local_mirror.py --render-only` | Renders static HTML under `.tmp/local-mirror/<guide_slug>/` |
| `/preview/<subpath>` | `GET` | `.tmp/local-mirror/<subpath>` | Serves rendered local HTML preview (`400` traversal, `404` missing) |
| `/api/brands/<slug>/gate` | `GET` | `approvals/pending.md` + `wp_sync.py --dry-run` | Approval gate state + read-only WordPress dry-run payload preview |

## 4. UI Views & Mandatory 4 States
- **Top Shell & Hero Bar:**
  - 1-input **Auto-Pull Website** Hero Bar (`1. Crawling Pages -> 2. Extracting Entity & Facts -> 3. Auditing E-E-A-T & Sitemap -> 4. Generating GEO Brief`) that runs `/api/ingest-url` and switches the active brand automatically.
  - Brand Switcher dropdown (defaults to `growthhacksuite`), `+ New Brand` modal, live API health indicator, and 5 accessible tabs:
  1. **Entity & Trust Setup:** Domain, Region (`VN`/`US`), Language, Legal Entity, Jurisdiction, Branded Email, Author Name/Role/Bio URL, and Organization/Author `sameAs` links + `ENTITY_GAPS` alert.
  2. **Site & E-E-A-T Audit:** Domain Trust Scorecard (`PASS`/`FAIL` badges) + 4-bucket URL Purge breakdown (`KEEP_AND_REBUILD`, `REDIRECT_301`, `NOINDEX_PRUNE`, `TRUST_FIX`) + "Run Fresh Audit".
  3. **Grounded Fact Vault:** Active `verified-facts.md` table + raw-notes paste extractor + 1-click "Verify & Promote" with inline source/date validation.
  4. **SEO + GEO Content Studio:** Topic -> GEO brief generator, draft Markdown editor, live `verify_grounded_draft.py` status pill (`PASS` vs `BLOCKED` vs `ERROR`), line diagnostics, and "Open Local HTML Preview" link.
  5. **Gate & Sync Preview:** `approvals/pending.md` status/sections + `wp_sync.py --dry-run` payload inspector (strictly read-only).
- **4 Mandatory UI States (Every Tab):**
  - `Loading`: Accessible skeleton placeholders (`aria-busy="true"`).
  - `Empty`: Clear empty-state message with direct primary action (e.g., run audit, extract facts, create draft).
  - `Error`: Explicit fail-closed banner showing exact API error/exit code and a Retry action.
  - `Ready`: Interactive workspace backed by real local files.

## 5. Chaos & Failure Modes (5 Mandatory Checks)

| # | Chaos Check | Failure Mode | Guardrail / Mitigation |
|---|---|---|---|
| 1 | **Path Traversal & Slug Injection** | Crafted slug (`../evil`) or draft filename writes outside brand/draft roots. | `validate_brand_slug()`, strict `[a-z0-9-]+` regexes, and `.resolve().relative_to()` confinement returning HTTP `400`. |
| 2 | **Concurrency & `.tmp/*.lock`** | Parallel UI clicks or CLI runs corrupt JSON/Markdown files. | Exclusive `os.O_CREAT \| os.O_EXCL` `.tmp/*.lock` lockfiles + exit code `4` -> HTTP `409 Conflict` + atomic temp write + `os.replace`. |
| 3 | **Fail-Closed Grounding** | Drafts with invented stats/placeholders or unsourced facts get promoted. | `verify_grounded_draft.py` blocks ungrounded tokens/placeholders; `facts/promote` rejects `[Needs confirmation]`, missing sources, or invalid ISO dates (`HTTP 422`). |
| 4 | **Subprocess Timeouts & SSRF** | Slow external crawl or private-network/loopback URL stalls or probes localhost. | `ingest_url.py` rejects localhost/private IPs (`exit 2`/`HTTP 400`); `subprocess.run(..., timeout=...)` caps (`180s` ingest, `120s` audit, `60s` purge, `30s` others) -> HTTP `504`. |
| 5 | **Zero Silent Failures** | Script errors, empty ledgers, or failed fetches render blank/false-green UI. | Standardized JSON error envelopes (`{ ok: false, error, code, exit_code?, stderr? }`) surfaced directly in UI error banners and diagnostic pills. |
