"""猎聘 (liepin.com) adapter.

猎聘 的投递模型有两条主线：一是「投递简历」——直接把简历投给该岗位（一步到位，
之后等待 HR 处理）；二是「立即沟通 / 直接沟通」——和 HR 或猎头进入聊天，第一条
消息就相当于打招呼。本适配器优先走聊天流（和 Boss直聘 一致，方便复用自动回复回路），
当页面只有「投递简历」按钮时则退化为直接投递。

和其它适配器一样，选择器写得很「防御」（每个元素准备多个候选，尽量用属性 / 文本
匹配），因为猎聘的页面结构会不定期改版。一旦某个选择器失效，适配器只会记录告警并
返回部分结果，而不会让整轮任务崩溃。如果投递持续失败，请更新本文件顶部的选择器常量。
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

logger = logging.getLogger("findjobs.platform.liepin")

BASE = "https://www.liepin.com"

# 猎聘搜索使用 `dqs` 城市编码（city districts）。下面收录了主要城市的常用编码；
# 名称也接受并在这里映射，未知的城市名按原样透传给 URL。
# 注意：这些编码可能随猎聘改版而变化，如搜索定位不准请在此更新。
CITY_CODES = {
    "北京": "010",
    "上海": "020",
    "广州": "050020",
    "深圳": "050090",
    "杭州": "070020",
    "成都": "280020",
    "武汉": "170020",
    "南京": "060080",
    "西安": "270020",
    "苏州": "060020",
    "天津": "030",
    "重庆": "040",
    "长沙": "190020",
    "郑州": "150020",
}

# --- selector candidates (update here if 猎聘 changes its markup) --------------
SEL_JOB_CARD = (
    ".job-card-pc-container, ul.job-list-box > li, .job-detail-box, "
    ".job-list-item, li.job-card-box"
)
SEL_JOB_NAME = ".job-title-box .job-title, .job-name, .job-title, .ellipsis-1"
SEL_SALARY = ".job-salary, .salary, .job-salary-box"
SEL_COMPANY = ".company-name, .company-info .company-name, .comp-name a, .comp-name"
SEL_TAGS = ".job-labels-box span, .job-tags span, .labels-tag, .job-dq-box span"
SEL_AREA = ".job-dq-box, .job-area, .job-tags-box .area, .ellipsis-1.dq"
SEL_HR = ".recruiter-name, .recruiter-info .name, .contact-name"
SEL_CARD_LINK = "a.job-card-box, a.job-detail-box, .job-title-box a, a[href*='/job/']"

SEL_DETAIL_JD = (
    ".job-intro-content, .job-detail-content, .paragraph .content, "
    ".content-word, .job-description, dd.job-description"
)
SEL_DETAIL_HR_NAME = ".recruiter-name, .recruiter-info .name, .contact-name"
SEL_DETAIL_HR_ACTIVE = ".recruiter-online, .online-status, .active-time"

SEL_APPLY_BTN = (
    "a:has-text('投递简历'), button:has-text('投递简历'), "
    ".apply-btn, a:has-text('立即投递')"
)
SEL_CHAT_BTN = (
    "a:has-text('立即沟通'), button:has-text('立即沟通'), "
    "a:has-text('直接沟通'), button:has-text('直接沟通'), "
    ".btn-chat, a.chat-btn"
)
SEL_CHAT_INPUT = (
    ".im-input, .chat-input textarea, textarea.chat-input, "
    "[contenteditable='true'], textarea#chat-input"
)
SEL_CHAT_SEND = (
    ".im-send-btn, button:has-text('发送'), .send-btn, .chat-op .send-message"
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


class LiepinPlatform(Platform):
    platform = P.LIEPIN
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
                SelectorProbe(name="apply_button", selectors=[SEL_APPLY_BTN], required=False),
                SelectorProbe(name="chat_button", selectors=[SEL_CHAT_BTN], required=False),
            ],
            chat=[
                SelectorProbe(name="chat_input", selectors=[SEL_CHAT_INPUT]),
                SelectorProbe(name="send", selectors=[SEL_CHAT_SEND]),
            ],
            login_markers=["登录", "扫码"],
            limit_markers=["今日", "上限", "频繁"],
        )

    # ----------------------------------------------------------------- auth
    async def ensure_login(self, page: Any, *, timeout: float = 180.0) -> bool:
        await page.goto(f"{BASE}/", wait_until="domcontentloaded")
        await human_delay(1.0, 2.0)
        if await self._is_logged_in(page):
            logger.info("猎聘 已登录")
            return True

        logger.warning("猎聘 未登录 —— 请在打开的浏览器中扫码登录（最多等待 %.0f 秒）", timeout)
        try:
            await page.goto(f"{BASE}/account/login", wait_until="domcontentloaded")
        except Exception as exc:  # noqa: BLE001 - 登录页地址可能改版，失败不致命
            logger.debug("打开登录页失败: %s", exc)
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(3)
            if await self._is_logged_in(page):
                logger.info("猎聘 登录成功")
                return True
        logger.error("猎聘 登录超时")
        return False

    async def _is_logged_in(self, page: Any) -> bool:
        # 已登录页面会暴露用户头像 / 用户导航；未登录则展示「登录」入口。
        for sel in (
            ".user-avatar",
            ".header-user",
            ".user-info",
            "a[href*='/usercenter']",
            ".__menu-user",
        ):
            try:
                if await page.locator(sel).first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        # 兜底：可见的「登录/注册」入口意味着仍未登录。
        try:
            login_link = page.locator(
                "a:has-text('登录'), a.login, .login-btn, a:has-text('注册')"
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
        city_code = CITY_CODES.get(city or "", city or "")
        seen: set[str] = set()
        # 猎聘的 curPage 是 0 起始的，因此遍历 0..max_pages-1。
        for page_no in range(0, max_pages):
            url = (
                f"{BASE}/zhaopin/?key={quote(keyword)}"
                f"&dqs={city_code}&curPage={page_no}"
            )
            try:
                await page.goto(url, wait_until="domcontentloaded")
            except Exception as exc:  # noqa: BLE001
                logger.warning("打开搜索页失败 (curPage=%s): %s", page_no, exc)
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
            logger.info("猎聘 第 %s 页解析到 %s 个岗位", page_no, page_jobs)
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
                platform=P.LIEPIN,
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
        # 猎聘的 href 形如 /job/1234567890.shtml?... 或 /a/<encrypted>.shtml
        part = href.split("?")[0]
        seg = part.rstrip("/").split("/")[-1]
        return seg.replace(".shtml", "").replace(".html", "")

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

            # 优先走聊天流（可复用自动回复回路），没有沟通按钮时退化为直接投递简历。
            chat_btn = page.locator(SEL_CHAT_BTN).first
            apply_btn = page.locator(SEL_APPLY_BTN).first
            has_chat = bool(await chat_btn.count())
            has_apply = bool(await apply_btn.count())

            if not has_chat and not has_apply:
                return ApplyResult(
                    outcome=ApplyOutcome.SKIPPED,
                    message="未找到沟通/投递按钮（可能岗位已关闭）",
                )

            # 判断是否已投递 / 已沟通过：按钮文案常见「已投递」「继续沟通」。
            for btn in (chat_btn if has_chat else None, apply_btn if has_apply else None):
                if btn is None:
                    continue
                try:
                    btn_text = (await btn.inner_text() or "").strip()
                except Exception:  # noqa: BLE001
                    btn_text = ""
                if any(m in btn_text for m in ("已投递", "继续沟通", "已沟通", "已申请")):
                    return ApplyResult(
                        outcome=ApplyOutcome.ALREADY_APPLIED,
                        message=f"已处理过该岗位（{btn_text}）",
                    )

            if self.dry_run:
                mode = "打招呼" if has_chat else "投递简历"
                return ApplyResult(
                    outcome=ApplyOutcome.SUBMITTED,
                    message=f"(dry-run) 将{mode}: {greeting[:40]}…",
                )

            if has_chat:
                return await self._apply_via_chat(page, chat_btn, greeting, job)
            return await self._apply_via_submit(page, apply_btn, job)
        except Exception as exc:  # noqa: BLE001
            logger.warning("投递失败 (%s): %s", job.short(), exc)
            return ApplyResult(outcome=ApplyOutcome.FAILED, message=str(exc))

    async def _apply_via_chat(
        self, page: Any, chat_btn: Any, greeting: str, job: Job
    ) -> ApplyResult:
        await chat_btn.click()
        await human_delay(1.5, 3.0)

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

    async def _apply_via_submit(self, page: Any, apply_btn: Any, job: Job) -> ApplyResult:
        await apply_btn.click()
        await human_delay(1.5, 3.0)

        if await self._hit_limit(page):
            return ApplyResult(outcome=ApplyOutcome.LIMIT_REACHED, message="今日投递次数已达上限")

        # 部分岗位投递后会弹出确认框，尝试点击确认按钮（不存在也无所谓）。
        try:
            confirm = page.locator(
                "button:has-text('确认'), button:has-text('确定'), "
                ".confirm-btn, .dialog-footer button:has-text('投递')"
            ).first
            if await confirm.count():
                await confirm.click()
                await human_delay(0.8, 1.6)
        except Exception:  # noqa: BLE001
            pass
        if await self._already_applied(page):
            return ApplyResult(outcome=ApplyOutcome.SUBMITTED, message="已投递简历")
        return ApplyResult(outcome=ApplyOutcome.SKIPPED, message="未确认投递成功，需人工检查")

    async def _already_applied(self, page: Any) -> bool:
        for marker in ("已投递", "已申请", "投递成功", "申请成功", "已处理"):
            try:
                if await page.locator(f"text={marker}").first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    async def _hit_limit(self, page: Any) -> bool:
        for marker in ("今日沟通", "今日投递", "上限", "达到上限", "次数已用完", "已达每日上限"):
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
            await page.goto(f"{BASE}/im/chat", wait_until="domcontentloaded")
            await human_delay(1.5, 3.0)
            items = page.locator(".im-conversation-item, .chat-list li, .conversation-item")
            for i in range(min(await items.count(), 50)):
                it = items.nth(i)
                name = await _text(it, ".contact-name, .name, .nick-name")
                last = await _text(it, ".last-message, .last-msg-text, .preview-text")
                unread = bool(
                    await it.locator(".unread-count, .badge-count, .red-dot, .unread").first.count()
                )
                cid = await _any_attr(it, ("data-id", "data-uid", "data-cid")) or f"idx-{i}"
                convos.append(
                    Conversation(
                        platform=P.LIEPIN,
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
            items = page.locator(".im-conversation-item, .chat-list li, .conversation-item")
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
            bubbles = page.locator(".im-message-item, .message-item, .chat-content .item")
            for i in range(min(await bubbles.count(), 40)):
                b = bubbles.nth(i)
                txt = (await b.inner_text()).strip()
                if not txt:
                    continue
                cls = (await b.get_attribute("class")) or ""
                role = "candidate" if ("self" in cls or "myself" in cls or "is-mine" in cls) else "recruiter"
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
        """通过分几步滚动触发懒加载的岗位卡片。"""
        for _ in range(4):
            await page.mouse.wheel(0, int(jitter(600, 1100)))
            await asyncio.sleep(jitter(0.4, 0.9))

    async def _wait_for_cards(self, page: Any) -> None:
        try:
            await page.locator(SEL_JOB_CARD).first.wait_for(state="attached", timeout=12000)
        except Exception as exc:  # noqa: BLE001
            logger.debug("等待岗位卡片超时或无结果: %s", exc)
