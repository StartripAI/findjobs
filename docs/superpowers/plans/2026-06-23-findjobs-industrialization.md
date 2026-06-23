# findjobs Industrialization Implementation Plan

Date: 2026-06-23

## Phase 0: Safety Boundary

1. Add domain models in `findjobs/models.py`:
   - `RunMode`
   - `ActionKind`
   - `ReviewStatus`
   - `ReviewAction`
   - `AuditEvent`
2. Add `findjobs/safety.py`:
   - `resolve_mode(config)`
   - `require_consent(config, action)`
   - `redact_payload(payload)`
   - `review_payload_hash(payload)`
3. Extend `findjobs/config.py`:
   - `run.mode`
   - `consent` flags
   - backward-compatible `dry_run`
4. Extend `findjobs/tracker.py`:
   - `review_actions` table
   - `audit_events` table
   - CRUD methods for enqueue/list/approve/reject/consume
5. Modify `findjobs/pipeline.py`:
   - preview/assist generate review actions without calling `adapter.apply`
   - supervised-live submits only approved matching actions
   - chat preview drafts without `send_message` or `notify`
6. Modify `findjobs/cli.py`:
   - `--mode` on `apply`, `chat`, and `run`
   - `review list|approve|reject`
   - `audit list`
7. Add focused tests:
   - preview never applies
   - supervised-live requires approval
   - review/audit CRUD persistence
   - chat preview never sends

## Phase 1: Tracker Integrity

1. Add migrations in `findjobs/migrations.py`.
2. Add state validation in `findjobs/state.py`.
3. Add tracker claim/release and retry policy helpers.
4. Add backup import/export in `findjobs/backup.py`.
5. Add `backup export/import` CLI commands.
6. Add migration, state, claim, backup, and CLI tests.

## Phase 2: LLM Safety

1. Add typed schemas in `findjobs/llm/schemas.py`.
2. Add `LLMClient.complete_model`.
3. Add message validation in `findjobs/llm/validation.py`.
4. Store evidence refs on match results, greetings, and chat messages.
5. Fail invalid greeting to `skipped`; fail invalid reply to `escalated`.
6. Add structured-output, generated-message, provider-route, and eval tests.

## Phase 3: Adapter Reliability

1. Add adapter contract and diagnostic models to `findjobs/platforms/base.py`.
2. Add selector health helpers in `findjobs/platforms/diagnostics.py`.
3. Add `contract()` implementations to each platform adapter.
4. Add browser failure artifact capture.
5. Add DOM fixture and health tests.

## Phase 4: Local Product Surface

1. Add optional dashboard dependencies.
2. Add `findjobs/preferences.py`.
3. Add FastAPI app under `findjobs/dashboard/`.
4. Add static dashboard UI.
5. Add `findjobs dashboard`.
6. Add dashboard API, preference, CRM, and rollback tests.

## Phase 5: Release Readiness

1. Add build/check-wheel/twine package gates.
2. Make package metadata the version source of truth.
3. Add `CHANGELOG.md` and `docs/release.md`.
4. Add `findjobs/doctor.py`, `doctor --privacy`, and explicit platform probes.
5. Add GitHub issue templates.
6. Run full verification:
   - `ruff check .`
   - `mypy findjobs`
   - `pytest -q`
   - `python -m build`
   - `twine check dist/*`
   - `check-wheel-contents dist/*.whl`
   - wheel install smoke test
