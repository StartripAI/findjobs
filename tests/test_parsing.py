"""Tests for salary parsing and text heuristics — the logic most likely to
silently break a filter if it regresses."""

from __future__ import annotations

import pytest

from findjobs.parsing import (
    contains_any,
    looks_like_outsourcing,
    parse_salary,
)


@pytest.mark.parametrize(
    "raw, low, high, months",
    [
        ("15-25K·14薪", 15.0, 25.0, 14.0),
        ("15-25K", 15.0, 25.0, None),
        ("8千-1.2万", 8.0, 12.0, None),
        ("1.5-2万", 15.0, 20.0, None),
        ("20K", 20.0, 20.0, None),
        ("20k-35k", 20.0, 35.0, None),
        ("面议", None, None, None),
        ("", None, None, None),
    ],
)
def test_parse_salary_ranges(raw, low, high, months):
    sr = parse_salary(raw)
    assert sr.low == low
    assert sr.high == high
    assert sr.months == months
    # the raw string is always preserved for display (except empty input)
    if raw:
        assert sr.raw == raw


def test_parse_salary_annual_is_converted_to_monthly():
    sr = parse_salary("25-40万/年")
    assert sr.low is not None and sr.high is not None
    # 25万/年 ≈ 20.8K/月, 40万/年 ≈ 33.3K/月
    assert 20.0 <= sr.low <= 21.5
    assert 32.5 <= sr.high <= 34.0


def test_parse_salary_none_input():
    sr = parse_salary(None)
    assert sr.low is None and sr.high is None and sr.raw is None


def test_salary_overlaps():
    sr = parse_salary("15-25K")
    assert sr.overlaps(20, 30) is True       # overlaps
    assert sr.overlaps(26, 40) is False      # entirely above
    assert sr.overlaps(None, None) is True   # no preference => always ok
    assert sr.overlaps(10, None) is True     # open upper bound


def test_looks_like_outsourcing():
    assert looks_like_outsourcing("某某人力资源服务有限公司") is True
    assert looks_like_outsourcing("阿里巴巴", "后端工程师") is False
    assert looks_like_outsourcing(None, "驻场开发") is True
    assert looks_like_outsourcing("") is False


def test_contains_any():
    assert contains_any("高级后端工程师", ["后端", "前端"]) is True
    assert contains_any("产品经理", ["后端"]) is False
    assert contains_any("Golang Engineer", ["golang"]) is True  # case-insensitive
    assert contains_any(None, ["x"]) is False
    assert contains_any("anything", []) is False
