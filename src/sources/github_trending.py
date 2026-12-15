"""GitHub Trending 采集器：抓取趋势页 HTML，用正则解析（不依赖 bs4）。"""

import html
import logging
import re

import requests

from . import Item, make_item_id, now_iso

logger = logging.getLogger(__name__)

_TRENDING_URL = "https://github.com/trending?since=daily"
_TIMEOUT = 20
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_H2_REPO_RE = re.compile(r"<h2[^>]*>.*?href=\"(/[^\"]+)\"", re.S)
_DESC_RE = re.compile(r"<p[^>]*class=\"[^\"]*col-9[^\"]*\"[^>]*>(.*?)</p>", re.S)
_STARS_RE = re.compile(r"href=\"[^\"]*/stargazers\"[^>]*>(.*?)</a>", re.S)
_NUMBER_RE = re.compile(r"([\d.,]+)\s*([kK]?)")
_TAG_RE = re.compile(r"<[^>]+>")


def fetch_github_trending(topic: str, limit: int = 25) -> list[Item]:
    """抓取 GitHub 每日趋势仓库前 limit 个；失败返回空列表并记中文日志。"""
    try:
        resp = requests.get(
            _TRENDING_URL, timeout=_TIMEOUT, headers={"User-Agent": _USER_AGENT}
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        logger.error("GitHub Trending 抓取失败：%s", exc)
        return []
    return _parse_trending_html(resp.content.decode("utf-8", "replace"), topic, limit)


def _parse_trending_html(html_text: str, topic: str, limit: int) -> list[Item]:
    """按 <article> 分块解析 trending 页，产出前 limit 个仓库。"""
    items: list[Item] = []
    for block in html_text.split("<article")[1 : limit + 1]:
        item = _parse_repo_block(block, topic)
        if item is not None:
            items.append(item)
    return items


def _parse_repo_block(block: str, topic: str) -> Item | None:
    """单个仓库块转 Item；识别不出仓库名时返回 None。"""
    h2 = _H2_REPO_RE.search(block)
    if h2 is None:
        return None
    full_name = h2.group(1).lstrip("/").strip()
    if full_name.count("/") != 1 or not full_name.replace("/", "").strip():
        return None
    desc_match = _DESC_RE.search(block)
    description = ""
    if desc_match is not None:
        description = html.unescape(_TAG_RE.sub(" ", desc_match.group(1)))
        description = " ".join(description.split())
    url = f"https://github.com/{full_name}"
    summary = description or full_name
    stars = _extract_stars(block)
    if stars:
        summary = f"{summary}（star {stars}）"
    now = now_iso()
    return Item(
        id=make_item_id(url),
        url=url,
        title=full_name,
        source="github",
        topic=topic,
        published=now,
        fetched_at=now,
        raw_summary=summary,
    )


def _extract_stars(block: str) -> str:
    """从 stargazers 链接块提取星数文本（如 "1,234" / "42.1k"）；提取不到返回空串。"""
    star_match = _STARS_RE.search(block)
    if star_match is None:
        return ""
    text = _TAG_RE.sub(" ", star_match.group(1))
    number = _NUMBER_RE.search(text)
    if number is None:
        return ""
    return f"{number.group(1)}{number.group(2).lower()}"
