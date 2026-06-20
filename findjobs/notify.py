"""Optional outbound notifications.

When a recruiter replies or a conversation needs the human to step in, the user
probably is not staring at the terminal. A single configurable webhook lets
findjobs ping them — it posts a small JSON payload, which works with Server酱,
企业微信/钉钉/飞书 group bots, or any custom endpoint. Notifications are
best-effort: a failure here never interrupts a run.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger("findjobs.notify")


def notify(webhook: str | None, title: str, body: str = "") -> bool:
    """POST ``{title, body, text, content}`` to ``webhook``. No-op if unset.

    Several common bots read different field names, so we send a few aliases.
    Returns True on a 2xx response.
    """
    if not webhook:
        return False
    payload = {
        "title": title,
        "body": body,
        # aliases so the same payload works with Server酱 / WeCom / custom bots
        "text": title,
        "desp": body,
        "content": f"{title}\n{body}".strip(),
        "msgtype": "text",
        "msg": {"text": f"{title}\n{body}".strip()},
    }
    try:
        import httpx  # local import keeps import-time deps light

        resp = httpx.post(webhook, json=payload, timeout=10.0)
        ok = 200 <= resp.status_code < 300
        if not ok:
            logger.warning("通知发送失败 HTTP %s: %s", resp.status_code, resp.text[:200])
        return ok
    except Exception as exc:  # noqa: BLE001
        logger.warning("通知发送异常: %s", exc)
        return False


def format_reply_alert(company: str, title: str, last_message: str) -> tuple[str, str]:
    head = f"[findjobs] {company} · {title} 有新回复"
    body = json.dumps({"company": company, "job": title, "msg": last_message}, ensure_ascii=False)
    return head, body
