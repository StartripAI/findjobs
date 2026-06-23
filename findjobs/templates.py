"""Embedded starter templates for ``findjobs init``.

Shipping these as module constants (rather than reading files next to the
package) means ``findjobs init`` works identically whether the user installed
from PyPI, from a wheel, or from a git checkout. The repo-root
``config.example.yaml`` / ``resume.example.yaml`` are generated from the same
strings so the two never drift.
"""

from __future__ import annotations

CONFIG_TEMPLATE = """\
# ============================================================================
# findjobs 配置文件  (复制本文件或运行 `findjobs init` 生成)
# 提示: 默认 preview 只生成本地审批项；--no-dry-run / dry_run:false 会进入 supervised-live，
#      只投递你已批准且内容未变的审批项。
# ============================================================================

llm:
  # 任何 OpenAI 兼容的服务都可用，填对应的 base_url 即可：
  #   通义千问 DashScope : https://dashscope.aliyuncs.com/compatible-mode/v1
  #   DeepSeek           : https://api.deepseek.com/v1
  #   Kimi (Moonshot)    : https://api.moonshot.cn/v1
  #   智谱 GLM           : https://open.bigmodel.cn/api/paas/v4
  #   OpenAI             : (留空 base_url)
  #   本地 Ollama        : http://localhost:11434/v1
  provider: openai
  model: qwen-plus
  base_url: https://dashscope.aliyuncs.com/compatible-mode/v1
  # api_key_env: DASHSCOPE_API_KEY  # 可选：自定义或明确指定读取哪个环境变量
  # api_key: 强烈建议改用环境变量，不要写进文件。例如:
  #   export DASHSCOPE_API_KEY=sk-xxx   (或 OPENAI_API_KEY / DEEPSEEK_API_KEY ...)
  temperature: 0.4
  max_tokens: 1024
  # scoring_model: qwen-turbo   # 可选：用更便宜的模型做批量匹配打分

filters:
  salary_min: 15            # 月薪下限，单位 K（千元/月）
  salary_max: 45            # 月薪上限
  cities: ["上海"]
  include_keywords: []      # 标题必须包含其一（留空表示不限）
  exclude_keywords: ["外包", "销售", "外派"]
  exclude_companies: []     # 公司黑名单
  exclude_outsourcing: true # 自动过滤外包/中介/驻场
  min_match_score: 65       # LLM 匹配分阈值（低于此分不投）

run:
  dry_run: true             # 兼容旧配置；true=preview，false=supervised-live
  # mode: preview            # preview | assist | supervised-live | live
  headless: false           # false=显示浏览器（首次需扫码登录）
  daily_limit: 80           # 每日全平台投递总上限
  min_delay_seconds: 4      # 操作间隔（拟人化，越大越安全）
  max_delay_seconds: 11
  auto_chat: true           # 自动回复招聘方消息（Boss/猎聘）
  auto_chat_max_turns: 4    # 自动沟通几轮后转人工
  stealth: false            # 默认不隐藏自动化指纹；确需时再显式改 true

consent:
  webhook_notifications: false
  resume_upload: false
  stealth_mode: false
  auto_chat: false
  live_actions: false

platforms:
  boss:                     # Boss直聘（最推荐，沟通即投递）
    enabled: true
    keywords: ["后端工程师", "Golang"]
    cities: ["上海"]
    max_pages: 10
    daily_limit: 50
  liepin:                   # 猎聘
    enabled: false
    keywords: ["后端工程师"]
    cities: ["上海"]
    daily_limit: 50
  job51:                    # 前程无忧 51job
    enabled: false
    keywords: ["后端开发"]
    cities: ["上海"]
    daily_limit: 30
  zhilian:                  # 智联招聘（日投递约 100 上限）
    enabled: false
    keywords: ["后端开发"]
    cities: ["上海"]
    daily_limit: 50
  lagou:                    # 拉勾（反爬较强，可能需手动过验证）
    enabled: false
    keywords: ["后端开发"]
    cities: ["上海"]
    daily_limit: 30
  generic:                  # 海外/公司官网：keywords 直接写职位 URL
    enabled: false
    keywords:
      - "https://boards.greenhouse.io/example/jobs/1234567"
      - "https://jobs.lever.co/example/abcde-12345"

# notify_webhook: "https://sctapi.ftqq.com/xxx.send"  # 可选：有新回复时推送
# notify_include_message: false  # 默认不把招聘方原文发到 webhook
# data_dir: "./.findjobs"   # 可选：浏览器会话与数据库存放目录（默认在用户数据目录）
"""


RESUME_TEMPLATE = """\
# ============================================================================
# findjobs 简历文件  (LLM 据此匹配岗位、生成打招呼、回复招聘方)
# 请如实填写——工具绝不会编造你简历里没有的经历。
# ============================================================================

name: 张三
headline: 后端工程师 / Go / 5年经验
email: zhangsan@example.com
phone: "13800000000"
location: 上海
years_experience: 5

summary: >
  5 年后端研发经验，专注高并发分布式系统。主导过核心交易链路的性能优化与服务化拆分，
  熟悉 Go / 微服务 / 云原生技术栈，有从 0 到 1 的项目经验。

skills:
  - Go
  - MySQL
  - Redis
  - Kafka
  - Kubernetes
  - gRPC

work:
  - company: 某互联网公司
    title: 高级后端工程师
    start: "2021-06"
    end: 至今
    description: 负责核心交易系统的研发与稳定性建设。
    highlights:
      - 将订单服务 P99 延迟从 200ms 降至 60ms
      - 主导交易链路服务化拆分，支撑日订单量 10 倍增长
  - company: 某科技公司
    title: 后端工程师
    start: "2017-07"
    end: "2021-05"
    description: 参与广告投放系统后端开发。
    highlights:
      - 设计实时竞价模块，QPS 提升至 5 万

education:
  - school: 某大学
    degree: 本科
    major: 计算机科学与技术
    start: "2013-09"
    end: "2017-06"

projects:
  - "开源限流器 X：高性能分布式限流，GitHub 1k+ star"

# 招聘方常问的问题——填好后自动回复可直接引用，绝不会瞎编
qa:
  期望薪资: "30-40K"
  到岗时间: "一个月内"
  是否接受出差: "可短期出差"
  当前状态: "在职，考虑更好的机会"
  为什么看机会: "希望在更大规模的系统上深耕后端架构"

# image_resume_path: "./resume.png"   # Boss直聘 可在沟通中发送图片简历
# resume_file: "./resume.pdf"          # 海外官网申请时上传的简历文件
"""
