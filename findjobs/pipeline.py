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
from .models import (
    Application,
    ApplicationStatus,
    ChatMessage,
    Job,
    Platform,
    Resume,
)
from .notify import format_reply_alert, notify
from .platforms import REGISTRY, ApplyOutcome
from .tracker import Tracker

logger = logging.getLogger("findjobs.pipeline")


class RunStats:
    """Mutable counters surfaced at the end of a run."""

    def __init__(self) -> None:
        self.discovered = 0
        self.skipped = 0
        self.scored = 0
        self.applied = 0
        self.already = 0
        self.failed = 0

    def summary(self) -> str:
        return (
            f"发现 {self.discovered} · 跳过 {self.skipped} · 评分 {self.scored} · "
            f"投递 {self.applied} · 已投过 {self.already} · 失败 {self.failed}"
        )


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
        return cls(self.resume, dry_run=self.config.run.dry_run, llm=self.llm)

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

        global_limit = limit_override or self.config.run.daily_limit
        for platform in targets:
            already_today = self.tracker.count_applied_today()
            if already_today >= global_limit:
                self._emit("limit", f"今日全局投递已达上限 {global_limit}，停止。")
                break
            try:
                await self._apply_one_platform(session, platform, stats, global_limit)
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
        global_limit: int,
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
                if self.tracker.count_applied_today() >= global_limit:
                    self._emit("limit", f"今日全局投递已达上限 {global_limit}，停止。")
                    return
                if platform_done >= pcfg.daily_limit:
                    self._emit("limit", f"{platform.display_name}: 今日已达平台上限 {pcfg.daily_limit}。")
                    return

                # ---- dedupe ----
                if self.tracker.seen(job.key):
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
                result = await adapter.apply(page, job, greeting)
                self._apply_result_to_app(app, result, stats)
                if result.outcome == ApplyOutcome.SUBMITTED:
                    platform_done += 1
                self.tracker.upsert(app)

                if result.outcome == ApplyOutcome.LIMIT_REACHED:
                    self._emit("limit", f"{platform.display_name}: {result.message}")
                    return

                await human_delay(
                    self.config.run.min_delay_seconds,
                    self.config.run.max_delay_seconds,
                )

    def _apply_result_to_app(self, app: Application, result, stats: RunStats) -> None:
        tag = "[dry-run] " if self.config.run.dry_run else ""
        if result.outcome == ApplyOutcome.SUBMITTED:
            app.status = ApplicationStatus.APPLIED
            app.applied_at = datetime.now(timezone.utc)
            app.messages.append(ChatMessage(role="candidate", text=app.greeting or ""))
            stats.applied += 1
            self._emit("apply", f"{tag}✓ {app.job.short()} | 匹配 {app.match.score:.0f}")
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
        if decision.escalate:
            # Optionally send a polite holding line, then alert the human.
            if decision.reply and not self.config.run.dry_run:
                await adapter.send_message(page, convo, decision.reply)
            self._escalate(job, convo, decision.reason or "需要本人决策")
            return 0

        if self.config.run.dry_run:
            self._emit("chat", f"[dry-run] 拟回复 {convo.company or convo.contact_name}: {decision.reply}")
            return 1

        ok = await adapter.send_message(page, convo, decision.reply)
        if ok:
            self._emit("chat", f"→ {convo.company or convo.contact_name}: {decision.reply}")
            self._record_chat(job, convo, decision.reply, ApplicationStatus.CHATTING)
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
        last = convo.messages[-1].text if convo.messages else ""
        title, body = format_reply_alert(convo.company or convo.contact_name, convo.job_title, last)
        notify(self.config.notify_webhook, title, body)
        self._record_chat(job, convo, None, ApplicationStatus.ESCALATED, reason=reason)

    def _record_chat(
        self,
        job: Job,
        convo,
        reply: str | None,
        status: ApplicationStatus,
        *,
        reason: str | None = None,
    ) -> None:
        app = self.tracker.get(job.key) or Application(job=job)
        app.status = status
        if reason:
            app.skip_reason = reason
        app.messages = list(convo.messages)
        if reply:
            app.messages.append(ChatMessage(role="candidate", text=reply))
        self.tracker.upsert(app)
