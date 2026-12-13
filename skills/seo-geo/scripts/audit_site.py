#!/usr/bin/env python3
"""Read-only SEO & GEO site triage auditor for Unified Startup AIOS."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import gzip
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT = REPO_ROOT / "tasks" / "seo-audit-report.md"
LOCK_FILE = REPO_ROOT / ".tmp" / "audit_site.lock"
USER_AGENT = "Mozilla/5.0 (compatible; AIOS-SEO-Audit/1.0)"

EXIT_OK = 0
EXIT_CLI_ERROR = 2
EXIT_LOCK_ERROR = 4
EXIT_DISCOVERY_ERROR = 5

GLOSSARY_PREFIXES = ("what-is-", "what-are-", "definition-of-", "meaning-of-")
BOILERPLATE_SLUGS = {
    "shop",
    "cart",
    "checkout",
    "my-account",
    "sample-page",
    "hello-world",
    "privacy-policy",
}
GENERIC_AUTHORS = {
    "",
    "admin",
    "administrator",
    "editor",
    "staff",
    "team",
    "author",
    "writer",
    "user",
}
TRUST_KEYWORDS = (
    "about",
    "contact",
    "privacy",
    "terms",
    "disclosure",
    "affiliate",
    "author",
    "editorial",
    "methodology",
)
STOPWORDS = {
    "a", "an", "the", "to", "for", "of", "in", "on", "at", "by", "with", "from",
    "and", "or", "is", "are", "was", "were", "be", "been", "how", "what", "why",
    "when", "where", "who", "which", "that", "this", "best", "top", "free",
    "guide", "guides", "tutorial", "tutorials", "review", "reviews", "pricing",
    "price", "cost", "alternative", "alternatives", "vs", "versus", "compare",
    "comparison", "use", "using", "run", "setup", "set", "up", "install",
    "connect", "integrate", "integration", "cancel", "delete", "fix", "error",
    "errors", "tip", "tips", "feature", "features", "pros", "cons", "login",
    "account", "subscription", "plan", "plans", "campaign", "campaigns",
    "report", "reports", "multiple", "client", "clients", "tool", "tools",
    "software", "platform", "app", "apps", "service", "services", "email",
    "marketing", "hosting", "wordpress", "plugin", "plugins", "site", "sites",
    "website", "websites", "blog", "post", "posts", "page", "pages", "your",
    "my", "our", "you", "get", "make", "create", "add", "manage", "track",
    "check", "build", "start", "stop", "change", "update", "export", "import",
    "sync", "send", "receive", "list", "lists", "new", "more", "step", "steps",
    "2023", "2024", "2025", "2026", "2027",
}

PLACEHOLDER_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("bracket_your", re.compile(r"\[Your\s+[^\]]{1,60}\]", re.IGNORECASE)),
    ("bracket_insert", re.compile(r"\[Insert\s+[^\]]{1,60}\]", re.IGNORECASE)),
    (
        "bracket_template",
        re.compile(
            r"\[(?:Company|Blog|Site|Website|Author|Email|Date|Brand|Product)\s*[^\]]{0,40}\]",
            re.IGNORECASE,
        ),
    ),
    ("mustache", re.compile(r"\{\{[^{}]{1,60}\}\}")),
    ("tbd_todo", re.compile(r"\b(?:TBD|TODO)\b")),
    ("lorem_ipsum", re.compile(r"\blorem\s+ipsum\b", re.IGNORECASE)),
    ("example_domain", re.compile(r"\bexample\.com\b", re.IGNORECASE)),
]

CORE_TRUST_PATHS = ("/about", "/contact", "/privacy-policy", "/terms-of-service")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
FREE_EMAIL_DOMAINS = frozenset({
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "ymail.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "icloud.com",
    "aol.com",
    "protonmail.com",
    "proton.me",
})
SAME_AS_DOMAINS = (
    "linkedin.com",
    "x.com",
    "twitter.com",
    "github.com",
    "youtube.com",
    "youtu.be",
    "crunchbase.com",
    "wikipedia.org",
    "wikidata.org",
)


@dataclass
class UrlEntry:
    url: str
    slug: str
    kind: str  # page | post | taxonomy
    source_sitemap: str
    lastmod: str = ""


@dataclass
class PageAudit:
    url: str
    kind: str
    status: int | None = None
    title: str = ""
    robots_meta: str = ""
    canonical: str = ""
    authors: list[str] = field(default_factory=list)
    schema_types: list[str] = field(default_factory=list)
    placeholders: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    same_as_links: list[str] = field(default_factory=list)
    anonymous_byline: bool = False
    error: str = ""


class PageHTMLParser(HTMLParser):
    """Extract title, meta tags, links, JSON-LD blocks, and visible text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.skip_depth = 0
        self.in_jsonld = False
        self.in_author_el = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.jsonld_parts: list[str] = []
        self.jsonld_blocks: list[str] = []
        self.author_parts: list[str] = []
        self.author_candidates: list[str] = []
        self.links: list[str] = []
        self.robots_meta = ""
        self.canonical = ""
        self.meta_author = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if tag_l == "title":
            self.in_title = True
        elif tag_l in ("script", "style", "noscript", "svg"):
            self.skip_depth += 1
            if tag_l == "script" and "ld+json" in attr_map.get("type", "").lower():
                self.in_jsonld = True
                self.jsonld_parts = []
        elif tag_l == "meta":
            name = attr_map.get("name", "").strip().lower()
            content = attr_map.get("content", "").strip()
            if name == "robots" and content and not self.robots_meta:
                self.robots_meta = content
            elif name == "author" and content and not self.meta_author:
                self.meta_author = content
        elif tag_l == "link":
            rel = attr_map.get("rel", "").lower()
            href = attr_map.get("href", "").strip()
            if "canonical" in rel.split() and href and not self.canonical:
                self.canonical = href
        elif tag_l == "a":
            href = attr_map.get("href", "").strip()
            if href:
                self.links.append(href)

        rel_val = attr_map.get("rel", "").lower()
        cls_val = attr_map.get("class", "").lower()
        itemprop = attr_map.get("itemprop", "").lower()
        if (
            "author" in rel_val.split()
            or itemprop == "author"
            or any(tok in cls_val for tok in ("author-name", "byline", "entry-author"))
        ):
            self.in_author_el = True
            self.author_parts = []

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l == "title":
            self.in_title = False
        elif tag_l in ("script", "style", "noscript", "svg"):
            if tag_l == "script" and self.in_jsonld:
                raw_json = "".join(self.jsonld_parts).strip()
                if raw_json:
                    self.jsonld_blocks.append(raw_json)
                self.in_jsonld = False
                self.jsonld_parts = []
            if self.skip_depth > 0:
                self.skip_depth -= 1
        if self.in_author_el and tag_l in ("a", "span", "div", "p", "li"):
            text = " ".join("".join(self.author_parts).split())
            if text:
                self.author_candidates.append(text)
            self.in_author_el = False
            self.author_parts = []

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_jsonld:
            self.jsonld_parts.append(data)
        if self.in_author_el:
            self.author_parts.append(data)
        if self.skip_depth == 0:
            self.text_parts.append(data)


def acquire_lock(lock_path: Path) -> None:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    try:
        fd = os.open(lock_path, flags)
    except FileExistsError as exc:
        raise BlockingIOError(
            f"Lock already held ({lock_path}); another audit may be running."
        ) from exc
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(f"pid={os.getpid()} ts={int(time.time())}\n")


def release_lock(lock_path: Path) -> None:
    try:
        lock_path.unlink(missing_ok=True)
    except OSError as exc:
        print(f"WARNING: Failed to remove lock {lock_path}: {exc}", file=sys.stderr)


def atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, target)


def normalize_domain(raw_domain: str) -> str:
    value = raw_domain.strip()
    if not value:
        raise ValueError("--domain must not be empty.")
    if "://" not in value:
        value = "https://" + value
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid http/https domain URL: {raw_domain!r}")
    return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")


def fetch_bytes(url: str, timeout: float) -> tuple[int, str, bytes]:
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = getattr(resp, "status", 200)
        ctype = resp.headers.get("Content-Type", "")
        raw = resp.read()
        if url.lower().endswith(".gz") or resp.headers.get("Content-Encoding", "").lower() == "gzip":
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
        return status, ctype, raw


def local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def classify_url(url: str, source_sitemap: str) -> str:
    path = urllib.parse.urlsplit(url).path.lower().strip("/")
    sm_lower = source_sitemap.lower()
    if (
        "category-sitemap" in sm_lower
        or "tag-sitemap" in sm_lower
        or "author-sitemap" in sm_lower
        or path.startswith(("category/", "tag/", "author/"))
    ):
        return "taxonomy"
    if "page-sitemap" in sm_lower or path == "":
        return "page"
    if any(path == bp or path.startswith(bp + "/") for bp in BOILERPLATE_SLUGS):
        return "page"
    return "post"


def extract_slug(url: str) -> str:
    path = urllib.parse.urlsplit(url).path.strip("/")
    if not path:
        return "/"
    return path.rsplit("/", 1)[-1].lower()


def discover_urls(
    base_url: str, timeout: float, max_sitemaps: int
) -> tuple[str, list[UrlEntry], list[str], list[str]]:
    errors: list[str] = []
    candidate_sitemaps: list[str] = []
    seen_candidates: set[str] = set()

    def add_candidate(sm_url: str) -> None:
        sm_url = sm_url.strip()
        if sm_url and sm_url not in seen_candidates:
            seen_candidates.add(sm_url)
            candidate_sitemaps.append(sm_url)

    robots_url = f"{base_url}/robots.txt"
    try:
        status, _, raw = fetch_bytes(robots_url, timeout)
        if status == 200:
            for line in raw.decode("utf-8", "replace").splitlines():
                if line.lower().startswith("sitemap:"):
                    add_candidate(line.split(":", 1)[1])
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        errors.append(f"GET {robots_url}: {exc}")

    for default_path in ("/sitemap_index.xml", "/sitemap.xml", "/wp-sitemap.xml"):
        add_candidate(base_url + default_path)

    visited_sitemaps: set[str] = set()
    parsed_sitemaps: list[str] = []
    queue: list[str] = list(candidate_sitemaps)
    entries_by_url: dict[str, UrlEntry] = {}

    while queue and len(visited_sitemaps) < max_sitemaps:
        sm_url = queue.pop(0)
        if sm_url in visited_sitemaps:
            continue
        visited_sitemaps.add(sm_url)
        try:
            _, _, raw = fetch_bytes(sm_url, timeout)
            xml_text = raw.decode("utf-8", "replace").lstrip("\ufeff \t\r\n")
            if not xml_text.startswith("<"):
                continue
            root = ET.fromstring(xml_text)
        except (urllib.error.URLError, OSError, TimeoutError, ET.ParseError) as exc:
            errors.append(f"Sitemap {sm_url}: {exc}")
            continue

        parsed_sitemaps.append(sm_url)
        root_name = local_tag(root.tag)
        if root_name == "sitemapindex":
            for child in root:
                if local_tag(child.tag) == "sitemap":
                    for sub in child:
                        if local_tag(sub.tag) == "loc" and sub.text:
                            loc = sub.text.strip()
                            if loc not in visited_sitemaps:
                                queue.append(loc)
        elif root_name == "urlset":
            for child in root:
                if local_tag(child.tag) != "url":
                    continue
                loc = ""
                lastmod = ""
                for sub in child:
                    name = local_tag(sub.tag)
                    if name == "loc" and sub.text:
                        loc = sub.text.strip()
                    elif name == "lastmod" and sub.text:
                        lastmod = sub.text.strip()
                if loc and loc not in entries_by_url:
                    entries_by_url[loc] = UrlEntry(
                        url=loc,
                        slug=extract_slug(loc),
                        kind=classify_url(loc, sm_url),
                        source_sitemap=sm_url,
                        lastmod=lastmod,
                    )

    if entries_by_url:
        return "sitemap", list(entries_by_url.values()), parsed_sitemaps, errors

    # Homepage fallback if no sitemap yielded URLs
    base_host = urllib.parse.urlsplit(base_url).netloc.lower()
    try:
        _, _, raw = fetch_bytes(base_url + "/", timeout)
        parser = PageHTMLParser()
        parser.feed(raw.decode("utf-8", "replace"))
        for href in parser.links:
            abs_url = urllib.parse.urljoin(base_url + "/", href).split("#", 1)[0]
            parsed = urllib.parse.urlsplit(abs_url)
            if parsed.scheme in ("http", "https") and parsed.netloc.lower() == base_host:
                if abs_url not in entries_by_url:
                    entries_by_url[abs_url] = UrlEntry(
                        url=abs_url,
                        slug=extract_slug(abs_url),
                        kind=classify_url(abs_url, "homepage"),
                        source_sitemap="homepage_fallback",
                    )
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        errors.append(f"Homepage fallback {base_url}/: {exc}")

    return "homepage_fallback", list(entries_by_url.values()), parsed_sitemaps, errors


def tokenize_slug(slug: str) -> list[str]:
    parts = [p for p in re.split(r"[^a-z0-9]+", slug.lower()) if p]
    return [p for p in parts if len(p) >= 3 and p not in STOPWORDS and not p.isdigit()]


def cluster_posts(posts: list[UrlEntry]) -> tuple[list[dict], list[UrlEntry], list[dict]]:
    glossary_posts: list[UrlEntry] = []
    vs_posts: list[dict] = []
    clusterable: list[tuple[UrlEntry, list[str]]] = []
    token_df: Counter[str] = Counter()

    for entry in posts:
        if entry.slug.startswith(GLOSSARY_PREFIXES):
            glossary_posts.append(entry)
            continue
        if "-vs-" in entry.slug:
            left, right = entry.slug.split("-vs-", 1)
            vs_posts.append({"url": entry.url, "slug": entry.slug, "left": left, "right": right})
        tokens = list(dict.fromkeys(tokenize_slug(entry.slug)))
        if tokens:
            for tok in tokens:
                token_df[tok] += 1
            clusterable.append((entry, tokens))

    clusters_map: dict[str, list[UrlEntry]] = defaultdict(list)
    for entry, tokens in clusterable:
        anchor = max(tokens, key=lambda t: (token_df[t], len(t), t))
        clusters_map[anchor].append(entry)

    clusters: list[dict] = []
    for anchor, items in clusters_map.items():
        if len(items) < 2:
            continue
        vs_count = sum(1 for item in items if "-vs-" in item.slug)
        priority = "HIGH (301/Canonical Consolidation)" if len(items) >= 3 else "MEDIUM (Review Overlap)"
        clusters.append(
            {
                "topic": anchor,
                "count": len(items),
                "vs_count": vs_count,
                "priority": priority,
                "sample_urls": [item.url for item in items[:5]],
            }
        )
    clusters.sort(key=lambda c: (-c["count"], c["topic"]))
    return clusters, glossary_posts, vs_posts


def extract_jsonld_info(blocks: list[str]) -> tuple[list[str], list[str]]:
    authors: list[str] = []
    schema_types: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            typ = node.get("@type")
            if isinstance(typ, str):
                schema_types.append(typ)
            elif isinstance(typ, list):
                schema_types.extend(str(t) for t in typ)
            author = node.get("author")
            if isinstance(author, str) and author.strip():
                authors.append(author.strip())
            elif isinstance(author, dict):
                name = author.get("name")
                if isinstance(name, str) and name.strip():
                    authors.append(name.strip())
            elif isinstance(author, list):
                for a_item in author:
                    if isinstance(a_item, dict) and isinstance(a_item.get("name"), str):
                        authors.append(a_item["name"].strip())
                    elif isinstance(a_item, str) and a_item.strip():
                        authors.append(a_item.strip())
            for val in node.values():
                if isinstance(val, (dict, list)):
                    walk(val)

    for block in blocks:
        try:
            walk(json.loads(block))
        except json.JSONDecodeError:
            continue
    return list(dict.fromkeys(authors)), list(dict.fromkeys(schema_types))


def choose_sample_entries(
    entries: list[UrlEntry],
    clusters: list[dict],
    glossary_posts: list[UrlEntry],
    vs_posts: list[dict],
    limit: int,
) -> list[UrlEntry]:
    if limit <= 0:
        return []
    by_url = {e.url: e for e in entries}
    selected: list[UrlEntry] = []
    seen: set[str] = set()

    def pick(entry: UrlEntry | None) -> None:
        if entry and entry.url not in seen and len(selected) < limit:
            seen.add(entry.url)
            selected.append(entry)

    pages = [e for e in entries if e.kind == "page"]
    for e in sorted(
        pages,
        key=lambda x: (0 if x.slug == "/" else 1, 0 if any(k in x.slug for k in TRUST_KEYWORDS) else 1, x.slug),
    ):
        pick(e)

    for cl in clusters[:10]:
        for u in cl["sample_urls"][:2]:
            pick(by_url.get(u))

    for g in glossary_posts[:3]:
        pick(g)
    for vp in vs_posts[:3]:
        pick(by_url.get(vp["url"]))

    for e in entries:
        if len(selected) >= limit:
            break
        if e.kind != "taxonomy":
            pick(e)
    return selected


def extract_jsonld_same_as(blocks: list[str]) -> list[str]:
    """Extract sameAs URLs from JSON-LD blocks."""
    urls: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            same_as = node.get("sameAs")
            if isinstance(same_as, str) and same_as.strip():
                urls.append(same_as.strip())
            elif isinstance(same_as, list):
                for item in same_as:
                    if isinstance(item, str) and item.strip():
                        urls.append(item.strip())
            for val in node.values():
                if isinstance(val, (dict, list)):
                    walk(val)

    for block in blocks:
        try:
            walk(json.loads(block))
        except json.JSONDecodeError:
            continue
    return list(dict.fromkeys(urls))


def is_authority_same_as(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url.strip())
    if parsed.scheme not in ("http", "https"):
        return False
    host = parsed.netloc.lower().split(":", 1)[0]
    return any(host == dom or host.endswith("." + dom) for dom in SAME_AS_DOMAINS)


def inspect_page(entry: UrlEntry, domain_label: str, timeout: float) -> PageAudit:
    audit = PageAudit(url=entry.url, kind=entry.kind)
    try:
        status, _, raw = fetch_bytes(entry.url, timeout)
        audit.status = status
    except urllib.error.HTTPError as exc:
        audit.status = exc.code
        audit.error = str(exc)
        return audit
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        audit.error = str(exc)
        return audit

    parser = PageHTMLParser()
    parser.feed(raw.decode("utf-8", "replace"))
    audit.title = " ".join("".join(parser.title_parts).split())
    audit.robots_meta = parser.robots_meta
    audit.canonical = parser.canonical

    visible_text = " ".join("".join(parser.text_parts).split())
    found_placeholders: list[str] = []
    for label, pattern in PLACEHOLDER_PATTERNS:
        for match in pattern.findall(visible_text):
            snippet = f"{label}: {match.strip()}"
            if snippet not in found_placeholders:
                found_placeholders.append(snippet)
    audit.placeholders = found_placeholders

    emails: list[str] = [m.lower() for m in EMAIL_RE.findall(visible_text)]
    for href in parser.links:
        if href.lower().startswith("mailto:"):
            addr = href.split(":", 1)[1].split("?", 1)[0].strip().lower()
            if EMAIL_RE.fullmatch(addr):
                emails.append(addr)
    audit.emails = list(dict.fromkeys(emails))

    jsonld_authors, schema_types = extract_jsonld_info(parser.jsonld_blocks)
    audit.schema_types = schema_types
    jsonld_same_as = extract_jsonld_same_as(parser.jsonld_blocks)
    candidate_same_as = [
        urllib.parse.urljoin(entry.url, href)
        for href in parser.links
    ] + jsonld_same_as
    audit.same_as_links = list(
        dict.fromkeys(u for u in candidate_same_as if is_authority_same_as(u))
    )

    all_authors = list(dict.fromkeys(
        [a for a in jsonld_authors + parser.author_candidates + ([parser.meta_author] if parser.meta_author else []) if a]
    ))
    audit.authors = all_authors

    is_article = entry.kind == "post" or any(
        t.lower() in ("article", "blogposting", "newsarticle") for t in schema_types
    )
    if is_article:
        normalized_authors = [a.strip().lower() for a in all_authors]
        dom_l = domain_label.lower().removeprefix("www.")
        dom_stem = dom_l.rsplit(".", 1)[0]
        domain_tokens = {dom_l, dom_l.replace(".", " "), dom_stem, "growth hack suite"}
        has_named_human = any(
            a not in GENERIC_AUTHORS
            and a not in domain_tokens
            and dom_stem not in a
            and "growth hack suite" not in a
            for a in normalized_authors
        )
        audit.anonymous_byline = not has_named_human
    return audit


def probe_trust_routes(
    base_url: str,
    sampled_audits: list[PageAudit],
    author_bio_path: str | None,
    domain_host: str,
    timeout: float,
    errors: list[str],
) -> tuple[list[PageAudit], str | None]:
    """Ensure core trust routes and optional author bio URL are inspected once each."""
    by_norm_url = {a.url.rstrip("/"): a for a in sampled_audits}
    target_paths = list(CORE_TRUST_PATHS)
    author_bio_url: str | None = None
    if author_bio_path and author_bio_path.strip():
        raw_bio = author_bio_path.strip()
        if raw_bio.startswith(("http://", "https://")):
            author_bio_url = raw_bio.rstrip("/")
        else:
            norm_bio = "/" + raw_bio.lstrip("/")
            author_bio_url = (base_url + norm_bio).rstrip("/")
            if norm_bio.rstrip("/") not in target_paths:
                target_paths.append(norm_bio.rstrip("/"))

    trust_urls = [base_url + p for p in target_paths]
    if author_bio_url and author_bio_url not in {u.rstrip("/") for u in trust_urls}:
        trust_urls.append(author_bio_url)

    trust_audits: list[PageAudit] = []
    for t_url in trust_urls:
        existing = by_norm_url.get(t_url.rstrip("/"))
        if existing is not None:
            trust_audits.append(existing)
            continue
        entry = UrlEntry(
            url=t_url,
            slug=extract_slug(t_url),
            kind="page",
            source_sitemap="trust_probe",
        )
        audit = inspect_page(entry, domain_host, timeout)
        trust_audits.append(audit)
        if audit.error:
            errors.append(f"Trust probe {t_url}: {audit.error}")
    return trust_audits, author_bio_url


def evaluate_entity_trust(
    base_url: str,
    trust_audits: list[PageAudit],
    sampled_audits: list[PageAudit],
    author_bio_url: str | None,
) -> dict:
    """Evaluate the 6 mandatory Domain Entity & E-E-A-T Trust checks."""
    root_domain = urllib.parse.urlsplit(base_url).netloc.lower().split(":", 1)[0].removeprefix("www.")
    by_norm = {a.url.rstrip("/"): a for a in trust_audits}
    checks: list[dict] = []
    gaps: list[str] = []

    # 1. Core Trust Routes HTTP 200
    missing_routes = [
        urllib.parse.urlsplit(a.url).path or "/"
        for a in trust_audits
        if a.status != 200
    ]
    if not missing_routes:
        checks.append({
            "check": "Core Trust Routes (HTTP 200)",
            "status": "PASS",
            "detail": f"All {len(trust_audits)} trust routes returned HTTP 200.",
        })
    else:
        for route in missing_routes:
            gaps.append(f"MISSING_TRUST_PAGE:{route}")
        checks.append({
            "check": "Core Trust Routes (HTTP 200)",
            "status": "FAIL",
            "detail": "Non-200 on: " + ", ".join(missing_routes),
        })

    # 2. Branded domain email on /contact
    contact_audit = by_norm.get((base_url + "/contact").rstrip("/"))
    contact_emails = contact_audit.emails if contact_audit else []
    branded_emails = [
        e for e in contact_emails
        if e.rsplit("@", 1)[1] == root_domain or e.rsplit("@", 1)[1].endswith("." + root_domain)
    ]
    free_emails = [e for e in contact_emails if e.rsplit("@", 1)[1] in FREE_EMAIL_DOMAINS]
    if branded_emails:
        checks.append({
            "check": "Branded Domain Email (/contact)",
            "status": "PASS",
            "detail": ", ".join(branded_emails),
        })
    elif free_emails:
        gaps.append("GENERIC_FREE_EMAIL")
        checks.append({
            "check": "Branded Domain Email (/contact)",
            "status": "FAIL",
            "detail": f"GENERIC_FREE_EMAIL ({', '.join(free_emails)}); use *@{root_domain}.",
        })
    elif contact_emails:
        gaps.append("NON_BRANDED_EMAIL")
        checks.append({
            "check": "Branded Domain Email (/contact)",
            "status": "FAIL",
            "detail": f"NON_BRANDED_EMAIL ({', '.join(contact_emails)}); expected *@{root_domain}.",
        })
    else:
        gaps.append("MISSING_EMAIL")
        checks.append({
            "check": "Branded Domain Email (/contact)",
            "status": "FAIL",
            "detail": f"MISSING_EMAIL on /contact (expected *@{root_domain}).",
        })

    # 3. Zero placeholders across trust pages
    ph_pages = [a for a in trust_audits if a.placeholders]
    if not ph_pages:
        checks.append({
            "check": "Clean Legal & Trust Pages (No Placeholders)",
            "status": "PASS",
            "detail": f"0 placeholders across {len(trust_audits)} trust pages.",
        })
    else:
        details = []
        for a in ph_pages:
            slug = extract_slug(a.url)
            gaps.append(f"TRUST_PLACEHOLDER:{slug}")
            details.append(f"/{slug}: {'; '.join(a.placeholders)}")
        checks.append({
            "check": "Clean Legal & Trust Pages (No Placeholders)",
            "status": "FAIL",
            "detail": " | ".join(details),
        })

    # 4. Outbound sameAs / authority links on /about or author bio page
    authority_pages = [by_norm.get((base_url + "/about").rstrip("/"))]
    if author_bio_url:
        authority_pages.append(by_norm.get(author_bio_url.rstrip("/")))
    found_same_as = list(dict.fromkeys(
        link
        for page in authority_pages
        if page is not None
        for link in page.same_as_links
    ))
    if found_same_as:
        checks.append({
            "check": "Outbound sameAs / Authority Links",
            "status": "PASS",
            "detail": f"{len(found_same_as)} link(s): {', '.join(found_same_as[:3])}",
        })
    else:
        gaps.append("MISSING_SAME_AS_LINKS")
        checks.append({
            "check": "Outbound sameAs / Authority Links",
            "status": "FAIL",
            "detail": "No LinkedIn/X/GitHub/YouTube/Crunchbase links on /about or author bio.",
        })

    # 5. Organization + Person JSON-LD schema
    home_audit = next((a for a in sampled_audits if a.url.rstrip("/") == base_url.rstrip("/")), None)
    schema_pool = [a for a in ([home_audit] + trust_audits) if a is not None]
    schema_types_lower = {t.lower() for a in schema_pool for t in a.schema_types}
    has_org = "organization" in schema_types_lower
    has_person = "person" in schema_types_lower
    if has_org and has_person:
        checks.append({
            "check": "Organization & Person JSON-LD Schema",
            "status": "PASS",
            "detail": "Both Organization and Person schemas detected on homepage/trust pages.",
        })
    else:
        if not has_org:
            gaps.append("MISSING_ORG_SCHEMA")
        if not has_person:
            gaps.append("MISSING_PERSON_SCHEMA")
        checks.append({
            "check": "Organization & Person JSON-LD Schema",
            "status": "FAIL",
            "detail": f"Organization={'yes' if has_org else 'MISSING'}, Person={'yes' if has_person else 'MISSING'}.",
        })

    # 6. Named human author bylines on sampled posts
    sampled_posts = [a for a in sampled_audits if a.kind == "post"]
    anon_posts = [a for a in sampled_posts if a.anonymous_byline]
    if sampled_posts and not anon_posts:
        checks.append({
            "check": "Named Human Author Bylines (Posts)",
            "status": "PASS",
            "detail": f"All {len(sampled_posts)} sampled posts carry named human authors.",
        })
    else:
        gaps.append("ANONYMOUS_POST_BYLINES")
        detail = (
            f"{len(anon_posts)}/{len(sampled_posts)} sampled posts use anonymous/site-name bylines."
            if sampled_posts
            else "No sampled posts available to verify named author bylines."
        )
        checks.append({
            "check": "Named Human Author Bylines (Posts)",
            "status": "FAIL",
            "detail": detail,
        })

    passed = sum(1 for c in checks if c["status"] == "PASS")
    total = len(checks)
    return {
        "entity_trust_score": {
            "passed": passed,
            "total": total,
            "percent": round((passed / total) * 100) if total else 0,
        },
        "entity_gaps": gaps,
        "checks": checks,
    }


def render_markdown_report(summary: dict) -> str:
    m = summary["metrics"]
    lines = [
        f"# SEO & GEO Read-Only Triage Report — `{summary['domain']}`",
        "",
        f"- **Generated (UTC):** `{summary['generated_at']}`",
        f"- **Discovery Mode:** `{summary['discovery_mode']}` ({m['sitemaps_parsed']} sitemaps parsed)",
        f"- **Total Discovered URLs:** `{m['total_urls']}` "
        f"(Posts: `{m['post_count']}`, Pages: `{m['page_count']}`, Taxonomies: `{m['taxonomy_count']}`)",
        f"- **Duplicate Topic/Tool Clusters (`>=2` URLs):** `{m['cluster_count']}` "
        f"(High-priority `>=3`: `{m['high_priority_clusters']}`)",
        f"- **Thin Glossary `noindex` Candidates (`what-is-*`):** `{m['glossary_count']}`",
        f"- **Programmatic `X-vs-Y` Comparison Posts:** `{m['vs_count']}`",
        f"- **CMS/Ecommerce Boilerplate Slugs Found:** `{len(summary['boilerplate_pages'])}`",
        f"- **Sampled Pages Inspected:** `{m['sampled_pages']}` "
        f"(Placeholders flagged: `{m['pages_with_placeholders']}`, Anonymous/missing bylines: `{m['anonymous_bylines']}`)",
        "",
        "## 1. Duplicate Keyword & SaaS Tool Clusters (301 / Canonical Consolidation)",
        "",
        "| Topic / Tool | URL Count | `vs` Count | Priority | Sample URLs |",
        "|---|---:|---:|---|---|",
    ]
    for cl in summary["top_clusters"][:25]:
        samples = "<br>".join(f"`{u}`" for u in cl["sample_urls"][:3])
        lines.append(
            f"| `{cl['topic']}` | {cl['count']} | {cl['vs_count']} | {cl['priority']} | {samples} |"
        )
    if not summary["top_clusters"]:
        lines.append("| _None detected_ | 0 | 0 | - | - |")

    lines.extend([
        "",
        "## 2. Thin Generic Glossary `noindex` Candidates (`what-is-*`)",
        "",
        f"Total detected: **{m['glossary_count']}** URLs. Recommended action: `noindex` generic definitions lacking original founder benchmarks, or merge into pillar hubs.",
        "",
    ])
    for u in summary["glossary_samples"]:
        lines.append(f"- `{u}`")
    if not summary["glossary_samples"]:
        lines.append("- _None detected_")

    lines.extend([
        "",
        "## 3. Programmatic `X-vs-Y` Comparison Concentration",
        "",
        f"Total `*-vs-*` URLs: **{m['vs_count']}**. Top comparison entities:",
        "",
    ])
    for ent in summary["top_vs_entities"][:15]:
        lines.append(f"- `{ent['entity']}`: {ent['count']} comparisons")
    if not summary["top_vs_entities"]:
        lines.append("- _None detected_")

    lines.extend([
        "",
        "## 4. Boilerplate / Unneeded Pages",
        "",
    ])
    for u in summary["boilerplate_pages"]:
        lines.append(f"- `{u}` — verify whether active or `noindex`/remove.")
    if not summary["boilerplate_pages"]:
        lines.append("- _None detected_")

    lines.extend([
        "",
        "## 5. Sampled HTML Findings (Placeholders & Anonymous Bylines)",
        "",
        "| URL | Kind | Authors | Placeholders | Anonymous Byline | Status |",
        "|---|---|---|---|---|---:|",
    ])
    for p in summary["sampled_audits"]:
        auth = ", ".join(p["authors"]) if p["authors"] else "_None_"
        ph = "; ".join(p["placeholders"]) if p["placeholders"] else "-"
        anon = "YES" if p["anonymous_byline"] else "no"
        st = str(p["status"]) if p["status"] is not None else f"ERR: {p['error']}"
        lines.append(f"| `{p['url']}` | {p['kind']} | {auth} | {ph} | {anon} | {st} |")

    lines.extend([
        "",
        "## Domain Entity & Trust Audit (E-E-A-T / GEO Baseline)",
        "",
        f"- **Entity Trust Score:** `{summary['entity_trust_score']['passed']}/{summary['entity_trust_score']['total']}` (`{summary['entity_trust_score']['percent']}%`)",
        f"- **Entity Gaps Flagged:** `{', '.join(summary['entity_gaps']) if summary['entity_gaps'] else 'None'}`",
        "",
        "| Trust Check | Status | Details |",
        "|---|---|---|",
    ])
    for chk in summary["entity_trust_checks"]:
        detail = chk["detail"].replace("|", "\\|")
        lines.append(f"| {chk['check']} | **{chk['status']}** | {detail} |")

    lines.extend([
        "",
        "| Trust Route | Status | Emails | `sameAs` Links | Placeholders | Schemas |",
        "|---|---:|---|---|---|---:|",
    ])
    for t in summary["trust_audits"]:
        st = str(t["status"]) if t["status"] is not None else f"ERR: {t['error']}"
        ems = ", ".join(t["emails"]) if t["emails"] else "-"
        sal = str(len(t["same_as_links"])) if t["same_as_links"] else "0"
        phs = "; ".join(t["placeholders"]) if t["placeholders"] else "-"
        sch = ", ".join(t["schema_types"][:4]) if t["schema_types"] else "-"
        lines.append(f"| `{t['url']}` | {st} | {ems} | {sal} | {phs} | {sch} |")

    lines.extend([
        "",
        "## 6. Fetch / Parse Errors (Zero Silent Failures)",
        "",
    ])
    if summary["errors"]:
        for err in summary["errors"]:
            lines.append(f"- `{err}`")
    else:
        lines.append("- None")

    compact_json = {
        "domain": summary["domain"],
        "generated_at": summary["generated_at"],
        "discovery_mode": summary["discovery_mode"],
        "metrics": summary["metrics"],
        "entity_trust_score": summary["entity_trust_score"],
        "entity_gaps": summary["entity_gaps"],
        "entity_trust_checks": summary["entity_trust_checks"],
        "boilerplate_pages": summary["boilerplate_pages"],
        "top_clusters": summary["top_clusters"][:15],
        "placeholder_hits": [
            {"url": p["url"], "placeholders": p["placeholders"]}
            for p in summary["sampled_audits"]
            if p["placeholders"]
        ],
        "anonymous_byline_hits": [
            p["url"] for p in summary["sampled_audits"] if p["anonymous_byline"]
        ],
        "errors": summary["errors"],
    }
    lines.extend([
        "",
        "## 7. Machine-Readable Summary",
        "",
        "```json",
        json.dumps(compact_json, indent=2),
        "```",
        "",
    ])
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only SEO & GEO triage audit (sitemaps, clusters, placeholders, bylines)."
    )
    parser.add_argument("--domain", required=True, help="Target domain URL (e.g. https://growthhacksuite.com).")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Markdown triage report path.")
    parser.add_argument("--json-out", type=Path, default=None, help="Optional full JSON report output path.")
    parser.add_argument("--sample-pages", type=int, default=25, help="Max pages to fetch and inspect (default: 25).")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds (default: 15).")
    parser.add_argument("--max-sitemaps", type=int, default=50, help="Max sitemap XML files to parse (default: 50).")
    parser.add_argument(
        "--author-bio-path",
        default=None,
        help="Optional author bio path or URL to include in the Domain Entity & Trust Audit.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.timeout <= 0 or args.sample_pages < 0 or args.max_sitemaps < 1:
        print("ERROR: Invalid numeric CLI flag values.", file=sys.stderr)
        return EXIT_CLI_ERROR

    try:
        base_url = normalize_domain(args.domain)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CLI_ERROR

    out_path = args.out if args.out.is_absolute() else (REPO_ROOT / args.out)
    json_out = (
        None
        if args.json_out is None
        else (args.json_out if args.json_out.is_absolute() else (REPO_ROOT / args.json_out))
    )

    print(
        f"[RUNTIME] script={Path(__file__).name} domain={base_url} "
        f"out={out_path} sample_pages={args.sample_pages}"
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
        if not entries:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            print(
                f"ERROR: Zero URLs discovered for {base_url}; failing closed without overwriting {out_path}.",
                file=sys.stderr,
            )
            return EXIT_DISCOVERY_ERROR

        posts = [e for e in entries if e.kind == "post"]
        pages = [e for e in entries if e.kind == "page"]
        taxonomies = [e for e in entries if e.kind == "taxonomy"]

        clusters, glossary_posts, vs_posts = cluster_posts(posts)
        vs_entity_counts: Counter[str] = Counter()
        for vp in vs_posts:
            vs_entity_counts[vp["left"]] += 1
            vs_entity_counts[vp["right"]] += 1

        boilerplate_pages = [
            e.url
            for e in entries
            if any(e.slug == bp for bp in BOILERPLATE_SLUGS)
        ]

        sample_entries = choose_sample_entries(
            entries, clusters, glossary_posts, vs_posts, args.sample_pages
        )
        domain_host = urllib.parse.urlsplit(base_url).netloc
        sampled_audits: list[PageAudit] = []
        for entry in sample_entries:
            audit = inspect_page(entry, domain_host, args.timeout)
            sampled_audits.append(audit)
            if audit.error:
                errors.append(f"Sample {entry.url}: {audit.error}")

        trust_audits, author_bio_url = probe_trust_routes(
            base_url,
            sampled_audits,
            args.author_bio_path,
            domain_host,
            args.timeout,
            errors,
        )
        entity_trust = evaluate_entity_trust(
            base_url,
            trust_audits,
            sampled_audits,
            author_bio_url,
        )

        summary = {
            "domain": base_url,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "discovery_mode": mode,
            "sitemaps_parsed": parsed_sitemaps,
            "metrics": {
                "sitemaps_parsed": len(parsed_sitemaps),
                "total_urls": len(entries),
                "post_count": len(posts),
                "page_count": len(pages),
                "taxonomy_count": len(taxonomies),
                "cluster_count": len(clusters),
                "high_priority_clusters": sum(1 for c in clusters if c["count"] >= 3),
                "glossary_count": len(glossary_posts),
                "vs_count": len(vs_posts),
                "sampled_pages": len(sampled_audits),
                "pages_with_placeholders": sum(1 for a in sampled_audits if a.placeholders),
                "anonymous_bylines": sum(1 for a in sampled_audits if a.anonymous_byline),
                "entity_trust_passed": entity_trust["entity_trust_score"]["passed"],
                "entity_trust_total": entity_trust["entity_trust_score"]["total"],
                "error_count": len(errors),
            },
            "entity_trust_score": entity_trust["entity_trust_score"],
            "entity_gaps": entity_trust["entity_gaps"],
            "entity_trust_checks": entity_trust["checks"],
            "trust_audits": [
                {
                    "url": a.url,
                    "status": a.status,
                    "emails": a.emails,
                    "same_as_links": a.same_as_links,
                    "placeholders": a.placeholders,
                    "schema_types": a.schema_types,
                    "error": a.error,
                }
                for a in trust_audits
            ],
            "top_clusters": clusters,
            "glossary_samples": [g.url for g in glossary_posts[:25]],
            "top_vs_entities": [
                {"entity": ent, "count": cnt}
                for ent, cnt in vs_entity_counts.most_common(25)
            ],
            "boilerplate_pages": boilerplate_pages,
            "sampled_audits": [
                {
                    "url": a.url,
                    "kind": a.kind,
                    "status": a.status,
                    "title": a.title,
                    "robots_meta": a.robots_meta,
                    "canonical": a.canonical,
                    "authors": a.authors,
                    "schema_types": a.schema_types,
                    "placeholders": a.placeholders,
                    "anonymous_byline": a.anonymous_byline,
                    "error": a.error,
                }
                for a in sampled_audits
            ],
            "errors": errors,
        }

        report_md = render_markdown_report(summary)
        atomic_write_text(out_path, report_md)
        if json_out is not None:
            atomic_write_text(json_out, json.dumps(summary, indent=2) + "\n")

        print(
            f"[AUDIT OK] urls={len(entries)} clusters={len(clusters)} "
            f"glossary={len(glossary_posts)} vs={len(vs_posts)} "
            f"placeholders={summary['metrics']['pages_with_placeholders']} "
            f"anon_bylines={summary['metrics']['anonymous_bylines']} "
            f"entity_trust={entity_trust['entity_trust_score']['passed']}/{entity_trust['entity_trust_score']['total']} "
            f"report={out_path}"
        )
        return EXIT_OK
    finally:
        release_lock(LOCK_FILE)


if __name__ == "__main__":
    raise SystemExit(main())
