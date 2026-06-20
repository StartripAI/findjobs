"""Tests for the domain models' behaviour (not just field plumbing)."""

from __future__ import annotations

from findjobs.models import (
    Application,
    ApplicationStatus,
    Job,
    MatchResult,
    Platform,
    Resume,
    SalaryRange,
    WorkExperience,
)


def test_job_key_is_platform_scoped():
    j = Job(platform=Platform.BOSS, external_id="abc123")
    assert j.key == "boss:abc123"


def test_platform_display_names():
    assert Platform.BOSS.display_name == "Boss直聘"
    assert Platform.JOB51.display_name == "前程无忧"
    assert Platform.GENERIC.display_name == "海外/官网"


def test_match_result_score_clamped():
    assert MatchResult(score=150).score == 100.0
    assert MatchResult(score=-10).score == 0.0


def test_resume_to_prompt_block_is_compact_and_factual():
    r = Resume(
        headline="后端工程师 / Go",
        years_experience=5,
        skills=["Go", "MySQL"],
        work=[WorkExperience(company="A公司", title="后端", start="2020", end="2023", highlights=["优化性能"])],
    )
    block = r.to_prompt_block()
    assert "后端工程师 / Go" in block
    assert "Go, MySQL" in block
    assert "A公司" in block
    assert "优化性能" in block


def test_application_key_follows_job():
    j = Job(platform=Platform.LIEPIN, external_id="999")
    app = Application(job=j)
    assert app.key == "liepin:999"
    assert app.status == ApplicationStatus.DISCOVERED


def test_salary_range_midpoint():
    assert SalaryRange(low=10, high=20).midpoint == 15
    assert SalaryRange(low=None, high=30).midpoint == 30
    assert SalaryRange().midpoint is None


def test_job_short_render():
    j = Job(platform=Platform.BOSS, external_id="1", title="后端", company="字节", salary=SalaryRange(raw="20-30K"))
    s = j.short()
    assert "Boss直聘" in s and "后端" in s and "字节" in s and "20-30K" in s
