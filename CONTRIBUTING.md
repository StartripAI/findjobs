# 贡献指南 / Contributing

欢迎贡献！findjobs 采用 Apache-2.0 许可证，提交即代表你同意以该协议授权你的贡献。

## 开发环境

```bash
git clone https://github.com/StartripAI/findjobs.git
cd findjobs
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
playwright install chromium
```

## 提交前自检

```bash
ruff check .        # 代码风格（必须通过）
ruff format .       # 自动格式化（可选）
mypy findjobs       # 类型检查（非阻塞，但鼓励）
pytest -q           # 单元测试（必须通过，纯逻辑，无需浏览器/网络）
```

CI 会在 Python 3.10–3.13 上跑 `ruff` + `pytest`，请确保本地通过。

## 代码约定

- **纯逻辑可测**：解析、过滤、匹配等不依赖浏览器/网络的逻辑放在独立模块并配单测。
- **适配器要稳健**：平台适配器跑在真实登录会话上，CI 无法覆盖。务必：
  - 选择器多候选、优先用属性/文本匹配；
  - 解析失败要优雅降级（返回部分 `Job`），绝不让整轮崩溃；
  - 通过 `ApplyOutcome` 明确告知流水线结果（命中上限、未登录等）。
- **拟人化与配额**：任何会触发平台动作的代码都要走 `human_delay` 和每日配额，不要鼓励高频海投。
- **不编造**：涉及 LLM 生成内容（打招呼/回复）必须以简历事实为依据，不得替用户撒谎或承诺。
- **隐私**：不要把简历、Cookie、聊天记录写到数据目录之外，更不要上传到第三方。

## 新增一个招聘平台

1. 在 `findjobs/models.py` 的 `Platform` 枚举加一个值。
2. 新建 `findjobs/platforms/<name>.py`，继承 `findjobs.platforms.base.Platform`，实现
   `ensure_login` / `search`（异步生成器）/ `fetch_detail` / `apply`；支持聊天的再实现
   `list_conversations` / `read_conversation` / `send_message`。
3. 在 `findjobs/platforms/__init__.py` 的 `REGISTRY` 注册。
4. 参考 `boss.py`（最完整）与 `generic_web.py`（表单填写）。
5. 在 `tests/` 增补能在无浏览器环境运行的测试（如 URL/选择器常量、解析逻辑）。

## 选择器失效了怎么办

招聘网站经常改版。各适配器把选择器集中在文件顶部的 `SEL_*` 常量里，更新它们即可，
通常无需改动流程代码。欢迎提 PR 修复失效的选择器。

## 报告问题

提 issue 时请附上：平台、命令、`--verbose` 日志（**注意脱敏，去掉个人信息/Cookie**）、
以及你期望的行为。
