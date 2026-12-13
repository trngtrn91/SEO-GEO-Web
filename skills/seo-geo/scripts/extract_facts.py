#!/usr/bin/env python3
"""Founder truth extractor: scans memory/raw/<brand>/ into gated candidate fact tables."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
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
    release_lock,
)
from init_brand import RAW_ROOT, brand_paths, validate_brand_slug  # noqa: E402
from verify_grounded_draft import is_valid_iso_date  # noqa: E402

LOCK_FILE = REPO_ROOT / ".tmp" / "extract_facts.lock"

EXIT_OK = 0
EXIT_CLI_ERROR = 2
EXIT_INPUT_ERROR = 3
EXIT_LOCK_ERROR = 4

META_SOURCE_RE = re.compile(r"^(?:[-*]\s+)?(?:\*\*)?(?:Source|URL)(?:\*\*)?\s*:\s*(.+)$", re.IGNORECASE)
META_DATE_RE = re.compile(r"^(?:[-*]\s+)?(?:\*\*)?(?:Verified\s+Date|Date)(?:\*\*)?\s*:\s*(.+)$", re.IGNORECASE)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
URL_RE = re.compile(r"https?://[^\s)>\]\"']+")
RAW_FILE_RE = re.compile(r"\b(?:memory/raw/[^\s)>\]\"']+|(?:screenshot|export|test-log|invoice|receipt)\s*:\s*\S+)", re.IGNORECASE)
ISO_DATE_RE = re.compile(r"\b(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b")
UNVERIFIED_MARKERS_RE = re.compile(
    r"\b(?:tbd|todo|n/?a|none|unknown|unverified|guess|estimate|estimated|approx)\b|\[needs\s+confirmation\]",
    re.IGNORECASE,
)

NUMERIC_CLAIM_RE = re.compile(
    r"(?:"
    r"(?:USD|VND|EUR|[$₫€])\s*\d[\d.,]*"
    r"|\d[\d.,]*\s*(?:VND|USD|EUR|đ|₫|%)"
    r"|\bn\s*=\s*\d[\d,]*"
    r"|\b\d[\d.,]*\s*x\b"
    r"|\b\d[\d,]*(?:\.\d+)?\b"
    r")",
    re.IGNORECASE,
)
DIFFERENTIATOR_RE = re.compile(
    r"\b(?:differentiator|unique|limitation|caveat|breaks|does\s+not|cannot|only|unlike|"
    r"khác\s+biệt|giới\s+hạn|không\s+hỗ\s+trợ|ưu\s+điểm|nhược\s+điểm|ràng\s+buộc)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CandidateFact:
    fact_id: str
    category_key: str
    claim: str
    source: str
    verified_date: str
    freshness_days: int
    needs_confirmation: bool
    origin_file: str
    origin_line: int


def sanitize_cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").split())


def extract_concrete_source(text: str) -> str:
    """Return a concrete URL or evidence reference, or empty string if absent/placeholder."""
    if UNVERIFIED_MARKERS_RE.search(text):
        # Allow if an explicit URL is present alongside a word like "none" in prose? No, fail closed on metadata.
        if not URL_RE.search(text):
            return ""
    url_m = URL_RE.search(text)
    if url_m:
        return url_m.group(0).rstrip(".,;")
    raw_m = RAW_FILE_RE.search(text)
    if raw_m:
        return raw_m.group(0).rstrip(".,;")
    return ""


def extract_valid_date(text: str) -> str:
    for match in ISO_DATE_RE.findall(text):
        if is_valid_iso_date(match):
            return match
    return ""


def is_candidate_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped or stripped.startswith(("#", "|", "```", "<!--", "-->", "---")):
        return False
    if META_SOURCE_RE.match(stripped) or META_DATE_RE.match(stripped):
        return False
    cleaned_for_nums = ISO_DATE_RE.sub(" ", URL_RE.sub(" ", stripped))
    return bool(NUMERIC_CLAIM_RE.search(cleaned_for_nums) or DIFFERENTIATOR_RE.search(stripped))


def scan_raw_file(
    file_path: Path,
    slug: str,
    prefix: str,
    start_idx: int,
    freshness_days: int,
) -> list[CandidateFact]:
    """Scan a single raw text/markdown file for candidate facts."""
    try:
        raw_text = file_path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    except OSError as exc:
        raise ValueError(f"Cannot read raw input file {file_path}: {exc}") from exc

    try:
        rel_origin = str(file_path.resolve().relative_to(REPO_ROOT.resolve())).replace("\\", "/")
    except ValueError:
        rel_origin = str(file_path)

    doc_source = ""
    doc_date = ""
    section_source = ""
    section_date = ""
    section_seen = False
    current_heading = slug
    in_fence = False
    facts: list[CandidateFact] = []
    idx = start_idx

    for lineno, raw_line in enumerate(raw_text.splitlines(), start=1):
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not stripped:
            continue

        h_match = HEADING_RE.match(stripped)
        if h_match:
            level = len(h_match.group(1))
            current_heading = h_match.group(2).strip()
            if level >= 2:
                section_seen = True
                section_source = ""
                section_date = ""
            continue

        src_m = META_SOURCE_RE.match(stripped)
        if src_m:
            src_val = extract_concrete_source(src_m.group(1).strip())
            if section_seen:
                section_source = src_val
            else:
                doc_source = src_val
            inline_date = extract_valid_date(src_m.group(1))
            if inline_date:
                if section_seen:
                    section_date = inline_date
                else:
                    doc_date = inline_date
            continue

        date_m = META_DATE_RE.match(stripped)
        if date_m:
            d_val = extract_valid_date(date_m.group(1))
            if section_seen:
                section_date = d_val
            else:
                doc_date = d_val
            continue

        if not is_candidate_line(stripped):
            continue

        claim_text = re.sub(r"^[-*+]\s+|^\d+\.\s+", "", stripped).strip()
        inline_source = extract_concrete_source(claim_text)
        inline_date = extract_valid_date(claim_text)

        resolved_source = inline_source or (section_source if section_seen else doc_source)
        resolved_date = inline_date or (section_date if section_seen else doc_date) or doc_date

        # Fail closed: any claim lacking a concrete source URL/file or valid date is flagged.
        if resolved_source and resolved_date:
            source_cell = f"{resolved_source} (via {rel_origin}:L{lineno})"
            date_cell = resolved_date
            needs_confirm = False
        else:
            source_cell = "[Needs confirmation]"
            date_cell = "[Needs confirmation]"
            needs_confirm = True

        cat_key = sanitize_cell(f"{current_heading} — item {idx}").lower()
        facts.append(
            CandidateFact(
                fact_id=f"{prefix}-{idx:02d}",
                category_key=cat_key,
                claim=sanitize_cell(claim_text),
                source=sanitize_cell(source_cell),
                verified_date=date_cell,
                freshness_days=freshness_days,
                needs_confirmation=needs_confirm,
                origin_file=rel_origin,
                origin_line=lineno,
            )
        )
        idx += 1
    return facts


def resolve_input_files(raw_dir: Path, explicit_inputs: list[Path]) -> list[Path]:
    """Resolve explicit --input paths or discover sorted .md/.txt files in memory/raw/<slug>/."""
    if explicit_inputs:
        resolved: list[Path] = []
        for p in explicit_inputs:
            cand = p if p.is_absolute() else (REPO_ROOT / p)
            if not cand.is_file():
                raise ValueError(f"Input file not found: {cand}")
            resolved.append(cand)
        return resolved

    if not raw_dir.is_dir():
        raise ValueError(f"Raw brand directory not found: {raw_dir}")
    files = sorted(
        p
        for p in raw_dir.rglob("*")
        if p.is_file()
        and not p.name.startswith(".")
        and p.suffix.lower() in (".md", ".txt")
    )
    if not files:
        raise ValueError(
            f"No .md/.txt raw files found in {raw_dir}. Add founder notes or pass --input."
        )
    return files


def render_extracted_markdown(
    slug: str,
    input_files: list[Path],
    facts: list[CandidateFact],
) -> str:
    """Render candidate facts markdown (staging artifact; never auto-writes verified-facts.md)."""
    sourced = [f for f in facts if not f.needs_confirmation]
    flagged = [f for f in facts if f.needs_confirmation]
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    lines = [
        f"# Extracted Candidate Facts — `{slug}`",
        "",
        f"- **Generated (UTC):** `{generated_at}`",
        f"- **Source Files Scanned:** `{len(input_files)}`",
        f"- **Total Candidate Claims:** `{len(facts)}` (`Sourced`: `{len(sourced)}`, `Flagged [Needs confirmation]`: `{len(flagged)}`)",
        f"- **Target Ledger (Manual Promotion Only):** `memory/knowledge/{slug}/verified-facts.md`",
        "",
        "> **Fail-Closed Gate:** Rows marked `[Needs confirmation]` are intentionally rejected by `verify_grounded_draft.py` until a human supplies a concrete source URL/file and `YYYY-MM-DD` verification date.",
        "",
        "## Candidate Facts Table",
        "",
        "| Fact ID | Category / Key | Verified Claim & Exact Value | Source | Verified Date | Freshness Window (Days) |",
        "|---|---|---|---|---|---:|",
    ]
    for f in facts:
        lines.append(
            f"| {f.fact_id} | {f.category_key} | {f.claim} | {f.source} | {f.verified_date} | {f.freshness_days} |"
        )

    lines.extend([
        "",
        "## Flagged Claims Needing Source Confirmation",
        "",
    ])
    if flagged:
        for f in flagged:
            lines.append(
                f"- `{f.fact_id}` (`{f.origin_file}:L{f.origin_line}`): {f.claim} — **Source & Date:** `[Needs confirmation]`"
            )
    else:
        lines.append("- None (all extracted candidate claims had concrete sources and dates).")
    lines.append("")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Extract candidate founder facts from memory/raw/<brand>/ without writing verified-facts.md."
    )
    parser.add_argument("--brand", required=True, help="Onboarded brand slug.")
    parser.add_argument(
        "--input",
        action="append",
        type=Path,
        default=[],
        help="Optional raw .md/.txt file path(s). Defaults to scanning memory/raw/<brand>/.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output staging markdown path (default: tasks/extracted-facts-<brand>.md).",
    )
    parser.add_argument(
        "--freshness-days",
        type=int,
        default=30,
        help="Default freshness window in days (default: 30).",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON summary to stdout.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.freshness_days < 1:
        print("ERROR: --freshness-days must be >= 1.", file=sys.stderr)
        return EXIT_CLI_ERROR

    try:
        slug = validate_brand_slug(args.brand)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_CLI_ERROR

    paths = brand_paths(slug)
    out_path = (
        (args.out if args.out.is_absolute() else (REPO_ROOT / args.out))
        if args.out is not None
        else (REPO_ROOT / "tasks" / f"extracted-facts-{slug}.md")
    )
    if out_path.resolve() == paths["verified_facts"].resolve():
        print(
            "ERROR: Refusing to overwrite verified-facts.md directly; write to a staging tasks/ file.",
            file=sys.stderr,
        )
        return EXIT_CLI_ERROR

    try:
        input_files = resolve_input_files(paths["raw_dir"], args.input)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR

    print(
        f"[RUNTIME] script={Path(__file__).name} brand={slug} "
        f"inputs={len(input_files)} out={out_path}"
    )

    try:
        acquire_lock(LOCK_FILE)
    except BlockingIOError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_LOCK_ERROR

    try:
        prefix = re.sub(r"[^A-Z0-9]", "", slug.upper())[:3] or "BRD"
        all_facts: list[CandidateFact] = []
        next_idx = 1
        for fpath in input_files:
            try:
                batch = scan_raw_file(fpath, slug, prefix, next_idx, args.freshness_days)
            except ValueError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return EXIT_INPUT_ERROR
            all_facts.extend(batch)
            next_idx += len(batch)

        if not all_facts:
            print(
                f"ERROR: Zero candidate claims extracted for brand {slug!r} (failing closed).",
                file=sys.stderr,
            )
            return EXIT_INPUT_ERROR

        report_md = render_extracted_markdown(slug, input_files, all_facts)
        atomic_write_text(out_path, report_md)

        flagged_cnt = sum(1 for f in all_facts if f.needs_confirmation)
        sourced_cnt = len(all_facts) - flagged_cnt
        if args.json:
            print(json.dumps({
                "brand": slug,
                "out": str(out_path),
                "total": len(all_facts),
                "sourced": sourced_cnt,
                "needs_confirmation": flagged_cnt,
                "facts": [asdict(f) for f in all_facts],
            }, indent=2))
        else:
            print(
                f"[EXTRACT OK] brand={slug} total={len(all_facts)} sourced={sourced_cnt} "
                f"needs_confirmation={flagged_cnt} out={out_path}"
            )
        return EXIT_OK
    finally:
        release_lock(LOCK_FILE)


if __name__ == "__main__":
    raise SystemExit(main())
