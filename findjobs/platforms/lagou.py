"""拉勾网 (lagou.com) adapter — 互联网岗位的「投递简历」平台。

与 Boss直聘 不同，拉勾的主流程不是聊天，而是直接投递在线简历：在岗位页点
「投递简历」即完成应聘，部分岗位额外提供「立即沟通」入口。因此本适配器以投递
为主，把聊天当作可选的兜底（``supports_chat = False``）——一旦投递按钮缺失才
退化到沟通入口。

两个工程上的坑值得在文件顶部说清楚：

1. **混淆/哈希化的 CSS 类名。** 拉勾前端打包后类名形如 ``item__10RTO`` /
   ``position-card__abcDE``，这类后缀每次发版都会变，写死精确类名几乎必然失
   效。所以本文件**优先使用属性选择器、文本选择器以及 ``[class*='item']`` 这类
   子串匹配**，并为每个元素准备多个候选选择器，尽量在改版后仍能命中。

2. **激进的反爬与滑块验证。** 拉勾对自动化非常敏感，搜索/投递过程中频繁弹出
   滑块（拼图）验证、二次登录或风控墙，且常常**需要人工介入**才能通过。本适配器
   会把这类风控墙识别为 :class:`ApplyOutcome.LIMIT_REACHED` 并停下来，而不是硬
   闯——硬闯只会更快把账号打入小黑屋。若投递持续失败，请先到打开的浏览器里手动
   过一遍验证，再让工具继续。

选择器若失效会退化为「部分结果 + 警告日志」而非崩溃，需要调整时改本文件顶部的
选择器常量即可。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

from ..browser.humanize import human_delay, human_type, jitter
from ..models import Job, JobType
from ..models import Platform as P
from ..parsing import parse_salary
from .base import AdapterContract, ApplyOutcome, ApplyResult, Conversation, Platform, SelectorProbe

logger = logging.getLogger("findjobs.platform.lagou")

BASE = "https://www.lagou.com"

# 拉勾的 `city` 参数直接吃中文城市名（如「北京」「上海」），不像 Boss直聘 用数字
# 城市码，所以这里**不需要** CITY_CODES 映射。保留一个轻量的别名直通表，仅用于把
# 个别常见写法归一化（例如把「全国」当作不带城市）；未命中的值原样透传。
CITY_ALIASES = {
    "全国": "",          # 拉勾用空 city 表示不限城市
    "北京市": "北京",
    "上海市": "上海",
    "广州市": "广州",
    "深圳市": "深圳",
    "杭州市": "杭州",
    "成都市": "成都",
}

# --- 选择器候选（拉勾改版后在此处调整）------------------------------------------
# 注意：拉勾类名被哈希混淆，下面尽量用子串匹配 [class*='...'] 和文本/属性选择器。
SEL_JOB_CARD = (
    "[class*='item__'], div[class*='position-card'], "
    "li[class*='con_list_item'], #jobList [class*='item']"
)
SEL_JOB_NAME = (
    "a[class*='position-card-jobname'], [class*='p-top__'] a, "
    "[class*='job-name'], a[href*='/wn/jobs/'], h3"
)
SEL_SALARY = "[class*='money__'], [class*='salary'], span.money, .money"
SEL_COMPANY = (
    "[class*='company-name__'], [class*='company__'] a, "
    "[class*='company-name'], div.company a"
)
SEL_TAGS = (
    "[class*='labels__'] span, [class*='industry__'] span, "
    "[class*='il__'] span, .position-label li, [class*='tag'] span"
)
SEL_AREA = (
    "[class*='add__'], [class*='ad__'], [class*='workAddress'], "
    "[class*='location'], span.add em"
)
SEL_CARD_LINK = (
    "a[href*='/wn/jobs/'], a[href*='/jobs/'], "
    "a[class*='position-card-jobname'], a[class*='job-name']"
)

SEL_DETAIL_JD = (
    "[class*='job-detail__'], [class*='jobDescription'], "
    "[class*='content__'] [class*='detail'], .job_bt div, "
    "[class*='description'], dd.job_bt"
)
SEL_DETAIL_TITLE = (
    "[class*='position-head'] [class*='name'], h1[class*='name'], "
    ".position-head .name h1, span[class*='name__']"
)
SEL_APPLY_BTN = (
    "a:has-text('投递简历'), button:has-text('投递简历'), "
    "[class*='resume-deliver'], #cln_a, a.send-cv"
)
# 部分岗位没有投递、只有「立即沟通」，作为兜底入口。
SEL_CHAT_BTN = (
    "a:has-text('立即沟通'), button:has-text('立即沟通'), "
    "a:has-text('在线沟通'), [class*='im-chat']"
)
# 已经投递过的岗位按钮文案会变成「已投递」。
SEL_APPLIED_MARK = (
    "text=已投递, text=已应聘, a:has-text('已投递'), "
    "button:has-text('已投递'), [class*='deliver-done']"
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


class LagouPlatform(Platform):
    platform = P.LAGOU
    # 拉勾以投递为主，聊天只是少数岗位的兜底，因此不声明支持自动聊天。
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
                SelectorProbe(name="apply_button", selectors=[SEL_APPLY_BTN], required=False),
                SelectorProbe(name="chat_button", selectors=[SEL_CHAT_BTN], required=False),
                SelectorProbe(name="applied_marker", selectors=[SEL_APPLIED_MARK], required=False),
            ],
            login_markers=["登录", "扫码"],
            limit_markers=["滑块", "验证", "频繁", "上限"],
        )

    # ----------------------------------------------------------------- auth
    async def ensure_login(self, page: Any, *, timeout: float = 180.0) -> bool:
        await page.goto(f"{BASE}/", wait_until="domcontentloaded")
        await human_delay(1.0, 2.0)
        if await self._is_logged_in(page):
            logger.info("拉勾 已登录")
            return True

        logger.warning("拉勾 未登录 —— 请在打开的浏览器中登录（最多等待 %.0f 秒）", timeout)
        try:
            await page.goto(f"{BASE}/login", wait_until="domcontentloaded")
        except Exception as exc:  # noqa: BLE001
            logger.debug("打开登录页失败: %s", exc)
        deadline = asyncio.get_event_loop().time() + timeout
        while asyncio.get_event_loop().time() < deadline:
            await asyncio.sleep(3)
            if await self._is_logged_in(page):
                logger.info("拉勾 登录成功")
                return True
        logger.error("拉勾 登录超时")
        return False

    async def _is_logged_in(self, page: Any) -> bool:
        # 已登录页面会出现用户头像 / 个人中心入口；未登录则露出「登录」链接。
        for sel in (
            "[class*='userInfo'], [class*='user-info']",
            "a[href*='/usercenter']",
            "[class*='avatar']",
            "a:has-text('我的拉勾')",
        ):
            try:
                if await page.locator(sel).first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        # 兜底：仍能看到「登录/注册」入口即视为未登录。
        try:
            login_link = page.locator(
                "a:has-text('登录'), a:has-text('登录/注册'), [class*='login']"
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
        # 拉勾直接用中文城市名，别名表只做轻量归一化，未命中原样透传。
        raw_city = city or ""
        city_name = CITY_ALIASES.get(raw_city, raw_city)
        seen: set[str] = set()
        for page_no in range(1, max_pages + 1):
            # pn 为 1-indexed 的页码；city 缺省则不加该参数表示全国。
            url = f"{BASE}/wn/jobs?kd={quote(keyword)}&pn={page_no}"
            if city_name:
                url += f"&city={quote(city_name)}"
            try:
                await page.goto(url, wait_until="domcontentloaded")
            except Exception as exc:  # noqa: BLE001
                logger.warning("打开搜索页失败 (page=%s): %s", page_no, exc)
                break
            await self._wait_for_cards(page)
            await human_delay(1.5, 3.0)

            # 命中风控/滑块墙时多翻无益，直接停下来交给人工。
            if await self._hit_verify_wall(page):
                logger.warning("拉勾 第 %s 页疑似触发验证/风控墙，停止翻页（可能需人工过验证）", page_no)
                break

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
            logger.info("拉勾 第 %s 页解析到 %s 个岗位", page_no, page_jobs)
            if page_jobs == 0:
                break

    async def _parse_card(self, card: Any) -> Job | None:
        try:
            href = await _attr(card, SEL_CARD_LINK, "href")
            url = ""
            if href:
                url = href if href.startswith("http") else f"{BASE}{href}"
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
                    if t and t not in tags:
                        tags.append(t)
            except Exception:  # noqa: BLE001
                pass
            # 即使缺少链接也返回部分 Job（用 external_id 兜底），绝不因解析失败崩溃。
            if not external_id and not url and not title:
                return None
            return Job(
                platform=P.LAGOU,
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
        # 详情链接形如 /wn/jobs/<id>.html 或 /jobs/<id>.html?...，取末段数字 id。
        if not href:
            return ""
        part = href.split("?")[0].split("#")[0]
        seg = part.rstrip("/").split("/")[-1]
        return seg.replace(".html", "")

    # --------------------------------------------------------------- detail
    async def fetch_detail(self, page: Any, job: Job) -> Job:
        if not job.url:
            return job
        try:
            await page.goto(job.url, wait_until="domcontentloaded")
            await human_delay(1.2, 2.5)
            if await self._hit_verify_wall(page):
                logger.warning("拉勾 详情页疑似触发验证墙 (%s)，跳过详情抓取", job.short())
                return job
            jd = await _text(page, SEL_DETAIL_JD)
            if jd:
                job.description = jd
            if not job.title:
                title = await _text(page, SEL_DETAIL_TITLE)
                if title:
                    job.title = title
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

            # 进详情页就可能撞上滑块/风控墙——拉勾在这一步尤其频繁，且常需人工拖动
            # 拼图才能继续，自动化无法可靠绕过，遇到就当作触顶停手。
            if await self._hit_verify_wall(page):
                return ApplyResult(
                    outcome=ApplyOutcome.LIMIT_REACHED,
                    message="触发拉勾验证/滑块墙，需人工到浏览器中手动通过后再继续",
                )

            # 已投递过的岗位直接返回，避免重复占用配额。
            if await page.locator(SEL_APPLIED_MARK).first.count():
                return ApplyResult(outcome=ApplyOutcome.ALREADY_APPLIED, message="已投递过该岗位")

            apply_btn = page.locator(SEL_APPLY_BTN).first
            chat_btn = page.locator(SEL_CHAT_BTN).first
            has_apply = await apply_btn.count()
            has_chat = await chat_btn.count()
            if not has_apply and not has_chat:
                return ApplyResult(
                    outcome=ApplyOutcome.SKIPPED,
                    message="未找到投递/沟通按钮（可能岗位已下线或被风控隐藏）",
                )

            # 优先「投递简历」，没有再退化到「立即沟通」。
            use_chat = not has_apply
            btn = chat_btn if use_chat else apply_btn
            action = "立即沟通" if use_chat else "投递简历"

            if self.dry_run:
                return ApplyResult(
                    outcome=ApplyOutcome.SUBMITTED,
                    message=f"(dry-run) 将{action}: {job.short()}",
                )

            await btn.click()
            await human_delay(1.5, 3.0)

            # 点击后可能弹出滑块验证或风控墙。
            if await self._hit_verify_wall(page):
                return ApplyResult(
                    outcome=ApplyOutcome.LIMIT_REACHED,
                    message="投递时触发验证/滑块墙，需人工通过",
                )

            if use_chat:
                # 沟通入口走聊天框，把打招呼语发出去当作一次应聘。
                ok = await self._send_greeting(page, greeting)
                if not ok:
                    return ApplyResult(outcome=ApplyOutcome.FAILED, message="未找到沟通输入框")
                await human_delay(1.0, 2.0)
                return ApplyResult(outcome=ApplyOutcome.SUBMITTED, message="已通过在线沟通投递")

            # 投递简历通常会弹一个确认框（选择简历/确认投递）。
            await self._confirm_deliver(page)
            await human_delay(1.0, 2.0)

            if await page.locator(SEL_APPLIED_MARK).first.count():
                return ApplyResult(outcome=ApplyOutcome.SUBMITTED, message="已投递简历")
            return ApplyResult(outcome=ApplyOutcome.SKIPPED, message="未确认投递成功，需人工检查")
        except Exception as exc:  # noqa: BLE001
            logger.warning("投递失败 (%s): %s", job.short(), exc)
            return ApplyResult(outcome=ApplyOutcome.FAILED, message=str(exc))

    async def _confirm_deliver(self, page: Any) -> None:
        """点掉投递确认弹窗里的「确认投递 / 确定 / 立即投递」按钮（若存在）。"""
        confirm_sel = (
            "[class*='dialog'] button:has-text('确认投递'), "
            "button:has-text('确认投递'), button:has-text('立即投递'), "
            "[class*='modal'] button:has-text('确定'), .layui-layer-btn0"
        )
        try:
            btn = page.locator(confirm_sel).first
            if await btn.count():
                await btn.click()
        except Exception as exc:  # noqa: BLE001
            logger.debug("点击投递确认按钮失败（可能无弹窗）: %s", exc)

    async def _send_greeting(self, page: Any, greeting: str) -> bool:
        """兜底沟通路径：把打招呼语填进聊天输入框并发送。"""
        input_sel = (
            "[contenteditable='true'], textarea[class*='chat'], "
            "textarea[placeholder*='输入'], #message-input"
        )
        send_sel = (
            "button:has-text('发送'), [class*='send-btn'], .send-message"
        )
        try:
            inp = page.locator(input_sel).first
            if not await inp.count():
                return False
            await human_type(inp, greeting)
            await human_delay(0.4, 1.0)
            send_btn = page.locator(send_sel).first
            if await send_btn.count():
                await send_btn.click()
            else:
                await inp.press("Enter")
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("发送沟通消息失败: %s", exc)
            return False

    async def _hit_verify_wall(self, page: Any) -> bool:
        """识别拉勾的滑块验证 / 风控 / 二次登录墙。

        拉勾反爬激进，验证多为拼图滑块且常需人工拖动，自动化无法可靠通过——命中
        即返回 True，让上层停手而非硬闯。
        """
        for marker in (
            "请完成安全验证", "拖动滑块", "拼图", "向右滑动",
            "操作频繁", "访问频率", "系统检测到", "稍后再试", "请登录",
        ):
            try:
                if await page.locator(f"text={marker}").first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        # 常见滑块验证组件容器（如极验 geetest）。
        for sel in (
            "[class*='geetest']", "[class*='slider']", "[class*='captcha']",
            "iframe[src*='captcha']",
        ):
            try:
                if await page.locator(sel).first.count():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    # ----------------------------------------------------------------- chat
    # 拉勾以投递为主，不实现完整的会话流程；如需读取沟通消息可后续在此扩展。
    async def list_conversations(self, page: Any) -> list[Conversation]:
        return []

    # --------------------------------------------------------------- helpers
    async def _scroll(self, page: Any) -> None:
        """通过分步滚动触发懒加载的岗位卡片。"""
        for _ in range(4):
            await page.mouse.wheel(0, int(jitter(600, 1100)))
            await asyncio.sleep(jitter(0.4, 0.9))

    async def _wait_for_cards(self, page: Any) -> None:
        try:
            await page.locator(SEL_JOB_CARD).first.wait_for(state="attached", timeout=12000)
        except Exception as exc:  # noqa: BLE001
            logger.debug("等待岗位卡片超时或无结果: %s", exc)
