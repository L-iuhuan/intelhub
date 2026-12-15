"""LLM 批量分析：Item → AnalyzedItem（中文摘要/三维评分/主题归类/同事件聚类）。

评分公式（代码侧计算，保证确定性可测）：score = 0.5*relevance + 0.3*importance + 0.2*novelty。
"""

import json
import logging

from .llm import LLMClient

logger = logging.getLogger("intelhub.analyze")

_TOPIC_WEIGHT_NOTE = "按兴趣画像与常识判断，评分给到整数。"

SYSTEM_PROMPT = (
    "你是一名资深情报分析师，为一位常驻中国的科技行业从业者（关注 AI/Agent、半导体产业、"
    "财经宏观、数据与财务分析）筛选每日信息。输出必须是严格 JSON，不写任何解释性文字。"
)

OUTPUT_SPEC = (
    '对每条输出对象，字段与语义：\n'
    '- "id": 原样返回输入 id\n'
    '- "title_zh": 中文标题（英文内容必须翻译成中文，≤40 字）\n'
    '- "summary_zh": 中文摘要，80-150 字，信息密度优先\n'
    '- "relevance": 0-100 整数，与兴趣画像的相关度\n'
    '- "importance": 0-100 整数，事件对行业/市场的实际影响\n'
    '- "novelty": 0-100 整数，信息新颖度（老调重弹给低分）\n'
    '- "category": 从主题 id 列表选最贴切的一个\n'
    '- "tags": ≤3 个短标签\n'
    '- "why_relevant": 一句话说明为什么值得看\n'
    '- "cluster_key": 若若干条明显是同一事件，给相同的短英文 slug；独立事件给 "u-" 加序号\n'
    f"评分要求：{_TOPIC_WEIGHT_NOTE}\n"
    '最终输出：{"items": [ ... ]}\n'
)

BATCH_TEMPLATE = """## 兴趣画像
{interests_json}

## 主题 id 列表
{topic_ids}

## 待分析条目（{n} 条）
{items_json}

## 任务
{output_spec}
"""


def _interests_brief(cfg: dict) -> str:
    topics = cfg.get("interests", {}).get("topics", [])
    rows = [
        {"id": t["id"], "name": t.get("name", ""), "weight": t.get("weight", 1.0), "keywords": t.get("keywords", [])}
        for t in topics
    ]
    return json.dumps(rows, ensure_ascii=False)


def build_batch_user(cfg: dict, items: list[dict]) -> str:
    slim = [
        {
            "id": it["id"],
            "title": it["title"][:120],
            "summary": (it.get("raw_summary") or "")[:800],
            "source": it["source"],
            "topic": it.get("topic", ""),
        }
        for it in items
    ]
    return BATCH_TEMPLATE.format(
        interests_json=_interests_brief(cfg),
        topic_ids=",".join(t["id"] for t in cfg.get("interests", {}).get("topics", [])),
        n=len(slim),
        items_json=json.dumps(slim, ensure_ascii=False),
        output_spec=OUTPUT_SPEC,
    )


def compute_score(relevance: int, importance: int, novelty: int) -> float:
    return round(0.5 * relevance + 0.3 * importance + 0.2 * novelty, 1)


def _coerce(row: dict) -> dict:
    try:
        rel = int(row.get("relevance", 0))
        imp = int(row.get("importance", 0))
        nov = int(row.get("novelty", 0))
    except (TypeError, ValueError):
        rel = imp = nov = 0
    return {
        "id": str(row.get("id", "")),
        "url": row.get("url", ""),
        "source": row.get("source", ""),
        "title_zh": str(row.get("title_zh", ""))[:80],
        "summary_zh": str(row.get("summary_zh", "")),
        "relevance": rel,
        "importance": imp,
        "novelty": nov,
        "score": compute_score(rel, imp, nov),
        "category": str(row.get("category", "")),
        "tags": [str(x) for x in (row.get("tags") or [])][:3],
        "why_relevant": str(row.get("why_relevant", "")),
        "cluster_key": str(row.get("cluster_key", "")),
        "novelty_level": "high" if nov >= 70 else ("medium" if nov >= 40 else "low"),
        "title": row.get("title", ""),
        "url_final": row.get("url", ""),
    }


def analyze_items(cfg: dict, client: LLMClient, items: list[dict]) -> list[dict]:
    """批量分析：按 max_batch_items 分批，逐批调用；失败批次降级为半批重试一次后跳过。"""
    if not items:
        return []
    batch_size = int(cfg.get("llm", {}).get("max_batch_items", 25))
    results: list[dict] = []
    for start in range(0, len(items), batch_size):
        batch = items[start:start + batch_size]
        rows = _call_batch(cfg, client, batch)
        by_id = {r["id"]: r for r in rows}
        for it in batch:
            row = by_id.get(it["id"])
            if row is None:
                logger.warning("条目 %s 未出现在分析结果中，跳过", it["id"])
                continue
            merged = _coerce(row)
            merged["url"] = it["url"]
            merged["source"] = it["source"]
            merged["title"] = it["title"]
            results.append(merged)
    return results


def _call_batch(cfg: dict, client: LLMClient, batch: list[dict]) -> list[dict]:
    try:
        obj = client.chat_json(SYSTEM_PROMPT, build_batch_user(cfg, batch), scene="analyze")
    except Exception as exc:  # noqa: BLE001 - 批次级兜底，失败批次不拖垮整期
        logger.error("批次分析失败（%d 条）：%r，半批重试", len(batch), exc)
        if len(batch) > 8:
            half = len(batch) // 2
            return _call_batch(cfg, client, batch[:half]) + _call_batch(cfg, client, batch[half:])
        return []
    rows = obj.get("items")
    if not isinstance(rows, list):
        logger.error("分析结果缺少 items 数组")
        return []
    return rows
