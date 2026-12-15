"""Hacker News 采集器：官方 Firebase API，逐条拉取热榜条目。"""

import logging
from datetime import datetime, timezone

import requests

from . import Item, now_iso

logger = logging.getLogger(__name__)

_BASE_URL = "https://hacker-news.firebaseio.com/v0"
_TIMEOUT = 15


def fetch_hn(topic: str, limit: int = 30) -> list[Item]:
    """抓取 HN 热榜前 limit 条；热榜失败返回空列表，单条失败跳过。"""
    try:
        resp = requests.get(f"{_BASE_URL}/topstories.json", timeout=_TIMEOUT)
        resp.raise_for_status()
        raw_ids = resp.json()
        if not isinstance(raw_ids, list):
            logger.error("HN 热榜返回格式异常（非列表），放弃本次采集")
            return []
    except (requests.RequestException, ValueError) as exc:
        logger.error("HN 热榜获取失败：%s", exc)
        return []
    ids = [int(x) for x in raw_ids[:limit] if isinstance(x, int)]
    items: list[Item] = []
    for story_id in ids:
        item = _fetch_story(story_id, topic)
        if item is not None:
            items.append(item)
    return items


def _fetch_story(story_id: int, topic: str) -> Item | None:
    """拉取单个 HN 条目并转 Item；失败记中文日志并返回 None。"""
    try:
        resp = requests.get(f"{_BASE_URL}/item/{story_id}.json", timeout=_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict):
            logger.warning("HN 条目 %d 返回格式异常，已跳过", story_id)
            return None
        return _story_to_item(data, story_id, topic)
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        logger.warning("HN 条目 %d 获取失败，已跳过：%s", story_id, exc)
        return None


def _story_to_item(data: dict, story_id: int, topic: str) -> Item | None:
    """HN 条目数据转 Item；无标题返回 None，无 url 用讨论页地址。"""
    title = str(data.get("title") or "").strip()
    if not title:
        return None
    discuss = f"https://news.ycombinator.com/item?id={story_id}"
    link = str(data.get("url") or discuss)
    score = data.get("score") or 0
    published = datetime.fromtimestamp(
        float(data.get("time") or 0), tz=timezone.utc
    ).isoformat()
    return Item(
        id=f"hn-{story_id}",
        url=link,
        title=title,
        source="hn",
        topic=topic,
        published=published,
        fetched_at=now_iso(),
        raw_summary=f"score: {score}，讨论页：{discuss}",
    )
