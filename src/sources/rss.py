"""通用 RSS 采集器：requests 抓取（可控超时）+ feedparser 解析。"""

import logging
import time

import feedparser
import requests

from . import Item, make_item_id, now_iso

logger = logging.getLogger(__name__)

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def fetch_rss(slug: str, url: str, topic: str, timeout: int = 20) -> list[Item]:
    """抓取单个 RSS 源并转为 Item 列表；源级异常记中文日志并返回已成功条目。"""
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": _USER_AGENT})
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.error("RSS 源 %s 抓取失败：%s", slug, exc)
        return []
    feed = feedparser.parse(resp.content)
    if feed.get("bozo") and not feed.entries:
        logger.error("RSS 源 %s 解析失败：%s", slug, feed.get("bozo_exception", "格式无法解析"))
        return []
    now = now_iso()
    items: list[Item] = []
    for entry in feed.entries:
        try:
            item = _entry_to_item(entry, slug, topic, now)
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            logger.warning("RSS 源 %s 单条解析失败，已跳过：%s", slug, exc)
            continue
        if item is not None:
            items.append(item)
    return items


def _entry_to_item(
    entry: feedparser.FeedParserDict, slug: str, topic: str, now: str
) -> Item | None:
    """单条 entry 转 Item；无 link 的条目无法定位，返回 None。"""
    link = str(entry.get("link") or "").strip()
    if not link:
        logger.warning("RSS 源 %s 存在无 link 条目《%s》，已跳过", slug, entry.get("title", ""))
        return None
    return Item(
        id=make_item_id(link),
        url=link,
        title=str(entry.get("title") or link),
        source=slug,
        topic=topic,
        published=_entry_published(entry, now),
        fetched_at=now,
        raw_summary=str(entry.get("summary") or ""),
    )


def _entry_published(entry: feedparser.FeedParserDict, fallback: str) -> str:
    """取 entry 发布时间（ISO8601，UTC）；published/updated 均缺失时用抓取时间。"""
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", parsed)
    return fallback
