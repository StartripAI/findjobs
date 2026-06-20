"""Tests for the deterministic pre-LLM rule filter."""

from __future__ import annotations

from findjobs.config import Filters
from findjobs.models import Job, Platform
from findjobs.parsing import parse_salary


def _job(**kw) -> Job:
    base = {"platform": Platform.BOSS, "external_id": "x", "title": "后端工程师", "company": "某科技公司"}
    base.update(kw)
    return Job(**base)


def test_clean_job_returns_none():
    from findjobs.filters import rule_filter_reason

    f = Filters(salary_min=10, salary_max=40, cities=["上海"])
    j = _job(location="上海·浦东", salary=parse_salary("20-30K"))
    assert rule_filter_reason(j, f) is None


def test_exclude_keyword():
    from findjobs.filters import rule_filter_reason

    f = Filters(exclude_keywords=["销售"])
    assert rule_filter_reason(_job(title="销售工程师"), f) is not None


def test_exclude_company_blacklist():
    from findjobs.filters import rule_filter_reason

    f = Filters(exclude_companies=["某科技公司"])
    assert rule_filter_reason(_job(), f) is not None


def test_include_keyword_required():
    from findjobs.filters import rule_filter_reason

    f = Filters(include_keywords=["Golang", "Go"])
    assert rule_filter_reason(_job(title="Java 工程师"), f) is not None
    assert rule_filter_reason(_job(title="Go 后端工程师"), f) is None


def test_outsourcing_filter():
    from findjobs.filters import rule_filter_reason

    f = Filters(exclude_outsourcing=True)
    assert rule_filter_reason(_job(company="某人力资源服务公司"), f) is not None
    f2 = Filters(exclude_outsourcing=False)
    assert rule_filter_reason(_job(company="某人力资源服务公司"), f2) is None


def test_city_mismatch():
    from findjobs.filters import rule_filter_reason

    f = Filters(cities=["上海"])
    assert rule_filter_reason(_job(location="北京"), f) is not None
    assert rule_filter_reason(_job(location="上海·徐汇"), f) is None


def test_salary_below_range():
    from findjobs.filters import rule_filter_reason

    f = Filters(salary_min=20)
    assert rule_filter_reason(_job(salary=parse_salary("8-10K")), f) is not None
    assert rule_filter_reason(_job(salary=parse_salary("25-35K")), f) is None


def test_salary_unknown_passes():
    from findjobs.filters import rule_filter_reason

    # If a job advertises no number ("面议"), the salary gate must not drop it.
    f = Filters(salary_min=20)
    assert rule_filter_reason(_job(salary=parse_salary("面议")), f) is None


def test_hr_activity_filter():
    from findjobs.filters import rule_filter_reason

    f = Filters(hr_active_within=["在线", "今日活跃"])
    assert rule_filter_reason(_job(hr_active="本月活跃"), f) is not None
    assert rule_filter_reason(_job(hr_active="今日活跃"), f) is None
    # no hr_active info => not filtered on this rule
    assert rule_filter_reason(_job(hr_active=None), f) is None
