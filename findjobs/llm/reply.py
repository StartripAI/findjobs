"""Auto-reply to recruiter messages — the feature that sets findjobs apart.

Sending a greeting is the easy 10%. The real grind is the conversation that
follows: recruiters ask about salary expectations, availability, location,
years of experience, and whether you'll send a résumé. Most candidates lose
opportunities by replying slowly or not at all (the "已读不回" problem).

This module drafts the next reply from the candidate, grounded in the résumé and
the candidate-supplied Q&A facts. It also decides when a human must take over —
anything implying an interview invitation, a phone call, an offer, or a question
the résumé can't answer is *escalated* rather than auto-answered.
"""

from __future__ import annotations

import logging

from ..models import ChatMessage, Job, Resume
from .client import LLMClient, LLMError

logger = logging.getLogger("findjobs.llm.reply")

_SYSTEM = """你在替求职者本人回复招聘方（HR）的聊天消息。你要像真人一样自然、礼貌、简洁地回答。
严格规则：
- 只能依据"我的简历"和"补充信息"中的事实回答，绝不编造经历、学历、薪资或承诺
- 如果对方的问题需要本人决策或简历/补充信息里没有答案（例如：约面试时间、要电话、谈具体 offer、问敏感信息），不要自己回答
- 回复要短，1-3 句，口语化

输出 JSON：
  escalate: 布尔值。需要本人介入时为 true
  reply: 字符串。escalate=false 时给出要发送的回复内容；escalate=true 时给出一句得体的过渡话术（如"稍等我确认一下时间哈"）
  reason: 字符串。简要说明为什么这样处理（给用户看的）"""

_USER_TMPL = """# 我的简历
{resume}

# 补充信息（可直接用于回答）
{qa}

# 岗位
{job}

# 最近的对话（从旧到新）
{history}

请决定如何回复最新一条 HR 消息，并输出 JSON。"""


class ReplyDecision:
    """Result of drafting a reply."""

    def __init__(self, reply: str, escalate: bool, reason: str = ""):
        self.reply = reply
        self.escalate = escalate
        self.reason = reason


def _format_qa(resume: Resume) -> str:
    if not resume.qa:
        return "（无）"
    return "\n".join(f"- {k}: {v}" for k, v in resume.qa.items())


def _format_history(messages: list[ChatMessage], limit: int = 12) -> str:
    recent = messages[-limit:]
    out = []
    for m in recent:
        who = {"recruiter": "HR", "candidate": "我", "system": "系统"}.get(m.role, m.role)
        out.append(f"{who}: {m.text}")
    return "\n".join(out) if out else "（无）"


def draft_reply(
    client: LLMClient,
    resume: Resume,
    job: Job,
    messages: list[ChatMessage],
) -> ReplyDecision | None:
    """Draft the next candidate reply, or escalate. Returns None on hard failure
    (caller should then escalate to a human)."""
    user = _USER_TMPL.format(
        resume=resume.to_prompt_block(),
        qa=_format_qa(resume),
        job=job.short(),
        history=_format_history(messages),
    )
    try:
        data = client.complete_json(_SYSTEM, user, temperature=0.5, max_tokens=400)
    except LLMError as exc:
        logger.warning("生成回复失败，转人工: %s", exc)
        return None

    escalate = bool(data.get("escalate", False))
    reply = str(data.get("reply", "")).strip().strip('"').strip("“”").strip()
    reason = str(data.get("reason", "")).strip()
    if not reply and not escalate:
        return None
    return ReplyDecision(reply=reply, escalate=escalate, reason=reason)
