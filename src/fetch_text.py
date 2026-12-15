"""文章全文抓取：requests + 正则剥标签，取正文前 N 字符。失败回退摘要。"""

import logging
import re

import requests

logger = logging.getLogger("intelhub.fetch_text")

_TAG_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_STRIP_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def fetch_article_text(url: str, limit: int = 6000, timeout: int = 20) -> str:
    """抓取文章页面并抽取纯文本前 limit 字符；失败返回空字符串。"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        charset = resp.encoding or "utf-8"
        html = resp.text if charset else resp.content.decode("utf-8", errors="replace")
    except (requests.RequestException, UnicodeError) as exc:
        logger.warning("抓取失败 %s：%r", url, exc)
        return ""
    body = _TAG_RE.sub(" ", html)
    text = _SPACE_RE.sub(" ", _STRIP_RE.sub(" ", body)).strip()
    return text[:limit]
