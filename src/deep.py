"""深度分析（烧额度主引擎）：对单个主题抓全文做多源综合深度报告。"""

import json
import logging
import time

from .fetch_text import fetch_article_text
from .llm import LLMClient

logger = logging.getLogger("intelhub.deep")

DEEP_SYSTEM = (
    "你是一名资深行业情报分析师。你会拿到同一主题下的多条资讯（部分含原文全文），"
    "请写出信息密度极高、可直接决策参考的中文深度分析。使用 Markdown 格式输出，"
    "结构：## 核心结论 / ## 事件全景 / ## 趋势与关联 / ## 对我们的影响 / ## 风险与变数 / ## 值得继续跟踪。"
)

DEEP_TEMPLATE = """## 分析主题
{topic_name}（兴趣画像权重 {weight}）

## 素材（{n} 条，按综合分排序）
{materials}

## 要求
- 3000-5000 字，结论先行，数字与事实必须来自素材，不确定就明说"素材未覆盖"。
- 跨条目找关联：同一事件的不同报道要合并陈述，冲突信息要指出。
- 最后"值得继续跟踪"给 3-5 个具体问题。
"""


def build_materials(analyzed: list[dict], full_text_urls: set[str]) -> str:
    blocks: list[str] = []
    for it in analyzed:
        full = ""
        if it.get("url") in full_text_urls:
            full = fetch_article_text(it["url"], limit=6000)
        parts = [
            f"### [{it.get('title_zh') or it.get('title')}]（{it.get('source')}，评分 {it.get('score')}）",
            f"摘要：{it.get('summary_zh', '')}",
        ]
        if full:
            parts.append(f"原文节选：{full}")
        elif it.get("raw_summary"):
            parts.append(f"原始摘要：{str(it.get('raw_summary'))[:500]}")
        parts.append(f"链接：{it.get('url')}")
        blocks.append("\n".join(parts))
    return "\n\n".join(blocks)


def run_deep_dive(cfg: dict, client: LLMClient, topic: dict, analyzed: list[dict]) -> dict:
    """对一个主题生成深度报告；analyzed 为该主题本期全部条目。"""
    if not analyzed:
        return {"topic": topic["id"], "ok": False, "reason": "本期无条目"}
    top = sorted(analyzed, key=lambda x: float(x.get("score", 0)), reverse=True)
    materials = build_materials(top[:14], {it["url"] for it in top[:6]})
    user = DEEP_TEMPLATE.format(
        topic_name=topic.get("name", topic["id"]),
        weight=topic.get("weight", 1.0),
        n=min(len(top), 14),
        materials=materials,
    )
    md = client.chat_text(DEEP_SYSTEM, user, scene=f"deep:{topic['id']}")
    ts = time.strftime("%Y%m%d-%H%M")
    return {
        "topic": topic["id"],
        "topic_name": topic.get("name", topic["id"]),
        "ok": True,
        "ts": ts,
        "markdown": md,
        "item_count": len(analyzed),
    }
