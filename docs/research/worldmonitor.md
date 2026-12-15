# worldmonitor（koala73/worldmonitor）调研 — 供 intelhub 借鉴

> 调研日期：2026-12-15。目标仓库：https://github.com/koala73/worldmonitor（~94.8k★，AGPL-3.0，TypeScript）。
> 方法：zread 读 README/目录结构/核心文档（ai-intelligence / api-brief / mcp-overview / 搜索摘要），
> 辅以 web 检索同类项目（NewsPrism、osint-monitor、celerum）做对照。
> 本文对齐 intelhub `docs/CONTRACT.md` v1 的模块划分，结论见第四节。

---

## 一、worldmonitor 架构拆解

**定位**：实时全球情报态势大盘（新闻聚合 + 地缘监控 + 基础设施追踪），面向浏览器/桌面/Agent 三类消费者。
与 intelhub 的"个人日报推送"不同，它是一个**在线服务**（worldmonitor.app 及 5 个变体站点），核心产物是实时看板而非离线报告。

**总体形态**：TypeScript monorepo，单一代码库产出多形态交付物——

| 部件 | 技术 | 职责 |
|---|---|---|
| 前端看板 | Vanilla TS + Vite + globe.gl/deck.gl | 渲染面板，viewport-prime 按需加载 |
| API 网关 | Vercel Edge Functions + ProtoBuf 契约 | `server/worldmonitor/<域>/v1/` 约 38 个域路由 |
| 采集端 | Railway cron + Docker 镜像（十余个 Dockerfile.seed-*） | 定时抓取 → 写 Redis |
| 缓存 | Upstash Redis + 自建 redis-rest 代理 + CDN + Service Worker | 四层缓存 |
| 桌面端 | Tauri 2 (Rust) + Node sidecar | 打包同一前端 |
| 边缘辅助 | Cloudflare Workers（CORS 预检 / Railway 对账） | 纯技术性，与业务无关 |
| 程序化出口 | REST + MCP server + npm CLI + Python/Ruby/Go SDK | 面向 Agent |

**核心架构决策：seed / serve 分离**。这是最值得记的一条：

- **seeding**（写侧）：Railway 上跑的 cron 脚本主动抓上游（USGS、IMF、BIS、RSS…），把数据以
  `SeedEnvelope { _seed: { fetchedAt, interval, ... }, data: T }` 的形状写进 Redis。
- **bootstrap serving**（读侧）：Vercel Edge 函数收到请求时**只读 Redis** 并组装分层 envelope，
  从不打上游（除 no-store 实时层）。请求路径全链路可追溯：面板点击 → 网关 → Redis →（miss 才）上游。
- 好处：读路径延迟稳定（Edge 无冷启动抓取）、同一份数据被 1000 个并发用户复用、
  上游故障被 cron 层隔离而不打爆服务层。

**数据节奏分层**：六档 cadence，从 5 分钟实时流到每日静态参考，外加 no-store（永不缓存的实时追踪）。
每个面板声明数据依赖，视口内面板才加载数据（viewport-prime）。

**状态持久化**：Redis（缓存 + seed envelope + 摘要缓存 + brief 存储，`redis-data` 卷）、
Convex（180 天事件史，供语义检索/时间线/先例匹配，Pro 门槛）、浏览器 IndexedDB（本地 RAG）。
**没有数据库表意义上的"原始条目库"**——原始数据即缓存，过期即弃，只有"事件史"是持久层。

**多站点变体**：world/tech/finance/commodity/energy/happy 六个站点共用一套代码，
靠 variant 层切换（feed 目录按变体裁剪、prompt 按变体改写、禁用的面板不轮询）。
变体不改轮询间隔，只是"面板禁用 → 对应源不排程"。

## 二、数据源与定时机制

**数据源类型**（按采集方式）：

1. **RSS/Atom 订阅源**——主力。按可靠性分 4 层（Tier 1 通讯社/官方 → Tier 4 聚合器/博客），
   单独的 feed/Telegram 频道/X 账号都有 tier。约 134 条数据流、232 个受监控数据契约（健康端点口径）。
2. **结构化 API**——USGS 地震、IMF、BIS、ACLED 冲突、SEC EDGAR、气象/空质、AIS 船舶、航班（Wingbits ADS-B）等。
3. **Telegram OSINT 频道**——1 分钟级轮询（最高频）。
4. **X/Twitter 账号监视列表**——经 Railway relay 代理（rssProxyUrl）抓取，走 RSS 桥。
5. 爬虫仅作兜底（RSS 断供的个别站），不是主通道。

**定时机制**——**不是 GitHub Actions**，是 Railway cron + 客户端智能轮询双轨：

- **服务端（真定时）**：Railway 上每个 cron 任务一个专用 Docker 镜像
  （Dockerfile.relay / seed-bundle-* 等），周期从 1 分钟（telegramIntel）到每周（resilience 回测）。
  40+ 个具名刷新间隔按**上游数据特性**标定而非拍脑袋：`telegramIntel` 1min（实时 OSINT）、
  `feeds` 20min（RSS 发布者很少更快更新）、`markets` 12min（市场 15min 节奏，12min 保持领先）、
  每个间隔在代码注释里写了理由。
- **成本工程（亮点）**：X 账号轮询分层削峰——tier-1 每轮（15min）、tier-2 每小时、tier-3 每 4h，
  把 6,240 reads/天 削到 2,058 reads/天（-67%），突发新闻 cadence 不受影响。
- **客户端（调度）**：`startSmartPollLoop()` 指数退避（上限 4×）+ 视口条件刷新 + 变体感知。
- **陈旧度分类器**：Fresh < 1.5×interval；Aging < 3×；Stale ≥ 3×（或时间戳缺失/未来值）。
  "数据过期"是一等公民状态，UI 显式呈现而不是假装新鲜。

**LLM 在链路中的位置**（服务端分析，不在采集侧）：

- **摘要链**：4 层 provider 降级——Ollama 本地 → Groq → OpenRouter → 浏览器端 T5（Transformers.js ONNX），
  全走 OpenAI 兼容 `/v1/chat/completions`，共用一个 handler 工厂。
- **调用前省钱**：标题先 Jaccard 相似度 >0.6 去重合并，prompt 缩 20-40%。
- **调用后省钱**：Redis 摘要缓存 24h，键 `summary:v9:{mode}:{variant}:{lang}:{hash}`，
  1000 个并发用户同一组标题只触发 1 次 LLM 调用。
- **威胁分类三级流水线**：关键词（即时、~120 词、词边界正则防 "war" 匹配 "award"、生活方式词降级）→
  浏览器 ML（异步第二意见）→ LLM（批量异步，置信度更高才覆盖关键词结果；5xx 时自动暂停队列+指数退避）。
  每条分类带 `source: keyword|ml|llm` 标签，下游按来源加权置信度。
- **推理/预测**：deductSituation 端点把最近 15 条新闻标题拼进上下文，temp 0.3，1500 token 上限，
  结果 Redis 缓存 1h（按 query hash）。
- 变体感知 prompt + 语言感知输出（UI 是中文就要求中文摘要）。

## 三、报告/发布链路

worldmonitor 的"报告"是**多形态**的，和 intelhub 的静态 HTML 日报思路差异最大，这里拆开看：

1. **实时看板**（主发布面）：数据永远"最新"，报告=页面本身。不是 intelhub 的对手。
2. **per-user 每日 brief（最像 intelhub 报告）**：
   - Railway 上的 cron 按用户订阅规则排版 brief；默认每日，每条告警规则 `digestMode`
     可设 daily / twice-daily / weekly。
   - 存 Redis：`brief:{userId}:{issueSlot}`（issueSlot = `YYYY-MM-DD-HHMM` 冻结版键）+ `brief:latest:{userId}` 指针；
     同日两次发送产生两个独立冻结版。
   - 读取：HMAC 签名的 magazine 阅读页（Pro 门槛）；`{status:"composing"}` 与 200 明确区分。
   - 分享：`brief:public:{hash}` 惰性写指针，hash 是 `{userId, issueSlot, secret}` 纯函数（幂等、免存疑）。
   - 社媒分发：`@vercel/og` 服务端渲染 1200×630 PNG 轮播页（cover/threads/story 三页），
     直接喂 Telegram `sendMediaGroup` / Slack / LinkedIn；另有公开国家故事页 `/api/story`（为爬虫优化）+ OG 图。
3. **告警推送**（另一条发布链）：五种告警源（RSS 突发/关键词尖峰/热点升级/军事集结/防空警报）融合，
   防噪声闸门：内容 hash 30 分钟去重、60 秒全局冷却、15 分钟新近度门、源 tier 门（tier3+ 须 LLM 确认）、
   重要性下限 30、启动宽限 10 秒。
4. **程序化发布面（Agent 侧）**：
   - REST API（OpenAPI 描述，`api.worldmonitor.app`）；
   - MCP server `https://worldmonitor.app/mcp`（Streamable HTTP）——**MCP 的角色是"把已缓存数据
     以工具形式暴露给模型"**：tools/list 公开、tools/call 需 `X-WorldMonitor-Key` 或 OAuth；
     绝大多数工具是 Redis 缓存读（零额外成本），仅 `classify_event` 等 4 个 NLP 工具真的调 LLM（计配额）；
     另发布 prompts（6 个工作流模板）与资源（3 级访问），支持 MCP Apps 交互 UI 与 Agent Skills 扩展。
   - npm CLI（`npx worldmonitor tools`）+ 三语言 SDK 零依赖镜像 CLI。
   - 营收结构围绕这套出口：Pro 每日 50 次配额调用、免费档 get_sources 等 meta 工具免费。

**发布哲学总结**：采集结果不落"文章库"，一切发布物要么是从 Redis 缓存即时组装的读视图，
要么是 cron 排版后冻结的 brief 版次（issueSlot 不可变）。冻结版 + 指针是它能做"杂志式阅读/分享/轮播图"的基础。

## 四、对 intelhub 的借鉴清单

对照我们的契约（sources→dedup→analyze→report→push + editor 自迭代）逐条评估。
标注：✅ 建议抄 / ⚠️ 部分抄 / ❌ 不抄。

### ✅ 值得抄（按优先级）

1. **LLM 前本地去重（Jaccard 词重叠）** → 映射 `dedup.py`。
   我们契约里已有"URL 规范化+标题相似"，worldmonitor 的实践给了量化参数：词重叠 >0.6 合并、
   省 20-40% prompt。落地：dedup.py 标题相似用词级 Jaccard 而非纯编辑距离，阈值 0.6 起步。
2. **LLM 结果缓存（hash 键 + TTL）** → 映射 `llm.py`。
   我们的 usage.json 已记账，但没有"同输入不重复调用"层。落地：analyze 增加输入内容 hash →
   结果缓存（data/cache/ 或直接复用 state 思路，TTL 一期报告周期即可），editor 复盘重放时零 token。
3. **分类三级流水线：关键词即时 → LLM 批量异步精修，带 source 标签** → 映射 `analyze.py`。
   我们的 analyze 是一次性 LLM 批判。借鉴点：先跑零成本关键词粗分（采集后立刻能给 novelty/category 初值），
   LLM 只处理关键词拿不准的条目（降批量省额度，正中 burn 模式痛点）；AnalyzedItem 可加 `classified_by` 字段思路。
4. **间隔按上游特性标定 + 注释写理由** → 映射 `config.yaml` 源配置。
   每个 RSS 源写 `interval` 与一行理由（如 "36kr 每天几十条，30min 够"）；GitHub Actions cron 对应排布。
   直接防"所有源一个频率"的浪费。
5. **源分层（tier）+ 低层源降低频率** → 映射 `config.yaml` + `sources/`。
   我们源少（hn/trending/36kr…）但同样有可靠性差异；tier 也给 LLM 置信度兜底：
   低可信源的"高分条目"要求 LLM 二次确认才进 top_n（对应 worldmonitor 的 tier3+ 告警须 LLM 确认）。
6. **"冻结版次"概念** → 映射 `report.py`。
   我们已有 `report-YYYYMMDD-HHMM.html`，**这已经就是 issueSlot，方向正确**；
   增补两点：(a) index.html 列表页加"最新指针"语义（置顶最新一期，等价 brief:latest）；(b) 推送链接直接指向冻结版而非动态页。
7. **陈旧度显式化** → 映射 `report.py`。
   报告里每条新闻标注"发布于 X 小时前/采集于 Y"，不把旧闻当新闻。
   我们 Item 有 published/fetched_at，只差渲染层一条"age 徽章"。
8. **告警防噪声闸门** → 映射 `push/`。
   PushPlus 推送的静默规则可抄：同一事件 hash 30 分钟不重推、推送后全局冷却、
   重要性分数下限（低于 N 分不推，只进报告）。我们的 push send() 契约不变，闸门加在调用侧。
9. **MCP/REST 作为"第二发布面"（远期）** → 映射 `run.py`。
   不建服务，但可借鉴其"暴露只读缓存工具"思想：run.py 加 `query` 子命令
   （按关键词/日期查历史 AnalyzedItem），使我们自己的 agent 复盘（editor）与未来任何 MCP 客户端能查历史报告数据。低成本高杠杆。
10. **结构化导出**（其 JSON/CSV/Markdown 证据包）→ 映射 `report.py`：
    每期报告同时落一份 `docs/data/report-*.json`（仅 id/分数/分类/标签，无正文——符合我们 docs/data 纪律），
    给 editor 复盘与统计用，人只读 HTML。

### ⚠️ 部分抄

11. **provider 降级链（Ollama→云→浏览器 T5）** → 映射 `llm.py`。
    我们只有智谱一家，契约也定了 requests 直连。借鉴其"降级时静默推进+进度可见"的**形态**：
    智谱 429/超时已按契约有重试；可加第三级降级=跳过该批判定降级批次（契约已含"降级批次大小重试一次"，方向一致）。
    多 provider 暂不抄（个人单 key 够用，多余复杂度）。
12. **变体系统**（多站点共用代码）→ 映射 `config.yaml` 主题。
    不建多站点，但"一份源目录按 topic 裁剪、prompt 按主题改写"正好是我们 topic 预分类的加强版；
    editor 的 tuning.yaml 恰好承担了"变体切换"的角色，已覆盖，无需新机制。
13. **NewsPrism 的自演进编辑**（同类对照，github.com/moguiyu/NewsPrism）→ 映射 `editor.py`。
    NewsPrism 用 👍/👎 反馈每周微调影响权重并把"编辑政策 memo"蒸馏回 prompt——
    与我们 editor 契约（复盘→tuning.yaml→审计）几乎同构，验证了方向；可补一招：
    tuning.yaml 之外再维护一段机器写的"兴趣画像 memo"注入 analyze 的 system prompt（他们实测有效）。
    注意其教训：memo 注入会漂移，需审计行记录每次 memo 变更（我们已有 editor_audit.jsonl）。

### ❌ 不抄（及理由）

14. **Redis 四层缓存 + CDN + Service Worker**——我们单机单用户，requests+文件系统足够；
    引 Redis 纯属运维负担，违背"家机无服务"环境事实。
15. **Vercel/Railway/CF 多云拓扑与十余个 Dockerfile**——我们是 GitHub Actions+本地双跑，
    CONTRACT.md 的 docs/data/state.json 同步方案更简单且已定约。不学其部署面。
16. **实时看板（地图/globe/WebGL）**——产品形态不同：我们要的是"每天一份高信噪比推送"，
    实时大盘会把"浏览"变成新的时间黑洞，与"个人情报中心=替你读"的目标相反。
17. **浏览器端 ML（Transformers.js/IndexedDB RAG）**——依赖前端常驻，我们报告是静态 HTML；
    语义检索需求由第 9 条的 query 子命令在 Python 侧解决即可。
18. **Convex 180 天事件史**——又一个托管服务依赖；我们的等价物是报告 JSON 存档（第 10 条）+ state.json，
    全在 git 里，够用且可审计。
19. **OAuth/Pro 计费/配额那整套**——单用户系统无此需求，跳过。
20. **X/Telegram 监视通道**——国内网络与 relay 代理成本高，且非核心情报源，暂缓（README 的 issues
    也显示这类源是长期维护负担：232 个数据契约的外部源破损是"永久负担"）。教训倒是通用：
    **源越多，坏得越多——源目录要小而 tier 化**，与我们"少源高质量"的起点一致。

### 对照项目一览（一图流）

| 项目 | 形态 | 与 intelhub 最相关的一点 |
|---|---|---|
| worldmonitor | 在线多租户服务 | seed/serve 分离、间隔工程、brief 冻结版、LLM 省钱三招 |
| NewsPrism (moguiyu) | 自托管 Docker+静态 HTML 日报 | editor 自演进同构验证 + "兴趣 memo 注入 prompt" |
| osint-monitor (jloasxhq) | Vercel cron 每日 06:00 UTC brief | 无 key 时降级到规则合成器，报告永远出得来 |
| celerum (rafifmsn) | Go 单二进制 + SQLite | ETag/304 条件轮询省流量 + URL 集合指纹防重推 |

**最后一条附赠（celerum）**：`ETag/If-Modified-Since` 条件请求让 RSS 源 304 时零成本跳过——
requests 一个 header 的事，映射 `sources/rss.py`，建议纳入。

---

### 不确定项（诚实清单）

- 星标数（94.8k）与作者规模为任务书给定+README 佐证，未逐一核验贡献者结构。
- `data-sources.mdx` 全文未能读取（zread 超时），数据源清单基于搜索摘要（134 流/232 契约/tier 分层），
  具体每个源的名字未展开——对本文结论无影响（我们借鉴的是机制不是清单）。
- ARCHITECTURE.md 原文两次超时未读，架构结论综合自 README、deployment/variant/bootstrap/search 各文档摘要，
  互相印证无矛盾，但未逐字核对原文。
- brief 的 LLM grounding/bias 控制细节在未读的 methodology 页，第四节未对其方法论下结论。
