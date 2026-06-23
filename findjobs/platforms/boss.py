"""Boss直聘 (zhipin.com) adapter — the flagship platform.

On Boss直聘 there is no "submit résumé" button: you *chat* with the recruiter,
and the first message you send is effectively the application. That makes it the
platform where AI-native automation matters most — a tailored opening line plus
auto-reply to the follow-up questions is the whole game. This adapter therefore
implements the full surface: login, search, detail, apply-by-greeting, and the
conversation flow used by the auto-chat loop.

Selectors are written defensively (several candidates per element, attribute- and
text-based where possible) because Boss直聘's markup changes periodically. When a
selector goes stale the adapter degrades to a partial result and logs a warning
rather than crashing the run. If apply consistently fails, update the selector
constants near the top of this file.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..browser.humanize import human_delay, human_type, jitter
from ..models import ChatMessage, Job, JobType
from ..models import Platform as P
from ..parsing import parse_salary
from .base import AdapterContract, ApplyOutcome, ApplyResult, Conversation, Platform, SelectorProbe

logger = logging.getLogger("findjobs.platform.boss")

BASE = "https://www.zhipin.com"

# Common city codes used by Boss直聘's `city` query param. Names are also
# accepted and mapped here; unknown values are passed through as-is.
CITY_CODES = {
    "全国": "100010000",
    "北京": "101010100",
    "上海": "101020100",
    "广州": "101280100",
    "深圳": "101280600",
    "杭州": "101210100",
    "成都": "101270100",
    "武汉": "101200100",
    "南京": "101190100",
    "西安": "101110100",
    "苏州": "101190400",
    "天津": "101030100",
    "重庆": "101040100",
    "长沙": "101250100",
    "郑州": "101180100",
    "杭州市": "101210100",
}

# --- selector candidates (update here if Boss直聘 changes its markup) ---------
SEL_JOB_CARD = "li.job-card-wrapper, .job-card-wrapper, ul.job-list-box > li"
SEL_JOB_NAME = ".job-name, .job-card-left .job-title .job-name, span.job-name"
SEL_SALARY = ".salary, .job-salary"
SEL_COMPANY = ".company-name, .company-name a, .boss-info .company-name"
SEL_TAGS = ".tag-list li, .job-card-footer .tag-list li, .job-tags span"
SEL_AREA = ".job-area, .company-location, .job-card-left .job-area-wrapper"
SEL_HR = ".info-public, .boss-name, .recruiter-name, .info-public em"
SEL_CARD_LINK = "a.job-card-left, a.job-name, .job-card-body a"

SEL_DETAIL_JD = ".job-sec-text, .job-detail-section .text, .job-detail .text"
SEL_DETAIL_HR_NAME = ".boss-info-attr, .name, .boss-info .name"
SEL_DETAIL_HR_ACTIVE = ".boss-active-time, .job-boss-info .boss-active-time"
SEL_CHAT_BTN = (
    "a.btn-startchat, .btn-startchat, a:has-text('立即沟通'), "
    "a:has-text('继续沟通'), button:has-text('立即沟通')"
)
SEL_CHAT_INPUT = "#boss-chat-input, .chat-input, [contenteditable='true'], textarea#chat-input"
SEL_CHAT_SEND = ".chat-op .send-message, button:has-text('发送'), .send-message"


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


async def _any_attr(node: Any, attrs: tuple[str, ...]) -> str:
    for attr in attrs:
        try:
            val = await node.get_attribute(attr)
            if val:
                return val
        except Exception:  # noqa: BLE001
            pass
    for attr in attrs:
        try:
            loc = node.locator(f"[{attr}]").first
            if await loc.count():
                val = await loc.get_attribute(attr)
                if val:
                    return val
        except Exception:  # noqa: BLE001
            pass
    return ""


def _contact_selector(contact_id: str) -> str:
    safe = contact_id.replace("\\", "\\\\").replace('"', '\\"')
    return f'[data-id="{safe}"], [data-uid="{safe}"], [data-cid="{safe}"]'


class BossPlatform(Platform):
    platform = P.BOSS
    supports_chat = True

    def contract(self) -> AdapterContract:
        return AdapterContract(
            platform=self.platform,
            search=[
                SelectorProbe(name="job_card", selectors=[SEL_JOB_CARD]),
                SelectorProbe(name="job_name", selectors=[SEL_JOB_NAME]),
                SelectorProbe(name="company", selectors=[SEL_COMPANY]),
            ],
            detail=[
                SelectorProbe(name="description", selectors=[SEL_DETAIL_JD], required=False),
                SelectorProbe(name="hr_name", selectors=[SEL_DETAIL_HR_NAME], required=False),
            ],
            apply=[
                SelectorProbe(name="chat_button", selectors=[SEL_CHAT_BTN]),
                SelectorProbe(name="chat_input", selectors=[SEL_CHAT_INPUT]),
                SelectorProbe(name="send", selectors=[SEL_CHAT_SEND]),
            ],
            chat=[
                SelectorProbe(name="chat_input", selectors=[SEL_CHAT_INPUT]),
                SelectorProbe(name="send", selectors=[SEL_CHAT_SEND]),
            ],
            login_markers=["登录", "扫码"],
            limit_markers=["今日沟通人数已达上限", "操作过于频繁"],
        )

    # ----------------------------------------------------------------- auth
    async def ensure_login(self, page: Any, *, timeout: float = 180.0) -> bool:
        await page.goto(f"{BASE}/web/geek/job-recommend", wait_until="domcontentloaded")
        await human_delay(1.0, 2.0)
        if await self._is_logged_in(page):
            logger.info("Boss直聘 已登录")
            return True

        logger.warning("Boss直聘 未登录 —— 请在打开的浏览器中扫码登录（最多等待 %.0f 秒）", timeout)
        await page.goto(f"{BASE}/web/user/?ka=header-login", wait_until="domcontentloaded")
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(3)
            if await self._is_logged_in(page):
                logger.info("Boss直聘 登录成功")
                return True
        logger.error("Boss直聘 登录超时")
        return False

    async def _is_logged_in(self, page: Any) -> bool:
        # Logged-in pages expose the user nav / avatar; logged-out show a 登录 link.
        for sel in (".nav-figure", ".user-nav", "a[ka='header-username']", ".geek-nav"):
            try:
                if await page.locator(sel).first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        # Fallback: presence of a visible "登录/注册" entry means logged out.
        try:
            login_link = page.locator("a:has-text('登录'), a.btn-login").first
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
            url = (
                f"{BASE}/web/geek/job?query={quote(keyword)}"
                f"&city={city_code}&page={page_no}"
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
            logger.info("Boss直聘 第 %s 页解析到 %s 个岗位", page_no, page_jobs)
            if page_jobs == 0:
                break

    async def _parse_card(self, card: Any) -> Job | None:
        try:
            href = await _attr(card, SEL_CARD_LINK, "href")
            if not href:
                return None
            url = href if href.startswith("http") else f"{BASE}{href}"
            external_id = self._extract_job_id(href)
            title = await _text(card, SEL_JOB_NAME)
            salary_raw = await _text(card, SEL_SALARY)
            company = await _text(card, SEL_COMPANY)
            area = await _text(card, SEL_AREA)
            hr = await _text(card, SEL_HR)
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
                platform=P.BOSS,
                external_id=external_id or url,
                url=url,
                title=title,
                company=company,
                location=area or None,
                salary=parse_salary(salary_raw),
                job_type=JobType.FULL_TIME,
                tags=tags,
                hr_name=hr or None,
                raw={"href": href},
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("解析卡片失败: %s", exc)
            return None

    @staticmethod
    def _extract_job_id(href: str) -> str:
        # hrefs look like /job_detail/<encrypted>.html?lid=...&securityId=...
        part = href.split("?")[0]
        seg = part.rstrip("/").split("/")[-1]
        return seg.replace(".html", "")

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
            hr_active = await _text(page, SEL_DETAIL_HR_ACTIVE)
            if hr_active:
                job.hr_active = hr_active
            hr_name = await _text(page, SEL_DETAIL_HR_NAME)
            if hr_name and not job.hr_name:
                job.hr_name = hr_name
        except Exception as exc:  # noqa: BLE001
            logger.warning("获取岗位详情失败 (%s): %s", job.short(), exc)
        return job

    # ---------------------------------------------------------------- apply
    async def apply(self, page: Any, job: Job, greeting: str) -> ApplyResult:
        if not job.url:
            return ApplyResult(outcome=ApplyOutcome.FAILED, message="缺少岗位链接")
        try:
            if page.url.split("?")[0] != job.url.split("?")[0]:
                await page.goto(job.url, wait_until="domcontentloaded")
                await human_delay(1.2, 2.5)

            chat_btn = page.locator(SEL_CHAT_BTN).first
            if not await chat_btn.count():
                return ApplyResult(outcome=ApplyOutcome.SKIPPED, message="未找到沟通按钮（可能岗位已关闭）")
            btn_text = (await chat_btn.inner_text() or "").strip()
            if "继续沟通" in btn_text:
                return ApplyResult(outcome=ApplyOutcome.ALREADY_APPLIED, message="已沟通过该岗位")

            if self.dry_run:
                return ApplyResult(
                    outcome=ApplyOutcome.SUBMITTED,
                    message=f"(dry-run) 将发送打招呼: {greeting[:40]}…",
                )

            await chat_btn.click()
            await human_delay(1.5, 3.0)

            # A login/verify wall sometimes appears here.
            if await self._hit_limit(page):
                return ApplyResult(outcome=ApplyOutcome.LIMIT_REACHED, message="今日沟通次数已达上限")

            inp = page.locator(SEL_CHAT_INPUT).first
            if not await inp.count():
                return ApplyResult(outcome=ApplyOutcome.FAILED, message="未找到聊天输入框")
            await human_type(inp, greeting)
            await human_delay(0.4, 1.0)
            await self._send(page, inp)
            await human_delay(1.0, 2.0)
            return ApplyResult(outcome=ApplyOutcome.SUBMITTED, message="已发送打招呼")
        except Exception as exc:  # noqa: BLE001
            logger.warning("投递失败 (%s): %s", job.short(), exc)
            return ApplyResult(outcome=ApplyOutcome.FAILED, message=str(exc))

    async def _hit_limit(self, page: Any) -> bool:
        for marker in ("今日沟通", "上限", "达到上限", "次数已用完"):
            try:
                if await page.locator(f"text={marker}").first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    async def _send(self, page: Any, inp: Any) -> None:
        send_btn = page.locator(SEL_CHAT_SEND).first
        if await send_btn.count():
            await send_btn.click()
        else:
            await inp.press("Enter")

    # ----------------------------------------------------------------- chat
    async def list_conversations(self, page: Any) -> list[Conversation]:
        convos: list[Conversation] = []
        try:
            await page.goto(f"{BASE}/web/geek/chat", wait_until="domcontentloaded")
            await human_delay(1.5, 3.0)
            items = page.locator(".user-list li, .chat-list li, .geek-item-wrap")
            for i in range(min(await items.count(), 50)):
                it = items.nth(i)
                name = await _text(it, ".name-box .name, .name, .geek-name")
                last = await _text(it, ".push-text, .last-msg-text, .gray")
                unread = bool(await it.locator(".badge-count, .red-dot, .unread").first.count())
                cid = await _any_attr(it, ("data-id", "data-uid", "data-cid")) or f"idx-{i}"
                convos.append(
                    Conversation(
                        platform=P.BOSS,
                        contact_id=cid,
                        contact_name=name,
                        unread=unread,
                        messages=[ChatMessage(role="recruiter", text=last)] if last else [],
                        raw={"index": i},
                    )
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("获取会话列表失败: %s", exc)
        return convos

    async def read_conversation(self, page: Any, convo: Conversation) -> Conversation:
        try:
            idx = convo.raw.get("index", 0)
            items = page.locator(".user-list li, .chat-list li, .geek-item-wrap")
            clicked = False
            if not str(convo.contact_id).startswith("idx-"):
                stable = page.locator(_contact_selector(convo.contact_id)).first
                if await stable.count():
                    await stable.click()
                    clicked = True
            if not clicked and idx < await items.count():
                await items.nth(idx).click()
                clicked = True
            if clicked:
                await human_delay(1.0, 2.0)
            msgs: list[ChatMessage] = []
            bubbles = page.locator(".chat-message-list .message-item, .chat-content .item")
            for i in range(min(await bubbles.count(), 40)):
                b = bubbles.nth(i)
                txt = (await b.inner_text()).strip()
                if not txt:
                    continue
                cls = (await b.get_attribute("class")) or ""
                role = "candidate" if ("item-myself" in cls or "myself" in cls) else "recruiter"
                msgs.append(ChatMessage(role=role, text=txt))
            convo.messages = msgs or convo.messages
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取会话失败: %s", exc)
        return convo

    async def send_message(self, page: Any, convo: Conversation, text: str) -> bool:
        try:
            inp = page.locator(SEL_CHAT_INPUT).first
            if not await inp.count():
                return False
            await human_type(inp, text)
            await human_delay(0.4, 1.0)
            await self._send(page, inp)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("发送消息失败: %s", exc)
            return False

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
