"""去重：URL 规范化 + 状态文件 + 标题相似度预合并 + LLM 同事件聚类 + 代表条目选择。"""

import hashlib
import json
import logging
import re
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

if TYPE_CHECKING:
    from .llm import LLMClient

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "data" / "state.json"
logger = logging.getLogger("intelhub.dedup")

_UTM_PREFIXES = ("utm_", "spm", "share_", "chksm", "scene", "subscene", "cd")
_TITLE_STRIP_RE = re.compile(r"[\s|｜:：\-—·,，。!?？\"'「」【】()（）\[\]]+")

CLUSTER_SYSTEM = """你是情报中心的去重编辑。给你一批来自不同来源的资讯条目，请判定哪些条目报道的是**同一个具体事件**。

## 判定标准（从严）
- 同一事件 = 同一主体在同一时间发生的同一件事（同一发布、同一事故、同一政策、同一数据发布）。
- 同一事件的后续跟进、不同角度报道、多源转载 → 判为同一事件。
- 同一话题下的不同事件（如两家公司各自发布各自的模型）→ 必须分开，禁止合并。
- 仅有主题相似、主体或事实不同的条目 → 禁止合并。
- 信息不足无法确定时 → 不合并（宁可漏合，不可错合）。

## 输出格式（严格 JSON，禁止任何 JSON 之外文字）

{"clusters": [
  {"cluster_id": "c1", "member_ids": ["属于该事件的全部条目 id"], "event_label": "8字以内中文事件名"}
]}

规则：
1. 只输出 member 数 ≥2 的簇；独条目不要输出，代码按"未聚类"处理。
2. cluster_id 用 c1、c2… 顺序编号。
3. 每个输入 id 至多出现在一个簇里；未出现在任何簇的 id 即为独立条目。
4. event_label 必须能区分事件（如"GPT-5.3发布"），禁止用宽泛话题名。"""

CLUSTER_USER_TEMPLATE = """## 待判定条目（共 <<ITEM_COUNT>> 条）

<<ITEMS_JSON>>

请按 system 约定的 JSON 格式输出同事件分组；若没有任何两条属于同一事件，输出 {"clusters": []}。"""


def _title_key(title: str) -> str:
    return _TITLE_STRIP_RE.sub("", title).lower()


def precluster_by_title(items: list[dict], threshold: float = 0.92) -> dict[str, list[str]]:
    """标题相似度预聚类：返回 {代表id: [同组id列表]}（含代表自身，仅 ≥2 的组）。"""
    groups: dict[str, list[str]] = {}
    used: set[str] = set()
    for i, a in enumerate(items):
        if a["id"] in used:
            continue
        members = [a["id"]]
        ka = _title_key(a.get("title_zh") or a["title"])
        for b in items[i + 1:]:
            if b["id"] in used:
                continue
            kb = _title_key(b.get("title_zh") or b["title"])
            if ka and kb and SequenceMatcher(None, ka, kb).ratio() >= threshold:
                members.append(b["id"])
                used.add(b["id"])
        if len(members) > 1:
            groups[a["id"]] = members
            used.add(a["id"])
    return groups


def llm_cluster(cfg: dict, client: "LLMClient", analyzed: list[dict]) -> dict[str, list[str]]:
    """LLM 判定同事件分组（40 条一批）；返回 {cluster_id: [member_ids]}（仅合法的多成员簇）。"""
    if len(analyzed) < 2:
        return {}
    clusters: dict[str, list[str]] = {}
    for start in range(0, len(analyzed), 40):
        chunk = analyzed[start:start + 40]
        clusters.update(_cluster_chunk(cfg, client, chunk, start))
    return clusters


def _cluster_chunk(cfg: dict, client: "LLMClient", chunk: list[dict], base_index: int) -> dict[str, list[str]]:
    from .llm import LLMError

    slim = [
        {
            "id": it["id"],
            "title": (it.get("title_zh") or it["title"])[:60],
            "source": it["source"],
            "published": it.get("published", ""),
            "raw_summary": (it.get("raw_summary") or "")[:300],
        }
        for it in chunk
    ]
    user = CLUSTER_USER_TEMPLATE.replace("<<ITEM_COUNT>>", str(len(slim))).replace(
        "<<ITEMS_JSON>>", json.dumps(slim, ensure_ascii=False))
    try:
        obj = client.chat_json(CLUSTER_SYSTEM, user, scene="dedup",
                               max_tokens=8192, thinking="disabled")
    except LLMError as exc:
        logger.warning("LLM 聚类失败，本批全部按独立处理：%r", exc)
        return {}
    valid_ids = {it["id"] for it in chunk}
    seen: set[str] = set()
    clusters: dict[str, list[str]] = {}
    for row in obj.get("clusters") or []:
        if not isinstance(row, dict):
            continue
        members = [str(m) for m in row.get("member_ids") or []]
        members = [m for m in members if m in valid_ids and m not in seen]
        if len(members) < 2:
            continue
        cid = f"b{base_index // 40}-{row.get('cluster_id') or len(clusters) + 1}"
        clusters[str(cid)] = members
        seen.update(members)
    return clusters


def assign_cluster_keys(analyzed: list[dict], clusters: dict[str, list[str]]) -> None:
    """把聚类结果写回条目的 cluster_key 字段；未聚类的保持独立 id。"""
    for it in analyzed:
        it["cluster_key"] = it["id"]
    for cid, members in clusters.items():
        for mid in members:
            it = next((x for x in analyzed if x["id"] == mid), None)
            if it is not None:
                it["cluster_key"] = cid


def apply_title_preclusters(analyzed: list[dict]) -> int:
    """标题预合并直接写 cluster_key（代表=组内第一条），返回合并组数。"""
    groups = precluster_by_title(analyzed)
    for rep, members in groups.items():
        for mid in members:
            it = next((x for x in analyzed if x["id"] == mid), None)
            if it is not None:
                it["cluster_key"] = f"t-{rep}"
    return len(groups)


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
    """同一 cluster_key 只保留一条代表：importance 降序 → relevance 降序 → published 升序。"""
    best: dict[str, dict] = {}
    for it in analyzed:
        key = it.get("cluster_key") or it["id"]
        cur = best.get(key)
        if cur is None or _rep_rank(it) < _rep_rank(cur):
            best[key] = it
    dropped = len(analyzed) - len(best)
    if dropped:
        logger.info("同事件聚类去重：%d 条合并为 %d 条", len(analyzed), len(best))
    return list(best.values())


def _rep_rank(it: dict) -> tuple[int, int, str]:
    return (-int(it.get("importance", 0)), -int(it.get("relevance", 0)), str(it.get("published", "")))
