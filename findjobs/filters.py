"""Deterministic, pre-LLM rule filtering.

A run can surface hundreds of postings. Sending every one to the LLM is slow and
wasteful, so these cheap, explainable rules run first and drop the obvious
misses (wrong city, salary too low, blacklisted company, staffing agency). The
function returns a human-readable *reason* when a job is rejected so the user can
see — in the tracker — exactly why something was skipped.
"""

from __future__ import annotations

from .config import Filters
from .models import Job
from .parsing import contains_any, looks_like_outsourcing


def rule_filter_reason(job: Job, f: Filters) -> str | None:
    """Return a reason string if the job should be skipped, else ``None``."""

    title_company = f"{job.title} {job.company}"

    # Hard exclusions by keyword (title or company).
    if f.exclude_keywords and contains_any(title_company, f.exclude_keywords):
        return "命中排除关键词"
    if f.exclude_companies and any(c and c in job.company for c in f.exclude_companies):
        return f"公司在黑名单: {job.company}"

    # Required keywords: at least one must appear in the title.
    if f.include_keywords and not contains_any(job.title, f.include_keywords):
        return "标题未包含任何目标关键词"

    # Outsourcing / staffing.
    if f.exclude_outsourcing and looks_like_outsourcing(job.company, job.title, job.description):
        return "疑似外包/中介/驻场"

    # City.
    if f.cities and job.location and not any(c and c in job.location for c in f.cities):
        return f"城市不匹配: {job.location}"

    # Salary overlap (only when the job advertised a number).
    has_salary_pref = f.salary_min is not None or f.salary_max is not None
    job_has_salary = job.salary.low is not None or job.salary.high is not None
    if has_salary_pref and job_has_salary and not job.salary.overlaps(f.salary_min, f.salary_max):
        return f"薪资不匹配: {job.salary.raw}"

    # HR activity (Boss直聘 surfaces this; other platforms leave it empty).
    if (
        f.hr_active_within
        and job.hr_active
        and not any(state in job.hr_active for state in f.hr_active_within)
    ):
        return f"HR 不够活跃: {job.hr_active}"

    return None
