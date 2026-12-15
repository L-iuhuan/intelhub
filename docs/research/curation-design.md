# intelhub 智能推荐/筛选与自迭代调优 — 设计文档（curation-design）

> 版本 v1（2026-12-15）。本文档是 `src/analyze.py` / `src/dedup.py` / `src/editor.py` 的设计与提示词唯一来源，字段与调用约束以 `docs/CONTRACT.md`（§2/§3/§5）为准。
> 提示词为最终版，可直接粘贴进代码。占位符统一用 `<<名称>>` 记号（而非 `{}`），避免与 JSON 花括号冲突；代码侧用 `str.replace()` 填充即可，无需 jinja2。

---

## 一、同类机制调研

调研对象为任务书指定的五个开源项目，结论按"可借鉴机制 → intelhub 落地方式"归纳。

### 1.1 Blueturboguy07/Simplicity（Perplexity 分叉，model council）

- 仓库：https://github.com/Blueturboguy07/Simplicity（MIT，Vane 的桌面分叉）。
- 核心机制："model council"——最多 3 个不同厂商的模型基于**同一份检索结果**并行作答，再由一个 chair 模型比对三方输出，明确标出"一致处"与"分歧处"（与 Perplexity 官方 2026-02 的 Model Council 产品同构）。
- 其他可借鉴点：答案强制"检索先行"，模型不得凭记忆回答事实问题；每次查询展示精确 token 成本（"$0.0042 · 12.4k tokens"）。
- **对 intelhub 的启示**：① 多模型交叉验证成本高，不适合每期常规分析；但 `burn` 深度模式可用"双模型 + 比对"处理 borderline 条目（评分 55-65 区间）。② token 成本记账已是契约 §3 要求（data/usage.json），Simplicity 的"按场景分项记账"做法可直接沿用。③ "分歧显式化"思想用于 editor：调优建议必须写明"依据哪几期统计、与上次调优是否矛盾"。

### 1.2 ItzCrazyKns/Vane（cited answer 引擎）

- 仓库：https://github.com/ItzCrazyKns/Vane（Perplexica 后继）。
- 架构文档（docs/architecture/WORKING.md）显示的流水线：**先分类后行动**——收到输入先跑一个轻量分类步（判断是否需要检索、是否需要改写成独立完整的问题），再并行执行检索/widgets，最后生成带引用的答案；引用靠 prompt 强制要求模型标注所用来源。
- 提供 `optimizationMode`（speed/balanced/quality）三档权衡。
- **对 intelhub 的启示**：① "先分类后行动"对应 dedup 阶段的**代码级预筛**（URL 规范化 + 标题相似度），只有模糊残余才送 LLM，省 token（契约 §1 已含此分层）。② "引用强制"迁移为 analyze 的 `why_relevant` 强制字段：每条必须给"为什么值得看"的一句话，无理由即视为编造，代码校验非空。③ 三档质量模式对应 `burn.items_per_cycle` 与常规运行的区分。

### 1.3 mvanhorn/last30days-skill（agentic 社交搜索）

- 仓库：https://github.com/mvanhorn/last30days-skill（MIT）。
- 核心机制：跨 20 个平台并行拉取 → **同一事件的跨平台条目聚类合并成"证据簇"** → 以真实参与度（upvote/like/views/真金赔率）排序 → AI judge 综合成带引用简报。查询先拆成 2-4 个子查询提高召回；Discovery 模式走 sweep→judge→finalize 三段式。
- SKILL.md 定义了严格的输出合约（必须带 engine footer、不得拼接 sources 列表等），用合约稳定生成体验。
- **对 intelhub 的启示**：① "同事件跨源聚簇"正是 dedup.py 的 LLM 阶段职责（cluster_id 设计直接参考其证据簇）。② "参与度排序"不可照搬（RSS 无互动数），但其精神——**用外部客观信号而非纯语义判断**——迁移为：排序先按代码可算的 score，LLM 只给语义分项。③ 严格输出合约的做法用于三套模板的"输出格式"节：字段名、枚举值、禁止事项全部写死，降低解析失败率（契约 §3 的 JSON 整批失败降级重试即为此兜底）。

### 1.4 hindsightai/hindsight（会学习的 agent 记忆）

- 仓库：https://github.com/hindsightai/hindsight；官方文档 https://hindsight.ai/oss/developer/observations。
- 核心机制："observations"——从原始 facts 后台**合并固化**出的去重信念，每条带证据引用（精确引文）、proof count（支持事实数）和完整变更历史；新证据到达时**精炼而非覆盖**（refined, not overwritten）；矛盾证据走三种合并策略（冗余重述→合并、直接矛盾→保留双状态加时间标记、状态变更→写"过去 X 现在 Y"的演化叙事）；另用便宜 decision model 先分诊简单事实（省约 40% LLM 调用），近重复用 0.97 余弦阈值兜底合并。
- **对 intelhub 的启示**：这是 editor 兴趣画像演化的直接蓝本。① 兴趣画像（topics keywords）应当**增量演化**：keywords_add/keywords_remove 而非整表重写；② 每次调优必须落审计行（CONTRACT §5 的 editor_audit.jsonl），等价于 hindsight 的 history 审计链；③ "矛盾不覆盖"→ editor 发现统计与既有 tuning 冲突时，输出 risk_note 说明矛盾而不是硬改；④ "分诊省调用"→ editor 不是每期都跑（定期复盘），且输入先在代码层聚合统计，LLM 只看聚合结果。

### 1.5 ZhuLinsen/daily_stock_analysis（舆情/评分提示词）

- 仓库：https://github.com/ZhuLinsen/daily_stock_analysis。
- `src/analyzer.py` 的 SYSTEM_PROMPT 是中文评分提示词的成熟范本：① 0-100 综合分 + **分段语义锚**（0-19 卖出 / 20-39 减仓 / 40-59 观望 / 60-79 买入 / 80-100 强烈买入，每段配 ✅⚠️❌ 检查项）；② **稳定性约束写进 prompt**（"不得因单日涨跌在买卖间剧烈切换"）；③ 时间规则强制（超出时间窗/无日期的新闻一律忽略）；④ JSON 解析失败时降级为关键词计数的兜底路径；⑤ signal_attribution 字段解释结论构成。维护者在 issue #1299 确认：该评分是"Prompt 引导的多维综合判断 + 后处理稳定器"，并计划拆成明确权重提升可解释性。
- **对 intelhub 的启示**：① 分段语义锚直接采用（相关性/重要性/新颖度各配 5 段锚定描述，压住 LLM 打分发飘）；② "prompt 综合分 + 代码后处理稳定"的分层结构被采纳，且比该仓库更进一步：**LLM 只出三个 0-100 分项，加权合成放代码**（权重在 tuning.yaml 可调，调权重不用改 prompt——正是该 issue 想做未做的事）；③ 时间规则迁移为"超出本期窗口/无日期条目不参与"；④ 兜底路径对应契约 §3 的降级批次重试。

### 1.6 调研结论汇总

| 来源 | 借入 intelhub 的机制 | 落地点 |
|---|---|---|
| Simplicity | token 分项记账；分歧显式化 | llm.py / editor 模板 risk_note |
| Vane | 先分类后行动（代码预筛）；强制理由字段 | dedup.py 代码层 / analyze why_relevant |
| last30days | 同事件跨源聚簇；严格输出合约 | dedup 模板 / 三套模板输出节 |
| hindsight | 增量演化 + 审计链 + 矛盾不覆盖 + 聚合后进 LLM | editor 模板 + tuning.yaml 结构 |
| daily_stock | 分段语义锚 + 稳定性约束 + LLM 分项/代码合成 | analyze 模板 + §三 评分公式 |

---

## 二、三套提示词模板（最终版，可直接粘贴）

通用调用约定（三套共用，写在 `src/llm.py`）：
- 端点 `chat/completions`，`response_format={"type":"json_object"}`，`temperature=0.3`（config）。
- 占位符 `<<名称>>` 由各调用方 `str.replace()` 填充；填充前必须校验占位符已全部消失（残留即抛错，错误信息中文）。
- 每次调用记 usage 到 `data/usage.json`，场景键分别为 `analyze` / `dedup` / `editor`（契约 §3）。

### 2.1 模板 A：批量分析（analyze.py 用）

设计要点：LLM 只输出三个 0-100 分项（relevance/importance/novelty_score）+ 翻译与分类纠错；最终 `score` 与 `novelty` 枚举由代码合成（见 §三），`cluster_id` 由 dedup 结果在代码层合并（单一职责，LLM 不碰它）。单批 ≤25 条（契约 §3）。

**SYSTEM_PROMPT_ANALYZE**（原文如下）：

```text
你是个人情报中心的资深内容编辑，负责对一批采集到的资讯条目做批量分析与评分。你只依据条目给出的标题与摘要判断，严禁编造摘要中不存在的事实；无法判断时给保守分值并如实标注。

## 评分维度（各 0-100 整数，语义分段锚）

### 相关性 relevance（与用户兴趣画像的匹配度）
- 90-100：直接命中画像核心主题，且命中多个关键词或明显语义同构
- 70-89：明确属于某个画像主题，但非其核心方向
- 40-69：沾边画像中低权重主题，或仅部分内容相关
- 20-39：主题邻近但与画像任何主题都不实质相关
- 0-19：与画像完全无关

### 重要性 importance（对主题受众的实际影响面）
- 90-100：行业级/格局级事件：重大发布、并购、政策、突破性成果
- 70-89：头部公司/头部项目的重大动作，或领域内公认的重要进展
- 40-69：有一定参考价值的常规进展、融资、版本更新
- 20-39：小团队/边缘产品的例行更新
- 0-19：琐碎动态、营销软文、水文

### 新颖度 novelty_score（相对常识与近期同主题报道）
- 90-100：全新方法/全新数据/首次披露，刷新认知
- 70-89：已知方向上的显著新进展或首次规模化落地
- 40-69：已知方向的一般性推进
- 20-39：常规跟进报道、观点复述
- 0-19：重复报道、例行版本发布、旧闻

## 硬性规则
1. 只依据给到的标题+摘要评分；摘要信息不足以支撑某维度判断时，该维度给 50 并不得编造依据。
2. 英文内容必须译成中文标题（title_zh）；summary_zh 为 80-150 字中文摘要，忠实于原摘要，不得添加推测。
3. category 从画像主题 id 列表中选；若采集器预分类的 topic 明显错误必须纠正；确实不属于任何主题时用 "misc"。
4. tags 给 2-5 个中文短语，可包含原文关键实体名（保留英文原名）。
5. why_relevant 用一句中文说清"为什么值得看"；与画像无关的条目写"低相关性，仅备查"。
6. 超出本批次时间窗或无发布日期的条目一律按 relevance=0 处理。
7. 稳定性约束：同一批次内相同事件的不同条目必须给出一致的 relevance/importance（数值差 ≤10）。
8. 输出为严格 JSON，禁止输出任何 JSON 之外的文字、注释或 markdown 代码围栏。

## 输出格式（严格 JSON，items 数组顺序与输入一致，逐条对应，不得增删条目）

{"items": [
  {"id": "输入条目 id 原样回传",
   "title_zh": "中文标题",
   "summary_zh": "80-150字中文摘要",
   "relevance": 0-100整数,
   "importance": 0-100整数,
   "novelty_score": 0-100整数,
   "category": "画像主题 id 或 misc",
   "tags": ["标签"],
   "why_relevant": "一句话理由"}
]}
```

**USER_PROMPT_ANALYZE**（原文如下，占位符 4 个）：

```text
## 用户兴趣画像（topics）

<<TOPICS_TABLE>>

## 本期时间窗与参数

时间窗：<<WINDOW_DESC>>（窗外或无日期条目按 relevance=0）
评分基准日期：<<RUN_DATE>>

## 待分析条目（共 <<ITEM_COUNT>> 条，按序输出）

<<ITEMS_JSON>>

请按 system 约定的 JSON 格式输出全部 <<ITEM_COUNT>> 条的分析结果。
```

代码侧填充说明：
- `<<TOPICS_TABLE>>`：由 config.yaml `interests.topics` 生成 Markdown 表（列：id / name / weight / keywords），当前 tuning.yaml 覆盖值合并后生效。
- `<<ITEMS_JSON>>`：`[{"id","title","source","topic","published","raw_summary(截断至500字)"}]`。
- `<<WINDOW_DESC>>` 例："近 24 小时内发布（以 published 为准）"。
- 输出装配 AnalyzedItem：`score` 与 `novelty` 按公式三计算；`cluster_id` 从 dedup 的映射表回填；任一条目缺失字段 → 整批判定失败走契约 §3 降级重试。

### 2.2 模板 B：聚类去重（dedup.py 用）

设计要点：代码先做 URL 规范化与标题相似度预聚类（相似度 ≥0.92 直接合并，不进 LLM）；只有"预聚类残余 + 跨源可疑组"送 LLM 判定是否同一事件。LLM 只输出分组映射，代表条目由代码选（见 §三）。判定标准写死"同一具体事件"，同一话题的不同进展不算同事件。

**SYSTEM_PROMPT_DEDUP**（原文如下）：

```text
你是情报中心的去重编辑。给你一批来自不同来源的资讯条目，请判定哪些条目报道的是**同一个具体事件**。

## 判定标准（从严）
- 同一事件 = 同一主体在同一时间发生的同一件事（同一发布、同一事故、同一政策、同一数据发布）。
- 同一事件的后续跟进、不同角度报道、多源转载 → 判为同一事件。
- 同一话题下的不同事件（如两家公司各自发布各自的模型）→ 必须分开，禁止合并。
- 仅有主题相似、主体或事实不同的条目 → 禁止合并。
- 信息不足无法确定时 → 不合并（宁可漏合，不可错合）。

## 输出格式（严格 JSON，禁止任何 JSON 之外文字）

{"clusters": [
  {"cluster_id": "c1",
   "member_ids": ["属于该事件的全部条目 id"],
   "event_label": "8字以内中文事件名"},
  {"cluster_id": "c2", "member_ids": ["..."], "event_label": "..."}
]}

规则：
1. 只输出 member 数 ≥2 的簇；独条目不要输出，代码按"未聚类"处理。
2. cluster_id 用 c1、c2… 顺序编号。
3. 每个输入 id 至多出现在一个簇里；未出现在任何簇的 id 即为独立条目。
4. event_label 必须能区分事件（如"GPT-5.3发布"、"台积电Q4营收"），禁止用宽泛话题名（如"AI新闻"）。
```

**USER_PROMPT_DEDUP**（原文如下，占位符 2 个）：

```text
## 待判定条目（共 <<ITEM_COUNT>> 条）

<<ITEMS_JSON>>

请按 system 约定的 JSON 格式输出同事件分组；若没有任何两条属于同一事件，输出 {"clusters": []}。
```

代码侧填充说明：
- `<<ITEMS_JSON>>`：`[{"id","title","source","published","raw_summary(截断至300字)"}]`；送入前已滤掉 URL/标题预聚类的确定重复（其合并结果不进 LLM）。
- 输出处理：`cluster_id` 加批次前缀防跨批冲突（如 `b03-c1`）；非法 id、单成员簇、重复 id → 该簇整簇判失败，退回"全部独立"并记日志；不影响其他簇。
- 代表条目选择（代码）：簇内取 `importance` 最高者，并列取 `relevance` 高者，再并列取 `published` 最早者——因此代表选择放在 analyze 之后、report 之前执行；report 仅呈现代表条目，非代表条目仅入 state.json 防重收。

### 2.3 模板 C：编辑复盘（editor.py 用）

设计要点：输入是**代码层聚合好的统计**（不是原始条目，学 hindsight 分诊思想）；输出是 tuning 补丁 JSON，由代码校验红线（契约 §5：只许调 权重/关键词/源开关/top_n，单字段幅度 ≤当前生效值 ±20%）后写 `data/tuning.yaml` + 审计行；矛盾不覆盖，写 risk_note。

**SYSTEM_PROMPT_EDITOR**（原文如下）：

```text
你是情报中心的运营编辑，定期复盘内容质量并给出调优补丁。你只能基于给到的统计证据建议调整：主题权重、主题关键词（增删）、来源开关、top_n。每次建议必须可追溯到具体统计证据；证据不足以支撑调整时，明确输出"本次不调整"。

## 红线（违反即整份输出作废）
1. 只允许调整：topics.<id>.weight、topics.<id>.keywords 的增删、sources.<slug>.enabled、interests.top_n。
2. 单字段调整幅度 ≤ 当前生效值的 ±20%（如 weight 1.0 → 最多到 1.2/0.8；top_n 12 → 最多 14/10）。
3. 禁止建议修改 config.yaml、源码、推送通道、LLM 参数、新增主题、删除主题。
4. 禁止整表重写关键词：只能给 keywords_add / keywords_remove 增量，单次每主题 ≤3 个。
5. 与上次调优方向相反的建议，必须在 risk_note 里说明为何反转，否则不要给。

## 判断准则
- 某主题连续多期入选占比远高于其 weight 占比 → 建议小幅下调该主题 weight（画像收敛于用户真实阅读面）。
- 某主题持续有供给但长期 0 入选且均分低 → 建议下调 weight 或删过窄关键词。
- 某主题供给长期为 0 → 建议补关键词（keywords_add），不是调 weight。
- 单一来源入选占比 >50% → 建议该源关停一期观察（enabled:false）或建议加源限流（写入 risk_note 提示人工）。
- 新颖度 high 占比 <10% → 关键词面太窄，建议增补相邻词。
- 新颖度 low 占比 >60% → 关键词面太宽或源质量差，建议删宽泛词/关停低质源。
- 一切调整以"最小必要"为度：能用 weight 解决不动关键词，能小步不动大步。

## 输出格式（严格 JSON，禁止任何 JSON 之外文字）

{"adjusted": true 或 false,
 "rationale": "中文，逐条对应统计证据，≤200字",
 "patch": {
   "topics": {
     "<topic_id>": {"weight_delta": 0.1 或 -0.1 或 0,
                    "keywords_add": ["≤3个"],
                    "keywords_remove": ["≤3个"]}
   },
   "sources": {"<slug>": {"enabled": false 或 true}},
   "interests": {"top_n_delta": 0 或 1 或 -1}
 },
 "risk_note": "与上次调优的冲突、需要人工确认的事项；无则空字符串"}

规则：patch 内只放实际要改的字段，不动的字段不出现；adjusted=false 时 patch 为空对象 {}。
```

**USER_PROMPT_EDITOR**（原文如下，占位符 5 个）：

```text
## 当前生效配置（config.yaml 与 tuning.yaml 合并后）

<<EFFECTIVE_CONFIG_YAML>>

## 近 <<N_PERIODS>> 期统计（每期聚合）

<<STATS_JSON>>

## 上次调优记录（近 3 次，无则空数组）

<<TUNING_HISTORY_JSON>>

## 复盘日期

<<RUN_DATE>>

请依据统计证据输出调优补丁 JSON；证据不足时输出 adjusted=false。
```

代码侧填充说明：
- `<<STATS_JSON>>`（代码聚合，每期一对象）：
  `{"period": "20261215-0730", "items_total": 80, "clusters_merged": 9, "selected": 12, "by_topic": {"ai-agent": {"supply": 30, "selected": 4, "avg_score": 71.2, "novelty_high_pct": 20, "novelty_low_pct": 15}}, "by_source": {"hn": {"supply": 18, "selected": 3}}, "rejected_top_score_avg": 58.3}`
- `<<EFFECTIVE_CONFIG_YAML>>`：config.py 的合并视图（topics 表 + sources 开关 + top_n），**不得含任何 key**。
- 应用层：weight_delta 应用后 clamp 到 `[weight*0.8, weight*1.2]` 及 `[0.1, 1.0]`；top_n clamp 到 `[10, 14]`；超限自动截断并记审计；写 `data/tuning.yaml`（整文件重写，带 version 与 generated_at）+ `editor_audit.jsonl` 审计行（含 rationale、patch、是否触发 clamp）。回滚 = 删 tuning.yaml（契约 §5）。

---

## 三、评分公式与排序/防噪策略

### 3.1 评分合成（代码层，权重可在 tuning.yaml 覆盖）

```
score = round(0.5 * relevance + 0.3 * importance + 0.2 * novelty_score, 1)
```

- 三分项均 0-100 整数（LLM 输出），score 落在 0-100。
- novelty 枚举由 novelty_score 派生：≥70 → `high`；40-69 → `medium`；<40 → `low`。单一事实源，避免 LLM 枚举与数值打架。
- 分项缺失/非法（非整数、越界）：该分项按 50 计并记警告日志；若批次 JSON 整体解析失败走契约 §3 的降级重试。
- 权重 (0.5/0.3/0.2) 定义在 config 读取层（默认值），editor 可经 tuning.yaml 的 `scoring_weights` 覆盖（同样受 ±20% 与红线约束）——调权重不改 prompt，这是相对 daily_stock_analysis 的改进点。

### 3.2 跨主题公平性：分桶蛇形取位（snake draft）

目的：防止高 weight 主题霸屏（ai-agent weight=1.0 若全局裸排，可能 12 席占 8 席）。

算法（report.py 选 top_n=12）：
1. 按簇代表条目分桶：`buckets[topic_id] = [代表条目…]`，桶内按 score 降序。
2. 桶按主题 weight 降序排列，weight 相同按 topic_id 字典序（确定性）。
3. 蛇形取位：第 1 轮按 weight 降序每桶取 1 个；第 2 轮反向（升序）每桶再取 1 个；交替往复直到取满 top_n 或桶耗尽。
   - 当前 6 主题 × 2 轮 = 12 恰好填满 top_n：每主题保底 2 席，weight 决定先后而非数量。
4. 空桶自然跳过；某桶条目不足时该轮让位给下一桶，不回补。

性质：有供给的主题必出现（下限公平）；weight 只影响轮内优先序（优先权公平）；纯代码确定性可测。

### 3.3 防噪音策略（多层）

| 层 | 策略 | 参数 | 实施位置 |
|---|---|---|---|
| 输入 | 超时间窗/无日期条目 relevance=0，直接不进候选 | 24h（随运行档期） | analyze 输入装配 |
| 去重 | URL 规范化 + 标题相似 ≥0.92 代码预合并；LLM 判同事件，宁漏勿错 | 相似度阈值 0.92 | dedup |
| 簇 | 同 cluster 只出代表条目（importance>relevance>published 最早） | — | report 前装配 |
| 排序 | 蛇形分桶（§3.2）保证主题多样性 | top_n=12 | report |
| 限流 | **同源限流：单一 source 单期入选 ≤3 条**；超额时保留该源 score 最高的 ≤3 条，空位由蛇形序顺延补位 | max_per_source=3 | report 装配后处理 |
| 推送 | push 只取 top_n_in_push=6，且同主题 ≤2 条 | — | push |
| 自愈 | editor 监控 by_source 入选占比 >50% → 建议关停该源一期或记 risk_note | 50% | editor |

同源限流与蛇形取位的执行顺序：先蛇形取满 top_n → 再执行同源限流裁剪与顺延补位（从落选代表条目里按蛇形余序补，补入条目同样受 ≤3 约束），两步均为确定性代码，可单测。

### 3.4 边界与失败路径

- analyze 整批 JSON 失败：契约 §3——降级批次（25→12）重试一次，再失败则该批条目记 `score=50, novelty="low"` 入库但不进本期候选，editor 统计可见（视为供给不减、质量降级）。
- dedup 簇校验失败：该簇退回独立条目，不阻断管线。
- editor 输出违反红线：代码 clamp + 审计标记 `clamped: true`；patch 为空则只记审计不写 tuning.yaml。
- LLM 分项全 50（信息不足）：条目仍可入围但 novelty 按低处理；连续多期"信息不足占比高"会经 editor 统计暴露，触发源质量治理。

### 3.5 与契约的对齐清单

- AnalyzedItem（§2）：`score`/`novelty` 代码合成，`cluster_id` dedup 回填，其余字段 LLM 输出——字段集合不变。
- LLM 调用（§3）：批量 ≤25、usage 记账、降级重试、key 只从 env——三模板全部经 llm.py 统一走。
- editor（§5）：输出面（权重/关键词/源开关/top_n）、±20%、只写 tuning.yaml + 审计、回滚=删文件——模板红线与代码 clamp 双保险。
