"""管线编排：采集 → 去重 → 分析 → 精选 → 报告 → 推送 → 状态落盘。"""

import json
import logging
import time
from pathlib import Path

from .analyze import analyze_items
from .config import ROOT, load_config, resolve_api_key, sources_enabled
from .dedup import (
    filter_seen,
    load_state,
    mark_seen,
    pick_cluster_representatives,
    prune_state,
    save_state,
)
from .deep import run_deep_dive
from .llm import LLMClient

logger = logging.getLogger("intelhub.run")
RUNS_PATH = ROOT / "data" / "runs.jsonl"
STATE_MIRROR = ROOT / "docs" / "data" / "state.json"


def build_client(cfg: dict) -> LLMClient:
    llm_cfg = cfg.get("llm", {})
    return LLMClient(
        base_url=llm_cfg.get("base_url", ""),
        model=llm_cfg.get("model", "glm-5.3"),
        api_key=resolve_api_key(),
        temperature=float(llm_cfg.get("temperature", 0.3)),
    )


def merged_state() -> dict:
    """本地状态与 git 镜像（云端 Actions 也会写）取并集。"""
    state = load_state()
    if STATE_MIRROR.exists():
        try:
            mirror = json.loads(STATE_MIRROR.read_text(encoding="utf-8"))
            for k, v in mirror.items():
                state.setdefault(k, min(float(v), state.get(k, float(v))))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.warning("读取状态镜像失败：%r", exc)
    return state


def rank_selected(cfg: dict, analyzed: list[dict]) -> list[dict]:
    """按主题配额精选：配额 ∝ 权重（每主题至少 1 条），单源 ≤3，其余进"更多"区。"""
    topics = cfg.get("interests", {}).get("topics", [])
    top_n = int(cfg.get("interests", {}).get("top_n", 12))
    total_w = sum(t.get("weight", 1.0) for t in topics) or 1.0
    quota = {t["id"]: max(1, round(top_n * t.get("weight", 1.0) / total_w)) for t in topics}
    src_count: dict[str, int] = {}
    buckets: dict[str, list[dict]] = {}
    for it in sorted(analyzed, key=lambda x: float(x.get("score", 0)), reverse=True):
        buckets.setdefault(it.get("category") or "other", []).append(it)
    selected: list[dict] = []
    for tid, items in buckets.items():
        for it in items:
            if len(selected) >= top_n:
                break
            src = str(it.get("source", ""))
            if src_count.get(src, 0) >= 3:
                continue
            if quota.get(tid, 0) <= 0:
                continue
            quota[tid] = quota.get(tid, 0) - 1
            src_count[src] = src_count.get(src, 0) + 1
            selected.append(it)
    rest = [it for it in analyzed if it not in selected]
    rest.sort(key=lambda x: float(x.get("score", 0)), reverse=True)
    return selected + rest[: top_n * 2]


def _append_run(record: dict) -> None:
    RUNS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with RUNS_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def sync_state_mirror(state: dict) -> None:
    STATE_MIRROR.parent.mkdir(parents=True, exist_ok=True)
    STATE_MIRROR.write_text(json.dumps(prune_state(state), ensure_ascii=False), encoding="utf-8")


def push_digest(cfg: dict, selected: list[dict], report_file: str) -> tuple[str, str]:
    """生成推送摘要（标题 + markdown）。"""
    from .push import send_all  # 延迟导入避免循环依赖

    top = selected[: int(cfg.get("push", {}).get("top_n_in_push", 6))]
    lines = [f"- **{it.get('title_zh', '')}**（{it.get('source')}，评分 {it.get('score')}）"
             for it in top]
    markdown = "\n".join(lines) or "本期无新内容"
    title = f"情报速递 {time.strftime('%m-%d %H:%M')}：{len(selected)} 条精选"
    send_all(cfg.get("push", {}), title, markdown, url=None)
    return title, markdown


def pipeline_cycle(cfg: dict, client: LLMClient, deep_count: int = 0) -> dict:
    """完整运行一轮，返回运行记录。deep_count>0 时追加深度分析。"""
    started = time.time()
    from .sources import collect_all

    items = collect_all(sources_enabled(cfg))
    state = merged_state()
    fresh = filter_seen(items, state)
    cap = int(cfg.get("burn", {}).get("items_per_cycle", 150))
    fresh = fresh[:cap]
    analyzed = analyze_items(cfg, client, fresh)
    analyzed = pick_cluster_representatives(analyzed)
    for it in analyzed:
        it["raw_summary"] = next((x.get("raw_summary", "") for x in fresh if x["id"] == it["id"]), "")
    ranked = rank_selected(cfg, analyzed)
    from .report import render_index, render_report

    run_ts = time.strftime("%Y%m%d-%H%M")
    usage_summary = _usage_snapshot()
    report_file = render_report(ranked, run_ts, str(ROOT / "docs"), usage_summary)
    render_index([], str(ROOT / "docs"))
    push_digest(cfg, ranked, report_file)
    deep_results: list[dict] = []
    topics = cfg.get("interests", {}).get("topics", [])
    if deep_count and analyzed:
        for topic in topics[:deep_count]:
            topic_items = [it for it in analyzed if it.get("category") == topic["id"]]
            if topic_items:
                deep_results.append(run_deep_dive(cfg, client, topic, topic_items))
    state = mark_seen(fresh, state)
    save_state(prune_state(state))
    sync_state_mirror(state)
    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "collected": len(items),
        "fresh": len(fresh),
        "analyzed": len(analyzed),
        "selected": len(ranked),
        "report": report_file,
        "deep": [d.get("topic") for d in deep_results if d.get("ok")],
        "seconds": round(time.time() - started, 1),
        "usage": _usage_snapshot(),
        "top": [
            {"t": it.get("title_zh", ""), "s": it.get("score"), "src": it.get("source")}
            for it in ranked[: top_n_of(cfg)]
        ],
    }
    _append_run(record)
    for d in deep_results:
        if d.get("ok"):
            _write_deep_page(d)
    return record


def top_n_of(cfg: dict) -> int:
    return int(cfg.get("interests", {}).get("top_n", 12))


def _usage_snapshot() -> dict:
    usage_path = ROOT / "data" / "usage.json"
    if not usage_path.exists():
        return {}
    try:
        return json.loads(usage_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


_DEEP_PAGE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>body{{max-width:720px;margin:0 auto;padding:16px;font-family:system-ui,'Microsoft YaHei',sans-serif;line-height:1.7;color:#111827;background:#f8f9fa}}h1{{font-size:1.2em}}a{{color:#4f46e5}}</style>
</head><body><h1>{title}</h1><p><a href="index.html">← 返回列表</a></p>{body}</body></html>"""


def _write_deep_page(result: dict) -> str:
    """把深度分析 markdown 极简包装成 HTML 页（v1 不走 jinja2）。"""
    md_html = _md_to_html(result["markdown"])
    title = f"深度分析 · {result['topic_name']} · {result['ts']}"
    path = ROOT / "docs" / f"deep-{result['topic']}-{result['ts']}.html"
    path.write_text(_DEEP_PAGE.format(title=title, body=md_html), encoding="utf-8")
    logger.info("深度报告已写 %s", path.name)
    return path.name


def _md_to_html(md: str) -> str:
    """极简 markdown → html：标题/加粗/列表/换行。够用即可，v1 不引依赖。"""
    import html as html_mod
    import re

    out: list[str] = []
    for line in md.splitlines():
        escaped = html_mod.escape(line)
        escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
        if line.startswith("## "):
            out.append(f"<h2>{escaped[3:]}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{escaped[2:]}</h1>")
        elif line.startswith("- "):
            out.append(f"<li>{escaped[2:]}</li>")
        elif not line.strip():
            out.append("<p>​</p>")
        else:
            out.append(f"<p>{escaped}</p>")
    return "\n".join(out)
