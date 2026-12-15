"""自迭代编辑：复盘近 N 期运行记录，产出 data/tuning.yaml 调优补丁（白名单字段，幅度受限）。"""

import json
import logging
import time
from pathlib import Path

import yaml

from .llm import LLMClient

ROOT = Path(__file__).resolve().parent.parent
RUNS_PATH = ROOT / "data" / "runs.jsonl"
TUNING_PATH = ROOT / "data" / "tuning.yaml"
AUDIT_PATH = ROOT / "data" / "editor_audit.jsonl"
logger = logging.getLogger("intelhub.editor")

EDITOR_SYSTEM = (
    "你是情报中心的自迭代编辑。你复盘近期每期报告的选题结构与质量信号，"
    "给出小幅调优建议。输出严格 JSON，不写解释。红线：只能调 topics 权重/关键词、"
    "源开关、top_n；权重调整幅度单次不超过 ±20%（相对现值）；没有明确证据就建议不变。"
)

EDITOR_TEMPLATE = """## 当前兴趣画像
{topics_json}

## 近期运行记录（{n} 期）
{runs_digest}

## 历史调优（避免反复震荡）
{audit_digest}

## 输出格式
{{"reason": "一句话总结发现", "topics": [{{"id": "...", "weight": 新权重, "keywords": [增删后的完整关键词列表]}}], "top_n": 整数或 null, "sources": {{"slug": true/false}}}}
只列出需要变化的字段对应条目；不变的主题不要出现在 topics 数组里。
"""


def _load_recent_runs(limit: int = 12) -> list[dict]:
    if not RUNS_PATH.exists():
        return []
    lines = RUNS_PATH.read_text(encoding="utf-8").strip().splitlines()
    out: list[dict] = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            logger.warning("runs.jsonl 有坏行，跳过")
    return out


def _load_audit(limit: int = 6) -> list[dict]:
    if not AUDIT_PATH.exists():
        return []
    lines = AUDIT_PATH.read_text(encoding="utf-8").strip().splitlines()
    out: list[dict] = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _clamp_weight(base: float, new: float) -> float:
    lo, hi = base * 0.8, base * 1.2
    return round(min(max(new, lo), hi), 2)


def run_editor(cfg: dict, client: LLMClient) -> dict:
    """复盘并写 tuning.yaml + 审计行。返回本次调优摘要。"""
    runs = _load_recent_runs()
    if len(runs) < 2:
        return {"ok": False, "reason": "运行记录不足 2 期，暂不调优"}
    topics = cfg.get("interests", {}).get("topics", [])
    user = EDITOR_TEMPLATE.format(
        topics_json=json.dumps(topics, ensure_ascii=False),
        n=len(runs),
        runs_digest=json.dumps(runs, ensure_ascii=False),
        audit_digest=json.dumps(_load_audit(), ensure_ascii=False),
    )
    obj = client.chat_json(EDITOR_SYSTEM, user, scene="editor")
    patch = _apply_patch(cfg, obj)
    audit = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "reason": obj.get("reason", ""),
        "changes": patch,
    }
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(audit, ensure_ascii=False) + "\n")
    return {"ok": True, **audit}


def _apply_patch(cfg: dict, obj: dict) -> dict:
    """把 LLM 建议安全落地：白名单 + 幅度钳制；写 data/tuning.yaml。"""
    tuning: dict = {"topics": [], "sources": {}}
    by_id = {t["id"]: t for t in cfg.get("interests", {}).get("topics", [])}
    for row in obj.get("topics") or []:
        tid = row.get("id")
        if tid not in by_id:
            continue
        entry: dict = {"id": tid}
        if isinstance(row.get("weight"), (int, float)):
            entry["weight"] = _clamp_weight(float(by_id[tid].get("weight", 1.0)), float(row["weight"]))
        if isinstance(row.get("keywords"), list):
            entry["keywords"] = [str(k) for k in row["keywords"]][:15]
        tuning["topics"].append(entry)
    if isinstance(obj.get("top_n"), int):
        tuning["top_n"] = max(6, min(30, int(obj["top_n"])))
    for slug, enabled in (obj.get("sources") or {}).items():
        if isinstance(enabled, bool):
            tuning["sources"][str(slug)] = enabled
    if not tuning["topics"] and "top_n" not in tuning and not tuning["sources"]:
        logger.info("编辑器结论：无需调优")
        return {"changed": False}
    TUNING_PATH.parent.mkdir(parents=True, exist_ok=True)
    TUNING_PATH.write_text(yaml.safe_dump(tuning, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return {"changed": True, "tuning": tuning}
