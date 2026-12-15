"""sources 采集器包：Item 数据结构、URL 规范化与统一采集入口 collect_all。

子模块（rss / hn / github_trending）从本包导入 Item 等共享定义，
因此子模块导入必须放在文件末尾——Item 必须先定义完成，否则循环导入失败。
"""

import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from concurrent.futures import as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

logger = logging.getLogger(__name__)

_MAX_SUMMARY_CHARS = 2000
_TRACKING_PARAMS = {"spm", "ref", "from", "cid"}
_TRACKING_PREFIXES = ("utm_",)


@dataclass
class Item:
    """采集输出条目（CONTRACT §2）；raw_summary 超过 2000 字符自动截断。"""

    id: str
    url: str
    title: str
    source: str
    topic: str
    published: str
    fetched_at: str
    raw_summary: str

    def __post_init__(self) -> None:
        if len(self.raw_summary) > _MAX_SUMMARY_CHARS:
            self.raw_summary = self.raw_summary[:_MAX_SUMMARY_CHARS]


def normalize_url(url: str) -> str:
    """URL 规范化：去首尾空白与 fragment、剔除 utm_* 等跟踪参数，其余保持原样。"""
    parts = urlsplit(url.strip())
    kept = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in _TRACKING_PARAMS
        and not key.lower().startswith(_TRACKING_PREFIXES)
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), ""))


def make_item_id(url: str) -> str:
    """生成条目 id：sha1(规范化 url) 十六进制的前 16 位。"""
    return hashlib.sha1(normalize_url(url).encode("utf-8")).hexdigest()[:16]


def now_iso() -> str:
    """当前 UTC 时间的 ISO8601 字符串（秒级）。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def collect_all(source_cfgs: list[dict]) -> list[Item]:
    """并行采集所有源（8 线程，90 秒总闸）；单源失败/超时记中文日志并跳过。

    每个源配置为 dict：type ∈ {"rss", "hn", "github", "eastmoney", "sina", "thepaper"}；
    rss 需 slug/url/topic（可选 timeout），其余需 topic（可选 limit）。
    """
    items: list[Item] = []
    if not source_cfgs:
        return items
    pool = ThreadPoolExecutor(max_workers=8)
    try:
        future_map = {pool.submit(_dispatch_source, cfg): cfg for cfg in source_cfgs}
        for fut in as_completed(future_map, timeout=90):
            cfg = future_map[fut]
            slug = str(cfg.get("slug") or cfg.get("type", "<未知源>"))
            try:
                items.extend(fut.result())
            except (KeyError, TypeError, ValueError, requests.RequestException) as exc:
                logger.error("源 %s 采集失败，已跳过：%s", slug, exc)
        logger.info("本轮采集完成：%d 个源，共 %d 条", len(future_map), len(items))
    except FuturesTimeoutError:
        logger.error("部分源采集超过 90 秒总闸，未完成源本轮跳过")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return items


def _dispatch_source(cfg: dict) -> list[Item]:
    """把单条源配置分派到对应采集函数。"""
    source_type = str(cfg["type"])
    if source_type == "rss":
        return fetch_rss(
            str(cfg["slug"]),
            str(cfg["url"]),
            str(cfg["topic"]),
            int(cfg.get("timeout", 20)),
        )
    if source_type == "hn":
        return fetch_hn(str(cfg["topic"]), int(cfg.get("limit", 30)))
    if source_type == "github":
        return fetch_github_trending(str(cfg["topic"]), int(cfg.get("limit", 25)))
    if source_type == "eastmoney":
        return fetch_eastmoney(str(cfg["topic"]), int(cfg.get("limit", 20)))
    if source_type == "sina":
        return fetch_sina_roll(str(cfg["topic"]), int(cfg.get("limit", 20)))
    if source_type == "thepaper":
        return fetch_thepaper(str(cfg["topic"]), int(cfg.get("limit", 25)))
    raise ValueError(f"未知源类型：{source_type}")


# 子模块依赖本包的 Item 等定义，必须置于文件末尾导入，避免循环导入。
from .apis import fetch_eastmoney, fetch_sina_roll, fetch_thepaper  # noqa: E402
from .github_trending import fetch_github_trending  # noqa: E402
from .hn import fetch_hn  # noqa: E402
from .rss import fetch_rss  # noqa: E402
