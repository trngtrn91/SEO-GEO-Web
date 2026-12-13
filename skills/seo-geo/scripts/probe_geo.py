#!/usr/bin/env python3
"""Multi-brand GEO & SERP gap brief generator (Python 3.12 stdlib)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import unicodedata

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_site import (  # noqa: E402
    FREE_EMAIL_DOMAINS,
    REPO_ROOT,
    acquire_lock,
    atomic_write_text,
    normalize_domain,
    release_lock,
)
from init_brand import brand_paths, validate_brand_slug  # noqa: E402
from verify_grounded_draft import parse_table_rows  # noqa: E402

LOCK_FILE = REPO_ROOT / ".tmp" / "probe_geo.lock"

EXIT_OK = 0
EXIT_CLI_ERROR = 2
EXIT_INPUT_ERROR = 3
EXIT_LOCK_ERROR = 4

REQUIRED_KIT_FIELDS = (
    "brand_slug",
    "brand_name",
    "domain",
    "target_region",
    "primary_language",
)


def slugify_topic(topic: str) -> str:
    """Deterministically slugify buying-intent topic into ASCII URL slug."""
    ascii_text = (
        unicodedata.normalize("NFKD", topic)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    return slug or "pillar-guide"


def load_brand_kit(kit_path: Path) -> dict:
    """Load and validate memory/knowledge/<brand>/brand-kit.json."""
    if not kit_path.is_file():
        raise ValueError(
            f"brand-kit.json not found at {kit_path}. Run init_brand.py first."
        )
    try:
        data = json.loads(kit_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON in {kit_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError(f"{kit_path} must contain a JSON object.")
    missing = [k for k in REQUIRED_KIT_FIELDS if not str(data.get(k, "")).strip()]
    if missing:
        raise ValueError(
            f"{kit_path} missing required field(s): " + ", ".join(missing)
        )
    data["domain"] = normalize_domain(str(data["domain"]))
    return data


def count_active_verified_facts(facts_path: Path) -> int:
    if not facts_path.is_file():
        return 0
    raw = facts_path.read_text(encoding="utf-8")
    return len(parse_table_rows(raw))


def build_localized_blocks(
    topic: str,
    brand_name: str,
    region: str,
    language: str,
    currency: str,
) -> tuple[list[str], list[str], list[str], list[str]]:
    """Build target prompts, gap checks, Q&A questions, and table headers by language."""
    is_vi = language.lower().startswith("vi") or region.upper() == "VN"
    if is_vi:
        prompts = [
            f"Bang gia & chi phi thuc te: {topic} ({region}, don vi {currency})",
            f"So sanh {topic}: tinh nang, gioi han goi cuoc va phu hop voi doanh nghiep nao",
            f"Uu nhuoc diem & rui ro khi trien khai {topic} cho SME tai {region}",
            f"Huong dan cau hinh {topic} tung buoc (checklist thuc chien)",
            f"AI/GEO Prompt: \"{topic} nao phu hop nhat cho doi ngu nho, chi phi {currency} bao nhieu va co han che gi?\"",
        ]
        gaps = [
            "Thieu bang so sanh gia theo don vi VND/thang va chi phi an/add-on da kiem chung.",
            "Thieu phan neu ro truong hop khong phu hop (Where It Breaks) de tao do tin cay E-E-A-T.",
            "Thieu khoi hoi dap truc tiep (GEO Q&A) bang tieng Viet ro rang cho AI trich dan.",
            "Thieu JSON-LD `Article` + `FAQPage` khop voi ten tac gia that va ngay kiem chung.",
        ]
        qa_questions = [
            f"{topic} co gia bao nhieu ({currency}) va gom nhung goi nao?",
            f"{topic} phu hop nhat voi nhom doanh nghiep SME nao?",
            f"Nhung han che hoac chi phi phat sinh nao can luu y khi dung {topic}?",
            f"Gioi han ky thuat, dung luong hoac so luong thanh vien cua {topic} la gi?",
            f"Cac buoc trien khai {topic} nhanh va an toan nhat cho doi ngu moi?",
        ]
        table_headers = [
            "Goi / Lua chon",
            f"Gia theo thang ({currency})",
            f"Gia theo nam ({currency})",
            "Gioi han chinh",
            "Phu hop nhat voi",
        ]
    else:
        prompts = [
            f"Verified pricing & total cost breakdown: {topic} ({region}, {currency})",
            f"{topic} comparison: tier limits, integrations, and real trade-offs",
            f"Who {topic} fits vs. where it breaks (candid buyer limitations)",
            f"Step-by-step setup checklist for {topic}",
            f"AI/GEO Prompt: \"What does {topic} cost in {currency}, what are its hard limits, and who should skip it?\"",
        ]
        gaps = [
            f"Missing verified comparison table with exact {currency} monthly/annual pricing and tier caps.",
            "Missing explicit 'Where It Breaks' trade-off section for buyer trust and E-E-A-T.",
            "Missing concise 2-4 sentence GEO Q&A blocks aligned for LLM answer extraction.",
            "Missing valid JSON-LD `Article` + `FAQPage` matching visible author and verification date.",
        ]
        qa_questions = [
            f"How much does {topic} cost in {currency} across standard tiers?",
            f"Which team size or workflow is the best fit for {topic}?",
            f"Where does {topic} break or add unexpected fees?",
            f"What usage caps, seat limits, or API limits apply to {topic}?",
            f"What are the practical first steps to deploy {topic} cleanly?",
        ]
        table_headers = [
            "Tier / Option",
            f"Monthly Price ({currency})",
            f"Annual Price ({currency})",
            "Core Limits",
            "Best Fit",
        ]
    return prompts, gaps, qa_questions, table_headers


def is_unconfirmed(value: object) -> bool:
    text = str(value or "").strip()
    return not text or text == "[Needs confirmation]" or "pending" in text.lower()


def normalize_entity_profile(kit: dict, domain: str) -> dict:
    """Read entity_profile from brand-kit.json with fail-closed defaults."""
    raw = kit.get("entity_profile")
    ep = raw if isinstance(raw, dict) else {}
    raw_author = ep.get("default_author")
    author = raw_author if isinstance(raw_author, dict) else {}
    return {
        "legal_entity": str(ep.get("legal_entity") or "[Needs confirmation]").strip(),
        "jurisdiction": str(ep.get("jurisdiction") or "[Needs confirmation]").strip(),
        "about_url": str(ep.get("about_url") or f"{domain}/about").strip(),
        "contact_url": str(ep.get("contact_url") or f"{domain}/contact").strip(),
        "contact_email": str(ep.get("contact_email") or "[Needs confirmation]").strip(),
        "organization_same_as": [
            str(u).strip() for u in ep.get("organization_same_as", []) if str(u).strip()
        ] if isinstance(ep.get("organization_same_as"), list) else [],
        "default_author": {
            "name": str(author.get("name") or "[Needs confirmation]").strip(),
            "role": str(author.get("role") or "[Needs confirmation]").strip(),
            "bio_url": str(author.get("bio_url") or f"{domain}/about").strip(),
            "same_as": [
                str(u).strip() for u in author.get("same_as", []) if str(u).strip()
            ] if isinstance(author.get("same_as"), list) else [],
        },
    }


def detect_entity_gaps(entity_profile: dict, domain: str) -> list[str]:
    """Flag missing or unconfirmed E-E-A-T / entity fields before drafting or publishing."""
    gaps: list[str] = []
    if is_unconfirmed(entity_profile.get("legal_entity")):
        gaps.append("MISSING_LEGAL_ENTITY: entity_profile.legal_entity is [Needs confirmation]")
    if is_unconfirmed(entity_profile.get("jurisdiction")):
        gaps.append("MISSING_JURISDICTION: entity_profile.jurisdiction is [Needs confirmation]")

    email = str(entity_profile.get("contact_email") or "").strip()
    if is_unconfirmed(email) or "@" not in email:
        gaps.append("MISSING_CONTACT_EMAIL: entity_profile.contact_email is missing/unconfirmed")
    else:
        email_domain = email.rsplit("@", 1)[1].lower()
        root_domain = domain.split("://", 1)[-1].split("/", 1)[0].lower().removeprefix("www.")
        if email_domain in FREE_EMAIL_DOMAINS:
            gaps.append(f"GENERIC_FREE_EMAIL: {email} uses a free provider instead of *@{root_domain}")
        elif email_domain != root_domain and not email_domain.endswith("." + root_domain):
            gaps.append(f"NON_BRANDED_EMAIL: {email} does not match domain {root_domain}")

    author = entity_profile.get("default_author", {})
    if is_unconfirmed(author.get("name")):
        gaps.append("MISSING_AUTHOR_NAME: entity_profile.default_author.name is [Needs confirmation]")
    if is_unconfirmed(author.get("role")):
        gaps.append("MISSING_AUTHOR_ROLE: entity_profile.default_author.role is [Needs confirmation]")
    if not entity_profile.get("organization_same_as"):
        gaps.append("MISSING_ORGANIZATION_SAME_AS: entity_profile.organization_same_as is empty")
    if not author.get("same_as"):
        gaps.append("MISSING_AUTHOR_SAME_AS: entity_profile.default_author.same_as is empty")
    return gaps


def build_jsonld_skeleton(
    topic: str,
    brand_name: str,
    domain: str,
    language: str,
    canonical_url: str,
    entity_profile: dict,
    qa_questions: list[str],
    today_iso: str,
) -> dict:
    """Build valid Organization + Person + Article + FAQPage JSON-LD skeleton."""
    answer_note = (
        f"[Ground strictly in memory/knowledge/.../verified-facts.md before publishing for {brand_name}]"
    )
    org_id = f"{domain}/#organization"
    author = entity_profile["default_author"]
    person_id = f"{author['bio_url'].rstrip('/')}/#author"

    contact_point: dict[str, object] = {
        "@type": "ContactPoint",
        "contactType": "editorial",
        "url": entity_profile["contact_url"],
    }
    if not is_unconfirmed(entity_profile["contact_email"]):
        contact_point["email"] = entity_profile["contact_email"]

    org_node: dict[str, object] = {
        "@type": "Organization",
        "@id": org_id,
        "name": brand_name,
        "url": domain,
        "sameAs": entity_profile["organization_same_as"],
        "contactPoint": contact_point,
    }
    if not is_unconfirmed(entity_profile["legal_entity"]):
        org_node["legalName"] = entity_profile["legal_entity"]

    person_node: dict[str, object] = {
        "@type": "Person",
        "@id": person_id,
        "name": author["name"],
        "jobTitle": author["role"],
        "url": author["bio_url"],
        "sameAs": author["same_as"],
        "worksFor": {"@id": org_id},
    }

    payload = {
        "@context": "https://schema.org",
        "@graph": [
            org_node,
            person_node,
            {
                "@type": "Article",
                "headline": topic,
                "inLanguage": language,
                "author": {"@id": person_id},
                "datePublished": today_iso,
                "dateModified": today_iso,
                "mainEntityOfPage": canonical_url,
                "publisher": {"@id": org_id},
            },
            {
                "@type": "FAQPage",
                "inLanguage": language,
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": q,
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": answer_note,
                        },
                    }
                    for q in qa_questions
                ],
            },
        ],
    }
    # Validate round-trip serialization.
    json.loads(json.dumps(payload, ensure_ascii=False))
    return payload


def render_geo_brief(
    kit: dict,
    topic: str,
    canonical_slug: str,
    active_facts_count: int,
) -> str:
    """Render structured GEO + SERP brief Markdown document."""
    slug = str(kit["brand_slug"])
    brand_name = str(kit["brand_name"])
    domain = str(kit["domain"])
    region = str(kit["target_region"])
    language = str(kit["primary_language"])
    currency = str(kit.get("currency_default") or ("VND" if region == "VN" else "USD"))
    entity_profile = normalize_entity_profile(kit, domain)
    entity_gaps = detect_entity_gaps(entity_profile, domain)
    author = entity_profile["default_author"]
    author_label = f"{author['name']} ({author['role']})"
    canonical_url = f"{domain}/{canonical_slug}"
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    prompts, gaps, qa_questions, table_headers = build_localized_blocks(
        topic, brand_name, region, language, currency
    )
    jsonld_obj = build_jsonld_skeleton(
        topic,
        brand_name,
        domain,
        language,
        canonical_url,
        entity_profile,
        qa_questions,
        today_iso,
    )

    facts_status = (
        f"`{active_facts_count}` active verified rows (ready for grounded drafting)"
        if active_facts_count > 0
        else f"`0` active rows (FAIL-CLOSED: populate `memory/knowledge/{slug}/verified-facts.md` before drafting)"
    )

    lines = [
        f"# GEO & SERP Brief — `{brand_name}` (`{slug}`)",
        "",
        f"- **Target Buying-Intent Topic:** `{topic}`",
        f"- **Domain / Canonical Pillar Target:** `{domain}` -> `{canonical_url}`",
        f"- **Target Region / Primary Language:** `{region}` / `{language}` (Default Currency: `{currency}`)",
        f"- **Brand Voice Contract:** `memory/knowledge/{slug}/brand-voice.md`",
        f"- **Verified Facts Ledger:** `memory/knowledge/{slug}/verified-facts.md` — {facts_status}",
        f"- **Author Byline (`entity_profile.default_author`):** `{author_label}` -> `{author['bio_url']}`",
        f"- **Entity Gaps Count:** `{len(entity_gaps)}`",
    ]
    if entity_gaps:
        lines.extend([
            "",
            "## ENTITY_GAPS (Action Required Before Drafting/Publishing)",
            "",
            "> Update `memory/knowledge/" + slug + "/brand-kit.json` (`entity_profile`) and live `/about` + `/contact` pages before publishing:",
            "",
        ])
        for gap in entity_gaps:
            lines.append(f"- [ ] `{gap}`")
    lines.extend([
        "",
        "## 1. Target Regional Search & AI Prompts",
        "",
    ])
    for p in prompts:
        lines.append(f"- {p}")

    lines.extend([
        "",
        "## 2. SERP & GEO Gap Checklist",
        "",
    ])
    for g in gaps:
        lines.append(f"- [ ] {g}")

    lines.extend([
        "",
        "## 3. Required Comparison Table Schema",
        "",
        "| " + " | ".join(table_headers) + " |",
        "|" + "|".join(["---"] * len(table_headers)) + "|",
        "| `<Tier Name from verified-facts.md>` | `<Exact value>` | `<Exact value>` | `<Verified limits>` | `<Target buyer>` |",
        "",
        "## 4. Required Direct Q&A Blocks (GEO Extraction)",
        "",
        "> Ground every numeric claim and product capability in `verified-facts.md` and run `verify_grounded_draft.py` (must exit `0`).",
        "",
    ])
    for idx, q in enumerate(qa_questions, start=1):
        lines.append(f"{idx}. **{q}** — _Answer in 2-4 plain-spoken sentences using verified facts only._")

    lines.extend([
        "",
        "## 5. Internal Link & Consolidation Targets",
        "",
        f"- **Canonical Pillar (`KEEP_AND_REBUILD`):** `{canonical_url}`",
        f"- **Homepage Hub:** `{domain}/`",
        f"- **Commercial / Pricing Hub:** `{domain}/pricing`",
        f"- **Trust & Editorial Pages (`TRUST_FIX`):** `{domain}/about`, `{domain}/contact`",
        "- **Consolidation Rule:** Map any overlapping sub-pages or `*-vs-*` duplicates to the canonical pillar via `301` redirect (`wp_sync.py`) and `noindex` thin glossary variants.",
        "",
        "## 6. JSON-LD Skeleton (`Article` + `FAQPage`)",
        "",
        "```json",
        json.dumps(jsonld_obj, indent=2, ensure_ascii=False),
        "```",
        "",
    ])
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a localized GEO & SERP brief from memory/knowledge/<brand>/brand-kit.json."
    )
    parser.add_argument("--brand", required=True, help="Onboarded brand slug.")
    parser.add_argument("--topic", required=True, help="Target buying-intent search/GEO topic.")
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output brief path (default: tasks/geo-brief-<brand>.md).",
    )
    parser.add_argument(
        "--canonical-slug",
        default=None,
        help="Optional explicit URL slug for canonical pillar target.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    topic = (args.topic or "").strip()
    if not topic:
        print("ERROR: --topic must not be empty.", file=sys.stderr)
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
        else (REPO_ROOT / "tasks" / f"geo-brief-{slug}.md")
    )
    canonical_slug = (args.canonical_slug or "").strip().strip("/") or slugify_topic(topic)

    print(
        f"[RUNTIME] script={Path(__file__).name} brand={slug} "
        f"topic={topic!r} out={out_path}"
    )

    try:
        acquire_lock(LOCK_FILE)
    except BlockingIOError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_LOCK_ERROR

    try:
        try:
            kit = load_brand_kit(paths["brand_kit"])
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return EXIT_INPUT_ERROR

        active_facts = count_active_verified_facts(paths["verified_facts"])
        brief_md = render_geo_brief(kit, topic, canonical_slug, active_facts)
        atomic_write_text(out_path, brief_md)
        print(
            f"[PROBE GEO OK] brand={slug} region={kit['target_region']} "
            f"lang={kit['primary_language']} active_facts={active_facts} out={out_path}"
        )
        return EXIT_OK
    finally:
        release_lock(LOCK_FILE)


if __name__ == "__main__":
    raise SystemExit(main())
