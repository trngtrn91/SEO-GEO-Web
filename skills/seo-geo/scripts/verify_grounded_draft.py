#!/usr/bin/env python3
"""Fail-closed deterministic verifier for grounded SEO & GEO drafts."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re
import sys

REPO_ROOT = Path(__file__).resolve().parents[3]

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_CLI_ERROR = 2
EXIT_INPUT_ERROR = 3

URL_RE = re.compile(r"https?://[^\s)>\"]+")
ISO_DATE_RE = re.compile(r"\b(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b")
HEADING_RE = re.compile(r"^#{1,6}\s+")
ORDERED_LIST_RE = re.compile(r"^\s*\d+\.\s+")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

# Combined typed numeric pattern so currency/percent/sample_size/multiplier never double-match bare numbers.
TYPED_NUMBER_RE = re.compile(
    r"(?P<sample_size>\bn\s*=\s*\d[\d,]*)"
    r"|(?P<currency>(?:USD\s*|\$)\s*\d[\d,]*(?:\.\d+)?)"
    r"|(?P<percent>\d[\d,]*(?:\.\d+)?\s*%)"
    r"|(?P<multiplier>\b\d[\d,]*(?:\.\d+)?x\b)"
    r"|(?P<number>\b\d[\d,]*(?:\.\d+)?\+?)",
    re.IGNORECASE,
)

PLACEHOLDER_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\[Your\s+[^\]]{1,60}\]", re.IGNORECASE),
    re.compile(r"\[Insert\s+[^\]]{1,60}\]", re.IGNORECASE),
    re.compile(
        r"\[(?:Company|Blog|Site|Website|Author|Email|Date|Brand|Product)\s*[^\]]{0,40}\]",
        re.IGNORECASE,
    ),
    re.compile(r"\[Needs\s+confirmation\]", re.IGNORECASE),
    re.compile(r"\{\{[^{}]{1,60}\}\}"),
    re.compile(r"\b(?:TBD|TODO)\b"),
    re.compile(r"\blorem\s+ipsum\b", re.IGNORECASE),
]

TEMPLATE_ROW_RE = re.compile(r"<[^>\n]{2,}>|\b(?:TBD|TODO|EXAMPLE-)\b|\[Needs\s+confirmation\]", re.IGNORECASE)


@dataclass(frozen=True)
class NumericToken:
    kind: str  # percent | currency | sample_size | multiplier | number
    canonical: str
    raw: str


@dataclass(frozen=True)
class VerifiedEntry:
    source_file: str
    fact_id: str
    key: str
    text: str
    tokens: tuple[NumericToken, ...]


def normalize_key(raw: str) -> str:
    cleaned = re.sub(r"[*_`]+", "", raw).strip().lower()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def normalize_token(kind: str, raw: str) -> NumericToken:
    compact = re.sub(r"\s+", "", raw).replace(",", "")
    if kind == "sample_size":
        return NumericToken(kind, "n=" + compact.lower().lstrip("n="), raw)
    if kind == "currency":
        if compact.upper().startswith("USD"):
            return NumericToken(kind, "USD" + compact[3:], raw)
        return NumericToken(kind, compact, raw)
    if kind == "multiplier":
        return NumericToken(kind, compact.lower(), raw)
    return NumericToken(kind, compact, raw)


def preprocess_for_numbers(text: str) -> str:
    cleaned = URL_RE.sub(" ", text)
    cleaned = ISO_DATE_RE.sub(" ", cleaned)
    return cleaned


def extract_typed_tokens(text: str) -> list[NumericToken]:
    prepared = preprocess_for_numbers(text)
    tokens: list[NumericToken] = []
    for match in TYPED_NUMBER_RE.finditer(prepared):
        kind = match.lastgroup
        if kind:
            tokens.append(normalize_token(kind, match.group(kind)))
    return tokens


def strip_html_comments(raw_text: str) -> str:
    return HTML_COMMENT_RE.sub("", raw_text)


def is_valid_iso_date(value: str) -> bool:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return False
    try:
        datetime.strptime(value.strip(), "%Y-%m-%d")
        return True
    except ValueError:
        return False


def parse_table_rows(raw_text: str) -> list[tuple[int, list[str]]]:
    """Return active markdown table data rows outside code fences and HTML comments."""
    text = strip_html_comments(raw_text.replace("\r\n", "\n"))
    rows: list[tuple[int, list[str]]] = []
    in_fence = False
    header_seen = False

    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not stripped.startswith("|") or stripped.count("|") < 2:
            header_seen = False
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if cells and all(bool(c) and re.fullmatch(r":?-{2,}:?", c) for c in cells):
            header_seen = True
            continue
        if not header_seen and any(
            h in cells[0].lower() for h in ("fact id", "id", "metric", "category", "key")
        ):
            continue
        if any(TEMPLATE_ROW_RE.search(cell) for cell in cells):
            continue
        rows.append((lineno, cells))
    return rows


def parse_verified_facts_file(path: Path) -> list[VerifiedEntry]:
    if not path.is_file():
        raise ValueError(f"Verified facts file not found: {path}")
    raw = path.read_text(encoding="utf-8")
    if not raw.strip():
        raise ValueError(f"Verified facts file is empty: {path}")

    entries: list[VerifiedEntry] = []
    for lineno, cells in parse_table_rows(raw):
        if len(cells) < 5:
            raise ValueError(
                f"{path}:{lineno}: Expected >=5 table columns "
                "(Fact ID | Category / Key | Verified Claim | Source | Verified Date)."
            )
        fact_id, category_key, claim_val, source, verified_date = cells[:5]
        if not fact_id or not category_key or not claim_val:
            raise ValueError(f"{path}:{lineno}: Fact ID, Category/Key, and Claim must be non-empty.")
        if not source or source.lower() in ("none", "n/a", "-"):
            raise ValueError(f"{path}:{lineno}: Missing concrete Source for fact {fact_id!r}.")
        if not is_valid_iso_date(verified_date):
            raise ValueError(
                f"{path}:{lineno}: Invalid Verified Date {verified_date!r} (expected YYYY-MM-DD)."
            )
        tokens = tuple(extract_typed_tokens(f"{category_key} {claim_val}"))
        entries.append(
            VerifiedEntry(
                source_file=str(path),
                fact_id=fact_id,
                key=normalize_key(category_key),
                text=claim_val,
                tokens=tokens,
            )
        )
    if not entries:
        raise ValueError(f"No active verified facts found in {path} (failing closed).")
    return entries


def parse_extra_verified_file(path: Path) -> list[VerifiedEntry]:
    if not path.is_file():
        raise ValueError(f"Extra verified file not found: {path}")
    raw = strip_html_comments(path.read_text(encoding="utf-8").replace("\r\n", "\n"))
    if not raw.strip():
        raise ValueError(f"Extra verified file is empty: {path}")

    entries: list[VerifiedEntry] = []
    for _, cells in parse_table_rows(raw):
        if len(cells) >= 3:
            key = normalize_key(cells[1] if len(cells) >= 4 else cells[0])
            val_text = " ".join(cells[1:3])
            entries.append(
                VerifiedEntry(
                    source_file=str(path),
                    fact_id=cells[0],
                    key=key,
                    text=val_text,
                    tokens=tuple(extract_typed_tokens(val_text)),
                )
            )

    in_fence = False
    for lineno, line in enumerate(raw.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or stripped.startswith("|"):
            continue
        m = re.match(r"^[-*]\s+\*\*([^:*]+)\s*:?\*\*\s*:?\s*(.+)$", stripped)
        if not m:
            m = re.match(r"^[-*]\s+([^:]{2,50}):\s+(.+)$", stripped)
        if m:
            key = normalize_key(m.group(1))
            val = m.group(2).strip()
            if TEMPLATE_ROW_RE.search(val):
                continue
            tokens = tuple(extract_typed_tokens(val))
            if tokens:
                entries.append(
                    VerifiedEntry(
                        source_file=str(path),
                        fact_id=f"line-{lineno}",
                        key=key,
                        text=val,
                        tokens=tokens,
                    )
                )
    return entries


def find_contradictions(entries: list[VerifiedEntry]) -> list[dict]:
    per_entry_by_key_kind: dict[tuple[str, str], dict[str, set[str]]] = {}
    for entry in entries:
        if not entry.key or len(entry.key) < 3:
            continue
        entry_ref = f"{entry.source_file} ({entry.fact_id})"
        for tok in entry.tokens:
            per_entry = per_entry_by_key_kind.setdefault((entry.key, tok.kind), {})
            per_entry.setdefault(entry_ref, set()).add(tok.canonical)

    contradictions: list[dict] = []
    for (key, kind), per_entry in per_entry_by_key_kind.items():
        if len(per_entry) < 2:
            continue
        if len({frozenset(vals) for vals in per_entry.values()}) <= 1:
            continue
        val_map: dict[str, list[str]] = {}
        for ref, vals in per_entry.items():
            for val in vals:
                val_map.setdefault(val, []).append(ref)
        contradictions.append(
            {
                "type": "verified_corpus_contradiction",
                "key": key,
                "numeric_kind": kind,
                "values": {k: sorted(set(v)) for k, v in val_map.items()},
            }
        )
    return contradictions


def verify_draft(
    draft_path: Path, verified_entries: list[VerifiedEntry]
) -> dict:
    if not draft_path.is_file():
        raise ValueError(f"Draft file not found: {draft_path}")
    raw_draft = draft_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not raw_draft.strip():
        raise ValueError(f"Draft file is empty: {draft_path}")

    verified_token_set = {
        (tok.kind, tok.canonical)
        for entry in verified_entries
        for tok in entry.tokens
    }
    key_tokens_by_kind: dict[str, dict[str, set[str]]] = {}
    for entry in verified_entries:
        if entry.key and len(entry.key) >= 4 and entry.tokens:
            kind_map = key_tokens_by_kind.setdefault(entry.key, {})
            for tok in entry.tokens:
                kind_map.setdefault(tok.kind, set()).add(tok.canonical)

    corpus_contradictions = find_contradictions(verified_entries)
    ungrounded: list[dict] = []
    draft_contradictions: list[dict] = []
    placeholders: list[dict] = []

    cleaned_draft = strip_html_comments(raw_draft)
    in_fence = False
    fence_is_json = False
    total_claims_checked = 0

    for lineno, line in enumerate(cleaned_draft.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("```"):
            if not in_fence:
                lang = stripped[3:].strip().lower()
                fence_is_json = lang in ("json", "jsonld", "application/ld+json")
                in_fence = True
            else:
                in_fence = False
                fence_is_json = False
            continue
        if in_fence and not fence_is_json:
            continue

        for pat in PLACEHOLDER_PATTERNS:
            for match in pat.finditer(line):
                placeholders.append(
                    {"line": lineno, "match": match.group(0), "snippet": stripped[:120]}
                )

        analysis_line = HEADING_RE.sub("", line)
        analysis_line = ORDERED_LIST_RE.sub("", analysis_line)
        tokens = extract_typed_tokens(analysis_line)
        if not tokens:
            continue

        lower_line = re.sub(r"\s+", " ", analysis_line.lower())
        for tok in tokens:
            total_claims_checked += 1
            if (tok.kind, tok.canonical) not in verified_token_set:
                ungrounded.append(
                    {
                        "line": lineno,
                        "kind": tok.kind,
                        "value": tok.canonical,
                        "raw": tok.raw,
                        "snippet": stripped[:140],
                    }
                )
            for key, kind_map in key_tokens_by_kind.items():
                if re.search(r"(?<![a-z0-9])" + re.escape(key) + r"(?![a-z0-9])", lower_line):
                    expected = kind_map.get(tok.kind)
                    if expected and tok.canonical not in expected:
                        draft_contradictions.append(
                            {
                                "type": "draft_vs_verified_contradiction",
                                "line": lineno,
                                "key": key,
                                "numeric_kind": tok.kind,
                                "draft_value": tok.canonical,
                                "verified_values": sorted(expected),
                                "snippet": stripped[:140],
                            }
                        )

    all_contradictions = corpus_contradictions + draft_contradictions
    passed = not (ungrounded or all_contradictions or placeholders)
    return {
        "status": "PASS" if passed else "FAIL",
        "draft": str(draft_path),
        "verified_entries_count": len(verified_entries),
        "claims_checked": total_claims_checked,
        "ungrounded_claims": ungrounded,
        "contradictions": all_contradictions,
        "placeholders": placeholders,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic fail-closed verifier for grounded SEO & GEO drafts."
    )
    parser.add_argument("--draft", required=True, type=Path, help="Markdown draft path.")
    parser.add_argument("--facts", required=True, type=Path, help="Primary verified-facts.md path.")
    parser.add_argument(
        "--extra-verified",
        action="append",
        type=Path,
        default=[],
        help="Additional verified knowledge files to cross-check for contradictions.",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON output.")
    return parser


def resolve_path(p: Path) -> Path:
    return p if p.is_absolute() else (Path.cwd() / p)


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    draft_path = resolve_path(args.draft)
    facts_path = resolve_path(args.facts)
    extra_paths = [resolve_path(p) for p in args.extra_verified]

    try:
        verified_entries = parse_verified_facts_file(facts_path)
        for ep in extra_paths:
            verified_entries.extend(parse_extra_verified_file(ep))
        result = verify_draft(draft_path, verified_entries)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"[{result['status']}] draft={draft_path.name} "
            f"verified_facts={result['verified_entries_count']} "
            f"claims_checked={result['claims_checked']} "
            f"ungrounded={len(result['ungrounded_claims'])} "
            f"contradictions={len(result['contradictions'])} "
            f"placeholders={len(result['placeholders'])}"
        )
        for item in result["ungrounded_claims"]:
            print(
                f"  UNGROUNDED line {item['line']} ({item['kind']}): {item['value']} "
                f"| {item['snippet']}",
                file=sys.stderr,
            )
        for item in result["contradictions"]:
            print(f"  CONTRADICTION: {json.dumps(item)}", file=sys.stderr)
        for item in result["placeholders"]:
            print(
                f"  PLACEHOLDER line {item['line']}: {item['match']} | {item['snippet']}",
                file=sys.stderr,
            )

    return EXIT_PASS if result["status"] == "PASS" else EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
