"""自迭代编辑（设计依据 docs/research/curation-design.md 模板 C）。

复盘近 N 期聚合统计 → 产出受限补丁（白名单字段、幅度 ±20%、关键词只增删不重写）
→ 写 data/tuning.yaml + 审计行。矛盾调优必须写 risk_note，不静默反转。
"""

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

EDITOR_SYSTEM = """你是情报中心的运营编辑，定期复盘内容质量并给出调优补丁。你只能基于给到的统计证据建议调整：主题权重、主题关键词（增删）、来源开关、top_n。每次建议必须可追溯到具体统计证据；证据不足以支撑调整时，明确输出"本次不调整"。

## 红线（违反即整份输出作废）
1. 只允许调整：topics.<id>.weight、topics.<id>.keywords 的增删、sources.<slug>.enabled、interests.top_n。
2. 单字段调整幅度 ≤ 当前生效值的 ±20%。
3. 禁止建议修改 config.yaml、源码、推送通道、LLM 参数、新增主题、删除主题。
4. 禁止整表重写关键词：只能给 keywords_add / keywords_remove 增量，单次每主题 ≤3 个。
5. 与上次调优方向相反的建议，必须在 risk_note 里说明为何反转，否则不要给。

## 判断准则
- 某主题连续多期入选占比远高于其 weight 占比 → 建议小幅下调该主题 weight。
- 某主题持续有供给但长期 0 入选且均分低 → 建议下调 weight 或删过窄关键词。
- 某主题供给长期为 0 → 建议补关键词（keywords_add），不是调 weight。
- 单一来源入选占比 >50% → 建议该源关停一期观察（enabled:false）或写 risk_note 提示人工。
- 新颖度 high 占比 <10% → 关键词面太窄，建议增补相邻词。
- 新颖度 low 占比 >60% → 关键词面太宽或源质量差，建议删宽泛词/关停低质源。
- 一切调整以"最小必要"为度：能用 weight 解决不动关键词，能小步不动大步。

## 输出格式（严格 JSON，禁止任何 JSON 之外文字）

{"adjusted": true,
 "rationale": "中文，逐条对应统计证据，≤200字",
 "patch": {"topics": {"<topic_id>": {"weight_delta": 0.1, "keywords_add": ["≤3个"], "keywords_remove": ["≤3个"]}},
           "sources": {"<slug>": {"enabled": false}},
           "interests": {"top_n_delta": 1}},
 "risk_note": "与上次调优的冲突、需人工确认事项；无则空字符串"}

规则：patch 内只放实际要改的字段，不动的字段不出现；adjusted=false 时 patch 为空对象 {}。"""

EDITOR_USER_TEMPLATE = """## 当前生效配置（config.yaml 与 tuning.yaml 合并后）

<<EFFECTIVE_CONFIG>>

## 近 <<N_PERIODS>> 期统计（每期聚合）

<<STATS_JSON>>

## 上次调优记录（近 3 次，无则空数组）

<<TUNING_HISTORY>>

## 复盘日期

<<RUN_DATE>>

请依据统计证据输出调优补丁 JSON；证据不足时输出 adjusted=false。"""


def _load_recent_runs(limit: int = 12) -> list[dict]:
    if not RUNS_PATH.exists():
        return []
    out: list[dict] = []
    for line in RUNS_PATH.read_text(encoding="utf-8").strip().splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            logger.warning("runs.jsonl 有坏行，跳过")
    return out


def _load_audit(limit: int = 3) -> list[dict]:
    if not AUDIT_PATH.exists():
        return []
    out: list[dict] = []
    for line in AUDIT_PATH.read_text(encoding="utf-8").strip().splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _effective_brief(cfg: dict) -> str:
    brief = {
        "topics": [
            {"id": t["id"], "weight": t.get("weight", 1.0), "keywords": t.get("keywords", [])}
            for t in cfg.get("interests", {}).get("topics", [])
        ],
        "top_n": cfg.get("interests", {}).get("top_n", 12),
        "sources": {s.get("slug"): s.get("enabled", True) for s in cfg.get("sources", [])},
    }
    return yaml.safe_dump(brief, allow_unicode=True, sort_keys=False)


def _clamp(value: float, base: float, floor: float = 0.1, ceiling: float = 1.0) -> float:
    lo = max(base * 0.8, floor)
    hi = min(base * 1.2, ceiling)
    return round(min(max(value, lo), hi), 2)


def run_editor(cfg: dict, client: LLMClient) -> dict:
    """复盘近 N 期并写 tuning.yaml 补丁 + 审计行；证据不足时不调优只记审计。"""
    runs = _load_recent_runs()
    if len(runs) < 2:
        return {"ok": False, "reason": "运行记录不足 2 期，暂不调优"}
    user = (
        EDITOR_USER_TEMPLATE.replace("<<EFFECTIVE_CONFIG>>", _effective_brief(cfg))
        .replace("<<N_PERIODS>>", str(len(runs)))
        .replace("<<STATS_JSON>>", json.dumps(runs, ensure_ascii=False))
        .replace("<<TUNING_HISTORY>>", json.dumps(_load_audit(), ensure_ascii=False))
        .replace("<<RUN_DATE>>", time.strftime("%Y-%m-%d"))
    )
    obj = client.chat_json(EDITOR_SYSTEM, user, scene="editor")
    changed = _apply_patch(cfg, obj)
    audit = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "adjusted": bool(obj.get("adjusted")),
        "rationale": str(obj.get("rationale", ""))[:300],
        "risk_note": str(obj.get("risk_note", ""))[:300],
        "changes": changed,
    }
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(audit, ensure_ascii=False) + "\n")
    return {"ok": True, **audit}


def _apply_patch(cfg: dict, obj: dict) -> dict:
    """把补丁安全落地：白名单校验 + 幅度钳制；写 data/tuning.yaml（整文件重写）。"""
    if not obj.get("adjusted"):
        logger.info("编辑器结论：本次不调整")
        return {"changed": False}
    topics_cfg = {t["id"]: t for t in cfg.get("interests", {}).get("topics", [])}
    tuning_topics: list[dict] = []
    clamped: list[str] = []
    for tid, patch in (obj.get("patch", {}).get("topics") or {}).items():
        if tid not in topics_cfg or not isinstance(patch, dict):
            continue
        entry: dict = {"id": tid}
        base_w = float(topics_cfg[tid].get("weight", 1.0))
        if isinstance(patch.get("weight_delta"), (int, float)):
            wanted = base_w + float(patch["weight_delta"])
            final_w = _clamp(wanted, base_w)
            if final_w != round(wanted, 2):
                clamped.append(f"{tid}:weight")
            entry["weight"] = final_w
        kws = [str(k) for k in topics_cfg[tid].get("keywords", [])]
        for k in [str(x) for x in (patch.get("keywords_add") or [])][:3]:
            if k not in kws:
                kws.append(k)
        for k in [str(x) for x in (patch.get("keywords_remove") or [])][:3]:
            if k in kws:
                kws.remove(k)
        if kws != topics_cfg[tid].get("keywords", []):
            entry["keywords"] = kws
        if len(entry) > 1:
            tuning_topics.append(entry)
    tuning: dict = {"topics": tuning_topics, "sources": {}}
    for slug, s_patch in (obj.get("patch", {}).get("sources") or {}).items():
        if isinstance(s_patch, dict) and isinstance(s_patch.get("enabled"), bool):
            tuning["sources"][str(slug)] = s_patch["enabled"]
    top_delta = (obj.get("patch", {}).get("interests") or {}).get("top_n_delta")
    if isinstance(top_delta, (int, float)):
        base_n = int(cfg.get("interests", {}).get("top_n", 12))
        tuning["top_n"] = int(min(max(base_n + int(top_delta), 6), 30))
    if not tuning_topics and not tuning["sources"] and "top_n" not in tuning:
        logger.info("补丁为空，不写 tuning.yaml")
        return {"changed": False}
    TUNING_PATH.parent.mkdir(parents=True, exist_ok=True)
    TUNING_PATH.write_text(
        yaml.safe_dump(tuning, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return {"changed": True, "tuning": tuning, "clamped": clamped}
