# 架构 / Architecture

findjobs 是一个分层的本地命令行应用。各层职责单一，平台适配器只负责把网页 DOM
翻译成中立的数据模型，其余逻辑全部平台无关。

```
findjobs/
├── cli.py            Typer 命令行入口（init / doctor / login / apply / chat / run / status / list）
├── config.py         配置与简历加载、校验、环境变量展开
├── models.py         核心数据模型（Job / Resume / Application / MatchResult / SalaryRange …）
├── parsing.py        纯函数：薪资解析、外包识别、关键词匹配（有单测）
├── filters.py        纯函数：LLM 之前的规则过滤（有单测）
├── tracker.py        SQLite 追踪：去重、每日配额、历史查询
├── notify.py         可选 webhook 通知
├── pipeline.py       编排：搜索→过滤→打分→打招呼→投递→记录 / 自动对话
├── llm/
│   ├── client.py     provider 无关的 LLM 客户端（OpenAI 兼容 + Anthropic）
│   ├── matcher.py    简历↔JD 语义打分
│   ├── greeting.py   个性化打招呼生成
│   ├── reply.py      自动回复 / 转人工判定
│   └── resume_tailor.py  求职信 / 表单自由文本作答
├── browser/
│   ├── session.py    Playwright 持久化会话（一次登录，长期有效）
│   └── humanize.py   拟人化延迟、逐字输入、轻量反指纹
└── platforms/
    ├── base.py       抽象 Platform 接口 + ApplyResult / Conversation
    ├── boss.py       Boss直聘（功能最全：搜索/详情/打招呼/会话）
    ├── liepin.py     猎聘
    ├── job51.py      前程无忧 51job
    ├── zhilian.py    智联招聘
    ├── lagou.py      拉勾
    └── generic_web.py 海外/公司官网（识别 ATS 自动填表）
```

## 数据流

1. **CLI** 加载 `config.yaml` + `resume.yaml`，构造 `Tracker`、`LLMClient`、`Pipeline`。
2. **Pipeline.run_apply** 对每个启用的平台：
   - 取得共享的 `BrowserSession` 页面 → `adapter.ensure_login`（首次扫码）。
   - 对每个关键词 `adapter.search(...)`（异步生成器逐个产出 `Job`）。
   - 对每个 `Job`：
     1. `Tracker.seen` 去重；
     2. `filters.rule_filter_reason` 便宜的规则过滤（城市/薪资/黑名单/外包）；
     3. `adapter.fetch_detail` 补全 JD；
     4. `llm.matcher.score_job` 打分（0–100 + 理由）；低于阈值跳过；
     5. `llm.greeting.write_greeting` 生成打招呼；
     6. `adapter.apply` 投递/沟通（`dry_run` 时只预览不发送）；
     7. `Tracker.upsert` 记录，`human_delay` 拟人化间隔。
   - 命中全局/平台每日配额或上限即停止该平台。
3. **Pipeline.run_chat**（支持聊天的平台）：
   - `adapter.list_conversations` 列出会话 → 未读的 `read_conversation` 读取消息；
   - `llm.reply.draft_reply` 生成回复或判定转人工；
   - 自动回复 `adapter.send_message`，需要本人决策时通过 `notify` 推送并标记 `ESCALATED`。

## 关键设计取舍

- **为什么是浏览器自动化而不是 API**：国内招聘平台不提供投递/沟通的公开 API，唯一可行
  路径是驱动用户**本人登录**的浏览器会话。这也意味着所有动作都以用户身份、在用户机器上发生。
- **为什么是持久化 Context**：站点用扫码登录 + Cookie 维持会话。持久化 user-data 目录让
  用户每个平台只需扫码一次，之后免登录，且更接近真实浏览器。
- **为什么 provider 无关**：让用户用自己的模型与额度。绝大多数国内大模型都提供 OpenAI
  兼容端点，只需配 `base_url` 即可；Anthropic 作为可选后端。
- **为什么规则过滤在 LLM 之前**：打分要花 token 和时间，先用便宜可解释的规则筛掉明显不
  合适的，既省钱又把每日配额留给真正相关的岗位。
- **为什么默认 dry-run**：投递是不可逆的外发动作，默认只预览，确认后再 `--no-dry-run`。

## 可测试性

`parsing.py` / `filters.py` / `models.py` / `tracker.py` / `llm/client.py`（JSON 提取）
都是纯逻辑，单测无需浏览器或网络，CI 全程可跑。适配器跑在真实会话上无法在 CI 覆盖，
因此以稳健性（多候选选择器 + 优雅降级）替代单测保障。
