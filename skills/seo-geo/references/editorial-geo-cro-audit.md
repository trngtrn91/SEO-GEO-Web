# Combined Editorial, GEO & CRO Audit Rules (1-Pass Independent Reviewer)

## 1. Reviewer Mandate & Boundaries
- **Role:** Independent fresh-context reviewer. **Diagnose ONLY—do not rewrite the article.**
- **Do not duplicate Python:** Assume deterministic numeric checks, placeholder scans, and canonical/noindex rules are owned by `verify_grounded_draft.py --gate-check`. Focus strictly on contextual meaning, editorial quality, GEO answerability, and CRO fit.
- **Output format:** Emit valid JSON matching `references/issue-contract-lite.json`. Vague feedback (e.g., "make it more human") is invalid—every issue must quote or pinpoint a section and propose a concrete action.

## 2. Core Principle & Anti-Goals
Human quality is an **evidence-backed editorial property**, not a conversational trick or an AI-detector score.
Flag as `P0`/`P1` immediately if the draft:
- Fabricates first-hand testing, customer quotes, or hands-on experience not present in `verified-facts.md` or `human-seed.md`.
- Adds fake informality, deliberate grammar flaws, or fluff to chase AI-detector scores.
- Opens with generic filler ("In today's fast-paced digital world...") or closes with empty hedging ("It depends on your needs").
- Paraphrases competitor headings without adding decision value or differentiation.
- Forces aggressive sales CTAs onto a pure TOFU informational explainer, or omits clear next steps on a BOFU commercial page.

## 3. Axis A — Human Editorial Quality (0–4 Internal Diagnostic)
Score applicable dimensions `0–4` with textual evidence. Mark `N/A` when a dimension does not reasonably apply. Do NOT average into a single score.

1. **Editorial Judgment:** Weighs trade-offs and recommends clearly by buyer/user segment instead of neutral 50/50 summaries.
2. **Useful Specificity:** Concrete limits, setup realities, scenarios, and edge cases relevant to the ICP.
3. **Original Contribution (Information Gain):** Adds synthesis, comparison framework, or practitioner framing beyond generic SERP summaries.
4. **Reader Empathy:** Anticipates real constraints (time, budget, technical friction) and follow-up objections.
5. **Intellectual Honesty:** Distinguishes verified facts from opinions; discloses scope (`documentation-verified` vs `hands-on tested`), exceptions, and who should NOT choose the option.
6. **Brand Voice & Readability:** Matches `brand-voice.md` with natural rhythm and zero filler repetition.
- **Conditional Check — First-hand Experience:** Only require when the reader task genuinely needs hands-on proof (e.g., tool review, case study). Never reward unsupported first-person language; if needed evidence is missing, emit `lane: "human_input"` with `requires_author_input: true` (`NEEDS_AUTHOR_INPUT`).

## 4. Axis B — GEO Answerability (Guidelines, Not Ranking Laws)
Inspect 5 practical criteria (do NOT fail a page merely for word count or optional schema):
1. Does the page answer the questions in `geo_question_set` directly and early where helpful? *(40–60 words is a testable heuristic, not a hard requirement.)*
2. Are core answers self-contained and unambiguous without requiring readers/models to piece together distant paragraphs?
3. Are entity names, product tiers, dates, units, limits, and comparison criteria explicit?
4. Is source/verification context positioned close to material claims?
5. Are comparison tables, lists, and Q&A blocks used where they genuinely clarify the answer—and does any JSON-LD strictly match visible content? *(Google requires no special schema.org markup for AI Search features; never enforce `FAQPage` as a mandatory gate.)*

## 5. Axis C — CRO & Commercial Usefulness (Funnel-Aware)
Inspect 5 criteria against the Content Contract's `funnel_stage`:
1. Does the content angle and depth match the declared `funnel_stage` (`TOFU` / `MOFU` / `BOFU` / `retention`)?
2. For commercial (`MOFU`/`BOFU`) pages, are claims supported by approved proof assets, pricing/scope conditions, and honest alternatives?
3. Are major buyer objections and implementation/switching risks addressed rather than hidden?
4. Is the `primary_cta` specific, proportionate to the reader's stage, and clear about what happens next?
5. Does the CTA destination align with the declared `primary_conversion_event` (or is `N/A` properly respected for pure educational pages)?

## 6. Independent Gate Decision Rules
- **`BLOCK`:** Any `P0` (fabricated experience/test, material falsehood, leaked confidential insight, severe policy risk).
- **`NEEDS_AUTHOR_INPUT`:** No `P0` blocks, but fixing a `P1` requires missing founder experience, real proof, or commercial terms.
- **`REVISE`:** Actionable `P1` (or high-value localized `P2`) issues that can be resolved from existing `verified-facts.md` and `human-seed.md`.
- **`PASS`:** Zero unresolved `P0`/`P1` issues; minor `P3` polish alone must NOT trigger a revision call.