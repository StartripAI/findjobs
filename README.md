# findjobs

**AI 自动投简历助手** — 一条命令，跑遍 Boss直聘 / 猎聘 / 前程无忧 / 智联招聘 / 拉勾，外加海外公司官网。

本地运行，用**你自己的** LLM API（通义千问 / DeepSeek / Kimi / 智谱 / OpenAI / 本地 Ollama 皆可）。
你的简历、Cookie、账号永远留在自己电脑上，不经过任何第三方服务器。

> **English**: An AI-native, local-first job-application agent for China's major
> recruitment platforms and overseas career sites. Bring your own LLM key. See
> [English quick start](#english-quick-start) below.

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.10+-blue.svg)

---

## 为什么做这个 / 它和别的有什么不一样

市面上的"自动投递脚本"基本停在**投递**那一步。可是在国内找工作，真正的瓶颈不是投，
而是投完之后的**对话**——Boss直聘上你不是"投简历"，你是和 HR**聊天**；聊不上、回得慢、
已读不回，机会就没了。

findjobs 把整条链路用 LLM 串起来，做到别的工具做不到的事：

| 能力 | 普通投递脚本 | **findjobs** |
| --- | --- | --- |
| 批量搜索/投递 | ✅ | ✅ |
| 语义匹配（简历 ↔ JD 打分） | 关键词 | ✅ **LLM 打分 + 理由** |
| 个性化打招呼 | 模板/无 | ✅ **每个岗位单独生成，点出契合点** |
| **自动回复招聘方对话** | ❌ | ✅ **自动答常见问题，拿不准就转人工** |
| 外包/中介/僵尸岗过滤 | 部分 | ✅ |
| 海外公司官网投递 | ❌ | ✅ **识别 Greenhouse/Lever/Ashby/Workday 自动填表** |
| 自带大模型 | 绑定 | ✅ **任意 OpenAI 兼容端点** |
| 数据隐私 | 不一定 | ✅ **纯本地，Cookie 不出本机** |
| 防封策略 | 少 | ✅ **拟人化延迟 + 每日配额 + 默认 dry-run** |

**一句话差异化：别人帮你"投"，findjobs 帮你"投 + 聊 + 跟进"，而且模型是你自己的。**

---

## 支持的平台

| 平台 | 代号 | 投递方式 | 自动沟通 | 备注 |
| --- | --- | --- | --- | --- |
| Boss直聘 | `boss` | 打招呼即投递 | ✅ | 最推荐，AI 价值最大 |
| 猎聘 | `liepin` | 投递 / 沟通 | ✅ | |
| 前程无忧 51job | `job51` | 投递简历 | — | 反爬较强，有日投递上限 |
| 智联招聘 | `zhilian` | 申请职位 | — | 日投递约 100 上限 |
| 拉勾 | `lagou` | 投递简历 | — | 反爬强，可能需手动过验证码 |
| 海外/公司官网 | `generic` | 表单自动填写 | — | keywords 直接填职位 URL |

---

## 快速开始

### 1. 安装

```bash
# 需要 Python 3.10+
pip install -e .            # 或: uv pip install -e .
playwright install chromium # 首次需要下载浏览器内核
```

### 2. 生成配置

```bash
findjobs init               # 在当前目录生成 config.yaml 和 resume.yaml
```

### 3. 填写简历和配置

- 编辑 **`resume.yaml`**：如实填写你的简历（LLM 据此匹配、打招呼、回复，**绝不编造**）。
- 编辑 **`config.yaml`**：设置搜索关键词、城市、薪资过滤、启用哪些平台、LLM 服务。

### 4. 配置大模型（用你自己的 key）

任选一家 OpenAI 兼容的服务，在 `config.yaml` 里填 `base_url` 和 `model`，key 用环境变量：

```bash
# 例：通义千问（阿里 DashScope）
export DASHSCOPE_API_KEY=sk-xxxxxxxx
# 例：DeepSeek
export DEEPSEEK_API_KEY=sk-xxxxxxxx
# 例：OpenAI
export OPENAI_API_KEY=sk-xxxxxxxx
```

| 服务 | `base_url` | 示例 `model` |
| --- | --- | --- |
| 通义千问 DashScope | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| Kimi (Moonshot) | `https://api.moonshot.cn/v1` | `moonshot-v1-8k` |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4` | `glm-4-flash` |
| OpenAI | 留空 | `gpt-4o-mini` |
| 本地 Ollama | `http://localhost:11434/v1` | `qwen2.5` |

### 5. 自检 → 登录 → 预览 → 投递

```bash
findjobs doctor             # 检查依赖、浏览器、配置、LLM key
findjobs login              # 打开浏览器，手机扫码登录各平台（只需一次）
findjobs apply              # 默认 DRY-RUN：只预览匹配和打招呼，不真正投递
findjobs apply --no-dry-run # 确认效果满意后，真正投递
findjobs chat               # 自动回复招聘方消息
findjobs status             # 查看投递统计
```

> 登录是一次性的：findjobs 用一个持久化的浏览器 Profile，扫码登录后 Cookie 会保存在
> 本机数据目录，之后无需重复登录。

---

## 命令一览

| 命令 | 作用 |
| --- | --- |
| `findjobs init` | 生成 `config.yaml` / `resume.yaml` 模板 |
| `findjobs doctor` | 环境自检（依赖 / 浏览器 / 配置 / key） |
| `findjobs login` | 打开浏览器登录各平台 |
| `findjobs apply` | 搜索 → 匹配 → 打招呼 → 投递（默认 dry-run） |
| `findjobs chat` | 自动回复招聘方对话 |
| `findjobs run` | 先投递，再自动回复 |
| `findjobs status` | 投递统计 |
| `findjobs list` | 列出已记录岗位（可按状态/平台过滤） |

常用参数：`--config` / `--resume` 指定文件，`--platform boss` 只跑某平台，
`--limit 20` 限制本次投递数，`--dry-run/--no-dry-run` 覆盖配置，`--verbose` 看详细日志。

---

## 工作原理

```
                       ┌──────────────────────────────────────────────┐
   config.yaml ─┐      │                  Pipeline                     │
   resume.yaml ─┼────► │                                              │
                │      │  search ─► 规则过滤 ─► LLM 打分 ─► 阈值判断   │
   你的 LLM key ─┘      │     │          (便宜)      (匹配度+理由)       │
                       │     ▼                                         │
                       │  生成个性化打招呼 ─► 投递/沟通 ─► 记录到 SQLite │
                       │                                              │
                       │  自动对话: 读消息 ─► LLM 拟回复 ─► 发送/转人工  │
                       └──────────────────────────────────────────────┘
                                  │                       │
                          持久化浏览器会话           本地 SQLite 追踪
                          (Playwright, 你的账号)     (去重 / 配额 / 历史)
```

1. **搜索**：用 Playwright 驱动你**已登录**的浏览器会话，按关键词翻页抓取岗位。
2. **规则过滤**（便宜、可解释）：城市、薪资、黑名单、外包/中介，先把明显不合适的筛掉。
3. **LLM 匹配打分**：把简历和 JD 交给你的模型，给出 0–100 分 + 匹配理由 + 顾虑。
4. **个性化打招呼**：为通过阈值的岗位单独生成开场白，点出简历与岗位最契合的点。
5. **投递 / 沟通**：Boss直聘=发打招呼；51job/智联=申请职位；海外=自动填表上传简历。
6. **自动对话**：读取 HR 回复，LLM 生成回复（只依据简历事实），约面试/谈 offer 等自动转人工并推送通知。
7. **本地追踪**：所有动作写入本地 SQLite，去重、每日配额、完整历史。

## 视觉说明

![findjobs 是什么工具](docs/assets/findjobs-tool-overview.png)

![用户从 0 到日常使用流程](docs/assets/findjobs-user-workflow.png)

![投递流水线](docs/assets/findjobs-apply-pipeline.png)

![自动聊天与转人工](docs/assets/findjobs-auto-chat-escalation.png)

---

## 安全、合规与风险须知（请务必阅读）

findjobs 是一个**给你自己用**的本地自动化工具，它驱动的是**你本人登录**的浏览器、
用的是**你本人的账号**，就像你自己手动点一样——只是更快、更省事。即便如此，请理解并自担风险：

- **平台条款**：各招聘平台的用户协议通常限制自动化访问。使用本工具可能违反相关条款，
  极端情况下**账号可能被限制或封禁**。请自行评估，量力而行。
- **务必温和使用**：默认配置带有拟人化随机延迟和每日配额，**不要**把延迟调到很小或把
  配额调到很大去"海投"——那既不礼貌，也最容易触发风控。本工具的目标是**高质量的自动化**，
  不是高频爬取。
- **先 dry-run**：默认 `dry_run: true`，先预览匹配和打招呼内容，满意了再 `--no-dry-run`。
- **不编造**：打招呼和自动回复**只会使用你简历里的真实信息**，不会替你撒谎或承诺。
- **数据本地**：简历、Cookie、聊天记录只存在你本机的数据目录，不上传到任何服务器
  （除非你自己配置了 `notify_webhook`）。LLM 调用走的是**你自己配置的**服务商。
- **不抓取、不分发他人数据**：本工具只用于处理你自己可见的求职信息，请勿用于采集、
  倒卖简历或岗位数据。
- **页面会变**：招聘网站经常改版，选择器可能失效。失效时适配器会优雅降级并打日志，
  你可以按需更新 `findjobs/platforms/*.py` 顶部的选择器常量。

**本项目仅供个人学习与提效使用，开发者不对因使用本工具造成的任何账号或法律风险负责。**

---

## 给自己加一个平台（扩展）

所有平台都实现同一个接口 `findjobs/platforms/base.py` 里的 `Platform`，加新平台只需：

1. 新建 `findjobs/platforms/yourplatform.py`，继承 `Platform`，实现
   `ensure_login` / `search`（异步生成器，yield `Job`）/ `fetch_detail` / `apply`，
   支持聊天的再实现 `list_conversations` / `read_conversation` / `send_message`。
2. 在 `findjobs/models.py` 的 `Platform` 枚举里加一个值。
3. 在 `findjobs/platforms/__init__.py` 的 `REGISTRY` 里注册。

可直接参考 `boss.py`（功能最全）和 `generic_web.py`（表单自动填写）。

---

## English quick start

```bash
pip install -e . && playwright install chromium
findjobs init                       # writes config.yaml + resume.yaml
# edit resume.yaml (your real CV) and config.yaml (keywords, cities, LLM)
export OPENAI_API_KEY=sk-...         # or DASHSCOPE_/DEEPSEEK_/... any OpenAI-compatible
findjobs doctor                      # environment self-check
findjobs login                       # scan QR once per platform
findjobs apply                       # DRY-RUN preview (match + greeting, nothing sent)
findjobs apply --no-dry-run          # actually apply
findjobs chat                        # auto-reply to recruiters
```

findjobs drives **your own** logged-in browser session with **your own** LLM key,
fully locally. It scores each posting against your résumé, writes a tailored
opener, applies, and then auto-replies to recruiter messages — escalating to you
when a human decision (interview time, offer, anything not in your résumé) is
needed. Overseas roles are applied to directly on the company's ATS
(Greenhouse / Lever / Ashby / Workday) with LLM-assisted form filling.

Please use it gently and at your own risk: most platforms' terms restrict
automation, and aggressive use can get an account limited. Keep the built-in
human-paced delays and daily caps.

---

## 开发

```bash
uv venv && uv pip install -e ".[dev]"
ruff check .            # lint
pytest                  # 运行测试（纯逻辑，无需浏览器/网络）
```

详见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [docs/](docs/)。

---

## 许可证

[Apache License 2.0](LICENSE)。可自由使用、修改、分发，请保留 LICENSE 与 NOTICE。

本项目为独立开源项目，与文中提及的任何招聘平台、公司无任何隶属或合作关系；所有商标归各自所有者。
