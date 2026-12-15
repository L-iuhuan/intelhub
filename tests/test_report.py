"""report 模块单元测试：渲染分桶 / 单源限流折叠 / index 列表与扫描 / usage 脚注。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.report import render_index, render_report  # noqa: E402


def _fake_items() -> list[dict]:
    """4 条同源（hn）+ 2 条异源，共 3 个主题，分数递减保证顺序确定。"""
    same_src = [
        {
            "id": f"a{i}",
            "url": f"https://example.com/a{i}",
            "source": "hn",
            "title_zh": f"同源条目{i}",
            "summary_zh": f"摘要{i}",
            "score": 90 - i * 5,
            "category": "AI",
            "tags": ["llm"],
            "novelty": "high",
            "why_relevant": "值得看的理由",
            "cluster_id": "",
        }
        for i in range(1, 5)
    ]
    others = [
        {
            "id": "b1",
            "url": "https://example.com/b1",
            "source": "36kr",
            "title_zh": "芯片条目",
            "summary_zh": "芯片摘要",
            "score": 66,
            "category": "芯片",
            "tags": ["gpu"],
            "novelty": "medium",
            "why_relevant": "理由",
            "cluster_id": "",
        },
        {
            "id": "c1",
            "url": "https://example.com/c1",
            "source": "rss",
            "title_zh": "开源条目",
            "summary_zh": "开源摘要",
            "score": 55,
            "category": "开源",
            "tags": ["oss"],
            "novelty": "low",
            "why_relevant": "理由",
            "cluster_id": "",
        },
    ]
    return same_src + others


class TestRenderReport:
    def test_creates_file_and_returns_name(self, tmp_path: Path) -> None:
        name = render_report(_fake_items(), "20261215-1030", str(tmp_path), None)
        assert name == "report-20261215-1030.html"
        assert (tmp_path / name).exists()

    def test_html_basics(self, tmp_path: Path) -> None:
        name = render_report(_fake_items(), "20261215-1030", str(tmp_path), None)
        html = (tmp_path / name).read_text(encoding="utf-8")
        assert '<meta name="viewport"' in html
        assert ":root" in html
        assert "--primary" in html
        assert "--bg" in html
        assert "情报报告" in html
        assert "生成于 2026-12-15 10:30" in html
        assert "共 6 条" in html
        assert "同源条目1" in html
        assert "芯片条目" in html
        assert 'href="https://example.com/a1"' in html

    def test_per_source_limit_folds_overflow(self, tmp_path: Path) -> None:
        name = render_report(_fake_items(), "20261215-1030", str(tmp_path), None)
        html = (tmp_path / name).read_text(encoding="utf-8")
        marker = '<details class="more-fold">'
        assert marker in html
        idx = html.index(marker)
        assert html.index("同源条目4") > idx
        assert html.index("同源条目3") < idx
        assert html.index("同源条目1") < idx

    def test_usage_footer_only_when_present(self, tmp_path: Path) -> None:
        items = _fake_items()
        with_usage = render_report(items, "20261215-1030", str(tmp_path / "a"), {"prompt": 100, "completion": 50, "total": 150})
        html = (tmp_path / "a" / with_usage).read_text(encoding="utf-8")
        assert "token 用量" in html
        assert "150" in html
        no_usage = render_report(items, "20261215-1031", str(tmp_path / "b"), None)
        html2 = (tmp_path / "b" / no_usage).read_text(encoding="utf-8")
        assert "token 用量" not in html2


class TestRenderIndex:
    def _meta(self, file: str, count: int = 6) -> list[dict]:
        return [
            {
                "file": file,
                "time": "2026-12-15 10:30",
                "count": count,
                "categories": {"AI": 4, "芯片": 1, "开源": 1},
            }
        ]

    def test_lists_new_report(self, tmp_path: Path) -> None:
        report = render_report(_fake_items(), "20261215-1030", str(tmp_path), None)
        name = render_index(self._meta(report), str(tmp_path))
        assert name == "index.html"
        html = (tmp_path / "index.html").read_text(encoding="utf-8")
        assert report in html
        assert "AI 4" in html

    def test_scans_existing_files_without_parsing(self, tmp_path: Path) -> None:
        (tmp_path / "report-20251201-0000.html").write_text("x", encoding="utf-8")
        render_index([], str(tmp_path))
        html = (tmp_path / "index.html").read_text(encoding="utf-8")
        assert "report-20251201-0000.html" in html
        assert "2025-12-01 00:00" in html

    def test_new_report_first(self, tmp_path: Path) -> None:
        old = render_report(_fake_items(), "20261215-1030", str(tmp_path), None)
        new = render_report(_fake_items(), "20261216-0900", str(tmp_path), None)
        render_index(self._meta(new), str(tmp_path))
        html = (tmp_path / "index.html").read_text(encoding="utf-8")
        assert html.index(new) < html.index(old)
