# 定时管线 + 推送通道工程模式研究

> 研究对象：`ZhuLinsen/daily_stock_analysis`（GitHub Actions 零成本定时分析，多通道推送）与 `qwzhang01/ai_trending`（LangGraph 每日 AI 趋势报告 + 发布回传）。
> 用途：为 intelhub 的 **Windows 本地 + GitHub Actions 双运行** 部署与 `src/push/` 通道实现提供可抄用的工程模式。
> 契约对齐：本文所有建议均服从 `docs/CONTRACT.md` §3（LLM 调用：requests + JSON、重试 2 次指数退避）与 §4（push 统一接口 `send(title, markdown, url) -> bool`、未配置静默跳过）。

---

## 1. daily_stock_analysis：GitHub Actions 定时管线模式

### 1.1 workflow 骨架（.github/workflows/00-daily-analysis.yml）

```yaml
name: 每日股票分析
on:
  schedule:
    - cron: '0 10 * * 1-5'   # UTC 10:00 = 北京 18:00，周一到周五
  workflow_dispatch:
    inputs:
      mode:                   # full / market-only / stocks-only 三选一
        type: choice
        default: 'full'
      force_run:              # true = 跳过交易日检查
        type: boolean
        default: false

concurrency:
  group: stock-analysis       # 并发去锁
  cancel-in-progress: false   # 不掐掉进行中的运行，新触发排队

jobs:
  analyze:
    runs-on: ubuntu-latest
    environment: STOCK_LIST   # 可选的 Environment 保护
    timeout-minutes: 30       # 防卡死（可由 vars.ANALYSIS_TIMEOUT_MINUTES 覆盖）
    steps:
      - run: sleep $((RANDOM % 60))   # 随机延迟 0-60s，避免固定整点访问
      - uses: actions/checkout@v5
      - uses: actions/setup-python@v6
        with: { python-version: '3.11', cache: 'pip' }
      - run: pip install -r requirements.txt
      - run: python main.py            # 失败即非零退出 → Actions 标红
      - uses: actions/upload-artifact@v6
        if: always()                    # 失败也上传报告与日志
        with: { path: "reports/\nlogs/", retention-days: 30 }
```

要点逐条：

- **cron**：GitHub Actions 的 cron 用 **UTC**。北京 18:00 = UTC 10:00；`1-5` 只是工作日粗过滤，节假日剔除交给 Python 内部交易日历（见 §1.3）。ai_trending 用 `0 0 * * *`（UTC 0 点 = 北京 8 点），整点触发正撞 GitHub 高峰，实测常延迟 5-20 分钟——intelhub 建议**错峰**，如 `23 1 * * *`。
- **concurrency 去锁**：`group` 相同的运行互斥；`cancel-in-progress: false` 表示排队不掐杀。intelhub 双触发（schedule + workflow_dispatch）共用一个 group，防止本地/云端同时推送两份报告（Actions 侧；本地互斥见 §4.2）。
- **随机延迟**：`sleep $((RANDOM % 60))` 一行换来数据源限流豁免，成本为零。
- **失败语义（fail loud）**：非服务模式下 `main.py` 在无产出（`reports/` 为空、股票全失败、`STOCK_LIST` 为空）时返回**非零退出码**，Actions 直接标红。项目文档明言这是初学者判断"跑没跑成"最可靠的信号——不给假成功。
- **artifact 兜底**：`if: always()` 保证失败运行也能从 artifact 捞到日志和半成品报告，保留 30 天。

### 1.2 secrets / vars 组织（值得照抄的三级回退）

```yaml
env:
  REPORT_TYPE: ${{ vars.REPORT_TYPE || secrets.REPORT_TYPE || 'simple' }}
  OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}          # 纯密钥：只进 secrets
  PUSHPLUS_TOKEN: ${{ secrets.PUSHPLUS_TOKEN }}
```

模式：**非密配置 → `vars.X`；密钥 → `secrets.X`；二者都可能有 → `vars.X || secrets.X || '默认值'`**。vars 在 Settings 页面明文可见可改，适合调参（报告类型、超时、渠道路由）；secrets 只写不读，适合 token。另外它用 GitHub `environment:`（如 `STOCK_LIST`）做了一层兼容与保护位。

intelhub 映射：`ZHIPU_API_KEY`、`PUSHPLUS_TOKEN`、`DINGTALK_WEBHOOK_URL/SECRET`、`FEISHU_WEBHOOK_URL` 进 secrets；`TOP_N`、`REPORT_CHANNELS` 之类调参项走 vars。

### 1.3 交易日判断（cron 之外的第二道闸）

- cron `1-5` 只过滤周末；A/H/US 节假日由 Python 内 `src/core/trading_calendar.py`（A 股日历 244 交易日/年）判定，开关 `TRADING_DAY_CHECK_ENABLED`（默认 `true`），非交易日默认不执行。
- 手动触发传 `force_run: true` → CLI 追加 `--force-run` 跳过检查。
- intelhub 不需要交易日历，但同构问题是"**今天这期是否已生成**"——对应它的 run marker（§1.4）与我们的 `data/state.json`。

### 1.4 状态持久化与断点续传（跨运行去重的三层答案）

它分三种部署形态，持久化机制各不同，intelhub 直接可抄的是后两层：

1. **Actions 形态：不跨运行持久化。** 每次运行 `mkdir -p data logs reports` 全新开始，靠"每日一次 cron + 交易日检查 + 非零退出码"保证幂等；产物走 artifact（30 天）。**它没有把去重状态 commit 回仓库**——因为内容型产物（报告）本来就按天归档，不需要跨运行去重条目。
2. **断点续传（本地/Docker，数据库层）**：每个分析批次先查 `db.has_today_data(code, target_date)`，已落库且 `force_refresh=false` 的股票**完全跳过抓取直接进分析**——崩溃重跑只补"数据从未落库"的股票；批次内共享同一 `current_time` 保证跨市场收盘边界时续传日期一致。文档原话："崩溃、重启与重跑最终都收敛到同一份持久化状态"。
3. **每日运行标记（`src/core/analysis_run_marker.py`，schedule 模式）**：本地/容器长循环重启时防止"启动即跑"重复当日分析。要点极值得抄：
   - 标记文件 `data/analysis_run_state.json`：`{schema_version, run_date, scope: full|subset, stock_codes: [...], completed_at, pid}`；
   - 判定条件 = `run_date == 今天` **且** `scope == full` **且** `期望股票集 ⊆ 已覆盖集`（覆盖不足就重跑，宁重勿漏）；
   - **fail-open**：文件缺失/损坏/schema 不认识 → 一律放行运行（"never miss a run" 优先于 "never re-run"）；
   - **原子写**：写 `{name}.{pid}.tmp` 再 `os.replace`，两个进程并发写也不会交错；
   - subset 运行永不覆盖当日已有的 full 标记。

intelhub 对应：`data/state.json`（已见条目 ID 集合）就是我们的 run marker；双运行时同步为 `docs/data/state.json` 并 commit（CONTRACT §6），合并策略"字典并集"与上面"覆盖不足就重跑"同一哲学。

### 1.5 通知层工程模式（12+ 通道的组织方式）

`src/notification_sender/` 下每通道一个 `*_sender.py`（pushplus/dingtalk/feishu/wechat/email/serverchan3/telegram/discord/slack/ntfy/gotify/pushover/astrbot/custom_webhook），上层统一路由：

- 通知**按消息类型分路由**：`NOTIFICATION_REPORT_CHANNELS / ALERT_CHANNELS / SYSTEM_ERROR_CHANNELS`（日报走 A 组、告警走 B 组、系统错误走 C 组，留空=全部已配置渠道）。
- 通知**自身也去重降噪**：`NOTIFICATION_DEDUP_TTL_SECONDS`（同内容 TTL 内只发一次）、`COOLDOWN_SECONDS`（通道冷却）、`QUIET_HOURS`（免打扰时段）、`MIN_SEVERITY`、每日摘要聚合开关。
- 所有 sender 的公共套路：未配置 → `logger.warning + return False`（即 CONTRACT §4 的"静默跳过"）；发送前 `strip_hidden_markdown_metadata()` 清洗；超长**按 UTF-8 字节预算分片**（不是字符数！），分片间 `sleep(0.5~1s)`，标题追加 `(i/n)` 页码。
- 飞书/钉钉支持双形态：webhook（群自定义机器人）与 App Bot（lark-oapi SDK / 企业应用），webhook 优先。

---

## 2. ai_trending：LangGraph 每日趋势报告管线

### 2.1 管线结构（抓取 → 分析 → 报告 → 推送）

```
LangGraph 状态机（graph.py + nodes.py，状态字段随节点累加写入）:
START ─┬─ collect_github  → 写 github_data   （CrewAI: 关键词规划→搜索→排名）
       └─ collect_news    → 写 news_data     （HN/Reddit/newsdata/知乎 并发抓取→LLM 去噪）
     score_trends        → 写 scoring_result  （量化评分 + 排名）
     write_report        → 写 report_content  （七段式 Markdown 日报）
     publish             → 推送 GitHub        （fail-fast：失败直接终止，不写伪成功）
```

- **并行采集节点**是 LangGraph 原生能力：两条 collect 分支同时执行、汇合后进评分；每个节点只读写全局 state 的自己字段（`github_data / news_data / scoring_result / report_content`），边界干净。
- Agent 分层：编排用 LangGraph，每个阶段内部用 CrewAI crew（如 `report_writing/` 七段式撰写），工具层独立（`github_publish_tool.py` 等）。intelhub 对应：`run.py` CLI 编排 + `sources/dedup/analyze/report/push` 线性管线——我们不需要 LangGraph，但"**每阶段只写自己的 state 字段**"的纪律值得保留。
- **fail-fast 流水线**：publish 失败 → 整条运行终止并报错，绝不 commit 半成品或报成功。
- LLM 客户端三档（`light/default/strong`：采集用轻模型、写作用强模型），LiteLLM 统一接口，`.env` 一行切换 DeepSeek/Moonshot——等价于 intelhub `src/llm.py` 的 model/base_url 从 config 读。
- 基础设施层自带 `retry.py`（MAX_RETRIES=3 + 指数退避）与 `metrics.py`（每次运行的 token 用量/耗时/成本估算落盘 `metrics/`）。

### 2.2 Actions 定时 + 发布回传（daily-run.yml）

```yaml
on:
  schedule:
    - cron: '0 0 * * *'        # UTC 0 点 = 北京 8 点（整点高峰，延迟常见）
  workflow_dispatch:
    inputs: { date: { required: false, default: '' } }   # 可补跑历史日期
```

- **secrets → .env**：运行时用 heredoc 把 `secrets.*` 写进 `.env` 再 `uv run python run.py`，本地与 Actions 共用同一套 env 加载逻辑。intelhub 更简：`config.py` 已从 env/.env 读，Actions 直接注入 env 即可。
- **commit-back 只在有新产出时**：`git diff --name-only HEAD | grep -q "^reports/.*\.md$"` 有新报告才 `git add reports/ && git commit && git push`，避免空 commit 空跑噪声。
- **产物归档**：`actions/upload-artifact`（reports/logs/metrics，`if: always()`，保留 7 天）。
- 发布用 `GITHUB_TOKEN`（checkout 时 `token: ${{ secrets.GITHUB_TOKEN }}` + `fetch-depth: 0`），无需个人 PAT。
- 部署四形态：Actions（推荐）/ Docker / docker-compose（`ai-trending-cron` 每日 8 点服务）/ 本地 cron `0 8 * * * cd ... && .venv/bin/python run.py >> logs/cron.log 2>&1`。

### 2.3 跨运行记忆

`output/` 目录提交进仓库承载运行期记忆：`STYLE_MEMORY.md`（写作风格记忆）、`TOPIC_TRACKER.md`（选题去重与连续性）、`DECISION_MEMORY.md`、`dedup_cache/`（内容去重缓存）、`star_snapshots/`（星数追踪，用于"上期回顾"）。这与 intelhub 的 `docs/data/state.json` 同一思想：**把跨运行状态做成仓库内的小文件，跑一次 commit 一次**。

### 2.4 可抄结论

- 报告型产物天然按日期归档，**目录本身就是状态**（`reports/YYYY-MM-DD.md` 存在即当天已生成）；
- webhook 通知极简版：一个 `WEBHOOK_URL` env 同时兼容企微/飞书/钉钉/Slack（都收 `{"msg_type"/"text"}` 文本体）；
- `--date` 参数 + workflow_dispatch input = 轻松补跑任意历史日。

---

## 3. 推送通道代码级细节（可直接抄用）

> 以下示例均符合 intelhub 铁律：`requests` 直调、具体异常、中文错误信息；均实现 CONTRACT §4 的 `send(title, markdown, url) -> bool` 语义。分片/签名/限频数据来源：daily_stock_analysis sender 源码 + 各平台官方文档。

### 3.1 PushPlus（微信公众号推送）

- 端点：`POST http://www.pushplus.plus/send`（https 同样可用）
- 请求体：`{"token", "title", "content", "template": "markdown", "topic"?: 群组编码}`
- 成功判定：HTTP 200 **且** `json.code == 200`（注意是业务码，别只看 HTTP）
- 限制：单条内容按 **UTF-8 字节** 算预算（上游代码用 20000 字节上限、预留 1500 字节 JSON 开销后约 18500 可用），超长分片、片间 `sleep(1)`；免费额度充足，无明显限频
- markdown 坑：`template` 必须显式传 `"markdown"`，否则按 html/txt 解析；`url` 参数可直接附加在 content 末尾

```python
import requests

def send_pushplus(token: str, title: str, markdown: str, url: str | None = None) -> bool:
    content = markdown if url is None else f"{markdown}\n\n[查看完整报告]({url})"
    payload = {"token": token, "title": title, "content": content, "template": "markdown"}
    try:
        resp = requests.post("https://www.pushplus.plus/send", json=payload, timeout=10)
    except requests.RequestException as e:
        print(f"PushPlus 请求失败: {e}")
        return False
    if resp.status_code == 200 and resp.json().get("code") == 200:
        return True
    print(f"PushPlus 发送失败: HTTP {resp.status_code}, {resp.text[:200]}")
    return False
```

### 3.2 Server酱（ServerChan3）

- 端点按 sendkey 前缀分流：
  - `SCT****`（经典）：`POST https://sctapi.ftqq.com/{sendkey}.send`
  - `sctp{n}t****`（企业版）：`POST https://{n}.push.ft07.com/send/{sendkey}.send`
- 请求体：`{"title", "desp"}`（`desp` = markdown 正文，支持标题语法）
- 限制：**免费版每日 5 条**（公开资料值，付费提升），日报场景刚好够用；无分片机制，超长会截断
- markdown 坑：`desp` 里连续两个换行才是段落分隔；不支持表格

```python
import re, requests

def send_serverchan(sendkey: str, title: str, markdown: str) -> bool:
    if sendkey.startswith("sctp"):
        num = re.match(r"sctp(\d+)t", sendkey)
        if not num:
            print("Server酱 sendkey 格式非法")
            return False
        api = f"https://{num.group(1)}.push.ft07.com/send/{sendkey}.send"
    else:
        api = f"https://sctapi.ftqq.com/{sendkey}.send"
    try:
        resp = requests.post(api, json={"title": title, "desp": markdown}, timeout=10)
    except requests.RequestException as e:
        print(f"Server酱请求失败: {e}")
        return False
    return resp.status_code == 200
```

### 3.3 钉钉机器人（自定义 webhook）

- 端点：`POST https://oapi.dingtalk.com/robot/send?access_token=xxx`；若开了加签，追加 `&timestamp={毫秒}&sign={urlencode(base64(hmac_sha256(secret, f"{timestamp}\n{secret}")))}`
- 请求体：`{"msgtype": "markdown", "markdown": {"title": 标题, "text": 正文}}`
- 成功判定：HTTP 200 **且** `json.errcode == 0`
- 限频（官方文档）：**每个机器人 20 条/分钟，超限封禁 10 分钟**——日报分片 3-5 条没问题
- 尺寸：单条 markdown 约 20000 字节（上游用 19000 安全预算），超长分片、片间 `sleep(0.5)`
- markdown 坑：`title` 只出现在通知栏折叠预览，**正文 text 首片要自己补 `### {title}`**；标题 >100 字符截断；钉钉 markdown 不支持表格与嵌套列表，链接用 `[文字](url)`

```python
import base64, hashlib, hmac, time, urllib.parse, requests

def send_dingtalk(webhook: str, secret: str, title: str, markdown: str) -> bool:
    url = webhook
    if secret:  # 加签：key 与消息都是 "{timestamp}\n{secret}"
        ts = str(round(time.time() * 1000))
        sign = urllib.parse.quote_plus(base64.b64encode(
            hmac.new(secret.encode(), f"{ts}\n{secret}".encode(), hashlib.sha256).digest()))
        url = f"{webhook}&timestamp={ts}&sign={sign}"
    payload = {"msgtype": "markdown", "markdown": {"title": title[:100], "text": f"### {title}\n\n{markdown}"}}
    try:
        resp = requests.post(url, json=payload, timeout=10)
    except requests.RequestException as e:
        print(f"钉钉请求失败: {e}")
        return False
    if resp.status_code == 200 and resp.json().get("errcode") == 0:
        return True
    print(f"钉钉发送失败: {resp.text[:200]}")
    return False
```

### 3.4 飞书机器人（自定义 webhook）

- 端点：`POST https://open.feishu.cn/open-apis/bot/v2/hook/{hook_id}`
- 文本体：`{"msg_type": "text", "content": {"text": "..."}}`；富卡片体：`{"msg_type": "interactive", "card": {"config": {"wide_screen_mode": true}, "header": {...}, "elements": [...]}}`
- 成功判定：HTTP 200 **且** `json.code == 0`（旧版字段名 `StatusCode`）
- 安全设置三选一（群机器人创建时勾）：**关键词**（正文须包含关键词，上游做法是把关键词作为首行前缀注入）/ **加签**（`timestamp` + `sign = base64(hmac_sha256(key=f"{timestamp}\n{secret}", msg=""))`——注意与钉钉相反：**secret 拼进 key，消息为空**）/ IP 白名单
- 限频（官方文档，2022-01 起严格执行）：**单机器人 100 次/分钟、5 次/秒**
- 尺寸：webhook 请求体上游自控 20000 字节预算；卡片 JSON 会转义膨胀，须按序列化后字节数预留
- markdown 坑：卡片内用 `lark_md`（`{"tag": "lark_md", "content": ...}`），是 markdown 子集——**不支持表格**，标题/加粗/链接/代码可用但语法要做转换；纯 `msg_type: text` 不解析 markdown

```python
import base64, hashlib, hmac, time, requests

def send_feishu(webhook: str, secret: str, title: str, markdown: str) -> bool:
    payload: dict = {"msg_type": "text", "content": {"text": f"{title}\n{markdown}"}}
    if secret:  # 飞书加签：key = "{timestamp}\n{secret}"，无消息体
        ts = str(int(time.time()))
        sign = base64.b64encode(
            hmac.new(f"{ts}\n{secret}".encode(), digestmod=hashlib.sha256).digest()).decode()
        payload["timestamp"], payload["sign"] = ts, sign
    try:
        resp = requests.post(webhook, json=payload, timeout=30)
    except requests.RequestException as e:
        print(f"飞书请求失败: {e}")
        return False
    if resp.status_code == 200 and resp.json().get("code") == 0:
        return True
    print(f"飞书发送失败: {resp.text[:200]}")
    return False
```

### 3.5 企业微信机器人（群 webhook）

- 端点：`POST https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxx`
- 请求体：markdown 型 `{"msgtype": "markdown", "markdown": {"content": "..."}}`；文本型 `{"msgtype": "text", "text": {"content": "..."}}`
- 成功判定：HTTP 200 **且** `json.errcode == 0`
- 限制：**markdown 4096 字节、text 2048 字节**（超长自动分片，上游分别预留 4000/2000 预算）；每个机器人限频 **20 条/分钟**（超限禁发一段时间）
- markdown 坑（上游代码注释原话级别的经验）：markdown 类型**在微信手机端渲染支持有限**（不支持表格、部分嵌套语法），重要内容用 text 型更稳；标题、加粗、引用、链接可用

```python
import requests

def send_wecom(webhook: str, title: str, markdown: str, url: str | None = None) -> bool:
    content = f"## {title}\n\n{markdown}"
    if url is not None:
        content = f"{content}\n\n[打开报告]({url})"
    if len(content.encode("utf-8")) > 4000:          # 4096 字节硬限，留余量
        content = content[:1200] + "\n\n…内容过长，请查看报告链接"   # 粗截断兜底
    payload = {"msgtype": "markdown", "markdown": {"content": content}}
    try:
        resp = requests.post(webhook, json=payload, timeout=10)
    except requests.RequestException as e:
        print(f"企业微信请求失败: {e}")
        return False
    if resp.status_code == 200 and resp.json().get("errcode") == 0:
        return True
    print(f"企业微信发送失败: {resp.text[:200]}")
    return False
```

### 3.6 SMTP 邮件

- 协议：465 端口走 `smtplib.SMTP_SSL`；587 端口走 `SMTP + starttls()`。常用主机：`smtp.qq.com:465`（QQ/foxmail，用**授权码**非登录密码）、`smtp.163.com:465`、`smtp.gmail.com:587`、`smtp-mail.outlook.com:587`
- 正文：`MIMEMultipart("alternative")` 同时挂 plain + html（markdown 转 HTML），客户端自选渲染
- 乱码坑：中文主题必须 `Header(subject, "utf-8")`，发件人昵称用 `formataddr((Header(name, 'utf-8'), addr))`
- 限频：无协议级限频，但各家邮箱有**每日发信量**限制（QQ 普通号约百封级），日报 1 封/天无压力
- 唯一不受消息长度折磨的通道，长报告首选兜底

```python
import smtplib
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

def send_email(sender: str, auth_code: str, receiver: str, title: str, markdown: str) -> bool:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(title, "utf-8")
    msg["From"], msg["To"] = sender, receiver
    msg.attach(MIMEText(markdown, "plain", "utf-8"))
    msg.attach(MIMEText(f"<pre>{markdown}</pre>", "html", "utf-8"))
    try:
        with smtplib.SMTP_SSL("smtp.qq.com", 465, timeout=30) as server:
            server.login(sender, auth_code)
            server.send_message(msg)
        return True
    except smtplib.SMTPException as e:
        print(f"邮件发送失败: {e}")
        return False
```

### 3.7 通道速查表

| 通道 | 端点 | 成功判定 | 尺寸限制 | 限频 | markdown 兼容 |
|---|---|---|---|---|---|
| PushPlus | pushplus.plus/send | code==200 | ~20000 B（分片） | 无明显 | template=markdown，好 |
| Server酱3 | sctapi.ftqq.com | HTTP 200 | 无分片 | 免费 5 条/天 | desp 支持，无表格 |
| 钉钉 | oapi.dingtalk.com/robot/send | errcode==0 | ~20000 B（分片） | 20 条/分钟，超限封 10 分钟 | 子集：无表格 |
| 飞书 | open.feishu.cn/.../bot/v2/hook | code==0 | ~20000 B（卡片膨胀） | 100 次/分钟、5 次/秒 | lark_md 子集：无表格 |
| 企业微信 | qyapi.weixin.qq.com/webhook/send | errcode==0 | md 4096 B / text 2048 B | 20 条/分钟 | 子集，手机端渲染弱，text 更稳 |
| SMTP | 465 SSL / 587 TLS | 无异常 | 几乎无 | 邮箱日配额 | 自转 HTML，完全可控 |

**通用铁律（上游踩过的坑）**：① 长度一律按 **UTF-8 字节数**预算（中文 1 字 3 字节），不是 len(str)；② 成功判定必须查业务码（code/errcode），HTTP 200 不等于送达；③ 分片间 sleep 0.5-1s 防限频；④ 每通道独立 try/except 返回 bool，单通道失败不影响其他通道（对应 CONTRACT §4 的逐通道 bool 语义）。

---

## 4. intelhub 部署建议

### 4.1 GitHub Actions 侧（公开 repo）

```
结构建议：
.github/workflows/daily.yml     # schedule + workflow_dispatch
.github/workflows/pages.yml     # Pages 部署（或 daily.yml 内顺带 commit 即触发 Pages）
```

- **公开 repo 免费额度**：Actions 公共仓库免费无限分钟；Pages 公开仓库免费。代价：`docs/` 下报告**公网可见**——intelhub 报告含个人兴趣画像与中文摘要，若介意可 private（Actions 2000 分钟/月，每天 2 次运行约 60 分钟/月足够；Pages 私有站仅付费计划）或报告只走推送通道不落 Pages。
- **secrets 最小集**：`ZHIPU_API_KEY`、`PUSHPLUS_TOKEN`、`DINGTALK_WEBHOOK_URL`、`DINGTALK_SECRET`、`FEISHU_WEBHOOK_URL`、`SMTP_*`。调参项（`TOP_N`、渠道开关、超时分钟数）走 repository variables（明文可改，`vars.X || '默认值'` 三级回退）。
- **状态回传**（CONTRACT §6 已定）：运行结束把 `data/state.json` + `docs/report-*.html` + `docs/index.html` commit 回 main；**push 前先 `git pull --rebase`**，state.json 冲突按"字典并集"合并——这正是 ai_trending "git diff 有新产出才 commit" + daily_stock_analysis "fail loud" 的组合。commit 用 `GITHUB_TOKEN`（permissions: `contents: write`），不需要 PAT。
- **schedule**：`cron: '23 1 * * *'`（北京 09:23，错开 GitHub 整点高峰与飞书建议避开的整点/半点）；务必配 `workflow_dispatch`（电脑没开机/漏跑时手动补）；`concurrency: {group: intelhub-daily, cancel-in-progress: false}` 去锁。
- **失败策略**：推送全失败或报告未生成 → 非零退出码标红；`upload-artifact`（`if: always()`，含 `data/usage.json` 与日志）保留 7 天兜底；`timeout-minutes: 30`；`actions/setup-python` 带 `cache: 'pip'`。
- **首步 `sleep $((RANDOM % 60))`**：随机延迟，对 RSS 源和限频通道都友好。

### 4.2 本地 Windows 侧（计划任务 / 长循环双形态）

**形态 A：任务计划程序（推荐主用）**

```
schtasks /create /tn "intelhub-daily" /tr "cmd /c cd /d C:\Users\17986\intelhub && python run.py run >> logs\local.log 2>&1" /sc daily /st 09:00
```

坑与对策：
- **UTF-8**：控制台默认 GBK，命令里设 `set PYTHONUTF8=1`（或任务环境变量），文件写入一律显式 `encoding="utf-8"`；
- **休眠错过**：任务计划"唤醒计算机"需勾选电源选项；错过不补——所以本地是副线，Actions 是保底（**电脑关机不影响云端跑**，这是双运行的核心价值）；
- **工作目录**：`/tr` 里必须 `cd /d`，否则相对路径 `data/`、`config.yaml` 全部落空；
- **静默**：不想弹黑框用 `pythonw` 或 `conhost --headless`（日志必须重定向到文件，否则丢输出）。

**形态 B：长循环（burn/实时性场景）**

`python run.py --loop --interval 1800` 式常驻：每轮先读 `data/state.json` 去重（条目级幂等，等价 daily_stock_analysis 的数据库断点续传：已分析的条目零成本跳过），本轮无新条目则跳过 LLM 调用只记日志。循环体必须有**单实例锁**（`msvcrt.locking` 一个 lockfile，等价它的 `market_review_lock.py`），防止计划任务与手跑叠开。启动即跑的场景要"今日已生成则跳过"（抄 §1.4 run marker：fail-open + 日期 + 覆盖子集判定）。

### 4.3 双运行协调（本地 ↔ Actions）

- **状态唯一真相**：`docs/data/state.json`（git）为共享去重层；本地运行后同样 `pull --rebase` → commit → push；两边都按"并集合并"处理冲突（CONTRACT §6）。
- **分工建议**：Actions 跑每日主报告（免费算力 + 电脑无关机依赖）；本地跑 `burn`（烧额度）与 `editor`（调优、需要人复核 audit）与手动补跑（`run.py run` 幂等，重复跑只会发现 0 新条目）。
- **推送通道去重**：若本地与 Actions 同期各跑一次，推送会收到两份——靠 `concurrency`（云端互斥）+ 本地单实例锁 + "state 里已有今日报告日期则跳过推送"三重闸。亦可抄 daily_stock_analysis 的 `NOTIFICATION_DEDUP_TTL_SECONDS`（同标题 TTL 内只发一次）做最后保险。
- **额度记账**：两边都写 `data/usage.json` 并随 state 一起 commit（CONTRACT §6：docs/data/ 只放去重 ID 与统计，无正文无 key）。

### 4.4 坑清单（汇总）

1. cron 是 UTC，北京 = UTC+8；`schedule` 高峰延迟可达数十分钟，错峰 + dispatch 补跑。
2. 公开 repo 报告公网可见；secrets 只能进 Actions secrets 与 .env，绝不进 git（AGENTS.md 红线）。
3. push 回 main 需要 `permissions: contents: write`；GITHUB_TOKEN 对自己仓库够用。
4. push 前 `pull --rebase`，否则双运行必然互相 reject。
5. 推送长度按 UTF-8 字节算；钉钉/企微/飞书 markdown 都是子集（无表格），报告 HTML 落 Pages、推送里放链接 + 摘要即可。
6. 业务码才算成功（pushplus code、钉钉/企微 errcode、飞书 code）；每通道独立 bool 返回。
7. 钉钉/企微 20 条/分钟、飞书 100 次/分钟：分片 sleep，日报量级安全。
8. Windows 本地：GBK 控制台、任务计划工作目录、休眠错过、日志重定向四个坑见 §4.2。
9. fail loud：无产出非零退出；`if: always()` 上传 artifact 兜底。

---

## 不确定项

- **Server酱3 免费额度"每日 5 条"**：来自公开资料（官网/社区），本次未直接核验官网页面；付费档额度未查。
- **ai_trending 的 `output/` 记忆文件**（STYLE_MEMORY/TOPIC_TRACKER/dedup_cache）存在于仓库中，但其当前 `daily-run.yml` 的 commit 步骤只 `git add reports/`——运行期记忆是否每次自动回传仓库未确认（可能是历史手动提交），照抄时需把 output 类状态显式加进 `git add`。
- **daily_stock_analysis star 数**：任务书称 77k，本次未核验具体数字（不影响工程结论）。
- **PushPlus 官方限频**：未见官方文档化限频值；"免费额度充足"来自该仓库源码注释的实践经验。
- **企业微信 20 条/分钟**：来自二手资料（各平台对照文）与通行实践，未逐字核验企微官方文档。
