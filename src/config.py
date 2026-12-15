"""配置加载：config.yaml + data/tuning.yaml 覆盖层 + 凭据解析。

凭据解析顺序：环境变量 ZHIPU_API_KEY → 项目 .env → opencode auth.json（zhipuai-coding-plan.key）。
"""

import json
import logging
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
logger = logging.getLogger("intelhub.config")

_TUNABLE_KEYS = {"weight", "keywords", "enabled", "top_n"}


def load_config() -> dict:
    """读取 config.yaml，再叠加 data/tuning.yaml 白名单字段。"""
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError("config.yaml 结构异常：顶层必须是映射")
    tuning_path = ROOT / "data" / "tuning.yaml"
    if tuning_path.exists():
        tuning = yaml.safe_load(tuning_path.read_text(encoding="utf-8")) or {}
        cfg = _merge_tuning(cfg, tuning)
    return cfg


def _merge_tuning(cfg: dict, tuning: dict) -> dict:
    """仅允许白名单字段被调优层覆盖（CONTRACT §5 红线）。"""
    topics = tuning.get("topics")
    if isinstance(topics, list):
        by_id = {t.get("id"): t for t in cfg.get("interests", {}).get("topics", []) if isinstance(t, dict)}
        for t in topics:
            tid = t.get("id")
            base = by_id.get(tid)
            if not base:
                logger.warning("调优层出现未知主题 %s，已忽略", tid)
                continue
            for k in _TUNABLE_KEYS & set(t):
                base[k] = t[k]
    if "top_n" in tuning and isinstance(tuning["top_n"], int):
        cfg.setdefault("interests", {})["top_n"] = tuning["top_n"]
    sources = tuning.get("sources")
    if isinstance(sources, dict):
        for s in cfg.get("sources", []):
            enabled = sources.get(s.get("slug"))
            if isinstance(enabled, bool):
                s["enabled"] = enabled
    return cfg


def resolve_api_key() -> str:
    """按 环境变量 → .env → auth.json 顺序解析智谱 API key。"""
    load_dotenv(ROOT / ".env")
    env_key = os.environ.get("ZHIPU_API_KEY", "").strip()
    if env_key:
        return env_key
    auth_path = Path.home() / ".local" / "share" / "opencode" / "auth.json"
    try:
        auth = json.loads(auth_path.read_text(encoding="utf-8"))
        key = auth["zhipuai-coding-plan"]["key"]
        if isinstance(key, str) and key:
            return key
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        logger.error("从 auth.json 读取智谱 key 失败：%r", exc)
    raise RuntimeError("未找到智谱 API key：请设置环境变量 ZHIPU_API_KEY 或配置 .env")


def sources_enabled(cfg: dict) -> list[dict]:
    """返回启用的源配置列表（未声明 enabled 视为启用）。"""
    out: list[dict] = []
    for s in cfg.get("sources", []):
        if s.get("enabled", True):
            out.append(s)
    return out
