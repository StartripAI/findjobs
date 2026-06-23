"""End-to-end orchestration.

This module wires every layer together into two flows:

* :meth:`Pipeline.run_apply` — discover jobs, filter cheaply, score with the LLM,
  write a tailored greeting, and apply, all while honouring daily quotas, dedupe,
  human-paced delays, and dry-run safety.
* :meth:`Pipeline.run_chat` — walk the recruiter conversations, draft replies with
  the LLM, send them or escalate to the human, and notify.

The pipeline is deliberately conservative: it stops a platform the moment it hits
a daily cap or a login wall, records *why* every job was skipped, and never sends
anything in dry-run mode.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from .browser.humanize import human_delay
from .browser.session import BrowserSession
from .config import Config
from .filters import rule_filter_reason
from .llm.client import LLMClient
from .llm.greeting import write_greeting
from .llm.matcher import score_job
from .llm.reply import draft_reply
from .llm.validation import derive_evidence_refs, validate_generated_message
from .models import (
    ActionKind,
    Application,
    ApplicationStatus,
    ChatMessage,
    Job,
    Platform,
    Resume,
    RetryDisposition,
    RetryPolicy,
    RunMode,
)
from .notify import format_reply_alert, notify
from .platforms import REGISTRY, ApplyOutcome
from .safety import ConsentError, require_consent, resolve_mode, review_payload_hash
from .tracker import Tracker

logger = logging.getLogger("findjobs.pipeline")


class RunStats:
    """Mutable counters surfaced at the end of a run."""

    def __init__(self) -> None:
        self.discovered = 0
        self.skipped = 0
        self.scored = 0
        self.applied = 0
        self.previewed = 0
        self.already = 0
        self.failed = 0

    def summary(self) -> str:
        return (
            f"发现 {self.discovered} · 跳过 {self.skipped} · 评分 {self.scored} · "
            f"预览 {self.previewed} · 投递 {self.applied} · 已投过 {self.already} · 失败 {self.failed}"
        )

    @property
    def run_submissions(self) -> int:
        return self.applied + self.previewed


class Pipeline:
    def __init__(
        self,
        config: Config,
        resume: Resume,
        tracker: Tracker,
        llm: LLMClient,
        *,
        on_event=None,
    ):
        self.config = config
        self.resume = resume
        self.tracker = tracker
        self.llm = llm
        self.mode = resolve_mode(config)
        # on_event(kind: str, message: str) -> None : optional UI hook.
        self.on_event = on_event or (lambda kind, message: None)

    def _emit(self, kind: str, message: str) -> None:
        try:
            self.on_event(kind, message)
        except Exception:  # noqa: BLE001
            pass
        logger.info("%s | %s", kind, message)

    def _make_adapter(self, platform: Platform):
        cls = REGISTRY[platform]
        return cls(
            self.resume,
            dry_run=self.mode in {RunMode.PREVIEW, RunMode.ASSIST},
            llm=self.llm,
            allow_resume_upload=self.config.consent.resume_upload,
        )

    # ================================================================ apply
    async def run_apply(
        self,
        session: BrowserSession,
        platforms: list[Platform] | None = None,
        *,
        limit_override: int | None = None,
    ) -> RunStats:
        stats = RunStats()
        targets = platforms or self.config.enabled_platforms()
        if not targets:
            self._emit("warn", "未启用任何平台，请在 config.yaml 的 platforms 下开启。")
            return stats

        daily_limit = self.config.run.daily_limit
        run_limit = limit_override
        for platform in targets:
            already_today = self.tracker.count_applied_today()
            if self.mode == RunMode.LIVE and already_today >= daily_limit:
                self._emit("limit", f"今日全局投递已达上限 {daily_limit}，停止。")
                break
            try:
                await self._apply_one_platform(session, platform, stats, daily_limit, run_limit)
            except Exception as exc:  # noqa: BLE001
                logger.exception("平台 %s 运行异常", platform.value)
                self._emit("error", f"{platform.display_name} 运行异常: {exc}")
        self._emit("done", f"投递完成：{stats.summary()}")
        return stats

    async def _apply_one_platform(
        self,
        session: BrowserSession,
        platform: Platform,
        stats: RunStats,
        daily_limit: int,
        run_limit: int | None,
    ) -> None:
        pcfg = self.config.platform(platform)
        adapter = self._make_adapter(platform)
        page = await session.new_page()

        self._emit("login", f"{platform.display_name}: 检查登录状态…")
        if not await adapter.ensure_login(page):
            self._emit("warn", f"{platform.display_name}: 未登录，已跳过。")
            return

        platform_done = self.tracker.count_applied_today(platform)
        keywords = pcfg.keywords or []
        if not keywords:
            self._emit("warn", f"{platform.display_name}: 未配置 keywords，已跳过。")
            return

        for keyword in keywords:
            city = pcfg.cities[0] if pcfg.cities else None
            self._emit("search", f"{platform.display_name}: 搜索“{keyword}”{f'（{city}）' if city else ''}")
            async for job in adapter.search(page, keyword, city=city, max_pages=pcfg.max_pages):
                stats.discovered += 1

                # ---- quota guards ----
                if run_limit is not None and stats.run_submissions >= run_limit:
                    self._emit("limit", f"本轮投递/预览已达上限 {run_limit}，停止。")
                    return
                # ---- dedupe ----
                existing = self.tracker.get(job.key)
                if existing and self._skip_existing(existing.status):
                    stats.already += 1
                    continue

                # ---- cheap rule filter ----
                reason = rule_filter_reason(job, self.config.filters)
                if reason:
                    stats.skipped += 1
                    self._record(job, ApplicationStatus.SKIPPED, skip_reason=reason)
                    continue

                # ---- enrich + score ----
                job = await adapter.fetch_detail(page, job)
                match = score_job(self.llm, self.resume, job)
                stats.scored += 1
                app = Application(job=job, match=match, status=ApplicationStatus.SCORED)

                if match.score < self.config.filters.min_match_score:
                    app.status = ApplicationStatus.SKIPPED
                    app.skip_reason = f"匹配分 {match.score:.0f} < 阈值 {self.config.filters.min_match_score:.0f}"
                    stats.skipped += 1
                    self.tracker.upsert(app)
                    self._emit("skip", f"✗ {job.short()} | {app.skip_reason}")
                    continue

                # ---- greeting + apply ----
                greeting = write_greeting(self.llm, self.resume, job)
                app.greeting = greeting
                app.greeting_evidence = derive_evidence_refs(self.resume, greeting)
                validation = validate_generated_message(
                    greeting,
                    self.resume,
                    kind="greeting",
                    evidence=app.greeting_evidence,
                    max_chars=140,
                )
                if not validation.ok:
                    app.status = ApplicationStatus.SKIPPED
                    app.skip_reason = "打招呼文案未通过安全校验: " + "; ".join(validation.warnings)
                    app.validation_warnings = validation.warnings
                    stats.skipped += 1
                    self.tracker.upsert(app)
                    self._emit("skip", f"✗ {job.short()} | {app.skip_reason}")
                    continue
                review_payload = self._apply_review_payload(app)

                if self.mode in {RunMode.PREVIEW, RunMode.ASSIST}:
                    self._queue_apply_review(app, review_payload, stats)
                    continue

                if self.mode == RunMode.SUPERVISED_LIVE:
                    consumed = self.tracker.consume_review_action(
                        kind=ActionKind.APPLY,
                        application_key=app.key,
                        payload_hash=review_payload_hash(review_payload),
                    )
                    if consumed is None:
                        self._queue_apply_review(
                            app,
                            review_payload,
                            stats,
                            reason="supervised-live requires approval before submit",
                        )
                        continue

                if self.tracker.count_applied_today() >= daily_limit:
                    self._emit("limit", f"今日全局投递已达上限 {daily_limit}，停止。")
                    return
                if platform_done >= pcfg.daily_limit:
                    self._emit("limit", f"{platform.display_name}: 今日已达平台上限 {pcfg.daily_limit}。")
                    return
                try:
                    require_consent(self.config, ActionKind.APPLY)
                except ConsentError as exc:
                    self._emit("error", str(exc))
                    return
                self.tracker.upsert(app)
                claim_owner = f"pipeline:{id(self)}"
                claimed = self.tracker.claim_application(app.key, owner=claim_owner)
                if claimed is None:
                    self._emit("warn", f"{job.short()} 已被其他运行占用或状态不可投递，跳过。")
                    continue
                self.tracker.append_audit(
                    "external.apply.started",
                    application_key=app.key,
                    message="Submitting approved application",
                    payload=review_payload,
                )
                result = await adapter.apply(page, job, greeting)
                if result.outcome in {
                    ApplyOutcome.FAILED,
                    ApplyOutcome.NEEDS_LOGIN,
                    ApplyOutcome.SKIPPED,
                }:
                    paths = await session.capture_failure(
                        page,
                        platform=platform.value,
                        action="apply",
                        job_key=job.key,
                    )
                    result.artifact_paths.extend(paths)
                    app.diagnostics.extend(paths)
                    if paths:
                        self._emit("diagnostic", f"{job.short()} 失败诊断已保存: {', '.join(paths)}")
                self.tracker.append_audit(
                    "external.apply.completed",
                    application_key=app.key,
                    message=result.message,
                    payload={"outcome": result.outcome.value},
                )
                self._apply_result_to_app(app, result, stats)
                self.tracker.set_retry_policy(self._retry_policy_for_result(app.key, result))
                self.tracker.release_claim(
                    app.key,
                    owner=claim_owner,
                    to_status=app.status,
                    message=result.message,
                    app=app,
                )
                if result.outcome == ApplyOutcome.SUBMITTED:
                    platform_done += 1

                if result.outcome == ApplyOutcome.LIMIT_REACHED:
                    self._emit("limit", f"{platform.display_name}: {result.message}")
                    return

                await human_delay(
                    self.config.run.min_delay_seconds,
                    self.config.run.max_delay_seconds,
                )

    @staticmethod
    def _skip_existing(status: ApplicationStatus) -> bool:
        return status in {
            ApplicationStatus.SKIPPED,
            ApplicationStatus.APPLIED,
            ApplicationStatus.REPLIED,
            ApplicationStatus.CHATTING,
            ApplicationStatus.ESCALATED,
            ApplicationStatus.INTERVIEW,
            ApplicationStatus.REJECTED,
        }

    def _apply_result_to_app(self, app: Application, result, stats: RunStats) -> None:
        tag = f"[{self.mode.value}] " if self.mode != RunMode.LIVE else ""
        if result.outcome == ApplyOutcome.SUBMITTED:
            app.status = ApplicationStatus.APPLIED
            app.applied_at = datetime.now(timezone.utc)
            stats.applied += 1
            app.messages.append(ChatMessage(role="candidate", text=app.greeting or ""))
            score = app.match.score if app.match else 0
            self._emit("apply", f"{tag}✓ {app.job.short()} | 匹配 {score:.0f}")
        elif result.outcome == ApplyOutcome.ALREADY_APPLIED:
            app.status = ApplicationStatus.APPLIED
            stats.already += 1
            self._emit("apply", f"↺ 已投过 {app.job.short()}")
        elif result.outcome == ApplyOutcome.SKIPPED:
            app.status = ApplicationStatus.SKIPPED
            app.skip_reason = result.message
            stats.skipped += 1
            self._emit("skip", f"✗ {app.job.short()} | {result.message}")
        elif result.outcome == ApplyOutcome.LIMIT_REACHED:
            app.status = ApplicationStatus.QUEUED  # not our turn; revisit later
        else:  # FAILED / NEEDS_LOGIN
            app.status = ApplicationStatus.FAILED
            app.skip_reason = result.message
            stats.failed += 1
            self._emit("error", f"⚠ 投递失败 {app.job.short()} | {result.message}")

    def _retry_policy_for_result(self, application_key: str, result) -> RetryPolicy:
        if result.outcome in {ApplyOutcome.SUBMITTED, ApplyOutcome.ALREADY_APPLIED}:
            return RetryPolicy(application_key=application_key, disposition=RetryDisposition.NONE)
        if result.outcome == ApplyOutcome.LIMIT_REACHED:
            return RetryPolicy(
                application_key=application_key,
                disposition=RetryDisposition.RETRYABLE,
                attempts=0,
                reason=result.message or "platform limit reached",
            )
        if result.outcome == ApplyOutcome.FAILED:
            return RetryPolicy(
                application_key=application_key,
                disposition=RetryDisposition.RETRYABLE,
                attempts=1,
                reason=result.message or "automation failed",
            )
        if result.outcome == ApplyOutcome.NEEDS_LOGIN:
            return RetryPolicy(
                application_key=application_key,
                disposition=RetryDisposition.MANUAL_REVIEW,
                reason=result.message or "login required",
            )
        return RetryPolicy(
            application_key=application_key,
            disposition=RetryDisposition.PERMANENT,
            reason=result.message or "not retryable",
        )

    def _apply_review_payload(self, app: Application) -> dict[str, object]:
        return {
            "job_key": app.key,
            "platform": app.job.platform.value,
            "external_id": app.job.external_id,
            "target_url": app.job.url,
            "title": app.job.title,
            "company": app.job.company,
            "match_score": app.match.score if app.match else None,
            "greeting": app.greeting or "",
            "evidence": [item.model_dump() for item in app.greeting_evidence],
            "validation_warnings": app.validation_warnings,
        }

    def _queue_apply_review(
        self,
        app: Application,
        payload: dict[str, object],
        stats: RunStats,
        *,
        reason: str | None = None,
    ) -> None:
        app.status = ApplicationStatus.PREVIEWED
        if app.greeting:
            app.messages.append(
                ChatMessage(
                    role="candidate",
                    text=app.greeting,
                    evidence=app.greeting_evidence,
                    validation_warnings=app.validation_warnings,
                )
            )
        self.tracker.upsert(app)
        action = self.tracker.enqueue_review_action(
            kind=ActionKind.APPLY,
            application_key=app.key,
            payload=payload,
            reason=reason,
        )
        stats.previewed += 1
        score = app.match.score if app.match else 0
        self._emit(
            "apply",
            f"[{self.mode.value}] 待审批 {app.job.short()} | 匹配 {score:.0f} | review {action.id}",
        )

    def _record(
        self,
        job: Job,
        status: ApplicationStatus,
        *,
        skip_reason: str | None = None,
    ) -> None:
        app = Application(job=job, status=status, skip_reason=skip_reason)
        self.tracker.upsert(app)
        if status == ApplicationStatus.SKIPPED:
            self._emit("skip", f"✗ {job.short()} | {skip_reason}")

    # ================================================================= chat
    async def run_chat(
        self,
        session: BrowserSession,
        platforms: list[Platform] | None = None,
    ) -> int:
        """Process recruiter conversations on chat-capable platforms.

        Returns the number of messages sent (or drafted, in dry-run)."""
        if not self.config.run.auto_chat:
            self._emit("warn", "auto_chat 已关闭，跳过自动回复。")
            return 0

        sent = 0
        targets = platforms or self.config.enabled_platforms()
        for platform in targets:
            adapter = self._make_adapter(platform)
            if not adapter.supports_chat:
                continue
            page = await session.new_page()
            self._emit("login", f"{platform.display_name}: 检查登录状态…")
            if not await adapter.ensure_login(page):
                self._emit("warn", f"{platform.display_name}: 未登录，已跳过。")
                continue

            convos = await adapter.list_conversations(page)
            self._emit("chat", f"{platform.display_name}: {len(convos)} 个会话")
            for convo in convos:
                if not convo.unread:
                    continue
                convo = await adapter.read_conversation(page, convo)
                sent += await self._handle_conversation(page, adapter, platform, convo)
                await human_delay(
                    self.config.run.min_delay_seconds,
                    self.config.run.max_delay_seconds,
                )
        self._emit("done", f"自动回复完成：处理 {sent} 条。")
        return sent

    async def _handle_conversation(self, page, adapter, platform: Platform, convo) -> int:
        # Reconstruct a Job context (prefer the tracked one if we can find it).
        job = self._job_for_conversation(platform, convo)

        # Too many of our own turns already → hand off to a human.
        my_turns = sum(1 for m in convo.messages if m.role == "candidate")
        if my_turns >= self.config.run.auto_chat_max_turns:
            self._escalate(job, convo, "已自动沟通多轮，转人工")
            return 0

        decision = draft_reply(self.llm, self.resume, job, convo.messages)
        if decision is None:
            self._escalate(job, convo, "无法自动回复（模型不确定）")
            return 0
        reply_evidence = getattr(decision, "evidence", None) or derive_evidence_refs(
            self.resume,
            decision.reply,
        )
        reply_validation = validate_generated_message(
            decision.reply,
            self.resume,
            kind="reply",
            evidence=reply_evidence,
            max_chars=240,
        )
        if decision.reply and not reply_validation.ok:
            self._escalate(
                job,
                convo,
                "生成回复未通过安全校验: " + "; ".join(reply_validation.warnings),
            )
            return 0
        if decision.escalate:
            # Optionally send a polite holding line, then alert the human.
            if decision.reply and self.mode == RunMode.LIVE:
                try:
                    require_consent(self.config, ActionKind.CHAT_REPLY)
                except ConsentError as exc:
                    self._emit("error", str(exc))
                    return 0
                await adapter.send_message(page, convo, decision.reply)
            elif decision.reply:
                self._queue_chat_review(
                    job,
                    convo,
                    decision.reply,
                    decision.reason,
                    evidence=reply_evidence,
                    warnings=reply_validation.warnings,
                )
            self._escalate(job, convo, decision.reason or "需要本人决策")
            return 0

        if self.mode != RunMode.LIVE:
            self._queue_chat_review(
                job,
                convo,
                decision.reply,
                decision.reason,
                evidence=reply_evidence,
                warnings=reply_validation.warnings,
            )
            self._emit("chat", f"[{self.mode.value}] 拟回复 {convo.company or convo.contact_name}: {decision.reply}")
            return 1

        try:
            require_consent(self.config, ActionKind.CHAT_REPLY)
        except ConsentError as exc:
            self._emit("error", str(exc))
            return 0
        ok = await adapter.send_message(page, convo, decision.reply)
        if ok:
            self._emit("chat", f"→ {convo.company or convo.contact_name}: {decision.reply}")
            self._record_chat(
                job,
                convo,
                decision.reply,
                ApplicationStatus.CHATTING,
                evidence=reply_evidence,
                warnings=reply_validation.warnings,
            )
            return 1
        self._escalate(job, convo, "发送失败")
        return 0

    def _job_for_conversation(self, platform: Platform, convo) -> Job:
        if convo.job_key:
            existing = self.tracker.get(convo.job_key)
            if existing:
                return existing.job
        return Job(
            platform=platform,
            external_id=convo.contact_id,
            title=convo.job_title,
            company=convo.company or convo.contact_name,
            hr_name=convo.contact_name,
        )

    def _escalate(self, job: Job, convo, reason: str) -> None:
        self._emit("escalate", f"⚑ 需人工 {convo.company or convo.contact_name}: {reason}")
        if self.mode != RunMode.LIVE:
            self._emit("chat", f"[{self.mode.value}] 将转人工: {reason}")
            self._record_chat(job, convo, None, ApplicationStatus.ESCALATED, reason=reason)
            return
        last = convo.messages[-1].text if convo.messages else ""
        if not self.config.notify_include_message:
            last = ""
        title, body = format_reply_alert(convo.company or convo.contact_name, convo.job_title, last)
        try:
            require_consent(self.config, ActionKind.NOTIFY)
        except ConsentError as exc:
            self._emit("warn", f"通知已跳过: {exc}")
        else:
            notify(self.config.notify_webhook, title, body)
        self._record_chat(job, convo, None, ApplicationStatus.ESCALATED, reason=reason)

    def _queue_chat_review(
        self,
        job: Job,
        convo,
        reply: str,
        reason: str = "",
        *,
        evidence=None,
        warnings: list[str] | None = None,
    ) -> None:
        payload: dict[str, object] = {
            "job_key": job.key,
            "platform": job.platform.value,
            "contact_id": convo.contact_id,
            "contact_name": convo.contact_name,
            "company": convo.company,
            "job_title": convo.job_title,
            "reply": reply,
            "reason": reason,
            "evidence": [item.model_dump() for item in (evidence or [])],
            "validation_warnings": warnings or [],
        }
        action = self.tracker.enqueue_review_action(
            kind=ActionKind.CHAT_REPLY,
            application_key=job.key,
            payload=payload,
            reason=reason or None,
        )
        self.tracker.append_audit(
            "chat.drafted",
            application_key=job.key,
            message=f"Queued chat reply review {action.id}",
            payload=payload,
        )

    def _record_chat(
        self,
        job: Job,
        convo,
        reply: str | None,
        status: ApplicationStatus,
        *,
        reason: str | None = None,
        evidence=None,
        warnings: list[str] | None = None,
    ) -> None:
        app = self.tracker.get(job.key) or Application(job=job)
        app.status = status
        if reason:
            app.skip_reason = reason
        app.messages = list(convo.messages)
        if reply:
            app.messages.append(
                ChatMessage(
                    role="candidate",
                    text=reply,
                    evidence=evidence or [],
                    validation_warnings=warnings or [],
                )
            )
        self.tracker.upsert(app)
