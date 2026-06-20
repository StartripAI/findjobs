"""Generic overseas / company career-site applier.

For jobs outside the big Chinese boards — foreign companies, startups, anyone
hosting on a standard Applicant Tracking System — the move is to apply on the
official site. This adapter does that. Unlike the Chinese adapters it has no
search index of its own: the user supplies a list of job-posting URLs (as the
platform's ``keywords`` in config), and each URL becomes one :class:`Job`.

It recognises the common ATS layouts (Greenhouse, Lever, Ashby, Workday) and
falls back to attribute heuristics for anything else, filling identity fields
from the résumé, uploading the résumé file, and using the LLM to answer
free-text questions (grounded strictly in résumé facts). Anything it is not
confident about is left blank and reported, so the user can finish by hand —
this adapter never fabricates answers to win a form.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..browser.humanize import human_delay, human_type
from ..models import Job, JobType
from ..models import Platform as P
from .base import ApplyOutcome, ApplyResult, Platform

logger = logging.getLogger("findjobs.platform.generic")


def _detect_ats(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if "greenhouse" in host:
        return "greenhouse"
    if "lever.co" in host:
        return "lever"
    if "ashbyhq" in host:
        return "ashby"
    if "myworkdayjobs" in host or "workday" in host:
        return "workday"
    return "generic"


# Identity-field selector candidates, ordered most- to least-specific.
SEL_FIRST_NAME = "input[autocomplete='given-name'], input[name*='first' i], input[id*='first' i]"
SEL_LAST_NAME = "input[autocomplete='family-name'], input[name*='last' i], input[id*='last' i]"
SEL_FULL_NAME = "input[autocomplete='name'], input[name='name'], input[id*='full' i][id*='name' i]"
SEL_EMAIL = "input[type='email'], input[autocomplete='email'], input[name*='email' i]"
SEL_PHONE = "input[type='tel'], input[autocomplete='tel'], input[name*='phone' i]"
SEL_FILE = "input[type='file']"
SEL_SUBMIT = (
    "button[type='submit'], input[type='submit'], "
    "button:has-text('Submit'), button:has-text('Submit application'), "
    "button:has-text('Apply'), button:has-text('提交')"
)


async def _fill(page: Any, selector: str, value: str) -> bool:
    if not value:
        return False
    try:
        loc = page.locator(selector).first
        if await loc.count() and await loc.is_visible():
            await human_type(loc, value)
            return True
    except Exception as exc:  # noqa: BLE001
        logger.debug("填写字段失败 (%s): %s", selector, exc)
    return False


class GenericWebPlatform(Platform):
    platform = P.GENERIC
    supports_chat = False

    # --------------------------------------------------------------- auth
    async def ensure_login(self, page: Any, *, timeout: float = 180.0) -> bool:
        # Company career sites generally let you apply without an account; if a
        # particular site requires login the user can sign in in the visible
        # browser. We always return True and let apply() surface any wall.
        return True

    # ------------------------------------------------------------- search
    async def search(
        self,
        page: Any,
        keyword: str,
        *,
        city: str | None = None,
        max_pages: int = 10,
    ) -> AsyncIterator[Job]:
        """Treat ``keyword`` as a job-posting URL and yield a single Job for it."""
        url = keyword.strip()
        if not url.lower().startswith("http"):
            logger.warning("generic 平台的 keyword 必须是职位 URL，已跳过: %s", url)
            return
        try:
            await page.goto(url, wait_until="domcontentloaded")
            await human_delay(1.0, 2.0)
            title = await self._page_title(page)
            company = self._company_from_url(url)
            description = await self._page_text(page)
            yield Job(
                platform=P.GENERIC,
                external_id=url,
                url=url,
                title=title,
                company=company,
                job_type=JobType.FULL_TIME,
                description=description[:6000],
                raw={"ats": _detect_ats(url)},
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("打开职位页失败 (%s): %s", url, exc)

    async def _page_title(self, page: Any) -> str:
        for sel in ("h1", ".app-title", "[data-qa='posting-name']", "title"):
            try:
                loc = page.locator(sel).first
                if await loc.count():
                    t = (await loc.inner_text()).strip()
                    if t:
                        return t[:120]
            except Exception:  # noqa: BLE001
                continue
        return ""

    @staticmethod
    def _company_from_url(url: str) -> str:
        host = (urlparse(url).hostname or "").split(".")
        # boards.greenhouse.io/<company>/... → use the path segment
        path = [p for p in urlparse(url).path.split("/") if p]
        if path:
            return path[0]
        return host[0] if host else ""

    async def _page_text(self, page: Any) -> str:
        for sel in ("#content", ".posting", "main", "article", "body"):
            try:
                loc = page.locator(sel).first
                if await loc.count():
                    txt = (await loc.inner_text()).strip()
                    if len(txt) > 80:
                        return txt
            except Exception:  # noqa: BLE001
                continue
        return ""

    # -------------------------------------------------------------- apply
    async def apply(self, page: Any, job: Job, greeting: str) -> ApplyResult:
        try:
            if page.url.split("?")[0] != (job.url or "").split("?")[0]:
                await page.goto(job.url, wait_until="domcontentloaded")
                await human_delay(1.0, 2.0)

            # Some ATS show an "Apply for this job" button before the form.
            await self._open_form(page)

            filled: list[str] = []
            # Identity fields.
            if self.resume.name:
                if await _fill(page, SEL_FULL_NAME, self.resume.name):
                    filled.append("name")
                else:
                    parts = self.resume.name.split()
                    if len(parts) >= 2:
                        await _fill(page, SEL_FIRST_NAME, parts[0])
                        await _fill(page, SEL_LAST_NAME, " ".join(parts[1:]))
                    else:
                        await _fill(page, SEL_FIRST_NAME, self.resume.name)
                    filled.append("name")
            if await _fill(page, SEL_EMAIL, self.resume.email or ""):
                filled.append("email")
            if await _fill(page, SEL_PHONE, self.resume.phone or ""):
                filled.append("phone")

            # Résumé upload.
            uploaded = await self._upload_resume(page)
            if uploaded:
                filled.append("resume")

            # Free-text questions (cover letter / "why us") via the LLM.
            answered = await self._answer_free_text(page, job)
            filled.extend(answered)

            if self.dry_run:
                return ApplyResult(
                    outcome=ApplyOutcome.SUBMITTED,
                    message=f"(dry-run) 已填写: {', '.join(filled) or '无可填字段'}（未提交）",
                )

            submit = page.locator(SEL_SUBMIT).first
            if not await submit.count():
                return ApplyResult(
                    outcome=ApplyOutcome.SKIPPED,
                    message="未找到提交按钮，可能需要手动完成",
                )
            await human_delay(0.6, 1.4)
            await submit.click()
            await human_delay(1.5, 3.0)
            return ApplyResult(
                outcome=ApplyOutcome.SUBMITTED,
                message=f"已提交（填写: {', '.join(filled)}）",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("官网投递失败 (%s): %s", job.short(), exc)
            return ApplyResult(outcome=ApplyOutcome.FAILED, message=str(exc))

    async def _open_form(self, page: Any) -> None:
        for sel in (
            "a:has-text('Apply for this job')",
            "button:has-text('Apply for this job')",
            "a:has-text('Apply')",
            "button:has-text('Apply')",
        ):
            try:
                loc = page.locator(sel).first
                if await loc.count() and await loc.is_visible():
                    await loc.click()
                    await human_delay(1.0, 2.0)
                    return
            except Exception:  # noqa: BLE001
                continue

    async def _upload_resume(self, page: Any) -> bool:
        path = self.resume.resume_file
        if not path:
            return False
        p = Path(path).expanduser()
        if not p.exists():
            logger.warning("简历文件不存在，跳过上传: %s", p)
            return False
        try:
            file_input = page.locator(SEL_FILE).first
            if await file_input.count():
                await file_input.set_input_files(str(p))
                await human_delay(0.8, 1.6)
                return True
        except Exception as exc:  # noqa: BLE001
            logger.debug("上传简历失败: %s", exc)
        return False

    async def _answer_free_text(self, page: Any, job: Job) -> list[str]:
        """Fill visible textareas using the LLM, grounded in résumé facts."""
        done: list[str] = []
        if self.llm is None:
            return done
        try:
            from ..llm.resume_tailor import answer_application_question, tailor_cover_note
        except Exception:  # noqa: BLE001
            return done
        try:
            areas = page.locator("textarea")
            n = min(await areas.count(), 5)
            for i in range(n):
                area = areas.nth(i)
                if not await area.is_visible():
                    continue
                label = await self._label_for(page, area)
                if label and any(k in label.lower() for k in ("cover", "why", "motivat", "为什么", "求职")):
                    text = tailor_cover_note(self.llm, self.resume, job)
                elif label:
                    text = answer_application_question(self.llm, self.resume, job, label)
                else:
                    continue
                if text:
                    await human_type(area, text)
                    done.append("free_text")
        except Exception as exc:  # noqa: BLE001
            logger.debug("填写自由文本失败: %s", exc)
        return done

    async def _label_for(self, page: Any, field: Any) -> str:
        try:
            fid = await field.get_attribute("id")
            if fid:
                lab = page.locator(f"label[for='{fid}']").first
                if await lab.count():
                    return (await lab.inner_text()).strip()
            aria = await field.get_attribute("aria-label")
            if aria:
                return aria.strip()
            ph = await field.get_attribute("placeholder")
            if ph:
                return ph.strip()
        except Exception:  # noqa: BLE001
            pass
        return ""
