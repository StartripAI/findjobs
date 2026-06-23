from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
HTML_PATH = ROOT / "findjobs-visuals.html"


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>findjobs visuals</title>
  <style>
    :root {
      --ink: #16201d;
      --muted: #5d6b66;
      --line: #d9e1dc;
      --paper: #f7f5ef;
      --panel: #ffffff;
      --teal: #178b80;
      --teal-2: #e5f4f0;
      --amber: #c97a16;
      --amber-2: #fff1d9;
      --red: #b9483f;
      --red-2: #fbe5e0;
      --graphite: #26322f;
      --gray: #eef1ed;
    }

    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: #e7ebe7;
      color: var(--ink);
      font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
    }

    .artboard {
      position: relative;
      width: 1600px;
      height: 900px;
      overflow: hidden;
      background:
        radial-gradient(circle at 10% 10%, rgba(23, 139, 128, 0.12), transparent 26%),
        radial-gradient(circle at 92% 15%, rgba(201, 122, 22, 0.12), transparent 24%),
        linear-gradient(135deg, #fbfaf5 0%, #f3f6f1 100%);
      padding: 58px 70px;
    }

    .artboard + .artboard { margin-top: 24px; }

    .kicker {
      font-size: 25px;
      line-height: 1.15;
      color: var(--teal);
      font-weight: 700;
      margin-bottom: 8px;
    }

    h1 {
      margin: 0;
      font-size: 58px;
      line-height: 1.05;
      letter-spacing: 0;
      color: var(--ink);
    }

    .subtitle {
      margin-top: 18px;
      font-size: 26px;
      line-height: 1.45;
      color: var(--muted);
      max-width: 1120px;
    }

    .surface {
      background: rgba(255, 255, 255, 0.92);
      border: 2px solid rgba(26, 39, 35, 0.08);
      box-shadow: 0 20px 50px rgba(22, 32, 29, 0.08);
      border-radius: 18px;
    }

    .pill {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 42px;
      padding: 8px 16px;
      border-radius: 999px;
      font-size: 22px;
      font-weight: 700;
      color: var(--graphite);
      background: var(--gray);
      border: 1.5px solid rgba(38, 50, 47, 0.12);
      white-space: nowrap;
    }

    .pill.teal { color: #0f675f; background: var(--teal-2); }
    .pill.amber { color: #8d520d; background: var(--amber-2); }
    .pill.red { color: #92372f; background: var(--red-2); }

    .node {
      min-height: 92px;
      padding: 18px 22px;
      border-radius: 16px;
      background: var(--panel);
      border: 2px solid var(--line);
      box-shadow: 0 12px 28px rgba(22, 32, 29, 0.06);
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 8px;
    }

    .node strong {
      display: block;
      font-size: 26px;
      line-height: 1.18;
      letter-spacing: 0;
      color: var(--ink);
    }

    .node span, .node li {
      display: block;
      font-size: 20px;
      line-height: 1.35;
      color: var(--muted);
    }

    .node.teal { border-color: rgba(23, 139, 128, 0.32); background: #f6fffc; }
    .node.amber { border-color: rgba(201, 122, 22, 0.35); background: #fffaf0; }
    .node.red { border-color: rgba(185, 72, 63, 0.30); background: #fff8f6; }
    .node.dark { background: #26322f; color: white; border-color: #26322f; }
    .node.dark strong, .node.dark span { color: white; }

    .diamond {
      min-height: 118px;
      padding: 18px 28px;
      border-radius: 22px;
      background: #fff8ef;
      border: 2px solid rgba(201, 122, 22, 0.42);
      display: flex;
      align-items: center;
      justify-content: center;
      text-align: center;
      font-size: 25px;
      font-weight: 800;
      line-height: 1.25;
      color: #8d520d;
      box-shadow: 0 12px 28px rgba(22, 32, 29, 0.06);
    }

    .arrow {
      display: flex;
      align-items: center;
      justify-content: center;
      color: var(--teal);
      font-size: 42px;
      font-weight: 900;
    }

    .arrow.down {
      font-size: 36px;
      line-height: 1;
      min-height: 24px;
    }

    .caption {
      position: absolute;
      left: 70px;
      right: 70px;
      bottom: 36px;
      font-size: 21px;
      line-height: 1.45;
      color: var(--muted);
      display: flex;
      justify-content: space-between;
      gap: 30px;
      align-items: center;
    }

    .caption strong { color: var(--ink); }

    .legend {
      display: flex;
      gap: 12px;
      align-items: center;
      flex-wrap: wrap;
      justify-content: flex-end;
    }

    .overview-layout {
      display: grid;
      grid-template-columns: 1.03fr 0.97fr;
      gap: 46px;
      margin-top: 34px;
      align-items: stretch;
    }

    .hero-copy {
      padding: 38px 42px;
      min-height: 585px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }

    .headline {
      font-size: 76px;
      font-weight: 900;
      line-height: 0.98;
      letter-spacing: 0;
      margin: 4px 0 18px;
    }

    .headline em {
      display: block;
      font-style: normal;
      color: var(--teal);
      font-size: 48px;
      margin-top: 18px;
    }

    .value-list {
      display: grid;
      gap: 16px;
      margin-top: 28px;
    }

    .value-row {
      display: grid;
      grid-template-columns: 128px 1fr;
      gap: 18px;
      align-items: center;
      padding: 16px 18px;
      border-radius: 14px;
      background: #f8faf7;
      border: 1.5px solid var(--line);
    }

    .value-row strong {
      font-size: 24px;
      color: var(--teal);
    }

    .value-row span {
      font-size: 22px;
      line-height: 1.35;
      color: var(--ink);
    }

    .mock-dashboard {
      padding: 28px;
      min-height: 585px;
      display: grid;
      grid-template-rows: auto 1fr auto;
      gap: 18px;
    }

    .terminal {
      background: #1f2b28;
      color: #f7fff9;
      border-radius: 14px;
      padding: 22px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 24px;
      line-height: 1.4;
      box-shadow: inset 0 0 0 1px rgba(255,255,255,0.08);
    }

    .dashboard-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      grid-template-rows: 1fr 1fr;
      gap: 14px;
    }

    .mini-card {
      border-radius: 14px;
      border: 1.5px solid var(--line);
      padding: 18px;
      background: #fbfcfa;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      min-height: 138px;
    }

    .mini-card strong {
      font-size: 24px;
      color: var(--ink);
    }

    .mini-card span {
      font-size: 20px;
      line-height: 1.35;
      color: var(--muted);
    }

    .platform-strip {
      display: grid;
      grid-template-columns: repeat(6, 1fr);
      gap: 10px;
    }

    .platform-strip div {
      text-align: center;
      padding: 12px 6px;
      border-radius: 12px;
      background: var(--teal-2);
      color: #0f675f;
      font-weight: 800;
      font-size: 18px;
    }

    .flow-row {
      display: grid;
      grid-template-columns: repeat(5, 1fr);
      gap: 20px;
      margin-top: 30px;
    }

    .flow-row.four {
      grid-template-columns: repeat(4, 1fr);
    }

    .split-row {
      display: grid;
      grid-template-columns: 1fr 110px 1fr 110px 1fr;
      gap: 16px;
      margin-top: 24px;
      align-items: center;
    }

    .gate-row {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 18px;
      margin-top: 22px;
    }

    .pipeline {
      display: grid;
      grid-template-columns: 250px 55px 260px 55px 260px 55px 260px 55px 260px;
      gap: 0;
      align-items: center;
      margin-top: 28px;
    }

    .pipeline-secondary {
      display: grid;
      grid-template-columns: repeat(5, 1fr);
      gap: 20px;
      margin-top: 24px;
    }

    .decision-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 22px;
      margin-top: 24px;
    }

    .chat-loop {
      display: grid;
      grid-template-columns: 260px 50px 260px 50px 260px 50px 260px 50px 260px;
      align-items: center;
      margin-top: 26px;
    }

    .branch {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 24px;
      margin-top: 24px;
    }

    .branch .node {
      min-height: 140px;
    }

    .risk-band {
      margin-top: 22px;
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 16px;
    }

    .risk-band .node {
      min-height: 116px;
    }
  </style>
</head>
<body>
  <section class="artboard" id="overview">
    <div class="kicker">findjobs / 项目介绍图</div>
    <div class="overview-layout">
      <div class="surface hero-copy">
        <div>
          <div class="headline">本地 AI 求职助手<em>投 + 聊 + 跟进</em></div>
          <div class="subtitle">
            用你自己的招聘账号和 LLM API，把岗位筛选、简历匹配、个性化打招呼、招聘方常规回复串成一条本地流程。
          </div>
        </div>
        <div class="value-list">
          <div class="value-row"><strong>本地运行</strong><span>简历、Cookie、SQLite 记录留在电脑；模型调用走你配置的服务商。</span></div>
          <div class="value-row"><strong>少海投</strong><span>先规则过滤，再用 LLM 对 JD ↔ 简历打分，低分直接跳过。</span></div>
          <div class="value-row"><strong>可接管</strong><span>常规问题自动回复；约面、谈薪、要电话、不确定内容转人工。</span></div>
        </div>
      </div>
      <div class="surface mock-dashboard">
        <div class="terminal">$ findjobs run<br><span style="color:#9de4d6">search → score → greet → apply → chat</span></div>
        <div class="dashboard-grid">
          <div class="mini-card"><strong>匹配分 86</strong><span>简历技能命中 JD 关键要求，生成岗位专属打招呼。</span></div>
          <div class="mini-card"><strong>默认 dry-run</strong><span>先预览匹配理由和外发内容，不满意不提交。</span></div>
          <div class="mini-card"><strong>本地追踪</strong><span>SQLite 去重、记录状态、统计今日配额。</span></div>
          <div class="mini-card"><strong>风险边界</strong><span>遇验证码、限额、敏感决策，停止或转人工。</span></div>
        </div>
        <div class="platform-strip">
          <div>Boss</div><div>猎聘</div><div>51job</div><div>智联</div><div>拉勾</div><div>官网 ATS</div>
        </div>
      </div>
    </div>
    <div class="caption">
      <span><strong>定位：</strong>不是“保证拿 offer”的黑盒，而是本地、克制、可预览的 AI 求职自动化。</span>
      <div class="legend"><span class="pill teal">自带模型</span><span class="pill amber">默认预览</span><span class="pill red">风险自评</span></div>
    </div>
  </section>

  <section class="artboard" id="user-workflow">
    <div class="kicker">流程图 1 / 用户从 0 到日常使用</div>
    <h1>先配置与预览，再决定是否真实投递</h1>
    <div class="subtitle">所有外发动作默认先 dry-run。确认内容和匹配逻辑后，用户再显式执行真实投递或自动聊天。</div>

    <div class="flow-row">
      <div class="node teal"><strong>安装环境</strong><span>pip install -e .</span><span>playwright install chromium</span></div>
      <div class="node"><strong>生成模板</strong><span>findjobs init</span><span>config.yaml / resume.yaml</span></div>
      <div class="node"><strong>填写真实简历</strong><span>经历、技能、项目</span><span>常见问答 qa</span></div>
      <div class="node"><strong>配置模型与筛选</strong><span>base_url / model / API key</span><span>关键词、城市、薪资、平台</span></div>
      <div class="node amber"><strong>环境自检</strong><span>findjobs doctor</span><span>依赖 / 浏览器 / key</span></div>
    </div>

    <div class="split-row">
      <div class="diamond">doctor 通过？</div>
      <div class="arrow">→</div>
      <div class="node teal"><strong>首次登录平台</strong><span>findjobs login</span><span>扫码后 Cookie 留本机</span></div>
      <div class="arrow">→</div>
      <div class="node amber"><strong>Dry-run 预览</strong><span>findjobs apply</span><span>只看匹配与打招呼</span></div>
    </div>

    <div class="flow-row four">
      <div class="diamond">内容满意？</div>
      <div class="node teal"><strong>真实投递</strong><span>findjobs apply --no-dry-run</span><span>按配额温和执行</span></div>
      <div class="node teal"><strong>自动回复</strong><span>findjobs chat</span><span>只处理未读会话</span></div>
      <div class="node"><strong>查看进展</strong><span>findjobs status</span><span>findjobs list</span></div>
    </div>

    <div class="caption">
      <span><strong>关键边界：</strong>配置和简历必须真实；投递不可逆，所以真实执行前保留预览关卡。</span>
      <div class="legend"><span class="pill teal">本机登录态</span><span class="pill amber">dry-run 优先</span></div>
    </div>
  </section>

  <section class="artboard" id="apply-pipeline">
    <div class="kicker">流程图 2 / 投递流水线</div>
    <h1>从岗位发现，到匹配打分，再到本地记录</h1>
    <div class="subtitle">平台适配器只把网页转成统一 Job；核心判断由 Pipeline、规则过滤、LLM 层和本地 Tracker 完成。</div>

    <div class="pipeline">
      <div class="node teal"><strong>输入</strong><span>config.yaml</span><span>resume.yaml</span><span>用户 LLM key</span></div>
      <div class="arrow">→</div>
      <div class="node dark"><strong>Pipeline</strong><span>选择启用平台</span><span>控制配额与事件</span></div>
      <div class="arrow">→</div>
      <div class="node"><strong>浏览器会话</strong><span>Playwright 持久化 Profile</span><span>用户本人账号</span></div>
      <div class="arrow">→</div>
      <div class="node"><strong>平台适配器</strong><span>Boss / 猎聘 / 51job</span><span>智联 / 拉勾 / 官网</span></div>
      <div class="arrow">→</div>
      <div class="node"><strong>岗位标准化</strong><span>网页 DOM → Job</span><span>补全 JD 详情</span></div>
    </div>

    <div class="pipeline-secondary">
      <div class="node amber"><strong>本地去重</strong><span>Job.key</span><span>已见过就跳过</span></div>
      <div class="node amber"><strong>规则过滤</strong><span>城市 / 薪资 / 黑名单</span><span>外包 / 中介</span></div>
      <div class="node teal"><strong>AI 匹配评分</strong><span>简历 ↔ JD</span><span>0-100 分 + 理由</span></div>
      <div class="node teal"><strong>个性化打招呼</strong><span>通过阈值才生成</span><span>只用简历事实</span></div>
      <div class="node"><strong>投递 / 沟通</strong><span>dry-run 只预览</span><span>live 才发送</span></div>
    </div>

    <div class="gate-row">
      <div class="node red"><strong>低分或规则不符</strong><span>记录 SKIPPED 与原因</span></div>
      <div class="node red"><strong>限额 / 验证墙</strong><span>停止该平台，不硬刷</span></div>
      <div class="node teal"><strong>SQLite Tracker</strong><span>去重、配额、历史、状态</span></div>
      <div class="node"><strong>拟人化延迟</strong><span>4-11 秒随机节奏</span><span>避免机械海投</span></div>
    </div>

    <div class="caption">
      <span><strong>状态流：</strong>APPLIED / CHATTING / ESCALATED / SKIPPED / QUEUED 都写入本地 SQLite。</span>
      <div class="legend"><span class="pill teal">LLM 在规则之后</span><span class="pill red">限额即停</span></div>
    </div>
  </section>

  <section class="artboard" id="auto-chat">
    <div class="kicker">流程图 3 / 自动聊天与转人工</div>
    <h1>能答则答，拿不准就交还给人</h1>
    <div class="subtitle">自动聊天只覆盖常规问答；面试时间、薪资、电话、承诺、简历外事实都会触发人工接管。</div>

    <div class="chat-loop">
      <div class="node teal"><strong>开始自动对话</strong><span>findjobs chat</span><span>检查 auto_chat</span></div>
      <div class="arrow">→</div>
      <div class="node"><strong>筛选平台</strong><span>仅聊天平台</span><span>Boss / 猎聘</span></div>
      <div class="arrow">→</div>
      <div class="node"><strong>读取未读会话</strong><span>list_conversations</span><span>read_conversation</span></div>
      <div class="arrow">→</div>
      <div class="node"><strong>恢复岗位上下文</strong><span>Tracker 中的 Job</span><span>匹配分和历史</span></div>
      <div class="arrow">→</div>
      <div class="node amber"><strong>LLM 决策</strong><span>回复？转人工？</span><span>只看简历 / QA / 最近消息</span></div>
    </div>

    <div class="branch">
      <div class="node teal"><strong>常规问题可回答</strong><span>发送自动回复或 dry-run 预览</span><span>状态记为 CHATTING</span></div>
      <div class="node red"><strong>需要本人决策</strong><span>约面、谈薪、要电话、不确定</span><span>通知用户，状态记为 ESCALATED</span></div>
    </div>

    <div class="risk-band">
      <div class="node amber"><strong>轮次上限</strong><span>超过 auto_chat_max_turns 自动转人工</span></div>
      <div class="node amber"><strong>模型失败</strong><span>JSON 异常或不确定，不强答</span></div>
      <div class="node teal"><strong>本地记录</strong><span>聊天消息和状态写入 SQLite</span></div>
      <div class="node"><strong>通知通道</strong><span>可选 notify_webhook</span><span>只在你配置后外发</span></div>
    </div>

    <div class="caption">
      <span><strong>原则：</strong>自动化不是替你编造，而是把真实简历事实更快、更稳定地表达出来。</span>
      <div class="legend"><span class="pill teal">常规自动</span><span class="pill red">人工接管</span></div>
    </div>
  </section>
</body>
</html>
"""


TARGETS = {
    "overview": "findjobs-tool-overview.png",
    "user-workflow": "findjobs-user-workflow.png",
    "apply-pipeline": "findjobs-apply-pipeline.png",
    "auto-chat": "findjobs-auto-chat-escalation.png",
}


def main() -> None:
    HTML_PATH.write_text(HTML, encoding="utf-8")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 900}, device_scale_factor=1)
        page.goto(HTML_PATH.as_uri())
        page.evaluate("document.fonts && document.fonts.ready")
        for selector_id, filename in TARGETS.items():
            locator = page.locator(f"#{selector_id}")
            locator.screenshot(path=str(ROOT / filename), animations="disabled")
        browser.close()


if __name__ == "__main__":
    main()
