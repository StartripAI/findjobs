"""Environment and privacy checks used by the CLI doctor command."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .config import Config


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    message: str
    severity: str = "error"  # error | warning | info


def privacy_checks(config: Config, *, config_path: str | Path, resume_path: str | Path) -> list[CheckResult]:
    results: list[CheckResult] = []
    data_dir = config.resolved_data_dir
    mode = data_dir.stat().st_mode & 0o777
    results.append(
        CheckResult(
            "data-dir-permissions",
            mode & 0o077 == 0,
            f"{data_dir} permissions are {oct(mode)}",
            "warning",
        )
    )
    cfg_path = Path(config_path)
    raw_config = cfg_path.read_text(encoding="utf-8") if cfg_path.exists() else ""
    has_plain_webhook = any(
        line.strip().startswith("notify_webhook:") and "https://" in line
        for line in raw_config.splitlines()
    )
    results.append(
        CheckResult(
            "webhook-in-config",
            not has_plain_webhook,
            "notify_webhook is stored directly in config" if has_plain_webhook else "no plaintext webhook found",
            "warning",
        )
    )
    parsed = urlparse(config.llm.base_url or "")
    unsafe_http = parsed.scheme == "http" and (parsed.hostname or "") not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }
    results.append(
        CheckResult(
            "llm-base-url",
            not unsafe_http,
            f"unsafe non-local HTTP LLM endpoint: {config.llm.base_url}" if unsafe_http else "LLM endpoint scheme ok",
        )
    )
    for label, path in (("config-readable", cfg_path), ("resume-readable", Path(resume_path))):
        results.append(CheckResult(label, path.exists() and path.is_file(), f"{path}"))
    return results
