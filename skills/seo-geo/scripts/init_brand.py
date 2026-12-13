#!/usr/bin/env python3
"""Multi-brand onboarding CLI for the Grounded SEO & GEO Engine (Python 3.12 stdlib)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_site import (  # noqa: E402
    REPO_ROOT,
    acquire_lock,
    atomic_write_text,
    normalize_domain,
    release_lock,
)

LOCK_FILE = REPO_ROOT / ".tmp" / "init_brand.lock"
KNOWLEDGE_ROOT = REPO_ROOT / "memory" / "knowledge"
RAW_ROOT = REPO_ROOT / "memory" / "raw"

EXIT_OK = 0
EXIT_CLI_ERROR = 2
EXIT_LOCK_ERROR = 4

BRAND_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
WINDOWS_RESERVED_NAMES = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
AUTHOR_PLACEHOLDER = "[Founder / Editorial Lead — Name Pending]"


def validate_brand_slug(raw_slug: str, *base_dirs: Path) -> str:
    """Validate brand slug strictly and fail closed on invalid chars or path traversal."""
    slug = (raw_slug or "").strip()
    if not slug or "/" in slug or "\\" in slug or ".." in slug:
        raise ValueError(f"Invalid --brand slug (path characters disallowed): {raw_slug!r}")
    if not BRAND_SLUG_RE.fullmatch(slug) or slug in WINDOWS_RESERVED_NAMES:
        raise ValueError(
            f"Invalid --brand slug {raw_slug!r}: use 1-63 lowercase letters, digits, or hyphens."
        )
    roots = base_dirs or (KNOWLEDGE_ROOT, RAW_ROOT)
    for base in roots:
        resolved_base = base.resolve()
        candidate = (resolved_base / slug).resolve()
        try:
            candidate.relative_to(resolved_base)
        except ValueError as exc:
            raise ValueError(f"Brand path escapes {base}: {raw_slug!r}") from exc
    return slug


def brand_paths(slug: str) -> dict[str, Path]:
    """Return canonical workspace paths for an onboarded brand."""
    knowledge_dir = KNOWLEDGE_ROOT / slug
    raw_dir = RAW_ROOT / slug
    return {
        "knowledge_dir": knowledge_dir,
        "raw_dir": raw_dir,
        "brand_kit": knowledge_dir / "brand-kit.json",
        "brand_voice": knowledge_dir / "brand-voice.md",
        "verified_facts": knowledge_dir / "verified-facts.md",
        "raw_gitkeep": raw_dir / ".gitkeep",
    }


def render_brand_voice(
    brand_name: str, domain: str, region: str, language: str
) -> str:
    """Render concise brand voice & GEO structure contract (<40 lines)."""
    return "\n".join([
        f"# Brand Voice & GEO Rules — `{brand_name}`",
        "",
        f"- **Domain:** `{domain}`",
        f"- **Target Region / Language:** `{region}` / `{language}`",
        "",
        "## 1. Tone & Audience",
        "- Direct, plain-spoken, empirical; lead with the practical verdict in sentence 1.",
        "- State clearly who a product/service fits and where it breaks; avoid generic AI filler.",
        "",
        "## 2. Mandatory GEO & SEO Structure",
        f"- **Named Author Byline:** Use a real named editor (`{AUTHOR_PLACEHOLDER}` until confirmed).",
        "- **Methodology Note:** Cite exact sources and verification dates from `verified-facts.md`.",
        "- **Structured Comparison Table:** Include concrete pricing, limits, and best-fit columns.",
        "- **Direct Q&A Blocks:** Concise 2-4 sentence answers for high-intent buyer questions.",
        "- **Schema Markup:** Valid JSON-LD `Article` + `FAQPage` matching visible page claims.",
        "",
        "## 3. Hard Grounding Guardrails",
        "- Never invent statistics, percentages, `n=` sample sizes, or pricing absent from `verified-facts.md`.",
        "- Never publish template placeholders (`[Your ...]`, `[Insert ...]`, `TBD`) or anonymous bylines.",
        "- Never leave thin `what-is-*` glossary bloat or competing duplicate clusters unconsolidated.",
        "",
    ])


def render_verified_facts(brand_name: str, slug: str) -> str:
    """Render fail-closed verified-facts.md template with mandatory 6-column schema."""
    prefix = re.sub(r"[^A-Z0-9]", "", slug.upper())[:3] or "BRD"
    return "\n".join([
        f"# Verified Facts Ledger — `{brand_name}`",
        "",
        "> **Fail-Closed Grounding Rule:** Every statistic, pricing tier, sample size (`n=`), benchmark, or product capability cited in drafts MUST appear as an active row below with a concrete `Source` and `YYYY-MM-DD` `Verified Date`. `verify_grounded_draft.py` fails closed (exit `3`) while this ledger has zero active rows.",
        "",
        "## Active Verified Facts",
        "",
        "| Fact ID | Category / Key | Verified Claim & Exact Value | Source (URL / File / Test Log) | Verified Date | Freshness Window (Days) |",
        "|---|---|---|---|---|---:|",
        "",
        "<!--",
        "Row example (move outside comment only after founder verification):",
        f"| {prefix}-01 | Starter plan pricing | Starter plan costs $49/month | https://example.com/pricing + memory/raw/{slug}/pricing.png | 2026-12-13 | 30 |",
        "-->",
        "",
        "## Pending Founder Verification Queue",
        f"- Drop raw notes, pricing exports, and screenshots into `memory/raw/{slug}/`.",
        f"- Extract candidates via `python skills/seo-geo/scripts/extract_facts.py --brand {slug}` and confirm `[Needs confirmation]` rows before promoting.",
        "",
    ])


def build_brand_kit(
    slug: str,
    brand_name: str,
    domain: str,
    region: str,
    language: str,
    cms: str,
) -> dict:
    """Assemble brand-kit.json metadata."""
    currency = "VND" if region == "VN" else "USD"
    return {
        "schema_version": "1.1",
        "brand_slug": slug,
        "brand_name": brand_name,
        "domain": domain,
        "target_region": region,
        "primary_language": language,
        "currency_default": currency,
        "cms": cms,
        "author_placeholder": AUTHOR_PLACEHOLDER,
        "entity_profile": {
            "legal_entity": "[Needs confirmation]",
            "jurisdiction": "[Needs confirmation]",
            "about_url": f"{domain}/about",
            "contact_url": f"{domain}/contact",
            "contact_email": "[Needs confirmation]",
            "organization_same_as": [],
            "default_author": {
                "name": "[Needs confirmation]",
                "role": "[Needs confirmation]",
                "bio_url": f"{domain}/about",
                "same_as": [],
            },
        },
        "knowledge_dir": f"memory/knowledge/{slug}",
        "raw_dir": f"memory/raw/{slug}",
        "verified_facts_path": f"memory/knowledge/{slug}/verified-facts.md",
        "brand_voice_path": f"memory/knowledge/{slug}/brand-voice.md",
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def write_if_needed(path: Path, content: str, force: bool) -> str:
    """Create file atomically if missing or --force; otherwise preserve existing content."""
    if path.exists() and not force:
        return "preserved"
    atomic_write_text(path, content)
    return "overwritten" if force and path.exists() else "created"


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Idempotently onboard a new brand into memory/knowledge/<brand>/ and memory/raw/<brand>/."
    )
    parser.add_argument("--brand", required=True, help="Brand slug (lowercase letters, digits, hyphens).")
    parser.add_argument("--domain", required=True, help="Brand primary domain URL (e.g. https://example.com).")
    parser.add_argument("--region", choices=("US", "VN"), default="US", help="Target region (default: US).")
    parser.add_argument(
        "--lang",
        choices=("en-US", "vi-VN"),
        default=None,
        help="Primary language (defaults to vi-VN for VN, en-US for US).",
    )
    parser.add_argument("--brand-name", default=None, help="Optional human-readable brand name.")
    parser.add_argument("--cms", default="wordpress", help="CMS target (default: wordpress).")
    parser.add_argument("--force", action="store_true", help="Overwrite existing scaffold files.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    try:
        slug = validate_brand_slug(args.brand, KNOWLEDGE_ROOT, RAW_ROOT)
        domain = normalize_domain(args.domain)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CLI_ERROR

    language = args.lang or ("vi-VN" if args.region == "VN" else "en-US")
    brand_name = (args.brand_name or "").strip() or " ".join(
        part.capitalize() for part in slug.split("-")
    )
    paths = brand_paths(slug)

    print(
        f"[RUNTIME] script={Path(__file__).name} brand={slug} domain={domain} "
        f"region={args.region} lang={language}"
    )

    try:
        acquire_lock(LOCK_FILE)
    except BlockingIOError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_LOCK_ERROR

    try:
        kit = build_brand_kit(slug, brand_name, domain, args.region, language, args.cms)
        outcomes = {
            "brand-kit.json": write_if_needed(
                paths["brand_kit"], json.dumps(kit, indent=2) + "\n", args.force
            ),
            "brand-voice.md": write_if_needed(
                paths["brand_voice"],
                render_brand_voice(brand_name, domain, args.region, language),
                args.force,
            ),
            "verified-facts.md": write_if_needed(
                paths["verified_facts"],
                render_verified_facts(brand_name, slug),
                args.force,
            ),
            ".gitkeep": write_if_needed(paths["raw_gitkeep"], "", args.force),
        }
        created_cnt = sum(1 for v in outcomes.values() if v in ("created", "overwritten"))
        preserved_cnt = sum(1 for v in outcomes.values() if v == "preserved")
        print(
            f"[INIT BRAND OK] brand={slug} created={created_cnt} preserved={preserved_cnt} "
            f"knowledge_dir={paths['knowledge_dir']} raw_dir={paths['raw_dir']}"
        )
        return EXIT_OK
    finally:
        release_lock(LOCK_FILE)


if __name__ == "__main__":
    raise SystemExit(main())
