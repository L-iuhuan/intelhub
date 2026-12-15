"""核心模块单元测试：config 调优合并 / dedup / analyze 评分 / llm JSON 抽取 / 精选配额。"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.analyze import compute_score  # noqa: E402
from src.dedup import (  # noqa: E402
    filter_seen,
    item_id,
    normalize_url,
    pick_cluster_representatives,
)
from src.llm import extract_json  # noqa: E402


class TestNormalizeUrl:
    def test_strips_utm(self) -> None:
        assert "utm_source" not in normalize_url("https://a.com/x?utm_source=rss&id=3")

    def test_keeps_id(self) -> None:
        assert "id=3" in normalize_url("https://a.com/x?utm_source=rss&id=3")

    def test_stable_id(self) -> None:
        a = item_id("https://Example.com/x/?utm_source=r")
        b = item_id("https://example.com/x")
        assert a == b

    def test_plain_url_untouched(self) -> None:
        assert item_id("https://a.com/x") == item_id("https://a.com/x")


class TestFilterSeen:
    def test_filters_seen(self) -> None:
        items = [{"id": "1"}, {"id": "2"}]
        state = {"1": 1.0}
        assert [i["id"] for i in filter_seen(items, state)] == ["2"]


class TestClusterRepresentatives:
    def test_keeps_best_representative(self) -> None:
        analyzed = [
            {"id": "a", "cluster_key": "ev1", "importance": 50, "relevance": 60, "published": "2026-12-14"},
            {"id": "b", "cluster_key": "ev1", "importance": 80, "relevance": 40, "published": "2026-12-15"},
            {"id": "c", "cluster_key": "", "importance": 30, "relevance": 30, "published": "2026-12-15"},
        ]
        reps = pick_cluster_representatives(analyzed)
        ids = {r["id"] for r in reps}
        assert ids == {"b", "c"}

    def test_missing_cluster_key_independent(self) -> None:
        analyzed = [{"id": "a"}, {"id": "b"}]
        assert len(pick_cluster_representatives(analyzed)) == 2


class TestComputeScore:
    def _cfg(self) -> dict:
        return {"interests": {}}

    def test_formula(self) -> None:
        assert compute_score(self._cfg(), 100, 100, 100) == 100.0
        assert compute_score(self._cfg(), 0, 0, 0) == 0.0

    def test_weighting(self) -> None:
        assert compute_score(self._cfg(), 100, 0, 0) == 50.0
        assert compute_score(self._cfg(), 0, 100, 0) == 30.0
        assert compute_score(self._cfg(), 0, 0, 100) == 20.0

    def test_weight_override(self) -> None:
        cfg = {"interests": {"scoring_weights": [0.2, 0.3, 0.5]}}
        assert compute_score(cfg, 0, 0, 100) == 50.0


class TestExtractJson:
    def test_plain(self) -> None:
        assert extract_json('{"a": 1}') == {"a": 1}

    def test_fenced(self) -> None:
        assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}

    def test_with_prefix_text(self) -> None:
        assert extract_json('好的，结果是：{"a": 1}') == {"a": 1}

    def test_rejects_non_object(self) -> None:
        with pytest.raises(Exception):
            extract_json("[1,2,3]")

    def test_rejects_garbage(self) -> None:
        with pytest.raises(Exception):
            extract_json("完全没有 JSON")


class TestRankSelected:
    def _cfg(self) -> dict:
        return {
            "interests": {
                "top_n": 4,
                "topics": [
                    {"id": "t1", "name": "一", "weight": 1.0, "keywords": []},
                    {"id": "t2", "name": "二", "weight": 1.0, "keywords": []},
                ],
            }
        }

    def test_quota_and_source_cap(self) -> None:
        from src.run_pipeline import rank_selected

        analyzed = []
        for i in range(6):
            analyzed.append({"id": f"a{i}", "category": "t1", "source": "srcA", "score": 90 - i,
                             "title_zh": f"条目{i}", "summary_zh": "", "url": f"https://x/{i}"})
        analyzed.append({"id": "b1", "category": "t2", "source": "srcB", "score": 40,
                         "title_zh": "二类", "summary_zh": "", "url": "https://y/1"})
        ranked = rank_selected(self._cfg(), analyzed)
        src_a_in_top4 = [x for x in ranked[:4] if x["source"] == "srcA"]
        assert len(src_a_in_top4) <= 3
        assert any(x["category"] == "t2" for x in ranked[:4])
