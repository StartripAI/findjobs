"""Pure, testable text parsing helpers shared by platform adapters.

Salary strings on Chinese job boards come in many shapes — ``15-25K·14薪``,
``8千-1.2万``, ``25-40万/年``, ``面议`` — and adapters should not each reinvent
the parsing. Keeping this logic pure (no I/O, no Playwright) makes it unit
testable, which matters because a mis-parsed salary silently breaks the salary
filter and wastes the daily quota.
"""

from __future__ import annotations

import re

from .models import SalaryRange

# Staffing / outsourcing / agency markers. A posting whose company or description
# matches these is very likely 外包/中介/驻场 — usually worth skipping.
OUTSOURCING_MARKERS = (
    "外包", "人力资源", "人力外包", "劳务派遣", "驻场", "外派", "人才服务",
    "信息技术服务", "人力资源服务", "咨询服务有限公司", "外协", "猎头",
)

_NUM = r"(\d+(?:\.\d+)?)"


def _to_thousands(value: float, unit: str) -> float:
    """Normalise a single number + its unit to monthly thousands-of-yuan (K)."""
    unit = unit.lower()
    if unit in ("万", "w"):
        return value * 10.0          # 1万 == 10K
    if unit == "千":
        return value                 # 1千 == 1K
    if unit in ("k", "K"):
        return value                 # already K
    if unit == "元" or unit == "":
        return value / 1000.0        # raw yuan
    return value


def parse_salary(raw: str | None) -> SalaryRange:
    """Parse a Chinese salary string into a normalised monthly K range.

    Returns an empty range (all ``None``) for "面议"/empty/unparseable input,
    but always preserves the original string in ``raw`` for display.
    """
    if not raw:
        return SalaryRange()
    text = raw.strip()
    sr = SalaryRange(raw=text)

    if any(k in text for k in ("面议", "薪资面议", "议")) and not re.search(r"\d", text):
        return sr

    # Trailing 14薪 / ·13薪 / （13薪）
    m_months = re.search(r"(\d+)\s*薪", text)
    if m_months:
        sr.months = float(m_months.group(1))

    per_year = "年" in text and "万" in text  # e.g. 25-40万/年

    # Range with a shared trailing unit: "15-25K", "8千-1.2万", "1.5-2万"
    m = re.search(rf"{_NUM}\s*([万千kKwW元]?)\s*[-~至到]\s*{_NUM}\s*([万千kKwW元]?)", text)
    if m:
        lo_v, lo_u, hi_v, hi_u = m.groups()
        unit = hi_u or lo_u or "K"
        lo_u = lo_u or unit
        low = _to_thousands(float(lo_v), lo_u)
        high = _to_thousands(float(hi_v), unit)
        if per_year:
            low, high = low / 12.0, high / 12.0
        sr.low, sr.high = round(low, 1), round(high, 1)
        return sr

    # Single value: "20K", "面议2万"
    m1 = re.search(rf"{_NUM}\s*([万千kKwW])", text)
    if m1:
        v = _to_thousands(float(m1.group(1)), m1.group(2))
        if per_year:
            v = v / 12.0
        sr.low = sr.high = round(v, 1)
    return sr


def looks_like_outsourcing(*texts: str | None) -> bool:
    """True if any provided text contains a staffing/agency marker."""
    blob = " ".join(t for t in texts if t)
    return any(marker in blob for marker in OUTSOURCING_MARKERS)


def contains_any(text: str | None, keywords: list[str]) -> bool:
    if not text or not keywords:
        return False
    low = text.lower()
    return any(k.lower() in low for k in keywords)
