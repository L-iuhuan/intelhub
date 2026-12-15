"""HTML 报告生成：按主题分桶渲染手机友好的静态报告页，并维护 docs/index.html 列表页。"""

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

_TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
_PER_SOURCE_LIMIT = 3
_TS_RE = re.compile(r"^\d{8}-\d{4}$")
_NAME_RE = re.compile(r"^report-(\d{8}-\d{4})\.html$")
_DEEP_RE = re.compile(r"^deep-([\w-]+)-(\d{8}-\d{4})\.html$")
_TOPIC_ZH = {
    "ai-agent": "AI/Agent",
    "semiconductor": "半导体/科技产业",
    "finance-macro": "财经/宏观",
    "data-processing": "数据处理",
    "finance-bp": "财务分析/BP",
    "social-policy": "社会/政策",
}
_NOVELTY_ZH = {"high": "新颖", "medium": "中等", "low": "常规"}

_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=True,
    trim_blocks=True,
    lstrip_blocks=True,
)


def _display_time(run_ts: str) -> str:
    """把 '20261215-1030' 转成 '2026-12-15 10:30'；不匹配则原样返回。"""
    if _TS_RE.match(run_ts):
        return f"{run_ts[0:4]}-{run_ts[4:6]}-{run_ts[6:8]} {run_ts[9:11]}:{run_ts[11:13]}"
    return run_ts


def _score_class(score: float) -> str:
    """评分 → 语义色阶：≥70 绿、40-69 靛蓝、20-39 黄、<20 红。"""
    if score >= 70:
        return "high"
    if score >= 40:
        return "mid"
    if score >= 20:
        return "low"
    return "vlow"


def _card(item: dict) -> dict:
    """把 AnalyzedItem 的 dict 归一化为模板卡片字段。"""
    try:
        score = float(item.get("score") or 0)
    except (TypeError, ValueError):
        score = 0.0
    novelty = str(item.get("novelty") or item.get("novelty_level") or "").lower()
    if novelty not in ("high", "medium", "low"):
        novelty = "low"
    return {
        "title_zh": str(item.get("title_zh") or item.get("title") or "（无标题）"),
        "summary_zh": str(item.get("summary_zh") or ""),
        "why_relevant": str(item.get("why_relevant") or ""),
        "url": str(item.get("url") or ""),
        "source": str(item.get("source") or ""),
        "tags": [str(t) for t in (item.get("tags") or [])][:6],
        "score": score,
        "score_class": _score_class(score),
        "novelty": novelty,
        "novelty_zh": _NOVELTY_ZH[novelty],
    }


def _bucketize(analyzed: list[dict]) -> list[dict]:
    """按 category 分桶、桶内按 score 降序；同源超过限额的条目移入 overflow。"""
    grouped: dict[str, list[dict]] = {}
    for raw in analyzed:
        card = _card(raw)
        grouped.setdefault(str(raw.get("category") or "未分类"), []).append(card)
    buckets: list[dict] = []
    for cat, cards in grouped.items():
        cards.sort(key=lambda c: c["score"], reverse=True)
        seen: dict[str, int] = {}
        main: list[dict] = []
        overflow: list[dict] = []
        for card in cards:
            src = card["source"] or "?"
            seen[src] = seen.get(src, 0) + 1
            (main if seen[src] <= _PER_SOURCE_LIMIT else overflow).append(card)
        buckets.append({"category": cat, "main": main, "overflow": overflow})
    buckets.sort(key=lambda b: b["main"][0]["score"] if b["main"] else 0.0, reverse=True)
    return buckets


def render_report(analyzed: list[dict], run_ts: str, out_dir: str, usage: dict | None) -> str:
    """渲染单期报告到 out_dir/report-{run_ts}.html，返回文件名（相对 out_dir）。"""
    buckets = _bucketize(analyzed)
    total = sum(len(b["main"]) + len(b["overflow"]) for b in buckets)
    html = _env.get_template("report.html").render(
        display_time=_display_time(run_ts),
        total=total,
        buckets=buckets,
        usage=usage,
    )
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    target = out_path / f"report-{run_ts}.html"
    target.write_text(html, encoding="utf-8")
    return target.name


def _norm_reports(reports: list[dict]) -> list[dict]:
    """把调用方传入的报告元数据归一化为列表页条目。"""
    entries: list[dict] = []
    for row in reports:
        file_name = str(row.get("file") or "")
        if not file_name:
            continue
        cats = row.get("categories") or {}
        cats_disp = ""
        if isinstance(cats, dict):
            cats_disp = " · ".join(f"{k} {v}" for k, v in cats.items())
        entries.append(
            {
                "file": file_name,
                "time": str(row.get("time") or ""),
                "count": row.get("count"),
                "cats_disp": cats_disp,
            }
        )
    return entries


def _scan_reports(out_dir: Path, known_files: set[str]) -> list[dict]:
    """扫描 out_dir 下已有 report-*.html 与 deep-*.html 文件名（不解析 HTML 内容）。"""
    entries: list[dict] = []
    for path in sorted(out_dir.glob("*.html"), reverse=True):
        report_match = _NAME_RE.match(path.name)
        if report_match is not None and path.name not in known_files:
            entries.append(
                {
                    "file": path.name,
                    "time": _display_time(report_match.group(1)),
                    "count": None,
                    "cats_disp": "",
                }
            )
            continue
        deep_match = _DEEP_RE.match(path.name)
        if deep_match is not None and path.name not in known_files:
            topic_label = _TOPIC_ZH.get(deep_match.group(1), deep_match.group(1))
            entries.append(
                {
                    "file": path.name,
                    "time": f"深度分析 · {topic_label} · {_display_time(deep_match.group(2))}",
                    "count": None,
                    "cats_disp": "深度",
                }
            )
    return entries


def render_index(reports: list[dict], out_dir: str) -> str:
    """渲染报告列表页 out_dir/index.html，新的在前，返回文件名。"""
    out_path = Path(out_dir)
    entries = sorted(_norm_reports(reports), key=lambda e: e["file"], reverse=True)
    known_files = {e["file"] for e in entries}
    if out_path.is_dir():
        entries = entries + _scan_reports(out_path, known_files)
    html = _env.get_template("index.html").render(entries=entries)
    out_path.mkdir(parents=True, exist_ok=True)
    (out_path / "index.html").write_text(html, encoding="utf-8")
    return "index.html"
