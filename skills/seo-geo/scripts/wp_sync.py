#!/usr/bin/env python3
"""Fail-closed WordPress REST API sync tool (defaults to --dry-run)."""

from __future__ import annotations

import argparse
import base64
from collections import Counter, defaultdict
import hashlib
import json
import os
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
    acquire_lock,
    atomic_write_text,
    normalize_domain,
    release_lock,
)

DOTENV_FILE = REPO_ROOT / ".env"
DEFAULT_MANIFEST = REPO_ROOT / "tasks" / "wordpress-purge-manifest.json"
DEFAULT_APPROVAL_FILE = REPO_ROOT / "approvals" / "pending.md"
STATE_DIR = REPO_ROOT / ".tmp"
LOCK_FILE = STATE_DIR / "wp_sync.lock"
STATE_FILE = STATE_DIR / "wp_sync_state.json"

EXIT_OK = 0
EXIT_CLI_OR_CONFIG_ERROR = 2
EXIT_INPUT_OR_APPROVAL_ERROR = 3
EXIT_LOCK_ERROR = 4
EXIT_HTTP_ERROR = 5

VALID_BUCKETS = (
    "KEEP_AND_REBUILD",
    "TRUST_FIX",
    "REDIRECT_301",
    "NOINDEX_PRUNE",
)
REQUIRED_WP_ENV = ("WP_SITE_URL", "WP_USERNAME", "WP_APP_PASSWORD")
USER_AGENT = "Mozilla/5.0 (compatible; AIOS-WP-Sync/1.0)"

APPROVAL_ID_RE = re.compile(
    r"^\s*(?:\*\*|__)?Approval\s+ID(?:\s*:\s*(?:\*\*|__)?\s*|(?:\*\*|__)?\s*:\s*)`?([A-Za-z0-9._-]+)`?\s*$",
    re.IGNORECASE | re.MULTILINE,
)
STATUS_APPROVED_RE = re.compile(
    r"^\s*(?:\*\*|__)?Status(?:\s*:\s*(?:\*\*|__)?\s*|(?:\*\*|__)?\s*:\s*)`?(APPROVED)`?\s*$",
    re.MULTILINE,
)
PLACEHOLDER_RE = re.compile(
    r"\[Your\s+[^\]]{1,60}\]|\[Insert\s+[^\]]{1,60}\]|\{\{[^{}]{1,60}\}\}|\b(?:TBD|TODO)\b",
    re.IGNORECASE,
)


class ConfigError(Exception):
    """Raised when WordPress or CLI config is missing or invalid."""


class ValidationError(Exception):
    """Raised when manifest, approval gate, or input files fail validation."""


def load_dotenv(dotenv_path: Path) -> bool:
    """Load key=value pairs from .env without overwriting existing non-empty env vars."""
    if not dotenv_path.is_file():
        return False
    try:
        raw = dotenv_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"Cannot read {dotenv_path}: {exc}") from exc

    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export "):].lstrip()
        if "=" not in stripped:
            continue
        key, val = stripped.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key and not os.environ.get(key, "").strip():
            os.environ[key] = val
    return True


def scrub_secrets(text: str, secrets: list[str]) -> str:
    """Redact credentials and encoded auth tokens from logs and errors."""
    cleaned = text
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "***")
    return cleaned


def load_and_validate_manifest(path: Path) -> dict:
    """Load purge manifest JSON and enforce strict structural integrity."""
    if not path.is_file():
        raise ValidationError(f"Manifest file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError(f"Invalid manifest JSON ({path}): {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("urls"), list) or not data["urls"]:
        raise ValidationError(f"Manifest {path} must contain a non-empty 'urls' list.")

    domain = str(data.get("domain", "")).strip()
    if not domain:
        raise ValidationError(f"Manifest {path} is missing 'domain'.")

    for idx, item in enumerate(data["urls"]):
        if not isinstance(item, dict):
            raise ValidationError(f"Manifest urls[{idx}] is not an object.")
        for req in ("url", "slug", "kind", "bucket"):
            if not str(item.get(req, "")).strip():
                raise ValidationError(f"Manifest urls[{idx}] missing required field {req!r}.")
        bucket = item["bucket"]
        if bucket not in VALID_BUCKETS:
            raise ValidationError(f"Manifest urls[{idx}] has invalid bucket {bucket!r}.")
        if bucket == "REDIRECT_301":
            target = item.get("target_url")
            if not isinstance(target, str) or not target.strip():
                raise ValidationError(f"Manifest urls[{idx}] REDIRECT_301 missing target_url.")
            if target.strip() == item["url"]:
                raise ValidationError(f"Manifest urls[{idx}] self-redirect loop: {target}")
        trust_fixes = item.get("trust_fixes", [])
        if not isinstance(trust_fixes, list):
            raise ValidationError(f"Manifest urls[{idx}] trust_fixes must be a list.")
    return data


def verify_approval_gate(approval_file: Path, expected_id: str) -> None:
    """Verify explicit Status: APPROVED for expected_id in approval file header/Status section."""
    if not approval_file.is_file():
        raise ValidationError(f"Approval file not found: {approval_file}")
    try:
        text = approval_file.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    except OSError as exc:
        raise ValidationError(f"Cannot read approval file {approval_file}: {exc}") from exc

    lines = text.splitlines()
    header_lines: list[str] = []
    status_lines: list[str] = []
    in_header = True
    in_status_section = False

    for line in lines:
        if line.startswith("## "):
            in_header = False
            in_status_section = line.strip().lower() == "## status"
            continue
        if in_header:
            header_lines.append(line)
        elif in_status_section:
            status_lines.append(line)

    gate_header = "\n".join(header_lines + status_lines)
    id_match = APPROVAL_ID_RE.search(gate_header)
    if not id_match:
        raise ValidationError(
            f"Approval gate failed: no 'Approval ID:' found in header of {approval_file}."
        )
    actual_id = id_match.group(1).strip()
    if actual_id != expected_id:
        raise ValidationError(
            f"Approval ID mismatch: expected {expected_id!r}, found {actual_id!r} in {approval_file}."
        )
    if not STATUS_APPROVED_RE.search(gate_header):
        raise ValidationError(
            f"Approval gate failed: {approval_file} does not record 'Status: APPROVED' "
            f"for {expected_id!r} (failing closed)."
        )


def resolve_wp_env(require_all: bool) -> tuple[dict[str, str], list[str]]:
    """Read WP_SITE_URL, WP_USERNAME, WP_APP_PASSWORD strictly from os.environ."""
    present: dict[str, str] = {}
    missing: list[str] = []
    for name in REQUIRED_WP_ENV:
        val = os.environ.get(name, "").strip()
        if val:
            present[name] = val
        else:
            missing.append(name)

    if require_all and missing:
        raise ConfigError(
            "Missing required WordPress environment variable(s): " + ", ".join(missing)
        )
    if "WP_SITE_URL" in present:
        try:
            present["WP_SITE_URL"] = normalize_domain(present["WP_SITE_URL"])
        except ValueError as exc:
            raise ConfigError(f"Invalid WP_SITE_URL: {exc}") from exc
    return present, missing


def load_tos_content(tos_path: Path | None) -> str | None:
    """Load optional Terms of Service replacement content and reject template placeholders."""
    if tos_path is None:
        return None
    if not tos_path.is_file():
        raise ValidationError(f"Terms of Service content file not found: {tos_path}")
    text = tos_path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValidationError(f"Terms of Service content file is empty: {tos_path}")
    bad = PLACEHOLDER_RE.search(text)
    if bad:
        raise ValidationError(
            f"Terms of Service file {tos_path} still contains unresolved placeholder: {bad.group(0)!r}"
        )
    return text


def build_operations(
    manifest: dict,
    site_url: str,
    redirect_provider: str,
    selected_buckets: set[str] | None,
    editor_user_id: int | None,
    tos_content: str | None,
) -> list[dict]:
    """Build deterministic WordPress REST API operations without performing network writes."""
    ops: list[dict] = []
    editor_val: int | str = (
        editor_user_id
        if editor_user_id is not None
        else "<FOUNDER_INPUT_REQUIRED:WP_EDITOR_USER_ID>"
    )
    tos_val = (
        tos_content
        if tos_content is not None
        else "<FOUNDER_INPUT_REQUIRED:TOS_CONTENT_WITHOUT_PLACEHOLDERS>"
    )

    for item in manifest["urls"]:
        bucket = item["bucket"]
        if selected_buckets is not None and bucket not in selected_buckets:
            continue

        url = item["url"]
        slug = item["slug"]
        kind = item["kind"]
        trust_fixes = item.get("trust_fixes", [])
        rm_object_type = "term" if kind == "taxonomy" else "post"
        wp_resource = "pages" if kind == "page" else "posts"
        id_placeholder = f"<resolve_wp_id:{kind}:{slug}>"

        if bucket == "REDIRECT_301":
            target_url = item["target_url"]
            if redirect_provider == "rankmath":
                ops.append({
                    "op_type": "redirect_301_rankmath",
                    "bucket": bucket,
                    "url": url,
                    "slug": slug,
                    "kind": kind,
                    "method": "POST",
                    "endpoint": f"{site_url}/wp-json/rankmath/v1/updateRedirection",
                    "resolve": {"kind": kind, "slug": slug, "url": url},
                    "payload": {
                        "objectID": id_placeholder,
                        "objectType": rm_object_type,
                        "hasRedirect": True,
                        "redirectionUrl": target_url,
                        "redirectionType": "301",
                    },
                })
            else:
                rel_source = "/" if slug == "/" else f"/{slug}"
                ops.append({
                    "op_type": "redirect_301_redirection",
                    "bucket": bucket,
                    "url": url,
                    "slug": slug,
                    "kind": kind,
                    "method": "POST",
                    "endpoint": f"{site_url}/wp-json/redirection/v1/redirect",
                    "resolve": None,
                    "payload": {
                        "url": rel_source,
                        "match_type": "url",
                        "action_type": "url",
                        "action_code": 301,
                        "action_data": {"url": target_url},
                        "group_id": 1,
                    },
                })

        elif bucket == "NOINDEX_PRUNE":
            ops.append({
                "op_type": "noindex_meta",
                "bucket": bucket,
                "url": url,
                "slug": slug,
                "kind": kind,
                "method": "POST",
                "endpoint": f"{site_url}/wp-json/rankmath/v1/updateMeta",
                "resolve": {"kind": kind, "slug": slug, "url": url},
                "payload": {
                    "objectID": id_placeholder,
                    "objectType": rm_object_type,
                    "meta": {"rank_math_robots": ["noindex", "follow"]},
                },
            })

        elif bucket == "KEEP_AND_REBUILD":
            ops.append({
                "op_type": "canonical_index_meta",
                "bucket": bucket,
                "url": url,
                "slug": slug,
                "kind": kind,
                "method": "POST",
                "endpoint": f"{site_url}/wp-json/rankmath/v1/updateMeta",
                "resolve": {"kind": kind, "slug": slug, "url": url},
                "payload": {
                    "objectID": id_placeholder,
                    "objectType": rm_object_type,
                    "meta": {
                        "rank_math_robots": ["index", "follow"],
                        "rank_math_canonical_url": url,
                    },
                },
            })
            if "replace_anonymous_byline" in trust_fixes:
                ops.append({
                    "op_type": "update_byline",
                    "bucket": bucket,
                    "url": url,
                    "slug": slug,
                    "kind": kind,
                    "method": "POST",
                    "endpoint": f"{site_url}/wp-json/wp/v2/{wp_resource}/{id_placeholder}",
                    "resolve": {"kind": kind, "slug": slug, "url": url},
                    "payload": {"author": editor_val},
                })

        elif bucket == "TRUST_FIX":
            if "remove_placeholders" in trust_fixes:
                ops.append({
                    "op_type": "update_tos_content",
                    "bucket": bucket,
                    "url": url,
                    "slug": slug,
                    "kind": kind,
                    "method": "POST",
                    "endpoint": f"{site_url}/wp-json/wp/v2/{wp_resource}/{id_placeholder}",
                    "resolve": {"kind": kind, "slug": slug, "url": url},
                    "payload": {"content": tos_val},
                })
            if "replace_anonymous_byline" in trust_fixes:
                ops.append({
                    "op_type": "update_byline",
                    "bucket": bucket,
                    "url": url,
                    "slug": slug,
                    "kind": kind,
                    "method": "POST",
                    "endpoint": f"{site_url}/wp-json/wp/v2/{wp_resource}/{id_placeholder}",
                    "resolve": {"kind": kind, "slug": slug, "url": url},
                    "payload": {"author": editor_val},
                })
    return ops


def check_unresolved_execute_inputs(ops: list[dict]) -> list[str]:
    """Fail closed before --execute if founder inputs (editor ID or TOS text) are unresolved."""
    missing: list[str] = []
    for op in ops:
        if op["op_type"] == "update_byline" and isinstance(op["payload"].get("author"), str):
            missing.append("--editor-user-id (required to replace anonymous bylines)")
            break
    for op in ops:
        if op["op_type"] == "update_tos_content" and str(op["payload"].get("content", "")).startswith(
            "<FOUNDER_INPUT_REQUIRED:"
        ):
            missing.append("--tos-content-file (required to replace /terms-of-service placeholders)")
            break
    return missing


def op_hash(op: dict) -> str:
    """Stable hash of an operation for idempotent live execution."""
    canonical = json.dumps(
        {
            "op_type": op["op_type"],
            "url": op["url"],
            "endpoint": op["endpoint"],
            "payload": op["payload"],
        },
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def load_completed_hashes(state_path: Path) -> set[str]:
    if not state_path.exists():
        return set()
    data = json.loads(state_path.read_text(encoding="utf-8"))
    completed = data.get("completed_hashes", [])
    if not isinstance(completed, list):
        raise ValidationError(f"Corrupt state file {state_path}: 'completed_hashes' must be a list.")
    return {str(h) for h in completed}


def save_completed_hashes(state_path: Path, completed: set[str]) -> None:
    payload = {"completed_hashes": sorted(completed)}
    atomic_write_text(state_path, json.dumps(payload, indent=2) + "\n")


def wp_request(
    method: str,
    url: str,
    auth_header: str,
    timeout: float,
    secrets: list[str],
    payload: dict | None = None,
) -> object:
    """Perform an authenticated WordPress REST request, scrubbing secrets on error."""
    headers = {
        "User-Agent": USER_AGENT,
        "Authorization": f"Basic {auth_header}",
        "Accept": "application/json",
    }
    data_bytes: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data_bytes = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(url, data=data_bytes, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, TimeoutError, json.JSONDecodeError) as exc:
        body = ""
        if isinstance(exc, urllib.error.HTTPError):
            try:
                body = " | " + exc.read().decode("utf-8", "replace")[:300]
            except OSError:
                body = ""
        raise RuntimeError(scrub_secrets(f"{method} {url}: {exc}{body}", secrets)) from exc


def resolve_wp_object_id(
    site_url: str,
    kind: str,
    slug: str,
    target_url: str,
    auth_header: str,
    timeout: float,
    secrets: list[str],
    cache: dict[tuple[str, str], int],
) -> int:
    """Resolve WordPress post/page/category numeric ID by slug or link."""
    cache_key = (kind, slug)
    if cache_key in cache:
        return cache[cache_key]

    endpoint_kind = "categories" if kind == "taxonomy" else ("pages" if kind == "page" else "posts")
    if slug == "/":
        query_url = f"{site_url}/wp-json/wp/v2/pages?per_page=100"
        items = wp_request("GET", query_url, auth_header, timeout, secrets)
        if isinstance(items, list):
            norm_target = target_url.rstrip("/")
            for obj in items:
                if isinstance(obj, dict) and str(obj.get("link", "")).rstrip("/") == norm_target:
                    wp_id = int(obj["id"])
                    cache[cache_key] = wp_id
                    return wp_id
        raise RuntimeError(f"Could not resolve homepage WordPress ID for {target_url}")

    encoded_slug = urllib.parse.quote(slug)
    query_url = f"{site_url}/wp-json/wp/v2/{endpoint_kind}?slug={encoded_slug}"
    items = wp_request("GET", query_url, auth_header, timeout, secrets)
    if isinstance(items, list) and items and isinstance(items[0], dict) and "id" in items[0]:
        wp_id = int(items[0]["id"])
        cache[cache_key] = wp_id
        return wp_id
    raise RuntimeError(f"WordPress REST lookup returned no ID for {kind} slug={slug!r}")


def execute_operations(
    ops: list[dict],
    wp_env: dict[str, str],
    timeout: float,
) -> int:
    """Execute validated REST API operations idempotently behind exclusive lock."""
    site_url = wp_env["WP_SITE_URL"]
    username = wp_env["WP_USERNAME"]
    app_password = wp_env["WP_APP_PASSWORD"]
    token_bytes = f"{username}:{app_password}".encode("utf-8")
    auth_header = base64.b64encode(token_bytes).decode("ascii")
    secrets = [app_password, auth_header]

    try:
        acquire_lock(LOCK_FILE)
    except BlockingIOError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_LOCK_ERROR

    try:
        try:
            completed = load_completed_hashes(STATE_FILE)
        except (OSError, ValueError, ValidationError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_INPUT_OR_APPROVAL_ERROR

        id_cache: dict[tuple[str, str], int] = {}
        executed = 0
        skipped = 0

        for op in ops:
            digest = op_hash(op)
            if digest in completed:
                skipped += 1
                continue

            endpoint = op["endpoint"]
            payload = dict(op["payload"])
            resolve_info = op.get("resolve")
            if resolve_info is not None:
                try:
                    wp_id = resolve_wp_object_id(
                        site_url,
                        resolve_info["kind"],
                        resolve_info["slug"],
                        resolve_info["url"],
                        auth_header,
                        timeout,
                        secrets,
                        id_cache,
                    )
                except RuntimeError as exc:
                    print(f"ERROR: {exc}", file=sys.stderr)
                    return EXIT_HTTP_ERROR
                placeholder = f"<resolve_wp_id:{resolve_info['kind']}:{resolve_info['slug']}>"
                endpoint = endpoint.replace(placeholder, str(wp_id))
                if payload.get("objectID") == placeholder:
                    payload["objectID"] = wp_id

            try:
                wp_request(op["method"], endpoint, auth_header, timeout, secrets, payload=payload)
            except RuntimeError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return EXIT_HTTP_ERROR

            completed.add(digest)
            save_completed_hashes(STATE_FILE, completed)
            executed += 1

        print(f"[EXECUTE OK] executed={executed} idempotent_skipped={skipped} total={len(ops)}")
        return EXIT_OK
    finally:
        release_lock(LOCK_FILE)


def print_dry_run_report(
    ops: list[dict],
    manifest_path: Path,
    site_url: str,
    wp_env: dict[str, str],
    missing_env: list[str],
    redirect_provider: str,
    limit: int,
) -> None:
    """Print summary counts and exact REST API payload previews without network writes."""
    by_type: dict[str, list[dict]] = defaultdict(list)
    by_bucket: Counter[str] = Counter()
    for op in ops:
        by_type[op["op_type"]].append(op)
        by_bucket[op["bucket"]] += 1

    env_status = (
        "configured"
        if not missing_env
        else f"dry-run-only (unset: {', '.join(missing_env)})"
    )
    print(
        f"[DRY-RUN] NO HTTP WRITES SENT. manifest={manifest_path} "
        f"site_url={site_url} wp_user={'<set>' if 'WP_USERNAME' in wp_env else '<unset>'} "
        f"wp_env={env_status} redirect_provider={redirect_provider} total_ops={len(ops)}"
    )
    print("Operations by bucket:", json.dumps(dict(sorted(by_bucket.items()))))
    print(
        "Operations by type:",
        json.dumps({k: len(v) for k, v in sorted(by_type.items())}),
    )

    for op_type in sorted(by_type):
        group = by_type[op_type]
        shown = group if limit == 0 else group[:limit]
        print(f"\n--- Sample Payloads: {op_type} (showing {len(shown)} of {len(group)}) ---")
        for item in shown:
            preview = {
                "method": item["method"],
                "endpoint": item["endpoint"],
                "bucket": item["bucket"],
                "source_url": item["url"],
                "payload": item["payload"],
            }
            print(json.dumps(preview, indent=2))


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="WordPress REST API sync for purge/301/noindex/trust-fix manifests (defaults to --dry-run)."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST,
        help="Path to wordpress-purge-manifest.json.",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Print exact REST API payloads without sending POST/PUT/DELETE requests (default).",
    )
    mode_group.add_argument(
        "--execute",
        action="store_true",
        help="Execute live REST writes (requires --approval-id, APPROVED gate, and WP_* env vars).",
    )
    parser.add_argument(
        "--approval-id",
        default=None,
        help="Approval ID matching approvals/pending.md (required with --execute).",
    )
    parser.add_argument(
        "--approval-file",
        type=Path,
        default=DEFAULT_APPROVAL_FILE,
        help="Path to approval gate markdown (default: approvals/pending.md).",
    )
    parser.add_argument(
        "--redirect-provider",
        choices=("rankmath", "redirection"),
        default="rankmath",
        help="301 redirect REST plugin target (default: rankmath).",
    )
    parser.add_argument(
        "--buckets",
        default=None,
        help="Optional comma-separated bucket filter (KEEP_AND_REBUILD,TRUST_FIX,REDIRECT_301,NOINDEX_PRUNE).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Sample payloads per operation type printed in --dry-run (default: 5; 0 = all).",
    )
    parser.add_argument(
        "--payload-out",
        type=Path,
        default=None,
        help="Optional JSON file path to save the full generated REST API operation list.",
    )
    parser.add_argument(
        "--editor-user-id",
        type=int,
        default=None,
        help="WordPress user ID for named human editor (required for byline updates in --execute).",
    )
    parser.add_argument(
        "--tos-content-file",
        type=Path,
        default=None,
        help="Path to verified /terms-of-service HTML/text without placeholders (required for TRUST_FIX in --execute).",
    )
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds (default: 15).")
    parser.add_argument("--no-dotenv", action="store_true", help="Do not load .env from repo root.")
    return parser


def resolve_path(path: Path) -> Path:
    return path if path.is_absolute() else (REPO_ROOT / path)


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.timeout <= 0 or args.limit < 0:
        print("ERROR: --timeout must be > 0 and --limit must be >= 0.", file=sys.stderr)
        return EXIT_CLI_OR_CONFIG_ERROR
    if args.editor_user_id is not None and args.editor_user_id <= 0:
        print("ERROR: --editor-user-id must be a positive integer.", file=sys.stderr)
        return EXIT_CLI_OR_CONFIG_ERROR

    selected_buckets: set[str] | None = None
    if args.buckets is not None:
        raw_buckets = [b.strip() for b in args.buckets.split(",") if b.strip()]
        invalid = [b for b in raw_buckets if b not in VALID_BUCKETS]
        if not raw_buckets or invalid:
            print(
                f"ERROR: Invalid --buckets {invalid!r}; expected subset of {VALID_BUCKETS}.",
                file=sys.stderr,
            )
            return EXIT_CLI_OR_CONFIG_ERROR
        selected_buckets = set(raw_buckets)

    try:
        dotenv_loaded = False if args.no_dotenv else load_dotenv(DOTENV_FILE)
    except ConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CLI_OR_CONFIG_ERROR

    manifest_path = resolve_path(args.manifest)
    approval_path = resolve_path(args.approval_file)
    tos_path = resolve_path(args.tos_content_file) if args.tos_content_file else None
    payload_out = resolve_path(args.payload_out) if args.payload_out else None

    try:
        manifest = load_and_validate_manifest(manifest_path)
        tos_content = load_tos_content(tos_path)
    except ValidationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_INPUT_OR_APPROVAL_ERROR

    mode = "execute" if args.execute else "dry-run"
    print(
        f"[RUNTIME] script={Path(__file__).name} mode={mode} dotenv={'loaded' if dotenv_loaded else 'none'} "
        f"manifest={manifest_path} redirect_provider={args.redirect_provider}"
    )

    if mode == "dry-run":
        try:
            wp_env, missing_env = resolve_wp_env(require_all=False)
        except ConfigError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_CLI_OR_CONFIG_ERROR

        site_url = wp_env.get("WP_SITE_URL") or normalize_domain(str(manifest["domain"]))
        ops = build_operations(
            manifest,
            site_url,
            args.redirect_provider,
            selected_buckets,
            args.editor_user_id,
            tos_content,
        )
        if payload_out is not None:
            atomic_write_text(payload_out, json.dumps({"site_url": site_url, "operations": ops}, indent=2) + "\n")
        print_dry_run_report(
            ops,
            manifest_path,
            site_url,
            wp_env,
            missing_env,
            args.redirect_provider,
            args.limit,
        )
        return EXIT_OK

    # --execute path: fail closed on missing --approval-id, unapproved gate, missing WP_* env, or unresolved inputs.
    approval_id = (args.approval_id or "").strip()
    if not approval_id:
        print("ERROR: --execute requires --approval-id <ID>.", file=sys.stderr)
        return EXIT_CLI_OR_CONFIG_ERROR

    try:
        verify_approval_gate(approval_path, approval_id)
    except ValidationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_INPUT_OR_APPROVAL_ERROR

    try:
        wp_env, _ = resolve_wp_env(require_all=True)
    except ConfigError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CLI_OR_CONFIG_ERROR

    ops = build_operations(
        manifest,
        wp_env["WP_SITE_URL"],
        args.redirect_provider,
        selected_buckets,
        args.editor_user_id,
        tos_content,
    )
    unresolved = check_unresolved_execute_inputs(ops)
    if unresolved:
        print(
            "ERROR: Refusing --execute with unresolved founder inputs: " + "; ".join(unresolved),
            file=sys.stderr,
        )
        return EXIT_INPUT_OR_APPROVAL_ERROR

    if payload_out is not None:
        atomic_write_text(
            payload_out,
            json.dumps({"site_url": wp_env["WP_SITE_URL"], "operations": ops}, indent=2) + "\n",
        )

    return execute_operations(ops, wp_env, args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
