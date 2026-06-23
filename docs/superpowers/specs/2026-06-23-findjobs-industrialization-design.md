# findjobs Industrialization Design

Date: 2026-06-23

## Goal

Turn findjobs from a useful local automation script into a safer, inspectable,
and releasable local-first product for job discovery, application drafting,
supervised submission, recruiter reply handling, and post-application tracking.

## Non-Negotiables

- Preview and assist modes must never call external side-effect methods:
  `adapter.apply`, `adapter.send_message`, `notify`, or resume upload.
- Live submission must be separated from draft generation by an explicit local
  review action.
- Every external action needs a redacted audit event.
- Tracker writes must go through explicit state helpers so the SQLite indexed
  status and JSON payload do not drift.
- Generated outbound text must pass deterministic validation before it can be
  sent or queued for sending.
- The dashboard is a local review surface first, not a remote control center for
  live browser automation.

## Phased Architecture

### P0 Safety And Trust

Introduce explicit run modes:

- `preview`: discover, score, draft, and enqueue review actions only.
- `assist`: same safety boundary as preview, reserved for richer local review.
- `supervised-live`: submit only a previously approved review action whose
  payload hash still matches the current draft.
- `live`: fully automated actions only when `consent.live_actions` is true.

`dry_run` remains a compatibility input. `dry_run=true` maps to `preview`, and
`--no-dry-run` maps to `supervised-live`, not unconditional submission.

### P1 Reliable Automation Core

Adapters expose contracts, selector probes, health checks, and diagnostics.
Failure artifacts are captured only after live failures, never during preview.
DOM fixture tests cover selector parsing and health signals without depending on
live recruitment sites.

### P2 State And Data Integrity

SQLite gains migrations, state transition validation, short atomic claims for
live apply, retry policy records, prompt records, and backup import/export.
Browser or LLM calls never run while holding a SQLite transaction.

### P3 LLM Safety And Quality

LLM outputs become typed contracts with evidence references. Any generated
greeting, reply, holding line, or free-form ATS answer is deterministically
validated for unsupported contact details, sensitive commitments, prompt
injection markers, and missing evidence before it is persisted or sent.

### P4 Product Experience

A local dashboard reads and updates tracker state: search results, apply review,
recruiter replies, CRM notes, preferences, and safe rollback for local-only
statuses. It defaults to `127.0.0.1` and does not launch live browser actions.

### P5 Release And Operations

CI blocks on lint, typing, tests, build checks, package metadata checks, and a
wheel smoke test. `doctor --privacy` and explicit `doctor --platform ...`
separate local privacy checks from flaky live-platform diagnostics.

## Implementation Order

1. P0 mode policy, review queue, and audit log.
2. P2 migrations, state transitions, claims, retry policy, and backup.
3. P3 typed LLM outputs, message validation, evidence persistence.
4. P1 adapter contract and diagnostics.
5. P4 local dashboard and preferences.
6. P5 release gates, doctor improvements, issue templates.

This order avoids building product surfaces on top of unsafe side effects or
unreliable tracker semantics.

## Acceptance Criteria

- Preview apply does not call `adapter.apply`.
- Preview chat does not call `adapter.send_message` or `notify`.
- Supervised-live without approval queues review actions and exits without side
  effects.
- Approved supervised-live consumes exactly one matching review action.
- Tracker review/audit/state records survive reopening SQLite.
- Generated unsafe messages fail closed into skipped or escalated status.
- Package checks and local verification commands pass.
