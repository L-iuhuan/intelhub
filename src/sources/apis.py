"""中文 JSON API 采集器：东方财富快讯 / 新浪滚动 / 澎湃首页聚合。

三个接口都是公开 JSON 端点（实测见 docs/research/sources-catalog.md），
字段结构各异，本模块做容错抽取：字段缺失跳过单条，整源失败返回空列表。
"""

import logging
from datetime import datetime, timezone

import requests

from . import Item, make_item_id, now_iso

logger = logging.getLogger(__name__)

_TIMEOUT = 20
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}


def _get_json(url: str, referer: str) -> dict | list | None:
    headers = dict(_HEADERS)
    headers["Referer"] = referer
    try:
        resp = requests.get(url, headers=headers, timeout=_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as exc:
        logger.error("JSON 接口获取失败 %s：%s", url, exc)
        return None


def _epoch_to_iso(epoch_ms: int) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc).isoformat(timespec="seconds")


def _mk(source: str, title: str, url: str, topic: str, published: str, summary: str) -> Item | None:
    if not title or not url:
        return None
    return Item(
        id=make_item_id(url),
        url=url,
        title=title[:200],
        source=source,
        topic=topic,
        published=published,
        fetched_at=now_iso(),
        raw_summary=(summary or "")[:2000],
    )


def fetch_eastmoney(topic: str, limit: int = 20) -> list[Item]:
    """东方财富快讯列表：data.fastNewsList[].{title,summary,showTime,code}，URL 由 code 构造。"""
    url = ("https://np-listapi.eastmoney.com/comm/web/getFastNewsList"
           "?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize=20&req_trace=1")
    body = _get_json(url, "https://finance.eastmoney.com/")
    if not isinstance(body, dict):
        return []
    rows = ((body.get("data") or {}).get("fastNewsList")) or []
    items: list[Item] = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        code = str(row.get("code") or "")
        link = f"https://finance.eastmoney.com/a/{code}.html" if code else ""
        item = _mk(
            "eastmoney",
            str(row.get("title") or ""),
            link,
            topic,
            str(row.get("showTime") or ""),
            str(row.get("summary") or ""),
        )
        if item is not None:
            items.append(item)
    logger.info("eastmoney 采集 %d 条", len(items))
    return items


def fetch_sina_roll(topic: str, limit: int = 20) -> list[Item]:
    """新浪滚动财经：result.data[].{title,url,intro,ctime}。"""
    url = "https://feed.mix.sina.com.cn/api/roll/get?pageid=153&lid=2516&num=20&page=1"
    body = _get_json(url, "https://finance.sina.com.cn/")
    if not isinstance(body, dict):
        return []
    rows = ((body.get("result") or {}).get("data")) or []
    items: list[Item] = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        try:
            published = _epoch_to_iso(int(row.get("ctime") or 0))
        except (TypeError, ValueError, OSError):
            published = ""
        item = _mk(
            "sina-roll",
            str(row.get("title") or ""),
            str(row.get("url") or ""),
            topic,
            published,
            str(row.get("intro") or ""),
        )
        if item is not None:
            items.append(item)
    logger.info("sina-roll 采集 %d 条", len(items))
    return items


def _walk_paper_items(node: object, out: list[dict]) -> None:
    if isinstance(node, dict):
        if "contId" in node and "name" in node:
            out.append(node)
        for value in node.values():
            _walk_paper_items(value, out)
    elif isinstance(node, list):
        for value in node:
            _walk_paper_items(value, out)


def fetch_thepaper(topic: str, limit: int = 25) -> list[Item]:
    """澎湃首页聚合 API：递归收集含 contId+name 的新闻对象。"""
    url = "https://cache.thepaper.cn/contentapi/wwwIndex/rightSidebar"
    body = _get_json(url, "https://www.thepaper.cn/")
    if not isinstance(body, dict):
        return []
    found: list[dict] = []
    _walk_paper_items(body.get("data"), found)
    seen: set[str] = set()
    items: list[Item] = []
    for row in found:
        cont_id = str(row.get("contId") or "")
        if not cont_id or cont_id in seen:
            continue
        seen.add(cont_id)
        link = str(row.get("url") or f"https://www.thepaper.cn/newsDetail_forward_{cont_id}")
        try:
            published = _epoch_to_iso(int(row.get("pubTimeLong") or 0))
        except (TypeError, ValueError, OSError):
            published = ""
        item = _mk(
            "thepaper",
            str(row.get("name") or ""),
            link,
            topic,
            published,
            str(row.get("summary") or row.get("abstract") or ""),
        )
        if item is not None:
            items.append(item)
        if len(items) >= limit:
            break
    logger.info("thepaper 采集 %d 条", len(items))
    return items
