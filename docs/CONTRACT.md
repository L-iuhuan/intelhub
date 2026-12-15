# CONTRACT — intelhub 模块契约（v1，2026-12-15）

> 本文是并行开发的唯一协调契约。改契约必须单独 commit 并同步所有 lane。

## 1. 目录与所有权

```
intelhub/
├── src/
│   ├── sources/        # 采集器：rss.py / github_trending.py / hn.py（每个源一个模块）
│   ├── dedup.py        # 去重：URL 规范化 + 标题相似 + LLM 跨源同事件聚合
│   ├── analyze.py      # LLM 批量分析：摘要/评分/分类/新颖度 → AnalyzedItem
│   ├── report.py       # HTML 报告生成（手机友好，jinja2）
│   ├── push/           # 推送：pushplus.py / dingtalk.py / feishu.py / console.py
│   ├── editor.py       # 自迭代：复盘 → 生成 tuning 补丁 → 审计
│   ├── llm.py          # 唯一 LLM 客户端（requests + JSON），token 用量记账
│   ├── config.py       # 配置加载（config.yaml + data/tuning.yaml 覆盖层）
│   └── burn.py         # 烧额度循环（到时自动停）
├── run.py              # CLI 入口：run / burn / editor / init
├── config.yaml         # 基础配置（人可读可改）
├── data/tuning.yaml    # editor 自动调优覆盖层（机器写，人可否决）
├── data/state.json     # 已见条目 ID（跨运行去重）
├── data/usage.json     # token 用量统计
├── data/editor_audit.jsonl  # editor 审计日志
├── docs/               # GitHub Pages 根：index.html、报告页 report-*.html
├── docs/data/          # 提交进 git 的去重/统计状态（无正文无 key）
└── tests/
```

## 2. 数据结构（pydantic-free，用 dataclass + dict）

```python
@dataclass
class Item:            # 采集输出
    id: str            # sha1(url) 前 16 位
    url: str
    title: str
    source: str        # 来源 slug，如 "hn"、"36kr"
    topic: str         # 预分类主题 id（采集器按源声明）
    published: str     # ISO8601，缺失用抓取时间
    fetched_at: str
    raw_summary: str   # RSS summary / 描述，≤2000 字符

@dataclass
class AnalyzedItem:    # analyze 输出（LLM JSON 反序列化）
    id: str
    title_zh: str      # 中文标题（英文内容必须译）
    summary_zh: str    # 80-150 字中文摘要
    score: float       # 0-100 兴趣画像综合分
    category: str      # 主题 id（可纠错）
    tags: list[str]
    novelty: str       # high/medium/low 新颖度
    why_relevant: str  # 一句话：为什么值得看
    cluster_id: str    # 同事件聚类 id（LLM 判定，代表条目保留）
```

## 3. LLM 调用契约（analyze / editor / dedup 共用 src/llm.py）

- 单次批量 ≤ max_batch_items(默认 25) 条 Item → 一次 chat/completions，response_format=json_object。
- 每次调用必须记录 usage（prompt/completion/total tokens）到 data/usage.json，键为调用场景。
- 失败重试 2 次（指数退避）；JSON 解析失败即整批判定失败并降级批次大小重试一次。
- model 与 base_url 从 config 读取；key 只从 env/.env 读取。

## 4. 推送契约

- push 模块统一接口 `send(title: str, markdown: str, url: str | None) -> bool`。
- 未配置 token/webhook 的通道静默跳过（记日志），console 通道永远可用。
- PushPlus：POST https://www.pushplus.plus/send {token, title, content, template:"markdown"}。
- 钉钉：POST webhook {msgtype:"markdown", markdown:{title, text}}。
- 飞书：POST webhook {msg_type:"text" 或 card}。

## 5. 自迭代（editor）契约

- 输入：近 N 期报告的入选/落选条目统计 + 用户兴趣画像 + 近期调优历史。
- 输出：仅写 data/tuning.yaml（权重/关键词/源开关/top_n 微调）+ data/editor_audit.jsonl 审计行 + git commit。
- 红线：editor 禁止改 config.yaml、源码、README；单次调优幅度 ≤ 各字段 ±20%；回滚机制 = 删除 tuning.yaml。

## 6. 状态与发布

- docs/ 为 GitHub Pages 根（main 分支 /docs）。每期报告写 docs/report-YYYYMMDD-HHMM.html 并更新 docs/index.html 列表页。
- data/state.json 每次运行后同步到 docs/data/state.json 并 commit（Actions 云端与本地共用去重状态）。
- 本地与 Actions 双运行时，push 前先 pull --rebase，冲突以 state.json 合并（字典并集）为准。
