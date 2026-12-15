# intelhub 信息源目录（实测版）

> 生成日期：2026-12-15 ｜ 实测环境：Windows 11 家机（外网直连），curl 8.x（`-sL --compressed`，UA 模拟 Chrome，max-time 15~30s）
> 契约参照：`docs/CONTRACT.md` §2（Item 需 source=slug / topic / url / title / published）
> 本文只登记**实测通过**的源（第 7 节 YAML 附录可直接回填 config.yaml）；实测失败的源见第 4 节。

## 1. 候选与实测方法

### 1.1 候选池（按任务书 6 大主题）

| 主题 | 候选源 |
|---|---|
| AI/Agent 技术动态 | Hacker News(API)、GitHub Trending(API)、TechCrunch RSS、Ars Technica RSS、机器之心、量子位、dev.to、雷锋网、Towards Data Science |
| 半导体/科技产业 | 半导体行业观察(微信公众号)、爱集微、TheElec、DigiTimes、IT之家、EE Times、Tom's Hardware、SemiAnalysis |
| 财经/宏观 | 财联社、华尔街见闻、金十数据、界面财经、FT中文网、CNBC、东方财富快讯、新浪滚动 |
| 社会新闻/国家政策 | 澎湃新闻、人民网、新华社/中新网、联合早报 |
| 数据处理 | OSCHINA、InfoQ 中国、阮一峰周刊、Towards Data Science、dev.to |
| 财务BP | 无专属候选（见第 5 节说明） |

### 1.2 实测方法（全部逐个 curl，不凭记忆）

- **原生 RSS/Atom**：`curl -sL` 取全文，判定标准 = HTTP 200 且响应体含 `<?xml`/`<rss`/`<feed` 结构。
- **API**：HTTP 200 且 JSON 可解析（用 PowerShell `ConvertFrom-Json` 或正则抽查字段），并抽样标题确认内容与主题匹配。
- **RSSHub 路由**：按任务书优先测 `rsshub.app`，失败后依次测 `rsshub.rssforever.com`、`rsshub.pseudoyu.com`、`rsshub.moeyy.xyz`；判定标准 = 200 且返回 RSS XML（实例返回 HTML 欢迎页/503 视为不可用）。
- **编码校验**：对中文源做字节级严格 UTF-8 解码测试，失败者按 GB18030 复核（发现 3 个源实际为 GBK，见第 6 节）。
- **DNS 排障**：连接超时(000)的域名用 `Resolve-DnsName` 区分"DNS 污染"与"服务超时"。
- **延迟观感**：分 快（体感 <3s）/ 中（3~10s）/ 慢（>10s）三档记录。

## 2. 逐源实测结果

### 2.1 AI/Agent 技术动态（8 个通过）

| 源 | 类型 | URL | 状态码 | 内容证据 | 延迟 | 编码 |
|---|---|---|---|---|---|---|
| Hacker News | api | https://hacker-news.firebaseio.com/v0/topstories.json | 200 | JSON 数组（story id 列表，4.5KB） | 快 | UTF-8 |
| Hacker News RSS | rss | https://hnrss.org/frontpage | 200 | RSS 2.0，`<title>Hacker News: Front Page`，15KB | 快 | UTF-8 |
| TechCrunch | rss | https://techcrunch.com/feed/ | 200 | RSS 2.0，WordPress 结构 | 快 | UTF-8 |
| Ars Technica | rss | https://feeds.arstechnica.com/arstechnica/index | 200 | RSS 2.0，76KB | 快 | UTF-8 |
| GitHub Trending | api | https://api.github.com/search/repositories?q=created%3E{N天前}&sort=stars&order=desc&per_page=25 | 200 | JSON：items[].full_name/html_url/stargazers_count/created_at | 快 | UTF-8 |
| 量子位 | rss | https://www.qbitai.com/feed | 200 | RSS 2.0（WordPress） | 快 | **GBK** |
| 雷锋网 | rss | https://www.leiphone.com/feed | 200 | RSS 2.0，467KB | 中 | UTF-8 |
| dev.to | rss | https://dev.to/feed | 200 | RSS 2.0，192KB | 快 | UTF-8 |

注：GitHub Trending 官方无 API，实测采用 search API 方案（`created:>日期 + sort=stars` 近似日榜）；非官方 gitterapp API 已死（见失败清单）。HN API 返回 id 数组，采集器需二跳 `/v0/item/{id}.json` 取 title/url/time。

### 2.2 半导体/科技产业（3 个通过）

| 源 | 类型 | URL | 状态码 | 内容证据 | 延迟 | 编码 |
|---|---|---|---|---|---|---|
| IT之家 | rss | https://www.ithome.com/rss/ | 200 | RSS 2.0，180KB，含大量科技/半导体新闻 | 快 | UTF-8 |
| EE Times | rss | https://www.eetimes.com/feed/ | 200 | RSS 2.0，23KB | 快 | UTF-8 |
| Tom's Hardware | rss | https://www.tomshardware.com/feeds/all | 200 | RSS 2.0，882KB（全站聚合，单次拉取量大建议截断） | 中 | UTF-8 |

注：半导体行业观察（微信公众号无公开 feed）、爱集微、TheElec、DigiTimes、SemiAnalysis 均实测失败或不可达（见第 4 节）；中文半导体垂直源是当前缺口，IT之家承担部分覆盖。

### 2.3 财经/宏观（4 个通过）

| 源 | 类型 | URL | 状态码 | 内容证据 | 延迟 | 编码 |
|---|---|---|---|---|---|---|
| CNBC Top News | rss | https://www.cnbc.com/id/100003114/device/rss/rss.html | 200 | RSS 2.0 | 快 | UTF-8 |
| 东方财富快讯 | api | https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize=20&req_trace=1 | 200 | JSON `data.fastNewsList[].title/summary`，抽样为真实财经快讯 | 快 | UTF-8 |
| 新浪滚动(财经) | api | https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2516&num=20&page=1 | 200 | JSON `result.data[].title/url/ctime`，抽样为宏观/市场新闻 | 快 | UTF-8 |
| 金十数据 | rss | https://rsshub.rssforever.com/jin10 | 200 | RSS 2.0（RSSHub 生成） | 慢 | UTF-8 |

注：金十依赖公共 RSSHub 实例 rssforever（其余实例全挂，且该实例大部分路由 503，仅此路由实测稳定通过），**建议后续自建 RSSHub 后切换**。新浪 API 的 lid=2516/2509 实测返回同一混合流（以财经/国际为主），只按一个源接入。财联社 API 需签名（errno 10012），华尔街见闻/界面/FT中文 DNS 污染不可达（见第 4 节）。

### 2.4 社会新闻/国家政策（3 个通过）

| 源 | 类型 | URL | 状态码 | 内容证据 | 延迟 | 编码 |
|---|---|---|---|---|---|---|
| 人民网时政 | rss | http://www.people.com.cn/rss/politics.xml | 200 | RSS 2.0，382KB，时政频道 | 快 | **GBK** |
| 澎湃新闻 | api | https://cache.thepaper.cn/contentapi/wwwIndex/rightSidebar | 200 | JSON：contId×47 条，name=新闻标题；URL 需拼 `https://www.thepaper.cn/newsDetail_forward_{contId}` | 快 | UTF-8 |
| 中新网滚动 | rss | https://www.chinanews.com.cn/rss/scroll-news.xml | 200 | RSS 2.0，18KB | 快 | **GBK** |

注：新华社/央视/gov.cn 官方 RSS 均已死链（404），澎湃用首页聚合 API 替代（无官方 RSS）。

### 2.5 数据处理（4 个通过）

| 源 | 类型 | URL | 状态码 | 内容证据 | 延迟 | 编码 |
|---|---|---|---|---|---|---|
| OSCHINA 资讯 | rss | https://www.oschina.net/news/rss | 200 | RSS 2.0，43KB | 快 | UTF-8 |
| InfoQ 中国 | rss | https://www.infoq.cn/feed | 200 | RSS 2.0，13KB | 快 | UTF-8 |
| 阮一峰周刊 | rss | https://www.ruanyifeng.com/blog/atom.xml | 200 | Atom，73KB（科技爱好者周刊，数据/工程密度高） | 快 | UTF-8 |
| Towards Data Science | rss | https://towardsdatascience.com/feed | 200 | RSS 2.0（Medium） | 快 | UTF-8 |

注：dev.to（已登记于 ai-agent）亦有大量数据处理内容，可在 config 中按需复制。

## 3. RSSHub 公共实例可用性（实测矩阵）

| 实例 | 结果 | 详情 |
|---|---|---|
| rsshub.app | ✗ 不可用 | 全部路由超时(000)，30s 重试仍失败 |
| rsshub.rssforever.com | △ 半残 | 10 路由中仅 `/jin10` 返回 200+RSS；其余全部 503（返回实例欢迎页，间隔 3s 重试无效） |
| rsshub.pseudoyu.com | ✗ 不可用 | DNS 可解析但 TCP 全部超时 |
| rsshub.moeyy.xyz | ✗ 不可用 | DNS 可解析但 TCP 全部超时 |

**结论**：本网络环境下公共 RSSHub 实例不可依赖。若要接入机器之心(/jiqizhixin/daily)、联合早报(/zaobao/realtime/china)、财联社(/cls/telegraph)等 RSSHub-only 路由，需**自建 RSSHub**（docker 一行部署，属后续独立任务，不在本目录承诺范围）。

## 4. 实测失败清单（含原因）

| 源/URL | 失败原因（实测证据） |
|---|---|
| api.gitterapp.com（GitHub Trending 非官方API） | 连接失败(000)，服务已死 |
| semianalysis.substack.com/feed | DNS 污染：解析到 199.59.149.237（Twitter 网段），TCP 超时 |
| thelec.io/rss、www.thelec.io/rss | DNS 异常（CNAME 无 IP），超时 |
| www.digitimes.com/rss/daily.asp | HTTP 500 |
| www.anandtech.com/rss | 站点已停更，返回人机验证 HTML |
| www.cls.cn/nodeapi/telegraphList | 404 |
| www.cls.cn/v1/roll/get_roll_list | 200 但返回 `{"errno":"10012","msg":"签名错误"}`，需签名不可直连 |
| api-one.wallstcn.com（华尔街见闻 lives） | DNS 解析异常（CNAME qcloud CDN 无 IP），超时 |
| dedicated.wallstcn.com/rss.xml、wallstcn.com/rss | 超时 |
| rss.jiemian.com、www.jiemian.com/rss | 超时 / 404（界面无可用 RSS） |
| www.ftchinese.com/rss/news、/rss/feed（含 big5 变体） | DNS 污染：解析到 31.13.81.4（Facebook 网段），超时 |
| 36kr.com/feed | 200 但返回 JS 挑战 HTML，非 RSS |
| flash-api.jin10.com/get_flash_list | 502（原生 API 拒绝直连，仅 RSSHub 路由可用） |
| www.news.cn/rss/politics.xml、www.xinhuanet.com/rss/politics.xml | 404（新华网 RSS 已下线） |
| www.gov.cn/rss/govall.xml | 404（中国政府网 RSS 已下线） |
| www.zaobao.com.sg/rss | 200 但返回 HTML 非 RSS |
| www.hk01.com/rss | 超时 |
| www.cctv.com/rss/01.xml | 404 |
| www.jiqizhixin.com/rss | 200 但返回 HTML 404 页（机器之心无原生 RSS，需自建 RSSHub /jiqizhixin/daily） |
| feed.infoq.com/infoq/cn/feed | 404（正确路径为 infoq.cn/feed） |
| 半导体行业观察（微信公众号 semiinsights）、爱集微 | 无公开 feed；RSSHub 微信/垂直路由随公共实例不可用，无法验证 |
| RSSHub 各实例路由（jiqizhixin/zaobao/cls/thepaper/gov/thelec/iijiwei/wechat 等） | 见第 3 节：实例超时或 503 |

## 5. 主题覆盖说明

- **数据处理**：OSCHINA + InfoQ 中国 + 阮一峰周刊（中文）+ Towards Data Science（英文）已覆盖工具/工程/方法三层；如需更纯的数据工程流，后续可自建 RSSHub 接 DataEngineering Weekly 等。
- **财务BP**：**实测无专属公开源**。该领域内容主要活在微信公众号生态（无公开 RSS）。建议由 finance-macro（东方财富/CNBC/金十）+ data-processing（InfoQ/OSCHINA 管理与方法内容）交叉覆盖，analyze 阶段用关键词（"经营分析/预算/FP&A/滚动预测"）打捞；若后续自建 RSSHub，可尝试微信公众号路由补齐。

## 6. 采集实现要点（给 sources 采集器的实测提示）

- **GBK 源必须显式 GB18030 解码**：people.com.cn、qbitai.com、chinanews.com.cn 三源字节级实测为 GBK（people 的 XML 声明写 UTF-8 是假的）。
- **HN API 两跳**：topstories → `/v0/item/{id}.json`（title/url/time 字段）。
- **澎湃 API 字段映射**：`contId` → `https://www.thepaper.cn/newsDetail_forward_{contId}`；`name` 为标题。
- **新浪 API 字段**：`result.data[].title/url/ctime`（ctime 为 unix 秒）。
- **东方财富 API**：`req_trace` 参数必传（任意值均可，实测缺参报错、传后成功）。
- **Tom's Hardware feed 882KB**：建议采集器截断解析或降低频率（每日 1 次足够）。
- **金十依赖 rssforever**：采集失败重试 1 次即可放行（实例不稳），长期方案是自建实例。

## 7. YAML 附录（可直接回填 config.yaml，仅 verified: true 源）

```yaml
sources:
  # ── ai-agent ──
  - slug: hn
    name: "Hacker News"
    topic: ai-agent
    type: api
    url: "https://hacker-news.firebaseio.com/v0/topstories.json"
    lang: en
    verified: true
  - slug: hnrss
    name: "Hacker News Front Page"
    topic: ai-agent
    type: rss
    url: "https://hnrss.org/frontpage"
    lang: en
    verified: true
  - slug: techcrunch
    name: "TechCrunch"
    topic: ai-agent
    type: rss
    url: "https://techcrunch.com/feed/"
    lang: en
    verified: true
  - slug: arstechnica
    name: "Ars Technica"
    topic: ai-agent
    type: rss
    url: "https://feeds.arstechnica.com/arstechnica/index"
    lang: en
    verified: true
  - slug: github-trending
    name: "GitHub Trending (search API)"
    topic: ai-agent
    type: api
    url: "https://api.github.com/search/repositories?q=created%3E{DATE}&sort=stars&order=desc&per_page=25"
    lang: en
    verified: true
  - slug: qbitai
    name: "量子位"
    topic: ai-agent
    type: rss
    url: "https://www.qbitai.com/feed"
    lang: zh
    verified: true
  - slug: leiphone
    name: "雷锋网"
    topic: ai-agent
    type: rss
    url: "https://www.leiphone.com/feed"
    lang: zh
    verified: true
  - slug: devto
    name: "DEV Community"
    topic: ai-agent
    type: rss
    url: "https://dev.to/feed"
    lang: en
    verified: true
  # ── semi-tech（半导体/科技产业）──
  - slug: ithome
    name: "IT之家"
    topic: semi-tech
    type: rss
    url: "https://www.ithome.com/rss/"
    lang: zh
    verified: true
  - slug: eetimes
    name: "EE Times"
    topic: semi-tech
    type: rss
    url: "https://www.eetimes.com/feed/"
    lang: en
    verified: true
  - slug: tomshardware
    name: "Tom's Hardware"
    topic: semi-tech
    type: rss
    url: "https://www.tomshardware.com/feeds/all"
    lang: en
    verified: true
  # ── finance-macro（财经/宏观）──
  - slug: cnbc
    name: "CNBC Top News"
    topic: finance-macro
    type: rss
    url: "https://www.cnbc.com/id/100003114/device/rss/rss.html"
    lang: en
    verified: true
  - slug: eastmoney
    name: "东方财富快讯"
    topic: finance-macro
    type: api
    url: "https://np-listapi.eastmoney.com/comm/web/getFastNewsList?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize=20&req_trace=1"
    lang: zh
    verified: true
  - slug: sina-roll
    name: "新浪滚动（财经/国际）"
    topic: finance-macro
    type: api
    url: "https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2516&num=20&page=1"
    lang: zh
    verified: true
  - slug: jin10
    name: "金十数据（RSSHub rssforever）"
    topic: finance-macro
    type: rss
    url: "https://rsshub.rssforever.com/jin10"
    lang: zh
    verified: true
  # ── social-policy（社会新闻/国家政策）──
  - slug: people
    name: "人民网时政"
    topic: social-policy
    type: rss
    url: "http://www.people.com.cn/rss/politics.xml"
    lang: zh
    verified: true
  - slug: thepaper
    name: "澎湃新闻（首页聚合 API）"
    topic: social-policy
    type: api
    url: "https://cache.thepaper.cn/contentapi/wwwIndex/rightSidebar"
    lang: zh
    verified: true
  - slug: chinanews
    name: "中新网滚动"
    topic: social-policy
    type: rss
    url: "https://www.chinanews.com.cn/rss/scroll-news.xml"
    lang: zh
    verified: true
  # ── data-processing ──
  - slug: oschina
    name: "OSCHINA 资讯"
    topic: data-processing
    type: rss
    url: "https://www.oschina.net/news/rss"
    lang: zh
    verified: true
  - slug: infoq
    name: "InfoQ 中国"
    topic: data-processing
    type: rss
    url: "https://www.infoq.cn/feed"
    lang: zh
    verified: true
  - slug: ruanyifeng
    name: "阮一峰科技爱好者周刊"
    topic: data-processing
    type: rss
    url: "https://www.ruanyifeng.com/blog/atom.xml"
    lang: zh
    verified: true
  - slug: towardsdatascience
    name: "Towards Data Science"
    topic: data-processing
    type: rss
    url: "https://towardsdatascience.com/feed"
    lang: en
    verified: true
```
