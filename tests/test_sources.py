"""sources 采集器测试：所有网络调用均被 monkeypatch 替换，禁止访问外网。"""

import logging
import sys
from collections.abc import Callable
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.sources import Item, collect_all, make_item_id  # noqa: E402
from src.sources.github_trending import fetch_github_trending  # noqa: E402
from src.sources.hn import fetch_hn  # noqa: E402
from src.sources.rss import fetch_rss  # noqa: E402


class FakeResponse:
    """离线替身：模拟 requests.Response 的最小接口。"""

    def __init__(self, content: bytes, json_data: object | None = None) -> None:
        self.content = content
        self.status_code = 200
        self._json_data = json_data

    def raise_for_status(self) -> None:
        return None

    def json(self) -> object:
        if self._json_data is None:
            raise ValueError("该替身未配置 JSON 数据")
        return self._json_data


RSS_FEED = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<rss version="2.0"><channel><title>测试源</title>'
    "<item><title>文章甲</title><link>https://example.com/a</link>"
    "<description>摘要甲</description>"
    "<pubDate>Mon, 14 Dec 2026 08:00:00 GMT</pubDate></item>"
    "<item><title>文章乙</title>"
    "<link>https://example.com/b?utm_source=feed&amp;id=9</link>"
    "<description>摘要乙</description></item>"
    "</channel></rss>"
).encode("utf-8")

HN_TOP: list[int] = [111, 222, 333, 404]
HN_STORIES: dict[str, dict[str, object]] = {
    "111": {"id": 111, "title": "Story One", "url": "https://example.com/one",
            "score": 300, "time": 1765500000},
    "222": {"id": 222, "title": "Ask HN 无外链", "score": 12, "time": 1765500100},
    "333": {"id": 333, "score": 5, "time": 1765500200},
    "404": {"id": 404, "title": "网络会失败的条目", "score": 1, "time": 1765500300},
}

TRENDING_HTML = """
<html><body><main>
<article class="Box-row">
  <h2 class="h3 lh-condensed">
    <a href="/owner/repo-one" class="Link">owner / repo-one</a>
  </h2>
  <p class="col-9 color-fg-muted my-1 pr-4">
    描述一 &amp; 补充说明
  </p>
  <a class="Link Link--muted d-inline-block mr-3" href="/owner/repo-one/stargazers">
    <svg aria-label="star" class="octicon" viewBox="0 0 16 16"></svg>
    1,234
  </a>
</article>
<article class="Box-row">
  <h2 class="h3 lh-condensed">
    <a href="/owner2/repo-two" class="Link">owner2 / repo-two</a>
  </h2>
  <a class="Link Link--muted d-inline-block mr-3" href="/owner2/repo-two/stargazers">
    <svg aria-label="star" class="octicon"></svg>
    42.1k
  </a>
</article>
</main></body></html>
"""


def _static_get(content: bytes) -> Callable[..., FakeResponse]:
    def fake_get(
        url: str, timeout: int = 0, headers: dict[str, str] | None = None
    ) -> FakeResponse:
        return FakeResponse(content)

    return fake_get


def _routing_get(
    url: str, timeout: int = 0, headers: dict[str, str] | None = None
) -> FakeResponse:
    """按请求 URL 分发离线 fixture；broken 域名模拟网络故障。"""
    if "broken" in url:
        raise requests.ConnectionError("模拟网络中断")
    if url.endswith("topstories.json"):
        return FakeResponse(b"", json_data=HN_TOP)
    if url.endswith("/item/404.json"):
        raise requests.ConnectionError("单条模拟失败")
    if "/v0/item/" in url:
        key = url.rsplit("/", 1)[-1].removesuffix(".json")
        return FakeResponse(b"", json_data=HN_STORIES[key])
    if "github.com/trending" in url:
        return FakeResponse(TRENDING_HTML.encode("utf-8"))
    return FakeResponse(RSS_FEED)


def test_make_item_id_stable_and_normalized() -> None:
    """同 URL 同 id；fragment 与跟踪参数不影响 id。"""
    url = "https://example.com/a"
    assert make_item_id(url) == make_item_id(url)
    assert len(make_item_id(url)) == 16
    assert make_item_id("https://example.com/a#section") == make_item_id(url)
    assert make_item_id("https://example.com/a?utm_source=x&id=1") == make_item_id(
        "https://example.com/a?id=1"
    )


def test_item_raw_summary_truncated() -> None:
    """raw_summary 超过 2000 字符时被截断。"""
    item = Item(
        id="x" * 16,
        url="https://example.com/x",
        title="超长摘要测试",
        source="test",
        topic="ai-agent",
        published="2026-12-15T00:00:00+00:00",
        fetched_at="2026-12-15T00:00:00+00:00",
        raw_summary="甲" * 3000,
    )
    assert len(item.raw_summary) == 2000


def test_fetch_rss_items_and_id_stability(monkeypatch) -> None:
    """RSS 解析字段正确，同 URL 两次抓取 id 稳定，无 pubDate 回退抓取时间。"""
    monkeypatch.setattr(requests, "get", _static_get(RSS_FEED))
    first = fetch_rss("test", "https://feed.example.com/rss", "ai-agent")
    second = fetch_rss("test", "https://feed.example.com/rss", "ai-agent")
    assert len(first) == 2
    assert [i.id for i in first] == [i.id for i in second]
    entry_a, entry_b = first
    assert entry_a.title == "文章甲"
    assert entry_a.raw_summary == "摘要甲"
    assert entry_a.published == "2026-12-14T08:00:00Z"
    assert entry_a.id == make_item_id("https://example.com/a")
    assert entry_b.id == make_item_id("https://example.com/b?id=9")
    assert entry_b.published == entry_b.fetched_at


def test_fetch_rss_network_error_returns_empty(monkeypatch, caplog) -> None:
    """源级网络异常返回空列表并记中文错误日志。"""

    def broken_get(
        url: str, timeout: int = 0, headers: dict[str, str] | None = None
    ) -> FakeResponse:
        raise requests.ConnectionError("模拟网络中断")

    monkeypatch.setattr(requests, "get", broken_get)
    with caplog.at_level(logging.ERROR):
        items = fetch_rss("bad", "https://bad.example.com/rss", "ai-agent")
    assert items == []
    assert any("抓取失败" in rec.getMessage() for rec in caplog.records)


def test_fetch_hn_filters_and_falls_back(monkeypatch) -> None:
    """HN：单条失败/无标题跳过，无 url 用讨论页，id 为 hn-数字。"""
    monkeypatch.setattr(requests, "get", _routing_get)
    items = fetch_hn("ai-agent", limit=4)
    assert [i.id for i in items] == ["hn-111", "hn-222"]
    story_one, story_two = items
    assert story_one.title == "Story One"
    assert story_one.url == "https://example.com/one"
    assert story_one.source == "hn"
    assert "300" in story_one.raw_summary
    assert story_one.published.startswith("2025-12-12T")
    assert story_two.url == "https://news.ycombinator.com/item?id=222"


def test_fetch_github_trending(monkeypatch) -> None:
    """GitHub：正则抽取仓库名/描述/star 数，描述为空用仓库名。"""
    monkeypatch.setattr(requests, "get", _static_get(TRENDING_HTML.encode("utf-8")))
    items = fetch_github_trending("ai-agent", limit=25)
    assert len(items) == 2
    repo_one, repo_two = items
    assert repo_one.title == "owner/repo-one"
    assert repo_one.url == "https://github.com/owner/repo-one"
    assert repo_one.id == make_item_id("https://github.com/owner/repo-one")
    assert repo_one.source == "github"
    assert repo_one.topic == "ai-agent"
    assert "描述一" in repo_one.raw_summary
    assert "&" in repo_one.raw_summary
    assert "1,234" in repo_one.raw_summary
    assert repo_two.raw_summary.startswith("owner2/repo-two")
    assert "42.1k" in repo_two.raw_summary


def test_collect_all_tolerates_broken_source(monkeypatch, caplog) -> None:
    """collect_all：坏源/坏配置不影响其他源，全部离线 mock。"""
    monkeypatch.setattr(requests, "get", _routing_get)
    cfgs = [
        {"type": "rss", "slug": "broken", "url": "https://broken.example.com/rss",
         "topic": "ai-agent"},
        {"type": "rss", "slug": "good", "url": "https://good.example.com/rss",
         "topic": "ai-agent"},
        {"type": "rss", "slug": "no-url", "topic": "ai-agent"},
        {"type": "mystery", "slug": "x", "topic": "ai-agent"},
        {"type": "hn", "slug": "hn", "topic": "ai-agent", "limit": 4},
        {"type": "github", "slug": "github", "topic": "ai-agent", "limit": 25},
    ]
    with caplog.at_level(logging.ERROR):
        items = collect_all(cfgs)
    assert sorted(i.source for i in items) == ["github", "github", "good", "good", "hn", "hn"]
    assert any("失败" in rec.getMessage() for rec in caplog.records)
