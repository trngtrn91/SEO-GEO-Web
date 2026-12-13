#!/usr/bin/env python3
"""Deterministic WordPress URL purge, 301 consolidation, and trust-fix planner."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_site import (  # noqa: E402
    GLOSSARY_PREFIXES,
    REPO_ROOT,
    UrlEntry,
    acquire_lock,
    atomic_write_text,
    discover_urls,
    normalize_domain,
    release_lock,
)

DEFAULT_PLAN_OUT = REPO_ROOT / "tasks" / "wordpress-purge-plan.md"
DEFAULT_MANIFEST_OUT = REPO_ROOT / "tasks" / "wordpress-purge-manifest.json"
LOCK_FILE = REPO_ROOT / ".tmp" / "generate_purge_plan.lock"
NAMED_EDITOR_PLACEHOLDER = "[FOUNDER_INPUT_REQUIRED: Named Human Editor]"

EXIT_OK = 0
EXIT_CLI_ERROR = 2
EXIT_LOCK_ERROR = 4
EXIT_DISCOVERY_ERROR = 5
EXIT_VALIDATION_ERROR = 6

VALID_BUCKETS = (
    "KEEP_AND_REBUILD",
    "TRUST_FIX",
    "REDIRECT_301",
    "NOINDEX_PRUNE",
)

CORE_PAGE_SLUGS = frozenset({
    "/",
    "solutions",
    "growth-hack-tools",
    "deals",
    "pricing",
    "case-study",
    "newsletter",
})
WOO_BOILERPLATE_SLUGS = frozenset({"shop", "cart", "checkout", "my-account"})
TRUST_LEGAL_SLUGS = frozenset({"privacy-policy", "affiliate-disclosure", "about", "contact"})
THIN_ORPHAN_SLUGS = frozenset({
    "claap-reviews",
    "free-trial-vs-freemium",
    "pro-rated-refund",
    "roi-on-sales-tools",
    "saas-vendor-lock-in",
})

TOOL_PILLAR_SLUGS: dict[str, str] = {
    "expandi": "expandi-review",
    "kinsta": "kinsta-review",
    "hunter": "hunter-io-pricing",
    "smartlead": "smartlead",
    "gmass": "gmass-review",
}

TOPIC_PILLAR_SLUGS: dict[str, str] = {
    "wordpress-hosting": "best-managed-wordpress-hosting",
    "email-verification": "best-email-verification-tools",
    "linkedin-automation": "best-linkedin-automation-tools",
    "cold-email": "best-cold-email-software",
    "email-finder": "best-email-finder-tools",
}

TOPIC_KEYWORD_RULES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    (
        "wordpress-hosting",
        (
            "wordpress-hosting",
            "hosting",
            "bluehost",
            "cloudways",
            "flywheel",
            "godaddy",
            "nexcess",
            "siteground",
            "wp-engine",
            "woocommerce",
        ),
        "best-managed-wordpress-hosting",
    ),
    (
        "linkedin-automation",
        ("linkedin", "dripify", "phantombuster", "waalaxy", "sales-navigator"),
        "best-linkedin-automation-tools",
    ),
    (
        "email-verification",
        (
            "verif",
            "bounce",
            "catch-all",
            "spam-trap",
            "clean-your-email",
            "clean-email",
            "invalid-email",
            "email-lists-decay",
            "bad-email-list",
            "opt-in",
            "email-validation",
        ),
        "best-email-verification-tools",
    ),
    (
        "cold-email",
        ("cold-email", "mail-merge", "multichannel-outreach"),
        "best-cold-email-software",
    ),
    (
        "email-finder",
        ("email-finder", "purchased-email-data", "vet-data-provider"),
        "best-email-finder-tools",
    ),
    (
        "activecampaign",
        ("activecampaign",),
        "growth-hack-tools",
    ),
)


class PlanValidationError(Exception):
    """Raised when discovered URLs fail classification or manifest integrity rules."""


@dataclass(frozen=True)
class ClassifiedUrl:
    url: str
    slug: str
    kind: str
    source_sitemap: str
    lastmod: str
    bucket: str
    cluster: str
    target_url: str | None
    trust_fixes: list[str]
    reason: str


def resolve_tool_cluster(slug: str) -> str | None:
    """Resolve core SaaS tool cluster deterministically, breaking -vs- ties left-first."""
    matched = [tool for tool in TOOL_PILLAR_SLUGS if tool in slug]
    if not matched:
        return None
    if len(matched) == 1:
        return matched[0]
    if "-vs-" in slug:
        left = slug.split("-vs-", 1)[0]
        left_matches = [tool for tool in matched if tool in left]
        if left_matches:
            return min(left_matches, key=lambda t: (left.index(t), t))
    return min(matched, key=lambda t: (slug.index(t), t))


def classify_entry(entry: UrlEntry, pillar_urls_by_slug: dict[str, str]) -> ClassifiedUrl:
    """Classify a single sitemap UrlEntry into one of the four explicit action buckets."""
    slug = entry.slug.lower()

    if entry.kind == "taxonomy":
        return ClassifiedUrl(
            url=entry.url,
            slug=entry.slug,
            kind=entry.kind,
            source_sitemap=entry.source_sitemap,
            lastmod=entry.lastmod,
            bucket="NOINDEX_PRUNE",
            cluster="taxonomy",
            target_url=None,
            trust_fixes=[],
            reason="Taxonomy archive page; set noindex,follow to prevent duplicate archive bloat.",
        )

    if entry.kind == "page":
        if slug in WOO_BOILERPLATE_SLUGS:
            return ClassifiedUrl(
                url=entry.url,
                slug=entry.slug,
                kind=entry.kind,
                source_sitemap=entry.source_sitemap,
                lastmod=entry.lastmod,
                bucket="NOINDEX_PRUNE",
                cluster="woocommerce-boilerplate",
                target_url=None,
                trust_fixes=[],
                reason="Unused WooCommerce/CMS boilerplate page; set noindex,follow and exclude from sitemap.",
            )
        if slug == "terms-of-service":
            return ClassifiedUrl(
                url=entry.url,
                slug=entry.slug,
                kind=entry.kind,
                source_sitemap=entry.source_sitemap,
                lastmod=entry.lastmod,
                bucket="TRUST_FIX",
                cluster="trust-legal",
                target_url=None,
                trust_fixes=["remove_placeholders", "replace_anonymous_byline"],
                reason=(
                    "Legal trust page contains template placeholders "
                    "([Your Blog Name], [Your Country/State]) and anonymous byline."
                ),
            )
        if slug in TRUST_LEGAL_SLUGS:
            return ClassifiedUrl(
                url=entry.url,
                slug=entry.slug,
                kind=entry.kind,
                source_sitemap=entry.source_sitemap,
                lastmod=entry.lastmod,
                bucket="TRUST_FIX",
                cluster="trust-legal",
                target_url=None,
                trust_fixes=["replace_anonymous_byline"],
                reason=(
                    "Trust/editorial page uses anonymous 'Growth Hack Suite' byline; "
                    f"replace with {NAMED_EDITOR_PLACEHOLDER}."
                ),
            )
        if slug in CORE_PAGE_SLUGS:
            return ClassifiedUrl(
                url=entry.url,
                slug=entry.slug,
                kind=entry.kind,
                source_sitemap=entry.source_sitemap,
                lastmod=entry.lastmod,
                bucket="KEEP_AND_REBUILD",
                cluster="core-page",
                target_url=None,
                trust_fixes=["replace_anonymous_byline"],
                reason=(
                    "Core site page; keep indexed, rebuild with founder-verified claims "
                    f"and assign {NAMED_EDITOR_PLACEHOLDER}."
                ),
            )
        raise PlanValidationError(f"Unclassified page slug encountered: {entry.url!r}")

    if slug.startswith(GLOSSARY_PREFIXES):
        return ClassifiedUrl(
            url=entry.url,
            slug=entry.slug,
            kind=entry.kind,
            source_sitemap=entry.source_sitemap,
            lastmod=entry.lastmod,
            bucket="NOINDEX_PRUNE",
            cluster="glossary-thin",
            target_url=None,
            trust_fixes=[],
            reason="Thin generic glossary post (what-is-*/what-are-*) lacking original benchmarks; set noindex,follow.",
        )

    tool = resolve_tool_cluster(slug)
    if tool is not None:
        pillar_slug = TOOL_PILLAR_SLUGS[tool]
        pillar_url = pillar_urls_by_slug[pillar_slug]
        if slug == pillar_slug:
            return ClassifiedUrl(
                url=entry.url,
                slug=entry.slug,
                kind=entry.kind,
                source_sitemap=entry.source_sitemap,
                lastmod=entry.lastmod,
                bucket="KEEP_AND_REBUILD",
                cluster=tool,
                target_url=None,
                trust_fixes=["replace_anonymous_byline"],
                reason=(
                    f"Canonical pillar URL for '{tool}' cluster; rebuild with verified facts, "
                    f"FAQ schema, and {NAMED_EDITOR_PLACEHOLDER}."
                ),
            )
        action_label = "vs-comparison" if "-vs-" in slug else "duplicate tool sub-page"
        return ClassifiedUrl(
            url=entry.url,
            slug=entry.slug,
            kind=entry.kind,
            source_sitemap=entry.source_sitemap,
            lastmod=entry.lastmod,
            bucket="REDIRECT_301",
            cluster=tool,
            target_url=pillar_url,
            trust_fixes=[],
            reason=f"Consolidate {action_label} in '{tool}' cluster via 301 redirect to canonical pillar.",
        )

    for topic, pillar_slug in TOPIC_PILLAR_SLUGS.items():
        if slug == pillar_slug:
            return ClassifiedUrl(
                url=entry.url,
                slug=entry.slug,
                kind=entry.kind,
                source_sitemap=entry.source_sitemap,
                lastmod=entry.lastmod,
                bucket="KEEP_AND_REBUILD",
                cluster=topic,
                target_url=None,
                trust_fixes=["replace_anonymous_byline"],
                reason=(
                    f"Canonical topic hub pillar for '{topic}'; rebuild with verified comparisons, "
                    f"FAQ schema, and {NAMED_EDITOR_PLACEHOLDER}."
                ),
            )

    for topic, keywords, target_slug in TOPIC_KEYWORD_RULES:
        if any(kw in slug for kw in keywords):
            target_url = pillar_urls_by_slug[target_slug]
            return ClassifiedUrl(
                url=entry.url,
                slug=entry.slug,
                kind=entry.kind,
                source_sitemap=entry.source_sitemap,
                lastmod=entry.lastmod,
                bucket="REDIRECT_301",
                cluster=topic,
                target_url=target_url,
                trust_fixes=[],
                reason=f"Consolidate overlapping '{topic}' post via 301 redirect to canonical hub /{target_slug}.",
            )

    if slug in THIN_ORPHAN_SLUGS:
        return ClassifiedUrl(
            url=entry.url,
            slug=entry.slug,
            kind=entry.kind,
            source_sitemap=entry.source_sitemap,
            lastmod=entry.lastmod,
            bucket="NOINDEX_PRUNE",
            cluster="thin-orphan",
            target_url=None,
            trust_fixes=[],
            reason="Thin/orphan post outside core SaaS buyer clusters; set noindex,follow.",
        )

    raise PlanValidationError(f"Unclassified post slug encountered: {entry.url!r} (slug={entry.slug!r})")


def classify_all_entries(entries: list[UrlEntry]) -> tuple[list[ClassifiedUrl], dict[str, str]]:
    """Build pillar lookup from live sitemap entries and validate 100% classification coverage."""
    required_pillar_slugs = (
        list(TOOL_PILLAR_SLUGS.values())
        + list(TOPIC_PILLAR_SLUGS.values())
        + ["growth-hack-tools"]
    )
    entries_by_slug: dict[str, UrlEntry] = {}
    for entry in entries:
        entries_by_slug.setdefault(entry.slug.lower(), entry)

    missing_pillars = [s for s in required_pillar_slugs if s not in entries_by_slug]
    if missing_pillars:
        raise PlanValidationError(
            "Required canonical pillar slug(s) missing from live sitemap: "
            + ", ".join(missing_pillars)
        )

    pillar_urls_by_slug = {slug: entries_by_slug[slug].url for slug in required_pillar_slugs}
    records = [classify_entry(entry, pillar_urls_by_slug) for entry in entries]

    validate_classified_records(entries, records)
    return records, pillar_urls_by_slug


def validate_classified_records(entries: list[UrlEntry], records: list[ClassifiedUrl]) -> None:
    """Enforce zero dropped URLs, zero redirect loops, and valid KEEP_AND_REBUILD targets."""
    if len(records) != len(entries):
        raise PlanValidationError(
            f"Coverage mismatch: classified {len(records)} vs discovered {len(entries)}."
        )

    seen_urls: set[str] = set()
    keep_urls: set[str] = set()
    for rec in records:
        if rec.url in seen_urls:
            raise PlanValidationError(f"Duplicate URL in classified records: {rec.url}")
        seen_urls.add(rec.url)
        if rec.bucket not in VALID_BUCKETS:
            raise PlanValidationError(f"Invalid bucket {rec.bucket!r} for {rec.url}")
        if rec.bucket == "KEEP_AND_REBUILD":
            keep_urls.add(rec.url)

    for rec in records:
        if rec.bucket == "REDIRECT_301":
            if not rec.target_url:
                raise PlanValidationError(f"REDIRECT_301 missing target_url: {rec.url}")
            if rec.target_url == rec.url:
                raise PlanValidationError(f"Self-redirect loop detected: {rec.url}")
            if rec.target_url not in keep_urls:
                raise PlanValidationError(
                    f"Redirect target {rec.target_url} for {rec.url} is not in KEEP_AND_REBUILD."
                )
        elif rec.target_url is not None:
            raise PlanValidationError(
                f"Non-redirect bucket {rec.bucket} must have target_url=None ({rec.url})."
            )


def build_manifest(
    base_url: str,
    generated_at: str,
    discovery_mode: str,
    records: list[ClassifiedUrl],
    pillar_urls_by_slug: dict[str, str],
) -> dict:
    """Assemble machine-readable JSON manifest."""
    bucket_order = {name: idx for idx, name in enumerate(VALID_BUCKETS)}
    sorted_records = sorted(
        records,
        key=lambda r: (bucket_order[r.bucket], r.cluster, r.slug, r.url),
    )
    bucket_counts = Counter(r.bucket for r in sorted_records)
    cluster_counts = Counter(r.cluster for r in sorted_records)

    canonical_pillars = {
        **{tool: pillar_urls_by_slug[slug] for tool, slug in TOOL_PILLAR_SLUGS.items()},
        **{topic: pillar_urls_by_slug[slug] for topic, slug in TOPIC_PILLAR_SLUGS.items()},
        "tools-hub": pillar_urls_by_slug["growth-hack-tools"],
    }

    return {
        "schema_version": "1.0",
        "domain": base_url,
        "generated_at": generated_at,
        "discovery_mode": discovery_mode,
        "total_urls": len(sorted_records),
        "named_editor_placeholder": NAMED_EDITOR_PLACEHOLDER,
        "counts_by_bucket": {bucket: bucket_counts.get(bucket, 0) for bucket in VALID_BUCKETS},
        "counts_by_cluster": dict(sorted(cluster_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "canonical_pillars": canonical_pillars,
        "urls": [asdict(r) for r in sorted_records],
    }


def render_markdown_plan(manifest: dict) -> str:
    """Render human-readable WordPress Purge & 301 Consolidation Plan with all URLs."""
    counts = manifest["counts_by_bucket"]
    pillars = manifest["canonical_pillars"]
    urls: list[dict] = manifest["urls"]
    trust_rows = [u for u in urls if u["bucket"] == "TRUST_FIX"]

    lines = [
        f"# WordPress Purge & 301 Consolidation Plan — `{manifest['domain']}`",
        "",
        f"- **Generated (UTC):** `{manifest['generated_at']}`",
        f"- **Discovery Mode:** `{manifest['discovery_mode']}`",
        f"- **Total Discovered URLs Classified:** `{manifest['total_urls']}` (100% deterministic coverage, zero guessed URLs)",
        f"- **Named Editor Placeholder:** `{manifest['named_editor_placeholder']}` (pending founder input before live execution)",
        "- **Machine-Readable Manifest:** `tasks/wordpress-purge-manifest.json`",
        "",
        "## 1. Action Bucket Summary",
        "",
        "| Bucket | URL Count | Action |",
        "|---|---:|---|",
        f"| `KEEP_AND_REBUILD` | {counts['KEEP_AND_REBUILD']} | Keep indexed (`index,follow`), rebuild with grounded founder facts, FAQ/Article JSON-LD, and named editor byline. |",
        f"| `TRUST_FIX` | {counts['TRUST_FIX']} | Remove template placeholders (`/terms-of-service`) and replace anonymous `Growth Hack Suite` bylines. |",
        f"| `REDIRECT_301` | {counts['REDIRECT_301']} | Set `301` redirect to canonical pillar target URL (`rankmath/v1/updateRedirection` or Redirection API). |",
        f"| `NOINDEX_PRUNE` | {counts['NOINDEX_PRUNE']} | Set `noindex,follow` (`rank_math_robots`) on thin `what-is-*` glossary posts, WooCommerce boilerplate, taxonomies, and orphans. |",
        f"| **Total** | **{manifest['total_urls']}** | **Exact 1:1 coverage across all sitemap URLs** |",
        "",
        "## 2. Canonical Pillar Targets",
        "",
        "| Cluster | Type | Canonical Pillar URL |",
        "|---|---|---|",
    ]
    for cluster_name, pillar_url in pillars.items():
        kind_label = "Core SaaS Tool Pillar" if cluster_name in TOOL_PILLAR_SLUGS else "Topic / Hub Pillar"
        lines.append(f"| `{cluster_name}` | {kind_label} | `{pillar_url}` |")

    lines.extend([
        "",
        "## 3. Trust & Placeholder Fix Queue (`TRUST_FIX`)",
        "",
        "| URL | Trust Fixes Required | Notes |",
        "|---|---|---|",
    ])
    for item in trust_rows:
        fixes = ", ".join(f"`{f}`" for f in item["trust_fixes"])
        lines.append(f"| `{item['url']}` | {fixes} | {item['reason']} |")

    lines.extend([
        "",
        f"## 4. Complete URL-by-URL Mapping ({len(urls)} URLs)",
        "",
        "| # | URL | Kind | Bucket | Cluster | Canonical / 301 Target | Trust Fixes | Reason |",
        "|---:|---|---|---|---|---|---|---|",
    ])
    for idx, item in enumerate(urls, start=1):
        target = f"`{item['target_url']}`" if item["target_url"] else "-"
        fixes = ", ".join(item["trust_fixes"]) if item["trust_fixes"] else "-"
        reason = item["reason"].replace("|", "\\|")
        lines.append(
            f"| {idx} | `{item['url']}` | {item['kind']} | `{item['bucket']}` | `{item['cluster']}` | "
            f"{target} | {fixes} | {reason} |"
        )
    lines.append("")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Classify 100% of sitemap URLs into WordPress purge/301/noindex/trust-fix buckets."
    )
    parser.add_argument("--domain", required=True, help="Target domain URL (e.g. https://growthhacksuite.com).")
    parser.add_argument("--plan-out", type=Path, default=DEFAULT_PLAN_OUT, help="Output Markdown plan path.")
    parser.add_argument("--manifest-out", type=Path, default=DEFAULT_MANIFEST_OUT, help="Output JSON manifest path.")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds (default: 15).")
    parser.add_argument("--max-sitemaps", type=int, default=50, help="Max sitemap XML files to parse (default: 50).")
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Allow proceeding if sitemap discovery encounters non-fatal fetch errors.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.timeout <= 0 or args.max_sitemaps < 1:
        print("ERROR: Invalid numeric CLI flag values.", file=sys.stderr)
        return EXIT_CLI_ERROR

    try:
        base_url = normalize_domain(args.domain)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CLI_ERROR

    plan_out = args.plan_out if args.plan_out.is_absolute() else (REPO_ROOT / args.plan_out)
    manifest_out = (
        args.manifest_out if args.manifest_out.is_absolute() else (REPO_ROOT / args.manifest_out)
    )

    print(
        f"[RUNTIME] script={Path(__file__).name} domain={base_url} "
        f"plan_out={plan_out} manifest_out={manifest_out}"
    )

    try:
        acquire_lock(LOCK_FILE)
    except BlockingIOError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_LOCK_ERROR

    try:
        mode, entries, parsed_sitemaps, errors = discover_urls(
            base_url, args.timeout, args.max_sitemaps
        )
        if not entries or (errors and not args.allow_partial):
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            print(
                f"ERROR: Discovery failed closed (urls={len(entries)}, errors={len(errors)}).",
                file=sys.stderr,
            )
            return EXIT_DISCOVERY_ERROR

        try:
            records, pillar_urls_by_slug = classify_all_entries(entries)
        except PlanValidationError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_VALIDATION_ERROR

        generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        manifest = build_manifest(base_url, generated_at, mode, records, pillar_urls_by_slug)
        plan_md = render_markdown_plan(manifest)

        atomic_write_text(manifest_out, json.dumps(manifest, indent=2) + "\n")
        atomic_write_text(plan_out, plan_md)

        c = manifest["counts_by_bucket"]
        print(
            f"[PURGE PLAN OK] sitemaps={len(parsed_sitemaps)} total_urls={manifest['total_urls']} "
            f"KEEP_AND_REBUILD={c['KEEP_AND_REBUILD']} TRUST_FIX={c['TRUST_FIX']} "
            f"REDIRECT_301={c['REDIRECT_301']} NOINDEX_PRUNE={c['NOINDEX_PRUNE']} "
            f"errors={len(errors)}"
        )
        return EXIT_OK
    finally:
        release_lock(LOCK_FILE)


if __name__ == "__main__":
    raise SystemExit(main())
