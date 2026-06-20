"""Command-line interface.

``findjobs`` exposes a small, predictable set of commands:

    findjobs init      # write starter config.yaml + resume.yaml
    findjobs doctor    # check the environment (deps, browser, LLM key)
    findjobs login     # open the browser and sign in to enabled platforms
    findjobs apply     # discover → match → greet → apply
    findjobs chat      # auto-reply to recruiter conversations
    findjobs run       # apply, then chat, in one pass
    findjobs status    # show tracker statistics
    findjobs list      # list tracked applications

Everything funnels through :class:`~findjobs.pipeline.Pipeline`. The default
``dry_run: true`` in config means nothing is ever sent until you opt in.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from . import __version__
from .config import Config, ConfigError, load_config, load_resume
from .models import ApplicationStatus, Platform
from .templates import CONFIG_TEMPLATE, RESUME_TEMPLATE

app = typer.Typer(
    name="findjobs",
    help="AI 自动投简历助手：Boss直聘/猎聘/前程无忧/智联/拉勾 + 海外官网。本地运行，用你自己的 LLM API。",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(console=console, rich_tracebacks=True, show_path=False)],
    )
    # keep noisy third-party loggers quiet
    for name in ("httpx", "httpcore", "openai", "urllib3", "asyncio"):
        logging.getLogger(name).setLevel(logging.WARNING)


def _load(config_path: Path, resume_path: Path):
    try:
        config = load_config(config_path)
        resume = load_resume(resume_path)
    except ConfigError as exc:
        console.print(f"[red]配置错误:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    return config, resume


def _build_pipeline(config: Config, resume):
    from .llm.client import LLMClient
    from .pipeline import Pipeline
    from .tracker import Tracker

    tracker = Tracker(config.resolved_data_dir / "findjobs.db")
    llm = LLMClient(config.llm)

    def on_event(kind: str, message: str) -> None:
        color = {
            "apply": "green",
            "skip": "yellow",
            "error": "red",
            "limit": "magenta",
            "escalate": "bright_red",
            "chat": "cyan",
            "done": "bold green",
        }.get(kind, "white")
        console.print(f"[{color}]{message}[/{color}]")

    pipeline = Pipeline(config, resume, tracker, llm, on_event=on_event)
    return pipeline, tracker


def _parse_platforms(values: list[str] | None) -> list[Platform] | None:
    if not values:
        return None
    out: list[Platform] = []
    for v in values:
        try:
            out.append(Platform(v))
        except ValueError as exc:
            valid = ", ".join(p.value for p in Platform)
            console.print(f"[red]未知平台 '{v}'。可选: {valid}[/red]")
            raise typer.Exit(code=1) from exc
    return out


async def _with_session(config: Config, headless: bool, coro_factory):
    from .browser.session import BrowserSession

    async with BrowserSession(
        config.resolved_data_dir,
        headless=headless,
        locale=config.run.locale,
    ) as session:
        return await coro_factory(session)


# ============================================================ commands
@app.command()
def version() -> None:
    """打印版本号。"""
    console.print(f"findjobs {__version__}")


@app.command()
def init(
    directory: Path = typer.Option(Path("."), "--dir", "-d", help="生成配置的目录"),
    force: bool = typer.Option(False, "--force", "-f", help="覆盖已存在的文件"),
) -> None:
    """在当前目录生成 config.yaml 与 resume.yaml 模板。"""
    directory.mkdir(parents=True, exist_ok=True)
    for filename, content in (
        ("config.yaml", CONFIG_TEMPLATE),
        ("resume.yaml", RESUME_TEMPLATE),
    ):
        target = directory / filename
        if target.exists() and not force:
            console.print(f"[yellow]已存在，跳过:[/yellow] {target}（用 --force 覆盖）")
            continue
        target.write_text(content, encoding="utf-8")
        console.print(f"[green]已生成:[/green] {target}")
    console.print(
        "\n下一步:\n"
        "  1. 编辑 [bold]resume.yaml[/bold] 填写你的简历\n"
        "  2. 编辑 [bold]config.yaml[/bold] 配置关键词、城市、LLM\n"
        "  3. 导出 LLM key，如 [bold]export DASHSCOPE_API_KEY=sk-xxx[/bold]\n"
        "  4. 运行 [bold]findjobs doctor[/bold] 自检，再 [bold]findjobs apply[/bold]（默认 dry-run 预览）"
    )


@app.command()
def doctor(
    config_path: Path = typer.Option(Path("config.yaml"), "--config", "-c"),
    resume_path: Path = typer.Option(Path("resume.yaml"), "--resume", "-r"),
) -> None:
    """环境自检：依赖、浏览器、配置、LLM key。"""
    ok = True

    # playwright + browser
    try:
        import playwright  # noqa: F401

        console.print("[green]✓[/green] playwright 已安装")
        chromium = Path.home() / "Library/Caches/ms-playwright"
        alt = Path.home() / ".cache/ms-playwright"
        if chromium.exists() or alt.exists():
            console.print("[green]✓[/green] 检测到 Playwright 浏览器缓存")
        else:
            console.print("[yellow]?[/yellow] 未检测到浏览器，请运行: playwright install chromium")
    except ImportError:
        ok = False
        console.print("[red]✗[/red] 缺少 playwright：pip install playwright && playwright install chromium")

    # config + resume
    if config_path.exists():
        try:
            config = load_config(config_path)
            console.print(f"[green]✓[/green] 配置已加载（启用平台: "
                          f"{', '.join(p.display_name for p in config.enabled_platforms()) or '无'}）")
            key = config.llm.resolved_api_key()
            if key:
                console.print(f"[green]✓[/green] LLM key 已配置（provider={config.llm.provider}, model={config.llm.model}）")
            else:
                ok = False
                console.print("[red]✗[/red] 未找到 LLM API key（设置 llm.api_key 或环境变量）")
        except ConfigError as exc:
            ok = False
            console.print(f"[red]✗[/red] 配置错误: {exc}")
    else:
        ok = False
        console.print(f"[red]✗[/red] 配置不存在: {config_path}（运行 findjobs init）")

    if resume_path.exists():
        try:
            r = load_resume(resume_path)
            console.print(f"[green]✓[/green] 简历已加载（{r.name or '未命名'}）")
        except ConfigError as exc:
            ok = False
            console.print(f"[red]✗[/red] 简历错误: {exc}")
    else:
        ok = False
        console.print(f"[red]✗[/red] 简历不存在: {resume_path}（运行 findjobs init）")

    console.print("\n[bold green]自检通过，可以开始。[/bold green]" if ok else "\n[bold red]请先修复以上问题。[/bold red]")
    raise typer.Exit(code=0 if ok else 1)


@app.command()
def login(
    config_path: Path = typer.Option(Path("config.yaml"), "--config", "-c"),
    resume_path: Path = typer.Option(Path("resume.yaml"), "--resume", "-r"),
    platforms: list[str] | None = typer.Option(None, "--platform", "-p", help="只登录指定平台"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """打开浏览器并确保各平台已登录（首次需手机扫码）。"""
    _setup_logging(verbose)
    config, resume = _load(config_path, resume_path)
    targets = _parse_platforms(platforms) or config.enabled_platforms()
    from .platforms import REGISTRY

    async def _run(session) -> None:
        for p in targets:
            adapter = REGISTRY[p](resume, dry_run=True)
            page = await session.new_page()
            console.print(f"[cyan]登录 {p.display_name}…（如未登录请扫码）[/cyan]")
            ok = await adapter.ensure_login(page)
            console.print(f"  {'[green]✓ 已登录[/green]' if ok else '[red]✗ 未完成[/red]'}")

    asyncio.run(_with_session(config, headless=False, coro_factory=_run))


@app.command()
def apply(
    config_path: Path = typer.Option(Path("config.yaml"), "--config", "-c"),
    resume_path: Path = typer.Option(Path("resume.yaml"), "--resume", "-r"),
    platforms: list[str] | None = typer.Option(None, "--platform", "-p"),
    dry_run: bool | None = typer.Option(None, "--dry-run/--no-dry-run", help="覆盖配置中的 dry_run"),
    limit: int | None = typer.Option(None, "--limit", "-l", help="本次最大投递数"),
    headless: bool | None = typer.Option(None, "--headless/--no-headless"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """搜索 → 匹配 → 生成打招呼 → 投递。"""
    _setup_logging(verbose)
    config, resume = _load(config_path, resume_path)
    if dry_run is not None:
        config.run.dry_run = dry_run
    if headless is not None:
        config.run.headless = headless
    if config.run.dry_run:
        console.print("[bold yellow]DRY-RUN 模式：只预览不实际投递。加 --no-dry-run 才会真正投递。[/bold yellow]")

    pipeline, tracker = _build_pipeline(config, resume)
    targets = _parse_platforms(platforms)

    async def _run(session):
        return await pipeline.run_apply(session, targets, limit_override=limit)

    try:
        asyncio.run(_with_session(config, config.run.headless, _run))
    finally:
        tracker.close()


@app.command()
def chat(
    config_path: Path = typer.Option(Path("config.yaml"), "--config", "-c"),
    resume_path: Path = typer.Option(Path("resume.yaml"), "--resume", "-r"),
    platforms: list[str] | None = typer.Option(None, "--platform", "-p"),
    dry_run: bool | None = typer.Option(None, "--dry-run/--no-dry-run"),
    headless: bool | None = typer.Option(None, "--headless/--no-headless"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """自动回复招聘方消息（支持的平台：Boss直聘、猎聘）。"""
    _setup_logging(verbose)
    config, resume = _load(config_path, resume_path)
    if dry_run is not None:
        config.run.dry_run = dry_run
    if headless is not None:
        config.run.headless = headless

    pipeline, tracker = _build_pipeline(config, resume)
    targets = _parse_platforms(platforms)

    async def _run(session):
        return await pipeline.run_chat(session, targets)

    try:
        asyncio.run(_with_session(config, config.run.headless, _run))
    finally:
        tracker.close()


@app.command()
def run(
    config_path: Path = typer.Option(Path("config.yaml"), "--config", "-c"),
    resume_path: Path = typer.Option(Path("resume.yaml"), "--resume", "-r"),
    dry_run: bool | None = typer.Option(None, "--dry-run/--no-dry-run"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """完整流程：先投递，再自动回复。"""
    _setup_logging(verbose)
    config, resume = _load(config_path, resume_path)
    if dry_run is not None:
        config.run.dry_run = dry_run

    pipeline, tracker = _build_pipeline(config, resume)

    async def _run(session):
        await pipeline.run_apply(session)
        await pipeline.run_chat(session)

    try:
        asyncio.run(_with_session(config, config.run.headless, _run))
    finally:
        tracker.close()


@app.command()
def status(
    config_path: Path = typer.Option(Path("config.yaml"), "--config", "-c"),
) -> None:
    """显示投递统计。"""
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    from .tracker import Tracker

    tracker = Tracker(config.resolved_data_dir / "findjobs.db")
    stats = tracker.stats()
    applied_today = tracker.count_applied_today()
    tracker.close()

    if not stats:
        console.print("还没有任何记录。先运行 [bold]findjobs apply[/bold]。")
        return
    table = Table(title="findjobs 投递统计", show_header=True, header_style="bold cyan")
    table.add_column("状态")
    table.add_column("数量", justify="right")
    for k, v in sorted(stats.items(), key=lambda x: -x[1]):
        table.add_row(k, str(v))
    console.print(table)
    console.print(f"今日已投递: [bold green]{applied_today}[/bold green]")


@app.command(name="list")
def list_apps(
    config_path: Path = typer.Option(Path("config.yaml"), "--config", "-c"),
    status_filter: str | None = typer.Option(None, "--status", "-s", help="按状态过滤"),
    platform_filter: str | None = typer.Option(None, "--platform", "-p"),
    limit: int = typer.Option(30, "--limit", "-l"),
) -> None:
    """列出已记录的岗位。"""
    try:
        config = load_config(config_path)
    except ConfigError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    st = ApplicationStatus(status_filter) if status_filter else None
    pf = Platform(platform_filter) if platform_filter else None
    from .tracker import Tracker

    tracker = Tracker(config.resolved_data_dir / "findjobs.db")
    apps = tracker.list(status=st, platform=pf, limit=limit)
    tracker.close()

    if not apps:
        console.print("没有匹配的记录。")
        return
    table = Table(show_header=True, header_style="bold cyan")
    table.add_column("平台")
    table.add_column("状态")
    table.add_column("分", justify="right")
    table.add_column("职位")
    table.add_column("公司")
    for a in apps:
        table.add_row(
            a.job.platform.display_name,
            a.status.value,
            f"{a.match.score:.0f}" if a.match else "-",
            a.job.title[:24],
            a.job.company[:20],
        )
    console.print(table)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
