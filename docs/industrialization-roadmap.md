# findjobs industrialization roadmap

This document turns the current tool into an industrial-grade local-first product.
It focuses on safety, reliability, user control, and maintainable platform automation.

## Product north star

findjobs should not be a high-volume auto-apply bot. It should be a supervised job-search operating system:

- users own the account, browser profile, resume, API key, and local database
- every irreversible action has a previewable plan and an auditable record
- automation handles repetitive work, but human decisions stay with the user
- platform adapters fail closed when they cannot verify login, recipient, or submission state

## P0: Safety and trust foundation

- Keep dry-run as a true preview mode: no external submission, no resume upload, no webhook side effect.
- Split modes clearly: `preview`, `assist`, `supervised-live`, and `live`.
- Add an action review queue before live apply/chat: job, score, greeting, risks, and exact target.
- Add local audit logs with redaction: what was generated, what was sent, why, and by which mode.
- Add explicit consent gates for webhook notifications, resume upload, stealth mode, and auto-chat.

## P1: Reliable automation core

- Define a formal adapter contract: search result identity, login state, detail enrichment, submit confirmation, chat identity, and retry semantics.
- Add DOM fixture tests for each platform adapter using saved HTML snapshots.
- Save Playwright traces/screenshots for failed live actions under the local data dir.
- Add platform health checks: selector hit rate, login wall detection, captcha/limit detection, and latest successful apply/chat timestamp.
- Replace ad-hoc sleeps with condition-based waits and diagnostic timeouts.

## P2: State machine and data integrity

- Make application lifecycle explicit: `discovered -> scored -> previewed -> queued -> applying -> applied -> replied -> chatting -> escalated -> closed`.
- Add SQLite migrations and schema versioning.
- Add atomic job claiming so two processes cannot submit the same job.
- Store retry policy separately from terminal state: retryable failures, permanent skips, manual-review items.
- Add export/import for backup: applications, prompts, settings, and audit history.

## P3: LLM safety and quality

- Use structured model outputs for match, greeting, reply, and form answers.
- Validate every generated message before sending: length, unsupported claims, contact info, sensitive commitments, and prompt-injection markers.
- Build a small eval suite with real anonymized JD/chat examples and expected decisions.
- Add provider routing rules: model capability, endpoint/key matching, HTTPS checks, cost ceiling, timeout, retry, and fallback.
- Show evidence to the user: which resume facts supported the generated greeting or reply.

## P4: Product experience

- Build a local GUI around three queues: search results, apply review, recruiter replies.
- Add filters that users can tune without editing YAML: city, salary, blacklist, title keywords, company blacklist, HR activity, and score threshold.
- Add a lightweight CRM view: company, role, status, last action, next action, notes, interview times, and source link.
- Add notification presets with privacy controls: title-only, redacted summary, or full message opt-in.
- Add one-click rollback for drafts and queued actions before they go live.

## P5: Release and operations

- Keep CI blocking on lint, tests, mypy, build, and package checks.
- Add changelog, semantic versioning, signed release artifacts, and upgrade notes.
- Add a `findjobs doctor --privacy` check for file permissions, plaintext webhook, unsafe LLM endpoint, and repo-local data dir.
- Add a `findjobs doctor --platform boss` check that verifies selectors without sending messages.
- Add issue templates for platform selector breakage with trace/screenshot attachment guidance.

## Near-term implementation order

1. Add adapter DOM fixture tests for Boss and generic ATS.
2. Add the review queue and make live mode require explicit approval per batch.
3. Add SQLite migrations and atomic job claiming.
4. Add generated-message validation and eval fixtures.
5. Add GUI or local web dashboard for queues, tracker, and audit logs.
