"""智联招聘 (zhaopin.com) adapter — the submit-résumé platform.

Unlike Boss直聘, on 智联招聘 there is no recruiter-chat handshake: you find a
posting and press「申请职位」to submit your résumé in one shot. The application
*is* the submit click, so this adapter sets ``supports_chat = False`` and the
whole apply flow reduces to "open the job, find the submit button, click it".

智联招聘 caps daily submissions at roughly 100 申请 per account, so apply()
detects the limit copy and surfaces :class:`ApplyOutcome.LIMIT_REACHED` rather
than hammering a wall — the pipeline stops the run when it sees that.

Selectors are written defensively (several candidates per element, attribute-
and text-based where possible) because 智联's search markup is React-rendered and
class names change between releases. When a selector goes stale the adapter
degrades to a partial Job and logs a warning rather than crashing the run. If
search or apply consistently fails, update the selector constants near the top
of this file.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..browser.humanize import human_delay, jitter
from ..models import Job, JobType
from ..models import Platform as P
from ..parsing import parse_salary
from .base import AdapterContract, ApplyOutcome, ApplyResult, Platform, SelectorProbe

logger = logging.getLogger("findjobs.platform.zhilian")

BASE = "https://www.zhaopin.com"
SEARCH_BASE = "https://sou.zhaopin.com"

# 智联招聘 search uses a numeric `jl` (job location) code rather than a city
# name. These are the best-known codes; they are stable but can be retired when
# 智联 reorganises its region list — if search for a known city returns nothing,
# verify the code here first. Unknown city names are passed through as-is so a
# caller can supply a raw code or let 智联's fuzzy matching handle it.
CITY_CODES = {
    "北京": "530",
    "上海": "538",
    "广州": "763",
    "深圳": "765",
    "杭州": "653",
    "成都": "801",
    "南京": "635",
    "武汉": "736",
}

# --- selector candidates (update here if 智联招聘 changes its markup) ----------
SEL_JOB_CARD = (
    ".joblist-box__item, .positionlist .iteminfo, "
    "div[class*='joblist'] div[class*='item'], .job-info, "
    ".positionlist__list .position-card"
)
SEL_JOB_NAME = (
    ".iteminfo__line1__jobname__name, .jobname__name, "
    "[class*='jobname'], .job-name, a[title]"
)
SEL_SALARY = ".iteminfo__line2__jobdesc__salary, [class*='salary'], .job-salary"
SEL_COMPANY = (
    ".iteminfo__line1__compname__name, [class*='compname'], "
    ".company-name, .companyname"
)
SEL_TAGS = (
    ".iteminfo__line3__welfare__item, [class*='welfare'] span, "
    ".job-tags span, .tag-list span"
)
SEL_AREA = (
    ".iteminfo__line2__jobdesc__demand__item, [class*='jobdesc__demand'] span, "
    ".job-area, [class*='area']"
)
SEL_CARD_LINK = "a[href*='jobs.zhaopin.com'], a[href*='/job/'], a.iteminfo, a[title]"

SEL_DETAIL_JD = (
    ".describtion__detail-content, .describtion, .job-detail, "
    "[class*='describtion'], .pos-ul, .job-description"
)
# 智联 labels the submit control「申请职位」; some templates use「投个简历」/「立即申请」.
SEL_APPLY_BTN = (
    "a:has-text('申请职位'), button:has-text('申请职位'), "
    "a:has-text('立即申请'), button:has-text('立即申请'), "
    "a:has-text('投个简历'), .apply-btn, .btn-apply, [class*='apply']"
)


async def _text(node: Any, selector: str) -> str:
    try:
        loc = node.locator(selector).first
        if await loc.count():
            return (await loc.inner_text()).strip()
    except Exception:  # noqa: BLE001 - selector miss is expected, return empty
        pass
    return ""


async def _attr(node: Any, selector: str, attr: str) -> str:
    try:
        loc = node.locator(selector).first
        if await loc.count():
            return (await loc.get_attribute(attr)) or ""
    except Exception:  # noqa: BLE001
        pass
    return ""


class ZhilianPlatform(Platform):
    platform = P.ZHILIAN
    supports_chat = False  # 智联 靠「申请职位」投递，没有招呼/聊天流程

    def contract(self) -> AdapterContract:
        return AdapterContract(
            platform=self.platform,
            search=[
                SelectorProbe(name="job_card", selectors=[SEL_JOB_CARD]),
                SelectorProbe(name="job_name", selectors=[SEL_JOB_NAME]),
                SelectorProbe(name="company", selectors=[SEL_COMPANY]),
            ],
            detail=[SelectorProbe(name="description", selectors=[SEL_DETAIL_JD], required=False)],
            apply=[SelectorProbe(name="apply_button", selectors=[SEL_APPLY_BTN])],
            login_markers=["登录", "扫码"],
            limit_markers=["上限", "频繁", "验证码"],
        )

    # ----------------------------------------------------------------- auth
    async def ensure_login(self, page: Any, *, timeout: float = 180.0) -> bool:
        await page.goto(f"{BASE}/", wait_until="domcontentloaded")
        await human_delay(1.0, 2.0)
        if await self._is_logged_in(page):
            logger.info("智联招聘 已登录")
            return True

        logger.warning("智联招聘 未登录 —— 请在打开的浏览器中扫码登录（最多等待 %.0f 秒）", timeout)
        await page.goto("https://passport.zhaopin.com/login", wait_until="domcontentloaded")
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(3)
            if await self._is_logged_in(page):
                logger.info("智联招聘 登录成功")
                return True
        logger.error("智联招聘 登录超时")
        return False

    async def _is_logged_in(self, page: Any) -> bool:
        # 登录后会出现用户名/头像入口；未登录则显示「登录」链接。
        for sel in (
            ".username",
            ".zp-user",
            "[class*='userInfo']",
            "a[href*='i.zhaopin.com']",
            ".nav-user",
        ):
            try:
                if await page.locator(sel).first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        # 兜底：仍能看到「登录」入口即视为未登录。
        try:
            login_link = page.locator("a:has-text('登录'), .login-btn, a[class*='login']").first
            if await login_link.count():
                return False
        except Exception:  # noqa: BLE001
            pass
        return False

    # --------------------------------------------------------------- search
    async def search(
        self,
        page: Any,
        keyword: str,
        *,
        city: str | None = None,
        max_pages: int = 10,
    ) -> AsyncIterator[Job]:
        city_code = CITY_CODES.get(city or "", city or "")
        seen: set[str] = set()
        for page_no in range(1, max_pages + 1):
            # 智联搜索分页参数 p 从 1 开始计数。
            url = (
                f"{SEARCH_BASE}/?kw={quote(keyword)}"
                f"&jl={city_code}&p={page_no}"
            )
            try:
                await page.goto(url, wait_until="domcontentloaded")
            except Exception as exc:  # noqa: BLE001
                logger.warning("打开搜索页失败 (page=%s): %s", page_no, exc)
                break
            await self._wait_for_cards(page)
            await human_delay(1.5, 3.0)
            await self._scroll(page)

            cards = page.locator(SEL_JOB_CARD)
            count = await cards.count()
            if count == 0:
                logger.info("第 %s 页无结果，停止翻页", page_no)
                break

            page_jobs = 0
            for i in range(count):
                card = cards.nth(i)
                job = await self._parse_card(card)
                if job is None or job.external_id in seen:
                    continue
                seen.add(job.external_id)
                page_jobs += 1
                yield job
            logger.info("智联招聘 第 %s 页解析到 %s 个岗位", page_no, page_jobs)
            if page_jobs == 0:
                break

    async def _parse_card(self, card: Any) -> Job | None:
        try:
            href = await _attr(card, SEL_CARD_LINK, "href")
            if not href:
                return None
            url = href if href.startswith("http") else f"https:{href}" if href.startswith("//") else f"{BASE}{href}"
            external_id = self._extract_job_id(href)
            title = await _text(card, SEL_JOB_NAME)
            salary_raw = await _text(card, SEL_SALARY)
            company = await _text(card, SEL_COMPANY)
            area = await _text(card, SEL_AREA)
            tags = []
            try:
                tag_nodes = card.locator(SEL_TAGS)
                for j in range(min(await tag_nodes.count(), 8)):
                    t = (await tag_nodes.nth(j).inner_text()).strip()
                    if t:
                        tags.append(t)
            except Exception:  # noqa: BLE001
                pass
            return Job(
                platform=P.ZHILIAN,
                external_id=external_id or url,
                url=url,
                title=title,
                company=company,
                location=area or None,
                salary=parse_salary(salary_raw),
                job_type=JobType.FULL_TIME,
                tags=tags,
                raw={"href": href},
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("解析卡片失败: %s", exc)
            return None

    @staticmethod
    def _extract_job_id(href: str) -> str:
        # 详情链接形如 //jobs.zhaopin.com/<id>.htm 或 /job/<id>?...
        part = href.split("?")[0]
        seg = part.rstrip("/").split("/")[-1]
        return seg.replace(".htm", "").replace(".html", "")

    # --------------------------------------------------------------- detail
    async def fetch_detail(self, page: Any, job: Job) -> Job:
        if not job.url:
            return job
        try:
            await page.goto(job.url, wait_until="domcontentloaded")
            await human_delay(1.2, 2.5)
            jd = await _text(page, SEL_DETAIL_JD)
            if jd:
                job.description = jd
        except Exception as exc:  # noqa: BLE001
            logger.warning("获取岗位详情失败 (%s): %s", job.short(), exc)
        return job

    # ---------------------------------------------------------------- apply
    async def apply(self, page: Any, job: Job, greeting: str) -> ApplyResult:
        # 智联招聘 每日「申请职位」约有 100 次上限，达到后会弹出限额提示。
        if not job.url:
            return ApplyResult(outcome=ApplyOutcome.FAILED, message="缺少岗位链接")
        try:
            if page.url.split("?")[0] != job.url.split("?")[0]:
                await page.goto(job.url, wait_until="domcontentloaded")
                await human_delay(1.2, 2.5)

            # 先看页面是否已经是「已申请/已投递」状态。
            if await self._already_applied(page):
                return ApplyResult(outcome=ApplyOutcome.ALREADY_APPLIED, message="已投递过该岗位")

            apply_btn = page.locator(SEL_APPLY_BTN).first
            if not await apply_btn.count():
                return ApplyResult(outcome=ApplyOutcome.SKIPPED, message="未找到申请按钮（可能岗位已关闭）")
            btn_text = (await apply_btn.inner_text() or "").strip()
            if "已申请" in btn_text or "已投递" in btn_text:
                return ApplyResult(outcome=ApplyOutcome.ALREADY_APPLIED, message="已投递过该岗位")

            if self.dry_run:
                return ApplyResult(
                    outcome=ApplyOutcome.SUBMITTED,
                    message="(dry-run) 将点击「申请职位」提交简历",
                )

            await apply_btn.click()
            await human_delay(1.5, 3.0)

            # 投递后可能弹出限额提示 / 确认弹窗。
            if await self._hit_limit(page):
                return ApplyResult(outcome=ApplyOutcome.LIMIT_REACHED, message="今日申请次数已达上限（约 100 次/天）")

            # 部分模板会再弹一个确认按钮。
            await self._confirm(page)
            await human_delay(1.0, 2.0)

            if await self._hit_limit(page):
                return ApplyResult(outcome=ApplyOutcome.LIMIT_REACHED, message="今日申请次数已达上限（约 100 次/天）")
            if await self._already_applied(page):
                return ApplyResult(outcome=ApplyOutcome.SUBMITTED, message="已提交申请")
            return ApplyResult(outcome=ApplyOutcome.SKIPPED, message="未确认申请成功，需人工检查")
        except Exception as exc:  # noqa: BLE001
            logger.warning("投递失败 (%s): %s", job.short(), exc)
            return ApplyResult(outcome=ApplyOutcome.FAILED, message=str(exc))

    async def _already_applied(self, page: Any) -> bool:
        for marker in ("已申请", "已投递", "申请成功", "投递成功"):
            try:
                if await page.locator(f"text={marker}").first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    async def _hit_limit(self, page: Any) -> bool:
        for marker in ("申请次数已达上限", "今日申请", "已达上限", "次数已用完", "今日投递已达上限"):
            try:
                if await page.locator(f"text={marker}").first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    async def _confirm(self, page: Any) -> None:
        # 投递确认弹窗里的「确定/确认投递」按钮（若存在）。
        try:
            confirm = page.locator(
                "button:has-text('确定'), button:has-text('确认投递'), "
                ".dialog button:has-text('确认'), .modal button:has-text('确定')"
            ).first
            if await confirm.count():
                await confirm.click()
        except Exception:  # noqa: BLE001
            pass

    # --------------------------------------------------------------- helpers
    async def _scroll(self, page: Any) -> None:
        """Trigger lazy-loaded cards by scrolling the results in a few steps."""
        for _ in range(4):
            await page.mouse.wheel(0, int(jitter(600, 1100)))
            await asyncio.sleep(jitter(0.4, 0.9))

    async def _wait_for_cards(self, page: Any) -> None:
        try:
            await page.locator(SEL_JOB_CARD).first.wait_for(state="attached", timeout=12000)
        except Exception as exc:  # noqa: BLE001
            logger.debug("等待岗位卡片超时或无结果: %s", exc)
