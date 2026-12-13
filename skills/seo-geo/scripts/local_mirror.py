#!/usr/bin/env python3
"""Read-only local mirror & Before/After SEO/GEO preview server (Python 3.12 stdlib)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from functools import partial
from html import escape
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_site import (  # noqa: E402
    REPO_ROOT,
    USER_AGENT,
    acquire_lock,
    atomic_write_text,
    normalize_domain,
    release_lock,
)

DEFAULT_OUT_DIR = REPO_ROOT / ".tmp" / "local-mirror"
DEFAULT_DRAFT = REPO_ROOT / "tasks" / "drafts" / "hunter-io-complete-guide.md"
LOCK_FILE = REPO_ROOT / ".tmp" / "local_mirror.lock"

EXIT_OK = 0
EXIT_CLI_ERROR = 2
EXIT_INPUT_ERROR = 3
EXIT_LOCK_ERROR = 4
EXIT_FETCH_ERROR = 5

MIRROR_ROUTES: tuple[tuple[str, str, str, str], ...] = (
    ("/", "index.html", "Home", "BASELINE"),
    (
        "/hunter-io-pricing-model",
        "hunter-io-pricing-model/index.html",
        "Old Hunter Post [Before: 301]",
        "BEFORE: 301 -> /hunter-io-pricing",
    ),
    (
        "/what-is-a-domain-name",
        "what-is-a-domain-name/index.html",
        "Thin Glossary [Before: Noindex]",
        "BEFORE: NOINDEX_PRUNE",
    ),
    (
        "/terms-of-service",
        "terms-of-service/index.html",
        "Terms of Service [Before: Trust Fix]",
        "BEFORE: TRUST_FIX (Placeholders)",
    ),
)

AFTER_ROUTE = (
    "/hunter-io-guide/",
    "hunter-io-guide/index.html",
    "New Hunter.io Pillar [After: Grounded GEO]",
    "AFTER: KEEP_AND_REBUILD (Grounded GEO)",
)

ASSET_ATTR_RE = re.compile(
    r"""(?P<attr>\b(?:href|src)\s*=\s*)(?P<q>["'])(?P<val>/(?:wp-content|wp-includes|wp-json)/[^"']*)(?P=q)""",
    re.IGNORECASE,
)
SRCSET_RE = re.compile(
    r"""(?P<attr>\bsrcset\s*=\s*)(?P<q>["'])(?P<val>[^"']+)(?P=q)""",
    re.IGNORECASE,
)
ANCHOR_HREF_RE = re.compile(
    r"""(<a\b[^>]*\bhref\s*=\s*)(["'])([^"']+)(\2)""",
    re.IGNORECASE,
)
BODY_OPEN_RE = re.compile(r"<body\b[^>]*>", re.IGNORECASE)
HEADER_TAG_RE = re.compile(r"<header\b[^>]*>.*?</header>", re.IGNORECASE | re.DOTALL)
FOOTER_TAG_RE = re.compile(r"<footer\b[^>]*>.*?</footer>", re.IGNORECASE | re.DOTALL)
STYLESHEET_LINK_RE = re.compile(
    r"""<link\b[^>]*\brel\s*=\s*["']stylesheet["'][^>]*>""",
    re.IGNORECASE,
)


def fetch_html(url: str, timeout: float) -> tuple[int, str]:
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
            html = resp.read().decode("utf-8", "replace")
            return status, html
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise RuntimeError(f"GET {url} failed: {exc}") from exc


def build_lab_toolbar(active_local_path: str, badge: str) -> str:
    """Render sticky top Local SEO/GEO Lab toolbar linking all comparison routes."""
    nav_items = [
        ("/", "Home"),
        ("/hunter-io-pricing-model/", "Old Hunter Post [Before: 301]"),
        ("/what-is-a-domain-name/", "Thin Glossary [Before: Noindex]"),
        ("/terms-of-service/", "Terms of Service [Before: Trust Fix]"),
        ("/hunter-io-guide/", "New Hunter.io Pillar [After: Grounded GEO]"),
        ("/smartlead-guide/", "New Smartlead Pillar [After: Grounded GEO]"),
    ]
    links_html: list[str] = []
    for href, label in nav_items:
        is_active = href == active_local_path
        bg = "#2563eb" if is_active else "#1e293b"
        border = "#60a5fa" if is_active else "#334155"
        links_html.append(
            f'<a href="{href}" style="color:#f8fafc;background:{bg};border:1px solid {border};'
            f'padding:4px 10px;border-radius:6px;text-decoration:none;font-size:12px;'
            f'font-weight:600;white-space:nowrap;">{escape(label)}</a>'
        )
    return (
        '<div id="aios-geo-lab-toolbar" style="position:sticky;top:0;z-index:999999;'
        'background:#0f172a;color:#e2e8f0;padding:10px 16px;border-bottom:2px solid #38bdf8;'
        'font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;display:flex;'
        'flex-wrap:wrap;align-items:center;gap:8px;box-shadow:0 2px 10px rgba(0,0,0,0.25);">'
        '<span style="font-size:12px;font-weight:700;color:#38bdf8;letter-spacing:0.03em;'
        'margin-right:4px;">AIOS LOCAL SEO/GEO LAB</span>'
        + "".join(links_html)
        + f'<span style="margin-left:auto;font-size:11px;font-weight:700;background:#334155;'
        f'color:#fde047;padding:4px 8px;border-radius:4px;">{escape(badge)}</span>'
        "</div>"
    )


def rewrite_snapshot_html(
    raw_html: str, base_url: str, active_local_path: str, badge: str
) -> str:
    """Rewrite asset URLs to live domain, rewrite mirrored routes locally, and inject toolbar."""
    base_host = urllib.parse.urlsplit(base_url).netloc.lower()
    mirrored_map = {
        "/": "/",
        "/terms-of-service": "/terms-of-service/",
        "/hunter-io-pricing-model": "/hunter-io-pricing-model/",
        "/what-is-a-domain-name": "/what-is-a-domain-name/",
    }

    # Ensure root-relative WordPress assets resolve against live domain.
    html = ASSET_ATTR_RE.sub(
        lambda m: f'{m.group("attr")}{m.group("q")}{base_url}{m.group("val")}{m.group("q")}',
        raw_html,
    )

    def rewrite_srcset(match: re.Match[str]) -> str:
        val = match.group("val")
        parts = []
        for item in val.split(","):
            stripped = item.strip()
            if stripped.startswith("/wp-content/") or stripped.startswith("/wp-includes/"):
                parts.append(base_url + stripped)
            else:
                parts.append(stripped)
        return f'{match.group("attr")}{match.group("q")}{", ".join(parts)}{match.group("q")}'

    html = SRCSET_RE.sub(rewrite_srcset, html)

    def rewrite_anchor(match: re.Match[str]) -> str:
        prefix, quote, href, _ = match.groups()
        parsed = urllib.parse.urlsplit(href.strip())
        if parsed.scheme in ("http", "https") and parsed.netloc.lower() == base_host:
            norm_path = "/" + parsed.path.strip("/") if parsed.path.strip("/") else "/"
            if norm_path in mirrored_map:
                return f"{prefix}{quote}{mirrored_map[norm_path]}{quote}"
        elif not parsed.scheme and not parsed.netloc and href.startswith("/"):
            norm_path = "/" + parsed.path.strip("/") if parsed.path.strip("/") else "/"
            if norm_path in mirrored_map:
                return f"{prefix}{quote}{mirrored_map[norm_path]}{quote}"
        return match.group(0)

    html = ANCHOR_HREF_RE.sub(rewrite_anchor, html)
    toolbar = build_lab_toolbar(active_local_path, badge)
    if BODY_OPEN_RE.search(html):
        html = BODY_OPEN_RE.sub(lambda m: m.group(0) + "\n" + toolbar, html, count=1)
    else:
        html = toolbar + "\n" + html
    return html


def format_inline_md(text: str) -> str:
    """Convert inline markdown (code, links, bold, italic) safely after HTML escaping."""
    code_tokens: list[str] = []

    def stash_code(m: re.Match[str]) -> str:
        idx = len(code_tokens)
        code_tokens.append(f"<code>{escape(m.group(1))}</code>")
        return f"\x00CODE{idx}\x00"

    working = re.sub(r"`([^`]+)`", stash_code, text)
    working = escape(working)
    working = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+|/[^)\s]*)\)",
        lambda m: f'<a href="{m.group(2)}" rel="noopener">{m.group(1)}</a>',
        working,
    )
    working = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", working)
    working = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", working)
    for idx, code_html in enumerate(code_tokens):
        working = working.replace(f"\x00CODE{idx}\x00", code_html)
    return working


def parse_draft_markdown(md_text: str) -> tuple[str, str, str, list[str]]:
    """Convert grounded draft markdown into HTML body and extract title/meta/JSON-LD blocks."""
    lines = md_text.replace("\r\n", "\n").splitlines()
    jsonld_blocks: list[str] = []
    body_lines: list[str] = []

    in_fence = False
    fence_lang = ""
    fence_buf: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            if not in_fence:
                in_fence = True
                fence_lang = stripped[3:].strip().lower()
                fence_buf = []
            else:
                if fence_lang in ("json", "jsonld", "application/ld+json"):
                    raw_json = "\n".join(fence_buf).strip()
                    if raw_json:
                        json.loads(raw_json)
                        jsonld_blocks.append(raw_json)
                else:
                    body_lines.append("<pre><code>" + escape("\n".join(fence_buf)) + "</code></pre>")
                in_fence = False
                fence_lang = ""
                fence_buf = []
            continue
        if in_fence:
            fence_buf.append(line)
        else:
            body_lines.append(line)

    title = "Hunter.io Pricing, Credit Math, and Practical Fit Guide (December 2026)"
    description = ""
    out_html: list[str] = []
    idx = 0
    total = len(body_lines)

    while idx < total:
        line = body_lines[idx]
        stripped = line.strip()
        if not stripped:
            idx += 1
            continue

        if re.match(r"^#{1,4}\s+", stripped):
            hashes, heading_text = stripped.split(" ", 1)
            level = len(hashes)
            if level == 1:
                title = heading_text.strip()
                out_html.append(f'<h1 class="entry-title">{format_inline_md(heading_text.strip())}</h1>')
            elif stripped.lower().startswith("## structured data"):
                idx += 1
                continue
            else:
                out_html.append(f"<h{level}>{format_inline_md(heading_text.strip())}</h{level}>")
            idx += 1
            continue

        if stripped == "---":
            out_html.append("<hr>")
            idx += 1
            continue

        if stripped.startswith("|") and idx + 1 < total and re.match(
            r"^\|?\s*:?-{2,}:?\s*\|", body_lines[idx + 1].strip()
        ):
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            idx += 2
            rows: list[list[str]] = []
            while idx < total and body_lines[idx].strip().startswith("|"):
                cells = [c.strip() for c in body_lines[idx].strip().strip("|").split("|")]
                rows.append(cells)
                idx += 1
            table_parts = [
                '<div class="aios-table-wrap"><table><thead><tr>',
                "".join(f"<th>{format_inline_md(h)}</th>" for h in headers),
                "</tr></thead><tbody>",
            ]
            for row in rows:
                table_parts.append(
                    "<tr>" + "".join(f"<td>{format_inline_md(c)}</td>" for c in row) + "</tr>"
                )
            table_parts.append("</tbody></table></div>")
            out_html.append("".join(table_parts))
            continue

        if re.match(r"^[-*]\s+", stripped):
            items: list[str] = []
            while idx < total and re.match(r"^[-*]\s+", body_lines[idx].strip()):
                item_text = re.sub(r"^[-*]\s+", "", body_lines[idx].strip())
                items.append(f"<li>{format_inline_md(item_text)}</li>")
                idx += 1
            out_html.append("<ul>" + "".join(items) + "</ul>")
            continue

        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while idx < total and re.match(r"^\d+\.\s+", body_lines[idx].strip()):
                item_text = re.sub(r"^\d+\.\s+", "", body_lines[idx].strip())
                items.append(f"<li>{format_inline_md(item_text)}</li>")
                idx += 1
            out_html.append("<ol>" + "".join(items) + "</ol>")
            continue

        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while idx < total and body_lines[idx].strip().startswith(">"):
                quote_lines.append(body_lines[idx].strip().lstrip(">").strip())
                idx += 1
            out_html.append(f"<blockquote>{format_inline_md(' '.join(quote_lines))}</blockquote>")
            continue

        para_lines: list[str] = [stripped]
        idx += 1
        while idx < total:
            nxt = body_lines[idx].strip()
            if (
                not nxt
                or nxt.startswith("#")
                or nxt.startswith("|")
                or nxt.startswith(">")
                or nxt == "---"
                or re.match(r"^[-*]\s+", nxt)
                or re.match(r"^\d+\.\s+", nxt)
            ):
                break
            para_lines.append(nxt)
            idx += 1
        para_text = " ".join(para_lines)
        if not description and para_text.startswith("**Bottom Line:**"):
            description = re.sub(r"\*\*([^*]+)\*\*", r"\1", para_text)[:160]
        out_html.append(f"<p>{format_inline_md(para_text)}</p>")

    if not description:
        description = title
    return title, description, "\n".join(out_html), jsonld_blocks


def extract_canonical_url(md_text: str, base_url: str) -> str:
    """Extract **Canonical Target:** URL from draft markdown or fall back to default."""
    m = re.search(r"\*\*Canonical\s+Target:\*\*\s*`?(https?://[^\s`]+)`?", md_text)
    return m.group(1).strip() if m else f"{base_url}/hunter-io-pricing"


def render_guide_preview(
    draft_path: Path,
    reference_html: str | None,
    base_url: str,
    guide_slug: str = "hunter-io-guide",
) -> tuple[str, str]:
    """Render grounded Markdown draft into an HTML page matching the site's visual shell."""
    if not draft_path.is_file():
        raise FileNotFoundError(f"Draft file not found: {draft_path}")

    md_text = draft_path.read_text(encoding="utf-8")
    canonical_url = extract_canonical_url(md_text, base_url)
    title, description, article_html, jsonld_blocks = parse_draft_markdown(md_text)

    stylesheet_tags: list[str] = []
    site_header = ""
    site_footer = ""
    if reference_html:
        stylesheet_tags = STYLESHEET_LINK_RE.findall(reference_html)
        hdr = HEADER_TAG_RE.search(reference_html)
        ftr = FOOTER_TAG_RE.search(reference_html)
        if hdr:
            site_header = hdr.group(0)
        if ftr:
            site_footer = ftr.group(0)

    jsonld_scripts = "\n".join(
        f'<script type="application/ld+json">\n{block}\n</script>'
        for block in jsonld_blocks
    )
    active_route = f"/{guide_slug.strip('/')}/"
    toolbar = build_lab_toolbar(active_route, AFTER_ROUTE[3])

    custom_css = """
    <style>
      .aios-guide-shell { max-width: 920px; margin: 32px auto; padding: 32px 36px; background: #ffffff;
        border: 1px solid #e2e8f0; border-radius: 10px; box-shadow: 0 4px 20px rgba(15,23,42,0.06);
        color: #1e293b; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; line-height: 1.7; }
      .aios-guide-shell h1 { font-size: 2rem; line-height: 1.25; margin-bottom: 16px; color: #0f172a; }
      .aios-guide-shell h2 { font-size: 1.4rem; margin-top: 32px; margin-bottom: 12px; color: #0f172a;
        border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; }
      .aios-guide-shell h3 { font-size: 1.12rem; margin-top: 20px; margin-bottom: 8px; color: #1e293b; }
      .aios-guide-meta { background: #f8fafc; border-left: 4px solid #2563eb; padding: 12px 16px;
        border-radius: 6px; margin-bottom: 24px; font-size: 0.95rem; }
      .aios-table-wrap { overflow-x: auto; margin: 20px 0; }
      .aios-guide-shell table { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
      .aios-guide-shell th, .aios-guide-shell td { border: 1px solid #cbd5e1; padding: 10px 12px; text-align: left; }
      .aios-guide-shell th { background: #f1f5f9; color: #0f172a; font-weight: 700; }
      .aios-guide-shell code { background: #f1f5f9; padding: 2px 5px; border-radius: 4px; font-size: 0.9em; }
      .aios-guide-shell ul, .aios-guide-shell ol { margin: 12px 0 16px 24px; }
      .aios-guide-shell li { margin-bottom: 6px; }
    </style>
    """

    return "\n".join([
        "<!DOCTYPE html>",
        '<html lang="en-US">',
        "<head>",
        '<meta charset="UTF-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
        f"<title>{escape(title)} - Growth Hack Suite</title>",
        f'<meta name="description" content="{escape(description)}">',
        '<meta name="robots" content="index, follow">',
        '<meta name="author" content="[Founder / Editorial Lead — Name Pending]">',
        f'<link rel="canonical" href="{escape(canonical_url)}">',
        *stylesheet_tags,
        custom_css,
        jsonld_scripts,
        "</head>",
        '<body class="wp-singular post-template-default single single-post">',
        toolbar,
        site_header,
        '<main id="main" class="site-main clr" role="main">',
        '<article class="aios-guide-shell">',
        '<div class="aios-guide-meta">',
        '<strong>Grounded GEO Pillar Preview</strong> — Canonical target: '
        f'<code>{escape(canonical_url)}</code> | Author: '
        '<span class="author-name">[Founder / Editorial Lead — Name Pending]</span>',
        "</div>",
        article_html,
        "</article>",
        "</main>",
        site_footer,
        "</body>",
        "</html>",
        "",
    ]), canonical_url


class MirrorRequestHandler(SimpleHTTPRequestHandler):
    """Serve static mirror directory cleanly without noisy tracebacks."""

    def log_message(self, format: str, *args: object) -> None:
        return


def snapshot_and_render(
    base_url: str,
    out_dir: Path,
    draft_path: Path,
    timeout: float,
    render_only: bool,
    guide_slug: str = "hunter-io-guide",
) -> dict:
    """Fetch 4 target pages (unless render_only), rewrite links, render After guide, and save manifest."""
    ref_html: str | None = None
    fetched_records: list[dict] = []

    if not render_only:
        for remote_path, rel_out, label, badge in MIRROR_ROUTES:
            full_url = base_url + ("" if remote_path == "/" else remote_path)
            if remote_path == "/":
                full_url = base_url + "/"
            status, raw_html = fetch_html(full_url, timeout)
            if status != 200 or not raw_html.strip():
                raise RuntimeError(f"Unexpected response for {full_url}: status={status}")
            local_nav = "/" if remote_path == "/" else f"{remote_path}/"
            rewritten = rewrite_snapshot_html(raw_html, base_url, local_nav, badge)
            target_file = out_dir / rel_out
            atomic_write_text(target_file, rewritten)
            if remote_path == "/hunter-io-pricing-model":
                ref_html = rewritten
            fetched_records.append({
                "remote_url": full_url,
                "local_route": local_nav,
                "file": str(target_file),
                "label": label,
                "badge": badge,
                "status": status,
                "bytes": len(rewritten.encode("utf-8")),
            })
    else:
        ref_file = out_dir / "hunter-io-pricing-model" / "index.html"
        if ref_file.is_file():
            ref_html = ref_file.read_text(encoding="utf-8")

    guide_html, canonical_url = render_guide_preview(draft_path, ref_html, base_url, guide_slug)
    guide_file = out_dir / guide_slug / "index.html"
    atomic_write_text(guide_file, guide_html)

    manifest = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "domain": base_url,
        "draft_source": str(draft_path),
        "routes": fetched_records + [
            {
                "remote_url": canonical_url,
                "local_route": f"/{guide_slug}/",
                "file": str(guide_file),
                "label": f"Preview ({guide_slug})",
                "badge": AFTER_ROUTE[3],
                "status": 200,
                "bytes": len(guide_html.encode("utf-8")),
            }
        ],
    }
    atomic_write_text(out_dir / "mirror-manifest.json", json.dumps(manifest, indent=2) + "\n")
    return manifest


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Snapshot growthhacksuite.com locally and serve Before/After SEO/GEO preview."
    )
    parser.add_argument("--domain", default="https://growthhacksuite.com", help="Target domain URL.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Mirror output directory.")
    parser.add_argument("--draft", type=Path, default=DEFAULT_DRAFT, help="Grounded Markdown draft path.")
    parser.add_argument(
        "--guide-slug",
        default="hunter-io-guide",
        help="Subdirectory slug under --out-dir for rendered draft preview (default: hunter-io-guide).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Local bind host (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8090, help="Local bind port (default: 8090).")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP fetch timeout in seconds.")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--snapshot-only", action="store_true", help="Fetch, render, and exit.")
    mode_group.add_argument("--serve-only", action="store_true", help="Serve existing --out-dir without fetching.")
    mode_group.add_argument("--render-only", action="store_true", help="Re-render draft preview and exit.")
    return parser


def resolve_path(p: Path) -> Path:
    return p if p.is_absolute() else (REPO_ROOT / p)


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.timeout <= 0 or not (1 <= args.port <= 65535):
        print("ERROR: Invalid --timeout or --port.", file=sys.stderr)
        return EXIT_CLI_ERROR

    try:
        base_url = normalize_domain(args.domain)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CLI_ERROR

    guide_slug = args.guide_slug.strip().strip("/")
    if not guide_slug or "/" in guide_slug or "\\" in guide_slug or ".." in guide_slug:
        print(f"ERROR: Invalid --guide-slug: {args.guide_slug!r}", file=sys.stderr)
        return EXIT_CLI_ERROR

    out_dir = resolve_path(args.out_dir)
    draft_path = resolve_path(args.draft)

    if not args.serve_only:
        try:
            acquire_lock(LOCK_FILE)
        except BlockingIOError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_LOCK_ERROR

        try:
            manifest = snapshot_and_render(
                base_url,
                out_dir,
                draft_path,
                args.timeout,
                render_only=args.render_only,
                guide_slug=guide_slug,
            )
            print(
                f"[MIRROR OK] out_dir={out_dir} routes={len(manifest['routes'])} "
                f"draft={draft_path.name}"
            )
        except (FileNotFoundError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_INPUT_ERROR
        except RuntimeError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_FETCH_ERROR
        finally:
            release_lock(LOCK_FILE)

        if args.snapshot_only or args.render_only:
            return EXIT_OK

    if not (out_dir / "index.html").is_file():
        print(
            f"ERROR: Mirror directory not initialized ({out_dir / 'index.html'} missing). "
            "Run without --serve-only or with --snapshot-only first.",
            file=sys.stderr,
        )
        return EXIT_INPUT_ERROR

    handler = partial(MirrorRequestHandler, directory=str(out_dir))
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"[SERVING] http://{args.host}:{args.port}/ (root={out_dir})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
