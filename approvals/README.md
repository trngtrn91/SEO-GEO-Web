# Approvals Gate (`approvals/`)

All high-impact, money-touching, or customer-facing actions fail closed until explicitly approved.

## Actions Requiring Approval
- Merging or deploying `[NON-TRIVIAL]` work to live operations.
- Changing pricing, billing, or user/team permissions (and any money-moving automation).
- Deleting customer or operational data.
- Sending external emails, SMS, or customer-facing messages.

## Required Format (`approvals/pending.md`)
Copy `approvals/pending.md.example` and fill all required `##` sections:
- `## Task` — What is being gated and its spec path.
- `## Done` — Exact files/changes plus blast radius and rollback plan.
- `## Assumed` — Open assumptions or environment dependencies.
- `## Proof` — Real test, typecheck, and artifact outputs (never summaries alone).
- `## Suggested Direction` — Recommended action once approved.
- `## Reply` — Must include `APPROVE` or `CHANGE: <specific instructions>`.

## Triggering the Email Gate (`scripts/send_approval_email.py`)
- Dry-run preview (validates `approvals/pending.md`, sends nothing):
  `python scripts/send_approval_email.py --dry-run`
- Live SMTP send (reads credentials from `APPROVAL_SMTP_HOST`, `APPROVAL_SMTP_PORT`, `APPROVAL_SMTP_USER`, `APPROVAL_SMTP_PASS`, `APPROVAL_EMAIL_FROM`, `APPROVAL_EMAIL_TO`):
  `python scripts/send_approval_email.py --send`
- Without flags: runs `[DRY-RUN]` if zero SMTP env vars are set; fails closed if config is partial; sends if all 6 vars are set.

## Valid Replies (Fail-Closed)
- `APPROVE` — Proceed only with the exact gated action in `approvals/pending.md`.
- `CHANGE: <specific instructions>` — Stop, revise, re-verify on real artifacts, and re-submit `approvals/pending.md`.

> **Current State Note:** Automated reply parsing for approval emails is not built yet; verify and act on `APPROVE` / `CHANGE: ...` replies manually until implemented.
