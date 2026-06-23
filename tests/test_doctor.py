"""Doctor privacy check tests."""

from __future__ import annotations

from findjobs.config import load_config
from findjobs.doctor import privacy_checks


def test_privacy_checks_flag_plain_webhook(tmp_path):
    cfg = tmp_path / "config.yaml"
    resume = tmp_path / "resume.yaml"
    cfg.write_text(
        'data_dir: "./data"\n'
        'notify_webhook: "https://example.com/hook"\n'
        "llm:\n"
        "  base_url: https://api.example.com/v1\n",
        encoding="utf-8",
    )
    resume.write_text("name: me\n", encoding="utf-8")
    config = load_config(cfg)

    checks = privacy_checks(config, config_path=cfg, resume_path=resume)
    webhook = next(item for item in checks if item.name == "webhook-in-config")
    assert webhook.ok is False
    assert webhook.severity == "warning"
