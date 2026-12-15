"""去重：URL 规范化 + 状态文件（data/state.json）已见过滤 + 同事件聚类代表条目筛选。"""

import hashlib
import json
import logging
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "data" / "state.json"
logger = logging.getLogger("intelhub.dedup")

_UTM_PREFIXES = ("utm_", "spm", "share_", "chksm", "scene", "subscene", "cd")


def normalize_url(url: str) -> str:
    """去掉跟踪参数、统一 scheme/host 小写、去尾部斜杠与井号。"""
    try:
        parts = urlparse(url.strip())
    except ValueError:
        return url.strip()
    if not parts.netloc:
        return url.strip()
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
              if not any(k.lower().startswith(p) for p in _UTM_PREFIXES)]
    path = parts.path.rstrip("/") or "/"
    return urlunparse((parts.scheme.lower(), parts.netloc.lower(), path, "", urlencode(query), ""))


def item_id(url: str) -> str:
    return hashlib.sha1(normalize_url(url).encode("utf-8")).hexdigest()[:16]


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("state.json 损坏，重建")
    return {}


def save_state(state: dict) -> None:
    """原子写状态：tmp + replace。state 形如 {id: 首见时间戳}。"""
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_PATH)


def prune_state(state: dict, keep_days: int = 7) -> dict:
    """只保留近 N 天见过的 id，防止状态无限膨胀。"""
    horizon = time.time() - keep_days * 86400
    return {k: v for k, v in state.items() if float(v) >= horizon}


def filter_seen(items: list[dict], state: dict) -> list[dict]:
    """过滤已见条目（以规范 URL 的 id 为键）。"""
    seen_ids = set(state)
    out = [it for it in items if it["id"] not in seen_ids]
    logger.info("去重：%d 条输入，%d 条新条目", len(items), len(out))
    return out


def mark_seen(items: list[dict], state: dict) -> dict:
    now = time.time()
    for it in items:
        state[it["id"]] = now
    return state


def pick_cluster_representatives(analyzed: list[dict]) -> list[dict]:
    """同一 cluster_key 只保留综合分最高的一条；无 cluster_key 视为独立。"""
    best: dict[str, dict] = {}
    for it in analyzed:
        key = it.get("cluster_key") or it["id"]
        cur = best.get(key)
        if cur is None or float(it.get("score", 0)) > float(cur.get("score", 0)):
            best[key] = it
    dropped = len(analyzed) - len(best)
    if dropped:
        logger.info("同事件聚类去重：%d 条合并为 %d 条", len(analyzed), len(best))
    return list(best.values())
