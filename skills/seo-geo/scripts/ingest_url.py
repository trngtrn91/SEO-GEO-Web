#!/usr/bin/env python3
"""1-URL auto-ingest orchestrator for the Grounded SEO & GEO Engine (Python 3.12 stdlib)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from html.parser import HTMLParser
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_site import (  # noqa: E402
    EMAIL_RE,
    GENERIC_AUTHORS,
    PLACEHOLDER_PATTERNS,
    REPO_ROOT,
    USER_AGENT,
    acquire_lock,
    atomic_write_text,
    extract_jsonld_same_as,
    is_authority_same_as,
    normalize_domain,
    release_lock,
)
from extract_facts import DIFFERENTIATOR_RE, NUMERIC_CLAIM_RE  # noqa: E402
from init_brand import (  # noqa: E402
    KNOWLEDGE_ROOT,
    RAW_ROOT,
    brand_paths,
    validate_brand_slug,
)
from probe_geo import detect_entity_gaps, normalize_entity_profile  # noqa: E402
from verify_grounded_draft import (  # noqa: E402
    TEMPLATE_ROW_RE,
    is_valid_iso_date,
    parse_table_rows,
    parse_verified_facts_file,
)

LOCK_FILE = REPO_ROOT / ".tmp" / "ingest_url.lock"
TASKS_DIR = REPO_ROOT / "tasks"

EXIT_OK = 0
EXIT_CLI_ERROR = 2
EXIT_LOCK_ERROR = 4
EXIT_FETCH_ERROR = 5

DISCOVERY_PATHS = (
    "/",
    "/about",
    "/contact",
    "/pricing",
    "/features",
    "/solutions",
    "/privacy-policy",
    "/terms-of-service",
)
SCRAPE_PATHS = ("/pricing", "/features", "/solutions", "/")
COMMON_TLD_SUFFIXES = (
    ".com.vn",
    ".co.uk",
    ".com.au",
    ".com",
    ".net",
    ".org",
    ".io",
    ".ai",
    ".co",
    ".vn",
    ".app",
    ".dev",
    ".tech",
    ".xyz",
)
BLOCK_TAGS = frozenset({
    "p", "li", "h1", "h2", "h3", "h4", "td", "th", "blockquote", "figcaption", "dt", "dd", "div",
})
NOISE_LINE_RE = re.compile(
    r"^(?:copyright\s+©|all\s+rights\s+reserved|cookie|accept\s+all|privacy\s+policy|terms\s+of\s+service|"
    r"sign\s+in|log\s+in|get\s+started|skip\s+to\s+content|menu|close)$",
    re.IGNORECASE,
)
LEGAL_ENTITY_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9&.,' -]{1,50}?(?:,\s*)?(?:LLC|Inc\.?|Ltd\.?|Corp\.?|Corporation|Co\.,?\s*Ltd\.?|GmbH|Pte\.?\s*Ltd\.?))\b"
)
JURISDICTION_RE = re.compile(
    r"governed\s+by\s+(?:and\s+construed\s+in\s+accordance\s+with\s+)?the\s+laws\s+of\s+"
    r"(?:the\s+State\s+of\s+)?([A-Z][A-Za-z\s,]{2,40}?)(?:\.|,|;|\n|without)",
    re.IGNORECASE,
)
GENERIC_H1_SET = frozenset({
    "home", "pricing", "plans", "features", "solutions", "about", "about us", "contact", "blog", "welcome",
})


class IngestHTMLParser(HTMLParser):
    """Extract language, title, headings, links, JSON-LD, and clean text lines."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_lang = ""
        self.in_title = False
        self.in_h1 = False
        self.in_h2 = False
        self.in_jsonld = False
        self.skip_depth = 0
        self.title_parts: list[str] = []
        self.h1_parts: list[str] = []
        self.h2_parts: list[str] = []
        self.h1s: list[str] = []
        self.h2s: list[str] = []
        self.jsonld_parts: list[str] = []
        self.jsonld_blocks: list[str] = []
        self.links: list[str] = []
        self.all_text_parts: list[str] = []
        self.line_buf: list[str] = []
        self.lines: list[str] = []

    def _flush_line(self) -> None:
        text = " ".join("".join(self.line_buf).split())
        self.line_buf = []
        if text:
            self.lines.append(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag_l == "html" and attr_map.get("lang") and not self.html_lang:
            self.html_lang = attr_map["lang"].strip()
        elif tag_l == "title":
            self.in_title = True
        elif tag_l in ("script", "style", "noscript", "svg", "nav"):
            self.skip_depth += 1
            if tag_l == "script" and "ld+json" in attr_map.get("type", "").lower():
                self.in_jsonld = True
                self.jsonld_parts = []
        elif tag_l == "h1":
            self._flush_line()
            self.in_h1 = True
            self.h1_parts = []
        elif tag_l == "h2":
            self._flush_line()
            self.in_h2 = True
            self.h2_parts = []
        elif tag_l in BLOCK_TAGS:
            self._flush_line()
        elif tag_l == "a":
            href = attr_map.get("href", "").strip()
            if href:
                self.links.append(href)

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "title":
            self.in_title = False
        elif tag_l in ("script", "style", "noscript", "svg", "nav"):
            if tag_l == "script" and self.in_jsonld:
                raw_json = "".join(self.jsonld_parts).strip()
                if raw_json:
                    self.jsonld_blocks.append(raw_json)
                self.in_jsonld = False
                self.jsonld_parts = []
            if self.skip_depth > 0:
                self.skip_depth -= 1
        elif tag_l == "h1" and self.in_h1:
            txt = " ".join("".join(self.h1_parts).split())
            if txt:
                self.h1s.append(txt)
            self.in_h1 = False
            self._flush_line()
        elif tag_l == "h2" and self.in_h2:
            txt = " ".join("".join(self.h2_parts).split())
            if txt:
                self.h2s.append(txt)
            self.in_h2 = False
            self._flush_line()
        elif tag_l in BLOCK_TAGS:
            self._flush_line()

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_jsonld:
            self.jsonld_parts.append(data)
        if self.in_h1:
            self.h1_parts.append(data)
        if self.in_h2:
            self.h2_parts.append(data)
        if self.skip_depth == 0:
            self.all_text_parts.append(data)
            self.line_buf.append(data)


def validate_public_url(raw_url: str) -> str:
    """Normalize URL and reject loopback/private/local SSRF targets."""
    domain = normalize_domain(raw_url)
    host = (urllib.parse.urlsplit(domain).hostname or "").strip().lower()
    if not host:
        raise ValueError(f"URL has no valid hostname: {raw_url!r}")
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError(f"Refusing local/internal hostname: {host!r}")
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        return domain
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
    ):
        raise ValueError(f"Refusing non-public IP target: {host!r}")
    return domain


def derive_brand_slug(domain_url: str) -> str:
    """Derive a valid lowercase brand slug from a normalized domain URL."""
    host = (urllib.parse.urlsplit(domain_url).hostname or "").lower().removeprefix("www.")
    stem = host
    for suffix in COMMON_TLD_SUFFIXES:
        if stem.endswith(suffix) and len(stem) > len(suffix):
            stem = stem[: -len(suffix)]
            break
    else:
        if "." in stem:
            stem = stem.rsplit(".", 1)[0]
    slug = re.sub(r"[^a-z0-9]+", "-", stem).strip("-")[:63].strip("-")
    if not slug:
        slug = "brand"
    return validate_brand_slug(slug, KNOWLEDGE_ROOT, RAW_ROOT)


def has_placeholder(text: str) -> bool:
    if not text or TEMPLATE_ROW_RE.search(text):
        return True
    return any(pat.search(text) for _, pat in PLACEHOLDER_PATTERNS)


def fetch_page(url: str, path: str, timeout: float) -> dict:
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            raw_html = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return {"url": url, "path": path, "status": exc.code, "error": str(exc)}
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return {"url": url, "path": path, "status": None, "error": str(exc)}

    parser = IngestHTMLParser()
    parser.feed(raw_html)
    parser._flush_line()
    visible_text = " ".join("".join(parser.all_text_parts).split())

    emails = [m.lower() for m in EMAIL_RE.findall(visible_text)]
    for href in parser.links:
        if href.lower().startswith("mailto:"):
            addr = href.split(":", 1)[1].split("?", 1)[0].strip().lower()
            if EMAIL_RE.fullmatch(addr):
                emails.append(addr)

    jsonld_same_as = extract_jsonld_same_as(parser.jsonld_blocks)
    candidate_links = [urllib.parse.urljoin(url, href) for href in parser.links] + jsonld_same_as
    same_as = list(dict.fromkeys(u for u in candidate_links if is_authority_same_as(u)))

    return {
        "url": url,
        "path": path,
        "status": status,
        "error": "",
        "html_lang": parser.html_lang,
        "title": " ".join("".join(parser.title_parts).split()),
        "h1s": parser.h1s,
        "h2s": parser.h2s,
        "lines": parser.lines,
        "visible_text": visible_text,
        "emails": list(dict.fromkeys(emails)),
        "same_as": same_as,
        "jsonld_blocks": parser.jsonld_blocks,
    }


def detect_locale(domain: str, pages: dict[str, dict]) -> tuple[str, str]:
    """Infer (region, language) from <html lang>, TLD, and currency markers."""
    home = pages.get("/", {})
    html_lang = str(home.get("html_lang") or "").lower()
    host = (urllib.parse.urlsplit(domain).hostname or "").lower()
    combined = " ".join(
        str(pages.get(p, {}).get("visible_text") or "")
        for p in ("/", "/pricing")
    )
    has_vnd = bool(re.search(r"\b(?:VND|VNĐ)\b|₫", combined, re.IGNORECASE))
    if html_lang.startswith("vi") or host.endswith(".vn") or has_vnd:
        return "VN", "vi-VN"
    return "US", "en-US"


def extract_jsonld_entities(blocks: list[str]) -> tuple[str, str, dict]:
    """Extract (org_name, legal_name, person_dict) from JSON-LD blocks."""
    org_name = ""
    legal_name = ""
    person: dict[str, object] = {}

    def walk(node: object) -> None:
        nonlocal org_name, legal_name, person
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            typ = node.get("@type")
            types = [typ] if isinstance(typ, str) else ([str(t) for t in typ] if isinstance(typ, list) else [])
            types_l = [t.lower() for t in types]
            if any(t in ("organization", "corporation", "localbusiness") for t in types_l):
                if not org_name and isinstance(node.get("name"), str):
                    org_name = node["name"].strip()
                if not legal_name and isinstance(node.get("legalName"), str):
                    legal_name = node["legalName"].strip()
            if "person" in types_l and not person:
                name = str(node.get("name") or "").strip()
                if name and name.lower() not in GENERIC_AUTHORS and not has_placeholder(name):
                    same_as_raw = node.get("sameAs")
                    same_list = (
                        [str(u).strip() for u in same_as_raw if str(u).strip()]
                        if isinstance(same_as_raw, list)
                        else ([same_as_raw.strip()] if isinstance(same_as_raw, str) and same_as_raw.strip() else [])
                    )
                    person = {
                        "name": name,
                        "role": str(node.get("jobTitle") or "").strip(),
                        "bio_url": str(node.get("url") or "").strip(),
                        "same_as": [u for u in same_list if is_authority_same_as(u)],
                    }
            for val in node.values():
                if isinstance(val, (dict, list)):
                    walk(val)

    for block in blocks:
        try:
            walk(json.loads(block))
        except json.JSONDecodeError:
            continue
    return org_name, legal_name, person


def derive_brand_name(slug: str, pages: dict[str, dict], org_name: str) -> str:
    if org_name and not has_placeholder(org_name):
        return org_name
    title = str(pages.get("/", {}).get("title") or "").strip()
    if title:
        for sep in (" | ", " - ", " – ", " — ", ": "):
            if sep in title:
                cand = title.split(sep, 1)[0].strip()
                if 2 <= len(cand) <= 45 and not has_placeholder(cand):
                    return cand
        if len(title) <= 40 and not has_placeholder(title):
            return title
    return " ".join(part.capitalize() for part in slug.split("-"))


def populate_entity_profile(
    slug: str, domain: str, pages: dict[str, dict], brand_name: str
) -> tuple[dict, list[str]]:
    """Populate brand-kit.json entity_profile from live crawled pages without overwriting confirmed values."""
    kit_path = brand_paths(slug)["brand_kit"]
    kit = json.loads(kit_path.read_text(encoding="utf-8"))
    ep = normalize_entity_profile(kit, domain)
    root_domain = (urllib.parse.urlsplit(domain).hostname or "").lower().removeprefix("www.")
    found: list[str] = []

    if pages.get("/about", {}).get("status") == 200:
        ep["about_url"] = f"{domain}/about"
        found.append("about_url")
    if pages.get("/contact", {}).get("status") == 200:
        ep["contact_url"] = f"{domain}/contact"
        found.append("contact_url")

    all_blocks = [b for p in pages.values() for b in p.get("jsonld_blocks", [])]
    _, jsonld_legal, jsonld_person = extract_jsonld_entities(all_blocks)

    # Contact email: prefer branded email on /contact -> /about -> /
    all_emails: list[str] = []
    for path_key in ("/contact", "/about", "/"):
        all_emails.extend(pages.get(path_key, {}).get("emails", []))
    branded_emails = [
        e for e in all_emails
        if "@" in e and (e.rsplit("@", 1)[1] == root_domain or e.rsplit("@", 1)[1].endswith("." + root_domain))
    ]
    chosen_email = branded_emails[0] if branded_emails else (all_emails[0] if all_emails else "")
    if chosen_email and not has_placeholder(chosen_email) and "[Needs confirmation]" in ep["contact_email"]:
        ep["contact_email"] = chosen_email
        found.append("contact_email")
    elif "[Needs confirmation]" not in ep["contact_email"]:
        found.append("contact_email")

    # Organization sameAs links
    org_same_as = list(dict.fromkeys(
        ep["organization_same_as"]
        + [u for p_key in ("/about", "/", "/contact") for u in pages.get(p_key, {}).get("same_as", [])]
    ))
    if org_same_as:
        ep["organization_same_as"] = org_same_as
        found.append("organization_same_as")

    # Legal entity & jurisdiction from legal pages or JSON-LD
    legal_text = "\n".join(
        "\n".join(str(ln) for ln in pages.get(p_key, {}).get("lines", []))
        for p_key in ("/terms-of-service", "/privacy-policy", "/about")
        if pages.get(p_key, {}).get("status") == 200
    )
    if "[Needs confirmation]" in ep["legal_entity"]:
        cand_legal = jsonld_legal
        if not cand_legal:
            m_leg = LEGAL_ENTITY_RE.search(legal_text)
            if m_leg:
                cand_legal = " ".join(m_leg.group(1).split())
        if cand_legal and not has_placeholder(cand_legal):
            ep["legal_entity"] = cand_legal
            found.append("legal_entity")
    else:
        found.append("legal_entity")

    if "[Needs confirmation]" in ep["jurisdiction"]:
        m_jur = JURISDICTION_RE.search(legal_text)
        if m_jur:
            cand_jur = " ".join(m_jur.group(1).split()).strip(" ,.;")
            if cand_jur and not has_placeholder(cand_jur):
                ep["jurisdiction"] = cand_jur
                found.append("jurisdiction")
    else:
        found.append("jurisdiction")

    # Default author from JSON-LD Person (rejecting generic/site names)
    dom_stem = root_domain.rsplit(".", 1)[0]
    if jsonld_person and "[Needs confirmation]" in ep["default_author"]["name"]:
        p_name = str(jsonld_person.get("name") or "")
        if p_name.lower() not in {brand_name.lower(), root_domain, dom_stem}:
            ep["default_author"]["name"] = p_name
            found.append("default_author.name")
            if jsonld_person.get("role") and "[Needs confirmation]" in ep["default_author"]["role"]:
                ep["default_author"]["role"] = str(jsonld_person["role"])
                found.append("default_author.role")
            if jsonld_person.get("bio_url"):
                ep["default_author"]["bio_url"] = str(jsonld_person["bio_url"])
            if jsonld_person.get("same_as"):
                ep["default_author"]["same_as"] = list(jsonld_person["same_as"])  # type: ignore[arg-type]
                found.append("default_author.same_as")

    kit["schema_version"] = "1.1"
    kit["brand_name"] = brand_name
    kit["entity_profile"] = ep
    if "[Needs confirmation]" not in ep["default_author"]["name"]:
        kit["author_placeholder"] = ep["default_author"]["name"]
    atomic_write_text(kit_path, json.dumps(kit, indent=2, ensure_ascii=False) + "\n")
    return kit, list(dict.fromkeys(found))


def build_auto_scraped_markdown(
    slug: str, domain: str, pages: dict[str, dict], today_iso: str
) -> str:
    sections: list[str] = [
        f"# Auto-Scraped Raw Notes — `{slug}`",
        "",
        f"- **Domain:** `{domain}`",
        f"- **Scraped Date:** `{today_iso}`",
        "",
    ]
    seen_lines: set[str] = set()
    for p_key in SCRAPE_PATHS:
        page = pages.get(p_key)
        if not page or page.get("status") != 200:
            continue
        clean_lines: list[str] = []
        for raw_ln in page.get("lines", []):
            ln = " ".join(str(raw_ln).split())
            if len(ln) < 18 or len(ln) > 260:
                continue
            if NOISE_LINE_RE.match(ln) or has_placeholder(ln):
                continue
            if ln in seen_lines:
                continue
            seen_lines.add(ln)
            clean_lines.append(ln)
        if not clean_lines:
            continue
        sections.extend([
            f"## {p_key} Page Extract",
            f"Source: {page['url']}",
            f"Verified Date: {today_iso}",
            "",
        ])
        for ln in clean_lines[:45]:
            sections.append(f"- {ln}")
        sections.append("")
    return "\n".join(sections)


def promote_high_confidence_facts(slug: str, candidates: list[dict]) -> int:
    """Promote only high-confidence sourced rows into verified-facts.md, fail-closed."""
    facts_path = brand_paths(slug)["verified_facts"]
    if not facts_path.is_file():
        return 0

    original_text = facts_path.read_text(encoding="utf-8")
    existing_rows = parse_table_rows(original_text)
    existing_ids = {cells[0].strip().upper() for _, cells in existing_rows if cells}
    existing_claims = {" ".join(cells[2].lower().split()) for _, cells in existing_rows if len(cells) >= 3}

    prefix = re.sub(r"[^A-Z0-9]", "", slug.upper())[:3] or "BRD"
    next_num = len(existing_rows) + 1
    new_rows: list[str] = []

    for item in candidates:
        if len(new_rows) >= 15:
            break
        if item.get("needs_confirmation"):
            continue
        claim = " ".join(str(item.get("claim") or "").replace("|", "\\|").split())
        cat_key = " ".join(str(item.get("category_key") or "").replace("|", "\\|").split())
        source = " ".join(str(item.get("source") or "").replace("|", "\\|").split())
        vdate = str(item.get("verified_date") or "").strip()
        freshness = int(item.get("freshness_days") or 30)

        if not claim or not cat_key or len(claim) < 20 or len(claim) > 240:
            continue
        if has_placeholder(claim) or has_placeholder(source) or has_placeholder(cat_key):
            continue
        if not re.search(r"https?://\S+", source) or not is_valid_iso_date(vdate):
            continue
        if not (NUMERIC_CLAIM_RE.search(claim) or DIFFERENTIATOR_RE.search(claim)):
            continue
        norm_claim = " ".join(claim.lower().split())
        if norm_claim in existing_claims:
            continue

        existing_claims.add(norm_claim)
        while f"{prefix}-{next_num:02d}" in existing_ids:
            next_num += 1
        fact_id = f"{prefix}-{next_num:02d}"
        existing_ids.add(fact_id)
        new_rows.append(f"| {fact_id} | {cat_key} | {claim} | {source} | {vdate} | {freshness} |")

    if not new_rows:
        return 0

    lines = original_text.replace("\r\n", "\n").splitlines()
    insert_at: int | None = None
    seen_active = False
    seen_sep = False
    for idx, ln in enumerate(lines):
        s = ln.strip()
        if s.lower().startswith("## active verified facts"):
            seen_active = True
            continue
        if not seen_active:
            continue
        if not seen_sep and s.startswith("|") and "---" in s:
            seen_sep = True
            insert_at = idx + 1
            continue
        if seen_sep:
            if s.startswith("|"):
                insert_at = idx + 1
            elif s.startswith("<!--") or s.startswith("##"):
                break

    if insert_at is None:
        return 0

    updated = "\n".join(lines[:insert_at] + new_rows + lines[insert_at:]).rstrip("\n") + "\n"
    atomic_write_text(facts_path, updated)
    try:
        parse_verified_facts_file(facts_path)
    except ValueError:
        atomic_write_text(facts_path, original_text)
        return 0
    return len(new_rows)


def derive_buying_intent_topic(brand_name: str, pages: dict[str, dict], year: int) -> str:
    for p_key in ("/pricing", "/solutions", "/features", "/"):
        page = pages.get(p_key, {})
        if page.get("status") != 200:
            continue
        for h1 in page.get("h1s", []):
            clean = " ".join(str(h1).split())
            if (
                clean
                and clean.lower() not in GENERIC_H1_SET
                and len(clean.split()) >= 3
                and len(clean) <= 90
                and not has_placeholder(clean)
            ):
                return clean
    return f"{brand_name} pricing, features, and limits {year}"


def run_child(script_name: str, args: list[str], timeout_sec: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT_DIR / script_name), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_sec,
    )


def resolve_scoped_paths(slug: str) -> dict[str, Path]:
    if slug == "growthhacksuite":
        return {
            "audit_md": TASKS_DIR / "seo-audit-report.md",
            "audit_json": TASKS_DIR / "seo-audit-report-growthhacksuite.json",
            "plan_md": TASKS_DIR / "wordpress-purge-plan.md",
            "manifest_json": TASKS_DIR / "wordpress-purge-manifest.json",
            "geo_brief_md": TASKS_DIR / "geo-brief-growthhacksuite.md",
        }
    return {
        "audit_md": TASKS_DIR / f"seo-audit-report-{slug}.md",
        "audit_json": TASKS_DIR / f"seo-audit-report-{slug}.json",
        "plan_md": TASKS_DIR / f"wordpress-purge-plan-{slug}.md",
        "manifest_json": TASKS_DIR / f"wordpress-purge-manifest-{slug}.json",
        "geo_brief_md": TASKS_DIR / f"geo-brief-{slug}.md",
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="1-URL auto-ingest orchestrator: onboard, scrape entity/facts, audit, and generate GEO brief."
    )
    parser.add_argument("--url", required=True, help="Live public website URL (e.g. https://example.com).")
    parser.add_argument("--brand", default=None, help="Optional brand slug override.")
    parser.add_argument("--sample-pages", type=int, default=15, help="Sample pages for audit_site.py (default: 15).")
    parser.add_argument("--timeout", type=float, default=12.0, help="HTTP timeout per request in seconds (default: 12).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.timeout <= 0 or args.sample_pages < 0:
        print("ERROR: --timeout must be > 0 and --sample-pages >= 0.", file=sys.stderr)
        return EXIT_CLI_ERROR

    try:
        domain = validate_public_url(args.url)
        slug = (
            validate_brand_slug(args.brand, KNOWLEDGE_ROOT, RAW_ROOT)
            if args.brand
            else derive_brand_slug(domain)
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CLI_ERROR

    try:
        acquire_lock(LOCK_FILE)
    except BlockingIOError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_LOCK_ERROR

    warnings: list[str] = []
    now_utc = datetime.now(timezone.utc)
    today_iso = now_utc.strftime("%Y-%m-%d")

    try:
        # 1. Crawl homepage + key discovery paths
        pages: dict[str, dict] = {}
        for rel_path in DISCOVERY_PATHS:
            full_url = domain + ("/" if rel_path == "/" else rel_path)
            res = fetch_page(full_url, rel_path, args.timeout)
            pages[rel_path] = res
            if rel_path != "/" and res.get("status") != 200:
                warnings.append(f"Optional page {rel_path} returned {res.get('status') or res.get('error')}")

        home = pages.get("/", {})
        if home.get("status") != 200:
            print(
                f"ERROR: Failed to fetch homepage {domain}/ ({home.get('status') or home.get('error')}).",
                file=sys.stderr,
            )
            return EXIT_FETCH_ERROR

        # 2. Detect locale, derive brand name, run init_brand.py
        region, language = detect_locale(domain, pages)
        all_blocks = [b for p in pages.values() for b in p.get("jsonld_blocks", [])]
        org_name, _, _ = extract_jsonld_entities(all_blocks)
        brand_name = derive_brand_name(slug, pages, org_name)

        init_proc = run_child(
            "init_brand.py",
            ["--brand", slug, "--domain", domain, "--region", region, "--lang", language, "--brand-name", brand_name],
            timeout_sec=30.0,
        )
        if init_proc.returncode != 0:
            print(init_proc.stderr.strip() or f"init_brand.py failed ({init_proc.returncode})", file=sys.stderr)
            return init_proc.returncode

        kit, entity_fields_found = populate_entity_profile(slug, domain, pages, brand_name)
        entity_gaps = detect_entity_gaps(kit["entity_profile"], domain)

        # 3. Save raw scraped notes, run extract_facts.py, promote high-confidence rows
        raw_md = build_auto_scraped_markdown(slug, domain, pages, today_iso)
        raw_file = brand_paths(slug)["raw_dir"] / "auto-scraped.md"
        atomic_write_text(raw_file, raw_md)

        facts_verified = 0
        facts_pending = 0
        ext_proc = run_child(
            "extract_facts.py",
            ["--brand", slug, "--input", str(raw_file), "--json"],
            timeout_sec=30.0,
        )
        if ext_proc.returncode == 0:
            idx_brace = ext_proc.stdout.find("{")
            if idx_brace != -1:
                ext_data = json.loads(ext_proc.stdout[idx_brace:])
                candidates = ext_data.get("facts", [])
                promoted_now = promote_high_confidence_facts(slug, candidates)
                total_active = len(parse_table_rows(brand_paths(slug)["verified_facts"].read_text(encoding="utf-8")))
                facts_verified = total_active
                facts_pending = int(ext_data.get("needs_confirmation", 0))
                if promoted_now == 0 and int(ext_data.get("total", 0)) > 0:
                    warnings.append("Extracted candidate facts staged in tasks/extracted-facts; none met auto-promote threshold.")
        elif ext_proc.returncode == 3:
            warnings.append("No candidate pricing/metric facts detected in scraped pages.")
            facts_verified = len(parse_table_rows(brand_paths(slug)["verified_facts"].read_text(encoding="utf-8")))
        else:
            warnings.append(ext_proc.stderr.strip() or f"extract_facts.py exited {ext_proc.returncode}")

        # 4. Run audit_site.py + generate_purge_plan.py
        scoped = resolve_scoped_paths(slug)
        audit_args = [
            "--domain", domain,
            "--out", str(scoped["audit_md"]),
            "--json-out", str(scoped["audit_json"]),
            "--sample-pages", str(args.sample_pages),
            "--timeout", str(args.timeout),
        ]
        bio_url = kit["entity_profile"]["default_author"].get("bio_url", "")
        if bio_url:
            audit_args.extend(["--author-bio-path", bio_url])

        audit_proc = run_child("audit_site.py", audit_args, timeout_sec=120.0)
        if audit_proc.returncode != 0:
            print(audit_proc.stderr.strip() or f"audit_site.py failed ({audit_proc.returncode})", file=sys.stderr)
            return EXIT_FETCH_ERROR if audit_proc.returncode == 5 else audit_proc.returncode

        audit_json = json.loads(scoped["audit_json"].read_text(encoding="utf-8"))
        urls_discovered = int(audit_json.get("metrics", {}).get("total_urls", 0))
        entity_trust_score = audit_json.get("entity_trust_score", {})

        purge_plan_rel: str | None = None
        purge_proc = run_child(
            "generate_purge_plan.py",
            [
                "--domain", domain,
                "--plan-out", str(scoped["plan_md"]),
                "--manifest-out", str(scoped["manifest_json"]),
                "--timeout", str(args.timeout),
            ],
            timeout_sec=60.0,
        )
        if purge_proc.returncode == 0:
            purge_plan_rel = str(scoped["plan_md"].relative_to(REPO_ROOT)).replace("\\", "/")
        else:
            warnings.append(purge_proc.stderr.strip() or f"generate_purge_plan.py exited {purge_proc.returncode}")

        # 5. Derive buying-intent topic and run probe_geo.py
        topic = derive_buying_intent_topic(brand_name, pages, now_utc.year)
        geo_proc = run_child("probe_geo.py", ["--brand", slug, "--topic", topic], timeout_sec=30.0)
        if geo_proc.returncode != 0:
            print(geo_proc.stderr.strip() or f"probe_geo.py failed ({geo_proc.returncode})", file=sys.stderr)
            return geo_proc.returncode

        summary = {
            "brand": slug,
            "brand_name": brand_name,
            "domain": domain,
            "region": region,
            "language": language,
            "entity_fields_found": entity_fields_found,
            "entity_gaps_remaining": entity_gaps,
            "facts_verified": facts_verified,
            "facts_pending": facts_pending,
            "urls_discovered": urls_discovered,
            "entity_trust_score": entity_trust_score,
            "audit_report": str(scoped["audit_md"].relative_to(REPO_ROOT)).replace("\\", "/"),
            "purge_plan": purge_plan_rel,
            "geo_brief": str(scoped["geo_brief_md"].relative_to(REPO_ROOT)).replace("\\", "/"),
            "topic": topic,
            "warnings": warnings,
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return EXIT_OK
    except subprocess.TimeoutExpired as exc:
        print(f"ERROR: Subprocess timed out: {exc}", file=sys.stderr)
        return EXIT_FETCH_ERROR
    finally:
        release_lock(LOCK_FILE)


if __name__ == "__main__":
    raise SystemExit(main())
