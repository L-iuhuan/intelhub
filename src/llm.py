"""唯一 LLM 客户端：requests 调 OpenAI 兼容 chat/completions，用量记账到 data/usage.json。

已知坑（经验库 P-064）：GLM reasoning 模型思考 token 计入 completion，max_tokens 过小会导致
content=null——本客户端默认给足输出预算，并在 content 为空时自动升档重试一次。
"""

import json
import logging
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
USAGE_PATH = ROOT / "data" / "usage.json"
logger = logging.getLogger("intelhub.llm")


class LLMError(Exception):
    """LLM 调用失败（网络/响应结构/JSON 解析）。"""


def extract_json(text: str) -> dict:
    """从模型输出中稳健抽取 JSON 对象：剥代码围栏后 raw_decode。"""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    start = cleaned.find("{")
    if start < 0:
        raise LLMError("模型输出中找不到 JSON 对象")
    try:
        obj, _ = json.JSONDecoder().raw_decode(cleaned[start:])
    except json.JSONDecodeError as exc:
        raise LLMError(f"JSON 解析失败: {exc}") from exc
    if not isinstance(obj, dict):
        raise LLMError("模型输出不是 JSON 对象")
    return obj


def _load_usage() -> dict:
    if USAGE_PATH.exists():
        try:
            return json.loads(USAGE_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("usage.json 损坏，重建")
    return {}


def record_usage(scene: str, usage: dict) -> None:
    """把一次调用的 usage 累加到 data/usage.json（按场景）。"""
    data = _load_usage()
    slot = data.setdefault(scene, {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
    slot["calls"] += 1
    for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
        slot[k] += int(usage.get(k, 0))
    slot["last_ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    USAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = USAGE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(USAGE_PATH)


class LLMClient:
    """chat/completions 封装：JSON 输出 + 用量记账 + 升档重试。"""

    def __init__(self, base_url: str, model: str, api_key: str, temperature: float = 0.3) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature

    def chat_text(self, system: str, user: str, scene: str, max_tokens: int = 32768,
                  thinking: str = "enabled") -> str:
        """一次对话拿纯文本（深度报告用），同样带用量记账与升档重试。"""
        current_tokens = max_tokens
        for round_i in range(3):
            if round_i:
                time.sleep(2 ** round_i)
                current_tokens = min(current_tokens * 2, 65536)
            try:
                text = self._chat_once(system, user, current_tokens, scene, thinking)
            except LLMError as exc:
                logger.warning("[%s] 文本调用第 %d 次失败：%s", scene, round_i + 1, exc)
                continue
            if text:
                return text
            logger.warning("[%s] content 为空，升档 max_tokens=%d", scene, current_tokens)
        raise LLMError(f"场景 {scene} 文本输出连续失败")

    def chat_json(self, system: str, user: str, scene: str, max_tokens: int = 32768,
                  thinking: str = "enabled") -> dict:
        """一次对话拿 JSON dict。失败重试 3 次（指数退避 + max_tokens 逐次升档翻倍）。"""
        current_tokens = max_tokens
        last_err: Exception | None = None
        for round_i in range(3):
            if round_i:
                time.sleep(2 ** round_i)
                current_tokens = min(current_tokens * 2, 65536)
            try:
                text = self._chat_once(system, user, current_tokens, scene, thinking)
                if not text:
                    logger.warning("[%s] content 为空，升档 max_tokens=%d 重试", scene, current_tokens)
                    continue
                try:
                    return extract_json(text)
                except LLMError as exc:
                    last_err = exc
                    logger.error("[%s] JSON 解析失败（max_tokens=%d，响应前 200 字符：%r）",
                                 scene, current_tokens, text[:200])
                    continue
            except LLMError as exc:
                last_err = exc
                logger.warning("[%s] 第 %d 次调用失败：%s", scene, round_i + 1, exc)
        raise LLMError(f"场景 {scene} 连续失败: {last_err!r}")

    def _chat_once(self, system: str, user: str, max_tokens: int, scene: str,
                   thinking: str = "enabled") -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self.temperature,
            "max_tokens": max_tokens,
            "thinking": {"type": thinking},
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            resp = requests.post(
                self.base_url + "/chat/completions",
                json=payload,
                headers=headers,
                timeout=240,
            )
            resp.raise_for_status()
            body = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise LLMError(f"HTTP 请求失败: {exc!r}") from exc
        usage = body.get("usage") or {}
        if usage:
            record_usage(scene, usage)
        choices = body.get("choices") or []
        if not choices:
            raise LLMError("响应无 choices")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if content is None:
            logger.warning("[%s] content=null（reasoning 耗尽额度？usage=%s）", scene, usage)
            return ""
        return str(content)
