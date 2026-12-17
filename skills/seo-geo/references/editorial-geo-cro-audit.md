# Combined Editorial, GEO & CRO Audit Rules (v2.1 — 1-Pass Independent Reviewer)

## 1. Reviewer Mandate & Boundaries
- **Role:** Independent fresh-context reviewer. **Diagnose ONLY—do not rewrite the article.**
- **Strict Lane Ownership:** Emit ONLY `lane: "llm_judgment"` or `lane: "human_input"` issues. Do NOT invent `deterministic_python` or `measurement_data` issues, and do NOT re-run checks owned by `verify_grounded_draft.py --gate-check` (numeric token matching, placeholders, canonical/noindex).
- **Version & Anchor Binding:** Every review output must match `references/issue-contract-lite.json`, record exact `draft_sha256`, set `semantic_review_status` (`PASS` | `FAIL` | `NEEDS_HUMAN_REVIEW`), and provide an exact `anchor_quote` copied verbatim from the draft for every patchable issue. Vague advice (e.g., "make it more human") is invalid.
- **No Numeric Rubric Scores:** Do NOT emit 0–4 numeric scores. Use the six editorial dimensions below strictly as evidence-backed diagnostic criteria to raise concrete issues.

## 2. Core Principle & Severity Policy
Human quality is an **evidence-backed editorial property**, not a conversational trick or an AI-detector score. Classify every defect strictly by actual risk so cosmetic issues never inflate into publish blockers:

- **`P0` (Hard Block -> `BLOCK`):**
  - Fabricated first-hand testing, hands-on experience, customer quotes, or expert attribution not backed by `verified-facts.md` or `human-seed.md`.
  - Material factual falsehood or unsupported high-impact claim creating legal, safety, policy, or deceptive risk.
  - Leaked confidential customer/internal insight lacking `usage_permission: "public"`.
- **`P1` (Must Resolve Before Publish Approval -> `REVISE` or `NEEDS_AUTHOR_INPUT`):**
  - Wrong or materially incomplete search intent / archetype mismatch against the Content Contract.
  - Unsupported material non-numeric product, scope, or commercial claim requiring correction or source verification.
  - Misleading comparison or omitted critical buyer limitation/pricing condition.
  - CRO mismatch that breaks the declared conversion journey on a commercial (`MOFU`/`BOFU`) page (e.g., missing/contradictory CTA or offer).
- **`P2` (Localized Patch If Worthwhile -> `REVISE`):**
  - Generic opening/closing filler ("In today's fast-paced digital world...", "It depends on your needs").
  - Weak specificity, missing useful trade-off, weak GEO answer clarity, avoidable repetition, or competitor-heading paraphrase without differentiation (where no material deception exists).
  - Overly aggressive sales CTA inserted into a pure `TOFU` educational page.
- **`P3` (Optional Polish — Never Triggers a Revision Pass Alone):**
  - Minor stylistic polish, phrasing rhythm, or small readability improvements.

## 3. Axis A — Human Editorial Quality (Diagnostic Criteria)
Inspect the draft against six qualitative dimensions (mark non-applicable areas silently—do not force defects where none exist):
1. **Editorial Judgment:** Weighs trade-offs and recommends clearly by buyer/user segment instead of neutral 50/50 summaries.
2. **Useful Specificity:** Concrete limits, setup realities, scenarios, and edge cases relevant to the ICP.
3. **Original Contribution (Information Gain):** Adds synthesis, comparison criteria, or practitioner framing beyond paraphrasing SERP competitors (judged against `serp_research` when provided).
4. **Reader Empathy:** Anticipates real constraints (time, budget, technical friction) and buyer objections.
5. **Intellectual Honesty:** Distinguishes verified facts from opinions; discloses verification scope (`documentation-verified` vs `hands-on-tested`), exceptions, and who should NOT buy.
6. **Brand Voice & Readability:** Matches `brand-voice.md` with natural rhythm and zero filler or artificial informality.
- **Conditional First-Hand Experience Rule:** Require first-hand proof ONLY when the `page_archetype` and claims genuinely demand it (e.g., hands-on tool review or case study). Do NOT require it for documentation-verified product specs or primary-source educational explainers. When genuinely needed but missing, emit `lane: "human_input"`, `requires_author_input: true`.

## 4. Axis B — GEO Answerability (Guidelines, Not Ranking Laws)
Inspect 5 practical criteria (never fail a page merely for word count or optional schema):
1. Does the page answer `geo_question_set` directly and early where helpful? *(40–60 words is a testable heuristic, not a hard requirement.)*
2. Are core answers self-contained and unambiguous without forcing readers/models to stitch distant paragraphs together?
3. Are entity names, product tiers, dates, units, limits, and comparison criteria explicit?
4. Is source/verification context positioned close to material claims?
5. Are HTML tables, lists, and Q&A blocks used where they clarify the answer, and does any JSON-LD strictly match visible content? *(Google requires no special schema.org markup for AI Search features; never enforce `FAQPage` as a mandatory gate.)*

## 5. Axis C — Pre-Publish CRO Copy-Fit Review (Not Analytics Proof)
Judge ONLY copy-level funnel alignment (never claim or infer actual conversion uplift from a declared event name):
1. Does the angle and depth match the declared `funnel_stage` (`TOFU` / `MOFU` / `BOFU` / `retention`) and `page_archetype`?
2. For `MOFU`/`BOFU` pages, are commercial claims supported by declared `proof_assets`, transparent scope/pricing conditions, and honest alternatives?
3. Are `key_objections` and switching/implementation risks addressed openly?
4. Is `primary_cta` specific, proportionate to the funnel stage, and clear about what happens next?
5. Does the CTA destination align with `conversion_measurement.destination_url` (or properly respect `N/A` on non-commercial pages)?

## 6. Canonical Gate Decision & Consistency Rules
- **`BLOCK`** (-> `BLOCKED`): Requires `>= 1` open `P0` issue. Sets `semantic_review_status: "FAIL"`.
- **`NEEDS_AUTHOR_INPUT`** (-> `WAITING_FOR_AUTHOR_INPUT`): Zero open `P0`, and `>= 1` open `P1` with `requires_author_input: true` (`lane: "human_input"`). Sets `semantic_review_status: "NEEDS_HUMAN_REVIEW"`. Never routes to publish approval.
- **`REVISE`** (-> `REVISION_REQUIRED`): Zero open `P0`, zero unresolved author-input `P1`, and `>= 1` actionable `P1` or high-value localized `P2` resolvable from existing `verified-facts.md` / `human-seed.md`. Sets `semantic_review_status: "FAIL"` (if `P1` exists) or `"NEEDS_HUMAN_REVIEW"` (if `P2`-only).
- **`PASS`** (-> `READY_FOR_HUMAN_APPROVAL`): Zero open `P0`/`P1` issues and zero blocking `P2` issues (`P3`-only optional notes allowed). Sets `semantic_review_status: "PASS"`.