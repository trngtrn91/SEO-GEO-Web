#!/usr/bin/env python3
"""100% local-first Python 3.12 stdlib API bridge for the SEO & GEO Web Portal."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import urllib.parse
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "skills" / "seo-geo" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from audit_site import (  # noqa: E402
    acquire_lock,
    atomic_write_text,
    normalize_domain,
    release_lock,
)
from init_brand import (  # noqa: E402
    AUTHOR_PLACEHOLDER,
    KNOWLEDGE_ROOT,
    RAW_ROOT,
    brand_paths,
    validate_brand_slug,
)
from probe_geo import (  # noqa: E402
    detect_entity_gaps,
    normalize_entity_profile,
    slugify_topic,
)
from verify_grounded_draft import (  # noqa: E402
    TEMPLATE_ROW_RE,
    is_valid_iso_date,
    parse_table_rows,
    parse_verified_facts_file,
)

TASKS_DIR = REPO_ROOT / "tasks"
DRAFTS_DIR = TASKS_DIR / "drafts"
MIRROR_DIR = REPO_ROOT / ".tmp" / "local-mirror"
TMP_DIR = REPO_ROOT / ".tmp"
APPROVAL_FILE = REPO_ROOT / "approvals" / "pending.md"

CORS_ORIGIN_RE = re.compile(r"^http://(?:localhost|127\.0\.0\.1):(?:517[3-9]|5180)$")
DRAFT_FILENAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}\.md$")
RAW_FILENAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}\.(?:md|txt)$")
GUIDE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
CONCRETE_SOURCE_RE = re.compile(
    r"https?://\S+|memory/raw/\S+|(?:screenshot|export|test-log|invoice|receipt)\s*:\s*\S+",
    re.IGNORECASE,
)
JSON_FENCE_RE = re.compile(r"```json\s*\n(.*?)\n```", re.DOTALL | re.IGNORECASE)
APPROVAL_ID_RE = re.compile(
    r"^\s*(?:\*\*|__)?Approval\s+ID(?:\s*:\s*(?:\*\*|__)?\s*|(?:\*\*|__)?\s*:\s*)`?([A-Za-z0-9._-]+)`?\s*$",
    re.IGNORECASE | re.MULTILINE,
)
APPROVAL_STATUS_RE = re.compile(
    r"^\s*(?:\*\*|__)?Status(?:\s*:\s*(?:\*\*|__)?\s*|(?:\*\*|__)?\s*:\s*)`?([A-Za-z0-9_-]+)`?\s*$",
    re.IGNORECASE | re.MULTILINE,
)
SECTION_RE = re.compile(r"^##\s+(.+?)\s*$")
MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB cap for local JSON payloads


class ApiError(Exception):
    """Structured fail-closed API exception."""

    def __init__(
        self,
        status: int,
        message: str,
        code: str = "api_error",
        *,
        exit_code: int | None = None,
        stderr: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code
        self.exit_code = exit_code
        self.stderr = stderr


def ensure_within_dir(target: Path, base_dir: Path, label: str) -> Path:
    """Resolve path and verify strict confinement inside base_dir."""
    resolved_base = base_dir.resolve()
    resolved_target = target.resolve()
    try:
        resolved_target.relative_to(resolved_base)
    except ValueError as exc:
        raise ApiError(400, f"{label} escapes allowed workspace directory.", "path_traversal") from exc
    return resolved_target


def validate_slug_or_400(raw_slug: str) -> str:
    try:
        return validate_brand_slug(raw_slug, KNOWLEDGE_ROOT, RAW_ROOT)
    except ValueError as exc:
        raise ApiError(400, str(exc), "invalid_brand_slug") from exc


def validate_draft_filename(raw_name: str) -> str:
    name = (raw_name or "").strip()
    if not DRAFT_FILENAME_RE.fullmatch(name):
        raise ApiError(
            400,
            f"Invalid draft filename {raw_name!r}. Use lowercase letters, digits, hyphens ending in .md.",
            "invalid_filename",
        )
    ensure_within_dir(DRAFTS_DIR / name, DRAFTS_DIR, "Draft path")
    return name


def validate_raw_filename(raw_name: str, slug: str) -> str:
    name = (raw_name or "").strip()
    if not RAW_FILENAME_RE.fullmatch(name):
        raise ApiError(
            400,
            f"Invalid raw note filename {raw_name!r}. Use lowercase letters, digits, ., _, - ending in .md or .txt.",
            "invalid_filename",
        )
    ensure_within_dir(RAW_ROOT / slug / name, RAW_ROOT / slug, "Raw note path")
    return name


def validate_guide_slug(raw_slug: str) -> str:
    slug = (raw_slug or "").strip().strip("/")
    if not GUIDE_SLUG_RE.fullmatch(slug):
        raise ApiError(
            400,
            f"Invalid guide_slug {raw_slug!r}. Use lowercase letters, digits, and hyphens.",
            "invalid_guide_slug",
        )
    ensure_within_dir(MIRROR_DIR / slug, MIRROR_DIR, "Preview directory")
    return slug


def run_script(
    script_name: str, args: list[str], timeout_sec: float = 30.0
) -> subprocess.CompletedProcess[str]:
    """Run an existing skills/seo-geo/scripts/*.py helper with timeout & lock handling."""
    script_path = ensure_within_dir(SCRIPTS_DIR / script_name, SCRIPTS_DIR, "Script")
    if not script_path.is_file():
        raise ApiError(500, f"Missing script: {script_name}", "missing_script")
    cmd = [sys.executable, str(script_path), *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
    except subprocess.TimeoutExpired as exc:
        raise ApiError(
            504,
            f"{script_name} timed out after {int(timeout_sec)}s.",
            "script_timeout",
            stderr=str(exc.stderr or "")[:500] or None,
        ) from exc

    if proc.returncode == 4:
        raise ApiError(
            409,
            proc.stderr.strip() or f"{script_name} reported lock contention (.tmp/*.lock).",
            "lock_contention",
            exit_code=4,
            stderr=proc.stderr.strip() or None,
        )
    return proc


def parse_json_from_stdout(stdout: str, context: str) -> dict:
    idx = stdout.find("{")
    if idx == -1:
        raise ApiError(502, f"Expected JSON output from {context}, got none.", "invalid_script_output")
    try:
        data = json.loads(stdout[idx:])
    except json.JSONDecodeError as exc:
        raise ApiError(502, f"Malformed JSON from {context}: {exc}", "invalid_script_output") from exc
    if not isinstance(data, dict):
        raise ApiError(502, f"Expected JSON object from {context}.", "invalid_script_output")
    return data


def load_brand_record(slug: str) -> dict:
    paths = brand_paths(slug)
    kit_path = paths["brand_kit"]
    if not kit_path.is_file():
        raise ApiError(404, f"Brand {slug!r} not found ({kit_path}).", "brand_not_found")
    try:
        kit = json.loads(kit_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApiError(500, f"Cannot read {kit_path}: {exc}", "invalid_brand_kit") from exc

    domain = normalize_domain(str(kit.get("domain") or "https://example.com"))
    entity_profile = normalize_entity_profile(kit, domain)
    entity_gaps = detect_entity_gaps(entity_profile, domain)
    normalized_kit = {
        "schema_version": str(kit.get("schema_version") or "1.1"),
        "brand_slug": slug,
        "brand_name": str(kit.get("brand_name") or slug),
        "domain": domain,
        "target_region": str(kit.get("target_region") or "US"),
        "primary_language": str(kit.get("primary_language") or "en-US"),
        "currency_default": str(kit.get("currency_default") or "USD"),
        "cms": str(kit.get("cms") or "wordpress"),
        "author_placeholder": str(kit.get("author_placeholder") or AUTHOR_PLACEHOLDER),
        "entity_profile": entity_profile,
        "knowledge_dir": f"memory/knowledge/{slug}",
        "raw_dir": f"memory/raw/{slug}",
        "verified_facts_path": f"memory/knowledge/{slug}/verified-facts.md",
        "brand_voice_path": f"memory/knowledge/{slug}/brand-voice.md",
        "created_at": str(kit.get("created_at") or ""),
    }

    facts_path = paths["verified_facts"]
    active_facts_count = 0
    if facts_path.is_file():
        active_facts_count = len(parse_table_rows(facts_path.read_text(encoding="utf-8")))

    audit_paths = resolve_brand_task_paths(slug)
    return {
        "brand_slug": slug,
        "brand_kit": normalized_kit,
        "entity_gaps": entity_gaps,
        "active_facts_count": active_facts_count,
        "has_audit": audit_paths["audit_json"].is_file() or audit_paths["audit_md"].is_file(),
        "has_purge_manifest": audit_paths["manifest_json"].is_file(),
    }


def resolve_brand_task_paths(slug: str) -> dict[str, Path]:
    if slug == "growthhacksuite":
        return {
            "audit_md": TASKS_DIR / "seo-audit-report.md",
            "audit_json": TASKS_DIR / "seo-audit-report-growthhacksuite.json",
            "plan_md": TASKS_DIR / "wordpress-purge-plan.md",
            "manifest_json": TASKS_DIR / "wordpress-purge-manifest.json",
            "extracted_md": TASKS_DIR / "extracted-facts-growthhacksuite.md",
            "geo_brief_md": TASKS_DIR / "geo-brief-growthhacksuite.md",
        }
    return {
        "audit_md": TASKS_DIR / f"seo-audit-report-{slug}.md",
        "audit_json": TASKS_DIR / f"seo-audit-report-{slug}.json",
        "plan_md": TASKS_DIR / f"wordpress-purge-plan-{slug}.md",
        "manifest_json": TASKS_DIR / f"wordpress-purge-manifest-{slug}.json",
        "extracted_md": TASKS_DIR / f"extracted-facts-{slug}.md",
        "geo_brief_md": TASKS_DIR / f"geo-brief-{slug}.md",
    }


def list_brands() -> list[dict]:
    if not KNOWLEDGE_ROOT.is_dir():
        return []
    items: list[dict] = []
    for entry in sorted(KNOWLEDGE_ROOT.iterdir(), key=lambda p: p.name):
        if entry.is_dir() and (entry / "brand-kit.json").is_file():
            try:
                slug = validate_brand_slug(entry.name, KNOWLEDGE_ROOT, RAW_ROOT)
            except ValueError:
                continue
            items.append(load_brand_record(slug))
    return items


def parse_markdown_table_after_heading(md_text: str, heading_prefix: str) -> list[list[str]]:
    """Parse rows of the first markdown table following a heading."""
    lines = md_text.replace("\r\n", "\n").splitlines()
    in_section = False
    header_skipped = False
    rows: list[list[str]] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            if in_section and rows:
                break
            in_section = stripped.lower().startswith(heading_prefix.lower())
            header_skipped = False
            continue
        if not in_section:
            continue
        if not stripped.startswith("|"):
            if rows:
                break
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if cells and all(bool(c) and re.fullmatch(r":?-{2,}:?", c) for c in cells):
            header_skipped = True
            continue
        if not header_skipped:
            continue
        rows.append(cells)
    return rows


def parse_audit_markdown(audit_md_path: Path) -> dict | None:
    if not audit_md_path.is_file():
        return None
    text = audit_md_path.read_text(encoding="utf-8", errors="replace")
    matches = JSON_FENCE_RE.findall(text)
    if not matches:
        return None
    try:
        summary = json.loads(matches[-1])
    except json.JSONDecodeError:
        return None
    if not isinstance(summary, dict):
        return None

    # Enrich with trust route table if not already present in compact markdown JSON.
    if "trust_audits" not in summary:
        trust_rows = parse_markdown_table_after_heading(text, "## Domain Entity & Trust Audit")
        # The first table under that heading is checks, the second is trust routes.
        lines = text.replace("\r\n", "\n").splitlines()
        trust_audits: list[dict] = []
        in_trust_routes = False
        sep_seen = False
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("| Trust Route |"):
                in_trust_routes = True
                sep_seen = False
                continue
            if not in_trust_routes:
                continue
            if not stripped.startswith("|"):
                break
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if cells and all(bool(c) and re.fullmatch(r":?-{2,}:?", c) for c in cells):
                sep_seen = True
                continue
            if sep_seen and len(cells) >= 6:
                status_raw = cells[1]
                status_val: int | None = int(status_raw) if status_raw.isdigit() else None
                trust_audits.append({
                    "url": cells[0].strip("`"),
                    "status": status_val,
                    "emails": [] if cells[2] == "-" else [e.strip() for e in cells[2].split(",")],
                    "same_as_count": int(cells[3]) if cells[3].isdigit() else 0,
                    "placeholders": [] if cells[4] == "-" else [p.strip() for p in cells[4].split(";")],
                    "schema_types": [] if cells[5] == "-" else [s.strip() for s in cells[5].split(",")],
                    "error": "" if status_val is not None else status_raw,
                })
        summary["trust_audits"] = trust_audits
        _ = trust_rows
    return summary


def load_audit_and_purge(slug: str) -> dict:
    brand = load_brand_record(slug)
    paths = resolve_brand_task_paths(slug)
    audit_data: dict | None = None
    if paths["audit_json"].is_file():
        try:
            audit_data = json.loads(paths["audit_json"].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            audit_data = None
    if audit_data is None and paths["audit_md"].is_file():
        audit_data = parse_audit_markdown(paths["audit_md"])

    purge_manifest: dict | None = None
    if paths["manifest_json"].is_file():
        try:
            purge_manifest = json.loads(paths["manifest_json"].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            purge_manifest = None

    return {
        "ok": True,
        "brand_slug": slug,
        "domain": brand["brand_kit"]["domain"],
        "has_audit": audit_data is not None,
        "audit": audit_data,
        "has_purge_manifest": purge_manifest is not None,
        "purge_manifest": purge_manifest,
        "purge_error": None,
        "purge_exit_code": None,
        "paths": {
            "audit_md": str(paths["audit_md"].relative_to(REPO_ROOT)).replace("\\", "/"),
            "manifest_json": str(paths["manifest_json"].relative_to(REPO_ROOT)).replace("\\", "/"),
        },
    }


def compute_days_old(iso_date: str) -> int | None:
    if not is_valid_iso_date(iso_date):
        return None
    dt = datetime.strptime(iso_date, "%Y-%m-%d").date()
    return (date.today() - dt).days


def load_facts_state(slug: str) -> dict:
    load_brand_record(slug)
    paths = brand_paths(slug)
    task_paths = resolve_brand_task_paths(slug)

    active_facts: list[dict] = []
    if paths["verified_facts"].is_file():
        raw_vf = paths["verified_facts"].read_text(encoding="utf-8")
        for _, cells in parse_table_rows(raw_vf):
            if len(cells) < 5:
                continue
            fact_id, category_key, claim, source, verified_date = cells[:5]
            freshness_raw = cells[5] if len(cells) > 5 else "30"
            try:
                freshness_days = int(freshness_raw)
            except ValueError:
                freshness_days = 30
            days_old = compute_days_old(verified_date)
            active_facts.append({
                "fact_id": fact_id,
                "category_key": category_key,
                "claim": claim,
                "source": source,
                "verified_date": verified_date,
                "freshness_days": freshness_days,
                "days_old": days_old,
                "is_stale": days_old is not None and days_old > freshness_days,
            })

    candidates: list[dict] = []
    if task_paths["extracted_md"].is_file():
        raw_ext = task_paths["extracted_md"].read_text(encoding="utf-8")
        for cells in parse_markdown_table_after_heading(raw_ext, "## Candidate Facts Table"):
            if len(cells) < 5:
                continue
            fact_id, category_key, claim, source, verified_date = cells[:5]
            freshness_raw = cells[5] if len(cells) > 5 else "30"
            try:
                freshness_days = int(freshness_raw)
            except ValueError:
                freshness_days = 30
            needs_confirm = (
                "[needs confirmation]" in source.lower()
                or "[needs confirmation]" in verified_date.lower()
                or not is_valid_iso_date(verified_date)
            )
            candidates.append({
                "fact_id": fact_id,
                "category_key": category_key,
                "claim": claim,
                "source": source,
                "verified_date": verified_date,
                "freshness_days": freshness_days,
                "needs_confirmation": needs_confirm,
            })

    raw_files: list[str] = []
    if paths["raw_dir"].is_dir():
        raw_files = sorted(
            p.name
            for p in paths["raw_dir"].iterdir()
            if p.is_file() and not p.name.startswith(".")
        )

    return {
        "ok": True,
        "brand_slug": slug,
        "active_facts": active_facts,
        "candidates": candidates,
        "raw_files": raw_files,
        "verified_facts_path": f"memory/knowledge/{slug}/verified-facts.md",
        "extracted_facts_path": str(task_paths["extracted_md"].relative_to(REPO_ROOT)).replace("\\", "/"),
    }


def sanitize_table_cell(text: str) -> str:
    return " ".join(str(text or "").replace("|", "\\|").split())


def append_verified_fact_row(slug: str, payload: dict) -> dict:
    load_brand_record(slug)
    category_key = sanitize_table_cell(payload.get("category_key", ""))
    claim = sanitize_table_cell(payload.get("claim", ""))
    source = sanitize_table_cell(payload.get("source", ""))
    verified_date = str(payload.get("verified_date") or "").strip()
    freshness_raw = payload.get("freshness_days", 30)

    try:
        freshness_days = int(freshness_raw)
    except (TypeError, ValueError) as exc:
        raise ApiError(422, "freshness_days must be a positive integer.", "validation_error") from exc
    if freshness_days < 1:
        raise ApiError(422, "freshness_days must be >= 1.", "validation_error")

    if not category_key or not claim:
        raise ApiError(422, "Category/Key and Claim are required.", "validation_error")
    if not source or source.lower() in ("none", "n/a", "-"):
        raise ApiError(422, "A concrete Source (URL or memory/raw/... path) is required.", "validation_error")
    for field_name, val in (("category_key", category_key), ("claim", claim), ("source", source)):
        if TEMPLATE_ROW_RE.search(val):
            raise ApiError(
                422,
                f"Fail-closed: {field_name} contains unconfirmed/template token ({val}).",
                "unverified_token",
            )
    if not CONCRETE_SOURCE_RE.search(source):
        raise ApiError(
            422,
            "Fail-closed: Source must include an http(s):// URL, memory/raw/ path, or screenshot:/export:/test-log: reference.",
            "missing_concrete_source",
        )
    if not is_valid_iso_date(verified_date):
        raise ApiError(422, "Verified Date must be a valid YYYY-MM-DD date.", "invalid_date")

    facts_path = brand_paths(slug)["verified_facts"]
    if not facts_path.is_file():
        raise ApiError(404, f"verified-facts.md not found for {slug}.", "missing_facts_file")

    lock_path = TMP_DIR / f"api_facts_{slug}.lock"
    try:
        acquire_lock(lock_path)
    except BlockingIOError as exc:
        raise ApiError(409, str(exc), "lock_contention") from exc

    try:
        original_text = facts_path.read_text(encoding="utf-8")
        existing_rows = parse_table_rows(original_text)
        existing_ids = {cells[0].strip().upper() for _, cells in existing_rows if cells}

        requested_id = sanitize_table_cell(payload.get("fact_id", "")).upper()
        prefix = re.sub(r"[^A-Z0-9]", "", slug.upper())[:3] or "BRD"
        if not requested_id or requested_id in existing_ids or TEMPLATE_ROW_RE.search(requested_id):
            idx = len(existing_rows) + 1
            while f"{prefix}-{idx:02d}" in existing_ids:
                idx += 1
            fact_id = f"{prefix}-{idx:02d}"
        else:
            fact_id = requested_id

        new_row = (
            f"| {fact_id} | {category_key} | {claim} | {source} | {verified_date} | {freshness_days} |"
        )
        lines = original_text.replace("\r\n", "\n").splitlines()
        insert_at: int | None = None
        seen_active_heading = False
        seen_separator = False
        for idx_line, ln in enumerate(lines):
            stripped = ln.strip()
            if stripped.lower().startswith("## active verified facts"):
                seen_active_heading = True
                continue
            if not seen_active_heading:
                continue
            if not seen_separator and stripped.startswith("|") and "---" in stripped:
                seen_separator = True
                insert_at = idx_line + 1
                continue
            if seen_separator:
                if stripped.startswith("|"):
                    insert_at = idx_line + 1
                elif stripped.startswith("<!--") or stripped.startswith("##"):
                    break

        if insert_at is None:
            raise ApiError(
                422,
                f"Cannot locate Active Verified Facts table in {facts_path}.",
                "malformed_facts_table",
            )

        updated_lines = lines[:insert_at] + [new_row] + lines[insert_at:]
        updated_text = "\n".join(updated_lines).rstrip("\n") + "\n"
        atomic_write_text(facts_path, updated_text)
        try:
            parse_verified_facts_file(facts_path)
        except ValueError as exc:
            atomic_write_text(facts_path, original_text)
            raise ApiError(422, f"Promoted row failed verifier check: {exc}", "verifier_rejected") from exc

        return {
            "ok": True,
            "promoted_fact": {
                "fact_id": fact_id,
                "category_key": category_key,
                "claim": claim,
                "source": source,
                "verified_date": verified_date,
                "freshness_days": freshness_days,
            },
            "state": load_facts_state(slug),
        }
    finally:
        release_lock(lock_path)


def parse_geo_brief_file(brief_path: Path) -> dict:
    if not brief_path.is_file():
        return {
            "exists": False,
            "path": str(brief_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "markdown": "",
            "entity_gaps": [],
            "jsonld": None,
        }
    md = brief_path.read_text(encoding="utf-8", errors="replace")
    gaps: list[str] = []
    in_gaps = False
    for line in md.splitlines():
        stripped = line.strip()
        if stripped.startswith("## ENTITY_GAPS"):
            in_gaps = True
            continue
        if in_gaps:
            if stripped.startswith("## "):
                break
            if stripped.startswith("- [ ]"):
                gaps.append(stripped.removeprefix("- [ ]").strip().strip("`"))

    jsonld_obj = None
    matches = JSON_FENCE_RE.findall(md)
    if matches:
        try:
            jsonld_obj = json.loads(matches[-1])
        except json.JSONDecodeError:
            jsonld_obj = None

    return {
        "exists": True,
        "path": str(brief_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        "markdown": md,
        "entity_gaps": gaps,
        "jsonld": jsonld_obj,
    }


def list_drafts() -> list[dict]:
    if not DRAFTS_DIR.is_dir():
        return []
    drafts: list[dict] = []
    for path in sorted(DRAFTS_DIR.glob("*.md"), key=lambda p: p.name):
        if not DRAFT_FILENAME_RE.fullmatch(path.name):
            continue
        stat = path.stat()
        first_h1 = path.stem
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip().startswith("# "):
                first_h1 = line.strip().removeprefix("# ").strip()
                break
        drafts.append({
            "filename": path.name,
            "title": first_h1,
            "size_bytes": stat.st_size,
            "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "guide_slug": path.stem,
        })
    return drafts


def parse_approval_markdown(path: Path) -> dict:
    if not path.is_file():
        return {
            "exists": False,
            "path": "approvals/pending.md",
            "approval_id": None,
            "status": "MISSING",
            "sections": {},
            "raw_markdown": "",
        }
    raw = path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    id_m = APPROVAL_ID_RE.search(raw)
    st_m = APPROVAL_STATUS_RE.search(raw)
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in raw.splitlines():
        sec_m = SECTION_RE.match(line)
        if sec_m:
            current = sec_m.group(1).strip()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)

    return {
        "exists": True,
        "path": "approvals/pending.md",
        "approval_id": id_m.group(1).strip() if id_m else None,
        "status": st_m.group(1).strip().upper() if st_m else "PENDING",
        "sections": {k: "\n".join(v).strip() for k, v in sections.items()},
        "raw_markdown": raw,
    }


def load_gate_and_sync_preview(slug: str) -> dict:
    load_brand_record(slug)
    approval = parse_approval_markdown(APPROVAL_FILE)
    task_paths = resolve_brand_task_paths(slug)
    manifest_path = task_paths["manifest_json"]

    if not manifest_path.is_file():
        return {
            "ok": True,
            "brand_slug": slug,
            "approval": approval,
            "wp_sync_dry_run": {
                "available": False,
                "mode": "dry-run",
                "manifest_path": str(manifest_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                "reason": "No purge manifest found for this brand yet. Run Site Audit first.",
                "total_ops": 0,
                "counts_by_bucket": {},
                "counts_by_type": {},
                "wp_env_status": "dry-run-only",
                "sample_operations": [],
            },
        }

    preview_out = TMP_DIR / f"wp-sync-preview-{slug}.json"
    proc = run_script(
        "wp_sync.py",
        [
            "--manifest",
            str(manifest_path),
            "--dry-run",
            "--limit",
            "3",
            "--payload-out",
            str(preview_out),
        ],
        timeout_sec=30.0,
    )
    if proc.returncode != 0:
        raise ApiError(
            422,
            proc.stderr.strip() or f"wp_sync.py --dry-run failed (exit {proc.returncode}).",
            "wp_sync_dry_run_failed",
            exit_code=proc.returncode,
            stderr=proc.stderr.strip() or None,
        )

    payload_data = json.loads(preview_out.read_text(encoding="utf-8"))
    ops: list[dict] = payload_data.get("operations", [])
    by_bucket: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for op in ops:
        b = str(op.get("bucket", "unknown"))
        t = str(op.get("op_type", "unknown"))
        by_bucket[b] = by_bucket.get(b, 0) + 1
        by_type[t] = by_type.get(t, 0) + 1

    env_match = re.search(r"wp_env=([^\s]+(?:\s*\([^)]+\))?)", proc.stdout)
    wp_env_status = env_match.group(1) if env_match else "dry-run-only"

    return {
        "ok": True,
        "brand_slug": slug,
        "approval": approval,
        "wp_sync_dry_run": {
            "available": True,
            "mode": "dry-run",
            "manifest_path": str(manifest_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "site_url": payload_data.get("site_url"),
            "total_ops": len(ops),
            "counts_by_bucket": by_bucket,
            "counts_by_type": by_type,
            "wp_env_status": wp_env_status,
            "sample_operations": ops[:30],
            "stdout_summary": proc.stdout.strip().splitlines()[:6],
        },
    }


class PortalRequestHandler(BaseHTTPRequestHandler):
    """Localhost-only REST bridge and local HTML preview handler."""

    server_version = "AIOS-SEO-GEO-Portal/1.0"

    def log_message(self, format: str, *args: object) -> None:
        return

    def _cors_origin(self) -> str | None:
        origin = (self.headers.get("Origin") or "").strip()
        if origin and CORS_ORIGIN_RE.fullmatch(origin):
            return origin
        return None

    def _send_cors_headers(self) -> None:
        allowed = self._cors_origin()
        if allowed:
            self.send_header("Access-Control-Allow-Origin", allowed)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, status: int, data: dict) -> None:
        body = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self, required: bool = False) -> dict:
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            if required:
                raise ApiError(400, "Request body is required.", "missing_body")
            return {}
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ApiError(400, "Invalid Content-Length header.", "invalid_body") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ApiError(413, "Request payload too large.", "payload_too_large")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, f"Invalid JSON request body: {exc}", "invalid_json") from exc
        if not isinstance(parsed, dict):
            raise ApiError(400, "JSON request body must be an object.", "invalid_json")
        return parsed

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path

            if path == "/api/health":
                self._send_json(200, {
                    "ok": True,
                    "service": "seo-geo-api",
                    "repo_root": str(REPO_ROOT),
                    "python": sys.version.split()[0],
                    "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                })
                return

            if path == "/api/brands":
                brands = list_brands()
                slugs = [b["brand_slug"] for b in brands]
                default_brand = "growthhacksuite" if "growthhacksuite" in slugs else (slugs[0] if slugs else None)
                self._send_json(200, {
                    "ok": True,
                    "default_brand": default_brand,
                    "brands": brands,
                })
                return

            if path.startswith("/preview"):
                self._handle_preview_static(path)
                return

            segments = [urllib.parse.unquote(seg) for seg in path.strip("/").split("/") if seg]
            if len(segments) >= 3 and segments[0] == "api" and segments[1] == "brands":
                slug = validate_slug_or_400(segments[2])
                if len(segments) == 4 and segments[3] == "audit":
                    self._send_json(200, load_audit_and_purge(slug))
                    return
                if len(segments) == 4 and segments[3] == "facts":
                    self._send_json(200, load_facts_state(slug))
                    return
                if len(segments) == 4 and segments[3] == "geo-brief":
                    load_brand_record(slug)
                    brief_path = resolve_brand_task_paths(slug)["geo_brief_md"]
                    self._send_json(200, {"ok": True, "brand_slug": slug, **parse_geo_brief_file(brief_path)})
                    return
                if len(segments) == 4 and segments[3] == "drafts":
                    load_brand_record(slug)
                    self._send_json(200, {"ok": True, "brand_slug": slug, "drafts": list_drafts()})
                    return
                if len(segments) == 5 and segments[3] == "drafts":
                    load_brand_record(slug)
                    fname = validate_draft_filename(segments[4])
                    draft_path = DRAFTS_DIR / fname
                    if not draft_path.is_file():
                        raise ApiError(404, f"Draft not found: {fname}", "draft_not_found")
                    self._send_json(200, {
                        "ok": True,
                        "brand_slug": slug,
                        "filename": fname,
                        "guide_slug": draft_path.stem,
                        "content": draft_path.read_text(encoding="utf-8", errors="replace"),
                    })
                    return
                if len(segments) == 4 and segments[3] == "gate":
                    self._send_json(200, load_gate_and_sync_preview(slug))
                    return

            raise ApiError(404, f"Endpoint not found: {path}", "not_found")
        except ApiError as exc:
            self._send_json(exc.status, {
                "ok": False,
                "error": exc.message,
                "code": exc.code,
                **({"exit_code": exc.exit_code} if exc.exit_code is not None else {}),
                **({"stderr": exc.stderr} if exc.stderr else {}),
            })
        except Exception as exc:  # pragma: no cover - defensive fail-closed surface
            self._send_json(500, {"ok": False, "error": str(exc), "code": "internal_error"})

    def do_POST(self) -> None:
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path

            if path == "/api/brands/init":
                body = self._read_json_body(required=True)
                self._send_json(200, self._handle_brand_init(body))
                return

            if path == "/api/ingest-url":
                body = self._read_json_body(required=True)
                self._send_json(200, self._handle_ingest_url(body))
                return

            segments = [urllib.parse.unquote(seg) for seg in path.strip("/").split("/") if seg]
            if len(segments) >= 4 and segments[0] == "api" and segments[1] == "brands":
                slug = validate_slug_or_400(segments[2])
                action = "/".join(segments[3:])
                body = self._read_json_body(required=False)

                if action == "audit":
                    self._send_json(200, self._handle_run_audit(slug, body))
                    return
                if action == "facts/extract":
                    self._send_json(200, self._handle_extract_facts(slug, body))
                    return
                if action == "facts/promote":
                    self._send_json(200, append_verified_fact_row(slug, body))
                    return
                if action == "geo-brief":
                    self._send_json(200, self._handle_geo_brief(slug, body))
                    return
                if action == "verify-draft":
                    self._send_json(200, self._handle_verify_draft(slug, body))
                    return
                if action == "drafts":
                    self._send_json(200, self._handle_save_draft(slug, body))
                    return
                if action == "preview":
                    self._send_json(200, self._handle_render_preview(slug, body))
                    return

            raise ApiError(404, f"Endpoint not found: {path}", "not_found")
        except ApiError as exc:
            self._send_json(exc.status, {
                "ok": False,
                "error": exc.message,
                "code": exc.code,
                **({"exit_code": exc.exit_code} if exc.exit_code is not None else {}),
                **({"stderr": exc.stderr} if exc.stderr else {}),
            })
        except Exception as exc:  # pragma: no cover
            self._send_json(500, {"ok": False, "error": str(exc), "code": "internal_error"})

    def _handle_preview_static(self, path: str) -> None:
        if not MIRROR_DIR.is_dir():
            raise ApiError(404, "Local mirror directory is not initialized.", "mirror_not_found")
        rel = urllib.parse.unquote(path.removeprefix("/preview")).lstrip("/")
        if "\\" in rel or ".." in rel.split("/"):
            raise ApiError(400, "Invalid preview path.", "path_traversal")
        candidate = MIRROR_DIR / rel if rel else (MIRROR_DIR / "index.html")
        resolved = ensure_within_dir(candidate, MIRROR_DIR, "Preview path")
        if resolved.is_dir():
            resolved = ensure_within_dir(resolved / "index.html", MIRROR_DIR, "Preview index")
        if not resolved.is_file():
            raise ApiError(404, f"Preview file not found: /{rel}", "preview_not_found")

        ctype, _ = mimetypes.guess_type(str(resolved))
        data = resolved.read_bytes()
        self.send_response(200)
        self._send_cors_headers()
        self.send_header("Content-Type", (ctype or "text/html") + ("; charset=utf-8" if (ctype or "text/html").startswith("text/") else ""))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_brand_init(self, body: dict) -> dict:
        slug = validate_slug_or_400(str(body.get("brand_slug") or ""))
        raw_domain = str(body.get("domain") or "").strip()
        try:
            domain = normalize_domain(raw_domain)
        except ValueError as exc:
            raise ApiError(400, str(exc), "invalid_domain") from exc

        region = str(body.get("region") or body.get("target_region") or "US").strip().upper()
        if region not in ("US", "VN"):
            raise ApiError(400, "region must be 'US' or 'VN'.", "invalid_region")
        lang_default = "vi-VN" if region == "VN" else "en-US"
        language = str(body.get("primary_language") or body.get("lang") or lang_default).strip()
        if language not in ("en-US", "vi-VN"):
            raise ApiError(400, "primary_language must be 'en-US' or 'vi-VN'.", "invalid_language")

        brand_name = str(body.get("brand_name") or "").strip()
        cms = str(body.get("cms") or "wordpress").strip() or "wordpress"

        args = ["--brand", slug, "--domain", domain, "--region", region, "--lang", language, "--cms", cms]
        if brand_name:
            args.extend(["--brand-name", brand_name])

        proc = run_script("init_brand.py", args, timeout_sec=30.0)
        if proc.returncode != 0:
            raise ApiError(
                400 if proc.returncode == 2 else 500,
                proc.stderr.strip() or f"init_brand.py failed (exit {proc.returncode}).",
                "init_brand_failed",
                exit_code=proc.returncode,
                stderr=proc.stderr.strip() or None,
            )

        kit_path = brand_paths(slug)["brand_kit"]
        lock_path = TMP_DIR / f"api_brand_kit_{slug}.lock"
        try:
            acquire_lock(lock_path)
        except BlockingIOError as exc:
            raise ApiError(409, str(exc), "lock_contention") from exc

        try:
            kit = json.loads(kit_path.read_text(encoding="utf-8"))
            kit["schema_version"] = "1.1"
            kit["domain"] = domain
            kit["target_region"] = region
            kit["primary_language"] = language
            kit["currency_default"] = "VND" if region == "VN" else "USD"
            kit["cms"] = cms
            if brand_name:
                kit["brand_name"] = brand_name

            ep_in = body.get("entity_profile")
            if isinstance(ep_in, dict):
                merged = normalize_entity_profile(kit, domain)
                for field in ("legal_entity", "jurisdiction", "about_url", "contact_url", "contact_email"):
                    if field in ep_in and ep_in[field] is not None:
                        val = str(ep_in[field]).strip()
                        merged[field] = val or ("[Needs confirmation]" if field in ("legal_entity", "jurisdiction", "contact_email") else f"{domain}/{field.split('_')[0]}")
                if isinstance(ep_in.get("organization_same_as"), list):
                    merged["organization_same_as"] = [str(u).strip() for u in ep_in["organization_same_as"] if str(u).strip()]
                if isinstance(ep_in.get("default_author"), dict):
                    a_in = ep_in["default_author"]
                    for afield in ("name", "role", "bio_url"):
                        if afield in a_in and a_in[afield] is not None:
                            val = str(a_in[afield]).strip()
                            merged["default_author"][afield] = val or ("[Needs confirmation]" if afield in ("name", "role") else f"{domain}/about")
                    if isinstance(a_in.get("same_as"), list):
                        merged["default_author"]["same_as"] = [str(u).strip() for u in a_in["same_as"] if str(u).strip()]
                    if merged["default_author"]["name"] and "[Needs confirmation]" not in merged["default_author"]["name"]:
                        kit["author_placeholder"] = merged["default_author"]["name"]
                kit["entity_profile"] = merged

            atomic_write_text(kit_path, json.dumps(kit, indent=2, ensure_ascii=False) + "\n")
        finally:
            release_lock(lock_path)

        return {"ok": True, "brand": load_brand_record(slug), "stdout": proc.stdout.strip()}

    def _handle_run_audit(self, slug: str, body: dict) -> dict:
        brand = load_brand_record(slug)
        kit = brand["brand_kit"]
        domain = kit["domain"]
        bio_url = kit["entity_profile"]["default_author"].get("bio_url", "")
        paths = resolve_brand_task_paths(slug)

        try:
            sample_pages = int(body.get("sample_pages", 25))
            http_timeout = float(body.get("timeout", 15.0))
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "sample_pages and timeout must be numeric.", "invalid_params") from exc
        if not (1 <= sample_pages <= 50) or not (3.0 <= http_timeout <= 30.0):
            raise ApiError(400, "sample_pages must be 1..50 and timeout 3..30.", "invalid_params")

        audit_args = [
            "--domain", domain,
            "--out", str(paths["audit_md"]),
            "--json-out", str(paths["audit_json"]),
            "--sample-pages", str(sample_pages),
            "--timeout", str(http_timeout),
        ]
        if bio_url:
            audit_args.extend(["--author-bio-path", bio_url])

        audit_proc = run_script("audit_site.py", audit_args, timeout_sec=120.0)
        if audit_proc.returncode != 0:
            status = 502 if audit_proc.returncode == 5 else 400
            raise ApiError(
                status,
                audit_proc.stderr.strip() or f"audit_site.py failed (exit {audit_proc.returncode}).",
                "audit_failed",
                exit_code=audit_proc.returncode,
                stderr=audit_proc.stderr.strip() or None,
            )

        purge_proc = run_script(
            "generate_purge_plan.py",
            [
                "--domain", domain,
                "--plan-out", str(paths["plan_md"]),
                "--manifest-out", str(paths["manifest_json"]),
                "--timeout", str(http_timeout),
            ],
            timeout_sec=60.0,
        )
        result = load_audit_and_purge(slug)
        if purge_proc.returncode != 0:
            result["purge_error"] = (
                purge_proc.stderr.strip()
                or f"generate_purge_plan.py exited {purge_proc.returncode}."
            )
            result["purge_exit_code"] = purge_proc.returncode
        result["audit_stdout"] = audit_proc.stdout.strip()
        return result

    def _handle_extract_facts(self, slug: str, body: dict) -> dict:
        load_brand_record(slug)
        raw_notes = str(body.get("raw_notes") or "").strip()
        freshness_raw = body.get("freshness_days", 30)
        try:
            freshness_days = int(freshness_raw)
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "freshness_days must be an integer.", "invalid_params") from exc
        if freshness_days < 1:
            raise ApiError(400, "freshness_days must be >= 1.", "invalid_params")

        saved_raw_file: str | None = None
        args = ["--brand", slug, "--freshness-days", str(freshness_days), "--json"]

        if raw_notes:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            fname = validate_raw_filename(str(body.get("filename") or f"portal-notes-{stamp}.md"), slug)
            target_raw = RAW_ROOT / slug / fname
            lock_path = TMP_DIR / f"api_raw_{slug}.lock"
            try:
                acquire_lock(lock_path)
            except BlockingIOError as exc:
                raise ApiError(409, str(exc), "lock_contention") from exc
            try:
                atomic_write_text(target_raw, raw_notes + "\n")
            finally:
                release_lock(lock_path)
            saved_raw_file = f"memory/raw/{slug}/{fname}"
            args.extend(["--input", str(target_raw)])

        proc = run_script("extract_facts.py", args, timeout_sec=30.0)
        if proc.returncode != 0:
            status = 422 if proc.returncode == 3 else 400
            raise ApiError(
                status,
                proc.stderr.strip() or f"extract_facts.py failed (exit {proc.returncode}).",
                "extract_failed",
                exit_code=proc.returncode,
                stderr=proc.stderr.strip() or None,
            )

        payload = parse_json_from_stdout(proc.stdout, "extract_facts.py")
        return {
            "ok": True,
            "brand_slug": slug,
            "saved_raw_file": saved_raw_file,
            "staging_path": payload.get("out"),
            "total": payload.get("total", 0),
            "sourced": payload.get("sourced", 0),
            "needs_confirmation": payload.get("needs_confirmation", 0),
            "state": load_facts_state(slug),
        }

    def _handle_geo_brief(self, slug: str, body: dict) -> dict:
        load_brand_record(slug)
        topic = str(body.get("topic") or "").strip()
        if not topic:
            raise ApiError(400, "Topic is required to generate a GEO brief.", "missing_topic")
        canonical_slug = str(body.get("canonical_slug") or "").strip().strip("/")
        args = ["--brand", slug, "--topic", topic]
        if canonical_slug:
            args.extend(["--canonical-slug", canonical_slug])

        proc = run_script("probe_geo.py", args, timeout_sec=30.0)
        if proc.returncode != 0:
            raise ApiError(
                422 if proc.returncode == 3 else 400,
                proc.stderr.strip() or f"probe_geo.py failed (exit {proc.returncode}).",
                "probe_geo_failed",
                exit_code=proc.returncode,
                stderr=proc.stderr.strip() or None,
            )

        brief_path = resolve_brand_task_paths(slug)["geo_brief_md"]
        return {
            "ok": True,
            "brand_slug": slug,
            "canonical_slug": canonical_slug or slugify_topic(topic),
            "stdout": proc.stdout.strip(),
            **parse_geo_brief_file(brief_path),
        }

    def _handle_verify_draft(self, slug: str, body: dict) -> dict:
        load_brand_record(slug)
        facts_path = brand_paths(slug)["verified_facts"]
        has_content = "content" in body and body["content"] is not None
        raw_filename = str(body.get("filename") or "").strip()

        if not has_content and not raw_filename:
            raise ApiError(400, "Provide either 'content' or 'filename'.", "missing_draft_input")

        temp_draft: Path | None = None
        try:
            if has_content:
                content = str(body["content"])
                if not content.strip():
                    return {
                        "ok": True,
                        "status": "ERROR",
                        "exit_code": 3,
                        "error": "Draft content is empty (failing closed).",
                        "claims_checked": 0,
                        "verified_entries_count": 0,
                        "ungrounded_claims": [],
                        "contradictions": [],
                        "placeholders": [],
                    }
                TMP_DIR.mkdir(parents=True, exist_ok=True)
                temp_draft = TMP_DIR / f"verify-draft-{slug}-{threading.get_ident()}-{uuid.uuid4().hex[:8]}.md"
                atomic_write_text(temp_draft, content)
                target_draft = temp_draft
            else:
                fname = validate_draft_filename(raw_filename)
                target_draft = DRAFTS_DIR / fname
                if not target_draft.is_file():
                    raise ApiError(404, f"Draft file not found: {fname}", "draft_not_found")

            proc = run_script(
                "verify_grounded_draft.py",
                ["--draft", str(target_draft), "--facts", str(facts_path), "--json"],
                timeout_sec=30.0,
            )
            if proc.returncode in (0, 1):
                result = parse_json_from_stdout(proc.stdout, "verify_grounded_draft.py")
                return {
                    **result,
                    "ok": True,
                    "status": "PASS" if proc.returncode == 0 else "BLOCKED",
                    "exit_code": proc.returncode,
                    "error": None,
                }
            return {
                "ok": True,
                "status": "ERROR",
                "exit_code": proc.returncode,
                "error": proc.stderr.strip() or f"verify_grounded_draft.py exited {proc.returncode}.",
                "claims_checked": 0,
                "verified_entries_count": 0,
                "ungrounded_claims": [],
                "contradictions": [],
                "placeholders": [],
            }
        finally:
            if temp_draft is not None:
                temp_draft.unlink(missing_ok=True)

    def _handle_save_draft(self, slug: str, body: dict) -> dict:
        load_brand_record(slug)
        fname = validate_draft_filename(str(body.get("filename") or ""))
        if "content" not in body or body["content"] is None:
            raise ApiError(400, "Draft content is required.", "missing_content")
        content = str(body["content"])
        if not content.strip():
            raise ApiError(400, "Draft content cannot be empty.", "empty_content")

        target = DRAFTS_DIR / fname
        lock_path = TMP_DIR / f"api_draft_{fname}.lock"
        try:
            acquire_lock(lock_path)
        except BlockingIOError as exc:
            raise ApiError(409, str(exc), "lock_contention") from exc
        try:
            atomic_write_text(target, content.rstrip("\n") + "\n")
        finally:
            release_lock(lock_path)

        return {
            "ok": True,
            "brand_slug": slug,
            "filename": fname,
            "guide_slug": target.stem,
            "path": f"tasks/drafts/{fname}",
            "size_bytes": target.stat().st_size,
        }

    def _handle_render_preview(self, slug: str, body: dict) -> dict:
        brand = load_brand_record(slug)
        fname = validate_draft_filename(str(body.get("filename") or ""))
        draft_path = DRAFTS_DIR / fname

        if "content" in body and body["content"] is not None and str(body["content"]).strip():
            self._handle_save_draft(slug, {"filename": fname, "content": body["content"]})

        if not draft_path.is_file():
            raise ApiError(404, f"Draft file not found: {fname}", "draft_not_found")

        guide_slug = validate_guide_slug(str(body.get("guide_slug") or draft_path.stem))
        proc = run_script(
            "local_mirror.py",
            [
                "--domain",
                brand["brand_kit"]["domain"],
                "--draft",
                str(draft_path),
                "--guide-slug",
                guide_slug,
                "--render-only",
            ],
            timeout_sec=30.0,
        )
        if proc.returncode != 0:
            raise ApiError(
                422 if proc.returncode == 3 else 500,
                proc.stderr.strip() or f"local_mirror.py failed (exit {proc.returncode}).",
                "preview_render_failed",
                exit_code=proc.returncode,
                stderr=proc.stderr.strip() or None,
            )

        port = self.server.server_port  # type: ignore[attr-defined]
        return {
            "ok": True,
            "brand_slug": slug,
            "filename": fname,
            "guide_slug": guide_slug,
            "preview_url": f"http://127.0.0.1:{port}/preview/{guide_slug}/index.html",
            "output_file": f".tmp/local-mirror/{guide_slug}/index.html",
            "stdout": proc.stdout.strip(),
        }

    def _handle_ingest_url(self, body: dict) -> dict:
        raw_url = str(body.get("url") or "").strip()
        if not raw_url:
            raise ApiError(400, "Website URL is required.", "missing_url")

        args = ["--url", raw_url]
        raw_brand = str(body.get("brand") or "").strip()
        if raw_brand:
            args.extend(["--brand", validate_slug_or_400(raw_brand)])

        if "sample_pages" in body and body["sample_pages"] is not None:
            try:
                sp = int(body["sample_pages"])
            except (TypeError, ValueError) as exc:
                raise ApiError(400, "sample_pages must be an integer.", "invalid_params") from exc
            if not (1 <= sp <= 30):
                raise ApiError(400, "sample_pages must be 1..30.", "invalid_params")
            args.extend(["--sample-pages", str(sp)])

        if "timeout" in body and body["timeout"] is not None:
            try:
                to = float(body["timeout"])
            except (TypeError, ValueError) as exc:
                raise ApiError(400, "timeout must be numeric.", "invalid_params") from exc
            if not (5.0 <= to <= 25.0):
                raise ApiError(400, "timeout must be 5..25.", "invalid_params")
            args.extend(["--timeout", str(to)])

        proc = run_script("ingest_url.py", args, timeout_sec=180.0)
        if proc.returncode != 0:
            status = 400 if proc.returncode == 2 else (502 if proc.returncode == 5 else 500)
            raise ApiError(
                status,
                proc.stderr.strip() or f"ingest_url.py failed (exit {proc.returncode}).",
                "ingest_failed",
                exit_code=proc.returncode,
                stderr=proc.stderr.strip() or None,
            )

        summary = parse_json_from_stdout(proc.stdout, "ingest_url.py")
        slug = validate_slug_or_400(str(summary.get("brand") or ""))
        return {
            "ok": True,
            "ingest": summary,
            "brand": load_brand_record(slug),
            "brands": list_brands(),
        }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Localhost-only SEO & GEO Portal API bridge.")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback bind host (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8000, help="Local bind port (default: 8000).")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.host not in ("127.0.0.1", "localhost"):
        print(f"ERROR: Refusing non-loopback host {args.host!r}; bind to 127.0.0.1 only.", file=sys.stderr)
        return 2
    if not (1 <= args.port <= 65535):
        print(f"ERROR: Invalid port {args.port}.", file=sys.stderr)
        return 2

    server = ThreadingHTTPServer((args.host, args.port), PortalRequestHandler)
    print(f"[SEO-GEO API READY] http://{args.host}:{args.port} (repo_root={REPO_ROOT})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
