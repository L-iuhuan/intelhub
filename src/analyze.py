"""LLM 批量分析：Item → AnalyzedItem（中文摘要/三维评分/主题归类）。

设计依据 docs/research/curation-design.md（模板 A）：
- LLM 只出 relevance/importance/novelty_score 三个 0-100 分项（带语义分段锚压分飘）
- score 与 novelty 枚举由代码合成（权重可被 tuning.yaml 覆盖）
- 同批同事件条目评分一致性约束写进 prompt
"""

import json
import logging

from .llm import LLMClient

logger = logging.getLogger("intelhub.analyze")

SYSTEM_PROMPT = """你是个人情报中心的资深内容编辑，负责对一批采集到的资讯条目做批量分析与评分。你只依据条目给出的标题与摘要判断，严禁编造摘要中不存在的事实；无法判断时给保守分值并如实标注。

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
9. 所有字符串值内部禁止出现英文双引号字符 "（会破坏 JSON 结构）；需要引用原文时使用中文引号「」或""，英文缩略语正常书写。

## 输出格式（严格 JSON，items 数组顺序与输入一致，逐条对应，不得增删条目）

{"items": [
  {"id": "输入条目 id 原样回传",
   "title_zh": "中文标题",
   "summary_zh": "80-150字中文摘要",
   "relevance": 0,
   "importance": 0,
   "novelty_score": 0,
   "category": "画像主题 id 或 misc",
   "tags": ["标签"],
   "why_relevant": "一句话理由"}
]}"""

USER_TEMPLATE = """## 用户兴趣画像（topics）

<<TOPICS_TABLE>>

## 本期时间窗与参数

时间窗：<<WINDOW_DESC>>（窗外或无日期条目按 relevance=0）
评分基准日期：<<RUN_DATE>>

## 待分析条目（共 <<ITEM_COUNT>> 条，按序输出）

<<ITEMS_JSON>>

请按 system 约定的 JSON 格式输出全部 <<ITEM_COUNT>> 条的分析结果。"""


def _topics_table(cfg: dict) -> str:
    rows = ["| id | name | weight | keywords |", "|---|---|---|---|"]
    for t in cfg.get("interests", {}).get("topics", []):
        rows.append(f"| {t['id']} | {t.get('name', '')} | {t.get('weight', 1.0)} | {'、'.join(t.get('keywords', []))} |")
    return "\n".join(rows)


def build_batch_user(cfg: dict, items: list[dict], window_desc: str) -> str:
    import time as _time

    slim = [
        {
            "id": it["id"],
            "title": it["title"][:120],
            "source": it["source"],
            "topic": it.get("topic", ""),
            "published": it.get("published", ""),
            "raw_summary": (it.get("raw_summary") or "")[:500],
        }
        for it in items
    ]
    text = USER_TEMPLATE
    text = text.replace("<<TOPICS_TABLE>>", _topics_table(cfg))
    text = text.replace("<<WINDOW_DESC>>", window_desc)
    text = text.replace("<<RUN_DATE>>", _time.strftime("%Y-%m-%d"))
    text = text.replace("<<ITEM_COUNT>>", str(len(slim)))
    text = text.replace("<<ITEMS_JSON>>", json.dumps(slim, ensure_ascii=False))
    if "<<" in text:
        raise ValueError("批量分析提示词存在未填充占位符")
    return text


def compute_score(cfg: dict, relevance: int, importance: int, novelty: int) -> float:
    weights = cfg.get("interests", {}).get("scoring_weights", [0.5, 0.3, 0.2])
    w_r, w_i, w_n = (weights + [0.5, 0.3, 0.2])[:3]
    return round(w_r * relevance + w_i * importance + w_n * novelty, 1)


def novelty_level(score: int) -> str:
    if score >= 70:
        return "high"
    if score >= 40:
        return "medium"
    return "low"


def _int_or_50(v: object) -> int:
    if isinstance(v, bool):
        return 50
    if isinstance(v, (int, float)):
        n = int(v)
    elif isinstance(v, str):
        try:
            n = int(v.strip())
        except ValueError:
            return 50
    else:
        return 50
    return n if 0 <= n <= 100 else 50


def _coerce(cfg: dict, row: dict, fallback: dict) -> dict:
    rel = _int_or_50(row.get("relevance"))
    imp = _int_or_50(row.get("importance"))
    nov = _int_or_50(row.get("novelty_score"))
    return {
        "id": fallback["id"],
        "url": fallback["url"],
        "source": fallback["source"],
        "title": fallback["title"],
        "title_zh": str(row.get("title_zh") or fallback["title"])[:80],
        "summary_zh": str(row.get("summary_zh", "")),
        "relevance": rel,
        "importance": imp,
        "novelty_score": nov,
        "score": compute_score(cfg, rel, imp, nov),
        "category": str(row.get("category") or fallback.get("topic") or "misc"),
        "tags": [str(x) for x in (row.get("tags") or [])][:5],
        "why_relevant": str(row.get("why_relevant", "")),
        "novelty": novelty_level(nov),
    }


def analyze_items(cfg: dict, client: LLMClient, items: list[dict]) -> list[dict]:
    """批量分析：按 max_batch_items 分批；失败批次减半重试一次后跳过（契约 §3）。"""
    if not items:
        return []
    batch_size = int(cfg.get("llm", {}).get("max_batch_items", 25))
    results: list[dict] = []
    for start in range(0, len(items), batch_size):
        batch = items[start:start + batch_size]
        rows = _call_batch(cfg, client, batch)
        by_id: dict[str, dict] = {}
        for row in rows:
            if isinstance(row, dict) and row.get("id"):
                by_id[str(row["id"])] = row
        for it in batch:
            row = by_id.get(it["id"])
            if row is None:
                logger.warning("条目 %s 未出现在分析结果中，降级 score=50", it["id"])
                row = {"relevance": 50, "importance": 50, "novelty_score": 50,
                       "title_zh": it["title"], "category": it.get("topic", "misc")}
            results.append(_coerce(cfg, row, it))
    return results


def _call_batch(cfg: dict, client: LLMClient, batch: list[dict]) -> list[dict]:
    window = "近 24 小时内发布（以 published 为准）"
    try:
        obj = client.chat_json(SYSTEM_PROMPT, build_batch_user(cfg, batch, window),
                               scene="analyze", max_tokens=16384, thinking="disabled")
    except Exception as exc:  # noqa: BLE001 - 批次级兜底，失败批次不拖垮整期
        logger.error("批次分析失败（%d 条）：%r，减半重试", len(batch), exc)
        if len(batch) > 8:
            half = len(batch) // 2
            return _call_batch(cfg, client, batch[:half]) + _call_batch(cfg, client, batch[half:])
        return []
    rows = obj.get("items")
    if not isinstance(rows, list):
        logger.error("分析结果缺少 items 数组")
        return []
    return [r for r in rows if isinstance(r, dict)]
