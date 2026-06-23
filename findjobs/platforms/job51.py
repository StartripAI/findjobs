"""前程无忧 / 51job (we.51job.com) adapter.

Unlike Boss直聘, 51job follows the classic "submit your résumé" model: you do
not chat with a recruiter to apply. Instead you open a job, click 「申请职位」/
「投递」, and the platform attaches one of your online résumés to the posting.
There is no conversation flow, so :attr:`supports_chat` is ``False`` and the
chat methods inherited from :class:`Platform` stay as no-ops.

51job's search is a JavaScript-heavy single-page app (the ``/pc/search`` route
renders job cards client-side after an XHR), so the adapter waits for content,
scrolls to trigger lazy loading, and uses several defensive selector candidates
per element — the rendered class names are obfuscated and change periodically.
When a selector goes stale the adapter degrades to a partial :class:`Job` and
logs a warning rather than crashing the run; if apply consistently fails, update
the selector constants near the top of this file.

Anti-bot caveat: 51job is aggressive about automation (sliding-puzzle captchas,
device fingerprinting) and enforces a per-day submission cap — 投递 is frequently
blocked outright. The adapter therefore paces itself with human-scale delays and
maps a refused submission to :class:`ApplyOutcome.LIMIT_REACHED` so the pipeline
can stop early instead of burning the quota.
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

logger = logging.getLogger("findjobs.platform.job51")

BASE = "https://we.51job.com"

# 51job 的 `jobArea` 区域编码。下列为常见城市的已知取值；51job 偶尔会调整编码，
# 如发现搜索结果异常请在此更新。未命中的城市原样透传（让站点自行解析或忽略）。
CITY_CODES = {
    "北京": "010000",
    "上海": "020000",
    "广州": "030200",
    "深圳": "040000",
    "杭州": "080200",
    "成都": "090200",
}

# --- selector candidates (update here if 51job changes its markup) ------------
# 51job 渲染后的 class 名经过混淆，故每项给出多个候选，并尽量用属性/包含匹配。
SEL_JOB_CARD = (
    ".joblist .joblist-item, .j_joblist .e, div[class*='joblist-item'], "
    "div[class*='joblist'] > div[class*='item']"
)
SEL_JOB_NAME = (
    ".jname, .job-name, span[class*='jname'], a[class*='jname'], "
    ".joblist-item-job .jname"
)
SEL_SALARY = ".sal, .salary, span[class*='sal'], span[class*='salary']"
SEL_COMPANY = (
    ".cname, .company-name, a[class*='cname'], span[class*='cname'], "
    ".joblist-item-comp .cname"
)
SEL_AREA = ".area, .job-area, span[class*='area'], span[class*='d_at']"
SEL_TAGS = (
    ".tags .tag, .tag, .joblist-item-job .tags span, span[class*='tag'], "
    "ul[class*='tag'] li"
)
SEL_CARD_LINK = "a[href*='/job/'], a[href*='jobid'], a[class*='jname'], a"

SEL_DETAIL_JD = (
    ".job-info-content, .bmsg.job_msg, .job_msg, div[class*='job-detail'], "
    "div[class*='job-info'], .tCompany_main .job_msg"
)

# 投递相关按钮（多语言/多版本兜底）。
SEL_APPLY_BTN = (
    "button:has-text('申请职位'), a:has-text('申请职位'), "
    "button:has-text('立即投递'), a:has-text('立即投递'), "
    "button:has-text('投递'), a:has-text('投递'), "
    ".but_box .but_001, a.but_001, button[class*='apply']"
)
# 选择在线简历后的确认/提交按钮（弹窗内）。
SEL_APPLY_CONFIRM = (
    "button:has-text('确定'), button:has-text('确认投递'), "
    "button:has-text('提交'), a:has-text('确定'), .ttd_btn a, "
    "div[class*='dialog'] button:has-text('投递')"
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


class Job51Platform(Platform):
    platform = P.JOB51
    # 51job 走「投递简历」模式而非聊天，故不支持自动沟通/回复流程。
    supports_chat = False

    def contract(self) -> AdapterContract:
        return AdapterContract(
            platform=self.platform,
            search=[
                SelectorProbe(name="job_card", selectors=[SEL_JOB_CARD]),
                SelectorProbe(name="job_name", selectors=[SEL_JOB_NAME]),
                SelectorProbe(name="company", selectors=[SEL_COMPANY]),
            ],
            detail=[SelectorProbe(name="description", selectors=[SEL_DETAIL_JD], required=False)],
            apply=[
                SelectorProbe(name="apply_button", selectors=[SEL_APPLY_BTN]),
                SelectorProbe(name="confirm_button", selectors=[SEL_APPLY_CONFIRM], required=False),
            ],
            login_markers=["登录", "扫码"],
            limit_markers=["上限", "频繁", "验证码"],
        )

    # ----------------------------------------------------------------- auth
    async def ensure_login(self, page: Any, *, timeout: float = 180.0) -> bool:
        await page.goto(f"{BASE}/pc/search", wait_until="domcontentloaded")
        await human_delay(1.5, 3.0)
        if await self._is_logged_in(page):
            logger.info("前程无忧 已登录")
            return True

        logger.warning("前程无忧 未登录 —— 请在打开的浏览器中登录（最多等待 %.0f 秒）", timeout)
        try:
            await page.goto("https://login.51job.com/login.php", wait_until="domcontentloaded")
        except Exception as exc:  # noqa: BLE001
            logger.warning("打开登录页失败: %s", exc)
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(3)
            if await self._is_logged_in(page):
                logger.info("前程无忧 登录成功")
                return True
        logger.error("前程无忧 登录超时")
        return False

    async def _is_logged_in(self, page: Any) -> bool:
        # 已登录页面会显示用户名/头像/「我的51job」等入口；未登录则显示「登录」链接。
        for sel in (
            ".uname",
            ".user-name",
            "a[href*='i.51job.com']",
            "a:has-text('我的51job')",
            ".u-tit",
        ):
            try:
                if await page.locator(sel).first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        # 兜底：存在可见的「登录/注册」入口即视为未登录。
        try:
            login_link = page.locator(
                "a:has-text('登录'), a[href*='login.51job.com'], .login"
            ).first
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
        area_code = CITY_CODES.get(city or "", city or "")
        seen: set[str] = set()
        for page_no in range(1, max_pages + 1):
            url = (
                f"{BASE}/pc/search?keyword={quote(keyword)}"
                f"&jobArea={area_code}&pageNum={page_no}"
            )
            try:
                await page.goto(url, wait_until="domcontentloaded")
            except Exception as exc:  # noqa: BLE001
                logger.warning("打开搜索页失败 (page=%s): %s", page_no, exc)
                break
            # SPA：内容由 JS 异步渲染，先等卡片出现再解析。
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
            logger.info("前程无忧 第 %s 页解析到 %s 个岗位", page_no, page_jobs)
            if page_jobs == 0:
                break

    async def _wait_for_cards(self, page: Any) -> None:
        """等待 SPA 渲染出岗位卡片（最多约 12 秒），失败不抛出。"""
        try:
            await page.locator(SEL_JOB_CARD).first.wait_for(
                state="attached", timeout=12000
            )
        except Exception:  # noqa: BLE001 - 无结果或渲染慢，交给后续 count 判断
            pass

    async def _parse_card(self, card: Any) -> Job | None:
        try:
            href = await _attr(card, SEL_CARD_LINK, "href")
            url = ""
            if href:
                url = href if href.startswith("http") else f"{BASE}{href}"
            external_id = self._extract_job_id(href) if href else ""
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
            # 没有任何可用标识时放弃这张卡片，避免产生无意义的占位 Job。
            if not (external_id or url or title):
                return None
            return Job(
                platform=P.JOB51,
                external_id=external_id or url or title,
                url=url or None,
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
        # 详情链接形如 /job/<jobid>.html 或带 jobid=<...> 查询参数。
        part = href.split("?")[0]
        seg = part.rstrip("/").split("/")[-1]
        seg = seg.replace(".html", "")
        if seg:
            return seg
        # 退而从查询串里找 jobid。
        for kv in href.split("?")[-1].split("&"):
            if kv.startswith("jobid="):
                return kv.split("=", 1)[1]
        return ""

    # --------------------------------------------------------------- detail
    async def fetch_detail(self, page: Any, job: Job) -> Job:
        if not job.url:
            return job
        try:
            await page.goto(job.url, wait_until="domcontentloaded")
            await human_delay(1.5, 3.0)
            jd = await _text(page, SEL_DETAIL_JD)
            if jd:
                job.description = jd
        except Exception as exc:  # noqa: BLE001
            logger.warning("获取岗位详情失败 (%s): %s", job.short(), exc)
        return job

    # ---------------------------------------------------------------- apply
    async def apply(self, page: Any, job: Job, greeting: str) -> ApplyResult:
        # 注意：51job 反爬较强（滑块验证码、设备指纹）且有每日投递上限，投递常被拦截。
        # 这里的 ``greeting`` 在 51job 模式下基本用不上（投递不附带打招呼语），保留参数
        # 仅为兼容统一的 Platform.apply 接口。
        if not job.url:
            return ApplyResult(outcome=ApplyOutcome.FAILED, message="缺少岗位链接")
        try:
            if page.url.split("?")[0] != job.url.split("?")[0]:
                await page.goto(job.url, wait_until="domcontentloaded")
                await human_delay(1.5, 3.0)

            # 先看是否已经投递过。
            if await self._already_applied(page):
                return ApplyResult(outcome=ApplyOutcome.ALREADY_APPLIED, message="已申请该岗位")

            apply_btn = page.locator(SEL_APPLY_BTN).first
            if not await apply_btn.count():
                return ApplyResult(
                    outcome=ApplyOutcome.SKIPPED,
                    message="未找到申请按钮（可能岗位已关闭或仅支持官网投递）",
                )
            btn_text = (await apply_btn.inner_text() or "").strip()
            if "已申请" in btn_text or "已投递" in btn_text:
                return ApplyResult(outcome=ApplyOutcome.ALREADY_APPLIED, message="已申请该岗位")

            if self.dry_run:
                return ApplyResult(
                    outcome=ApplyOutcome.SUBMITTED,
                    message="(dry-run) 将点击「申请职位」投递在线简历",
                )

            await apply_btn.click()
            await human_delay(1.5, 3.0)

            # 点击后可能弹出每日上限/反爬拦截提示。
            if await self._hit_limit(page):
                return ApplyResult(outcome=ApplyOutcome.LIMIT_REACHED, message="今日投递次数已达上限或被拦截")

            # 部分岗位会弹出「选择在线简历」对话框，需再点一次确认/投递。
            confirm = page.locator(SEL_APPLY_CONFIRM).first
            if await confirm.count():
                await confirm.click()
                await human_delay(1.5, 3.0)
                if await self._hit_limit(page):
                    return ApplyResult(
                        outcome=ApplyOutcome.LIMIT_REACHED, message="今日投递次数已达上限或被拦截"
                    )

            if await self._already_applied(page):
                return ApplyResult(outcome=ApplyOutcome.SUBMITTED, message="已投递简历")
            return ApplyResult(outcome=ApplyOutcome.SKIPPED, message="未确认投递成功，需人工检查")
        except Exception as exc:  # noqa: BLE001
            logger.warning("投递失败 (%s): %s", job.short(), exc)
            return ApplyResult(outcome=ApplyOutcome.FAILED, message=str(exc))

    async def _already_applied(self, page: Any) -> bool:
        for marker in ("已申请", "已投递", "您已成功申请", "投递成功"):
            try:
                if await page.locator(f"text={marker}").first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    async def _hit_limit(self, page: Any) -> bool:
        # 51job 每日投递有上限，超限或触发反爬时给出这些提示。
        for marker in ("今日投递", "上限", "已达上限", "次数已用完", "操作过于频繁", "请稍后再试"):
            try:
                if await page.locator(f"text={marker}").first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    # --------------------------------------------------------------- helpers
    async def _scroll(self, page: Any) -> None:
        """通过分段滚动触发 SPA 的懒加载，把更多岗位卡片渲染出来。"""
        for _ in range(4):
            await page.mouse.wheel(0, int(jitter(600, 1100)))
            await asyncio.sleep(jitter(0.4, 0.9))
