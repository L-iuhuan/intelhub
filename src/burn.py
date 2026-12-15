"""烧额度循环：按 config.burn 配置循环运行完整管线 + 深度分析，到 until 时间自动停。"""

import logging
import subprocess
import time
from datetime import datetime

from .llm import LLMClient
from .run_pipeline import _usage_snapshot, build_client, pipeline_cycle

logger = logging.getLogger("intelhub.burn")

_GIT = ["git", "-C", str(__import__("pathlib").Path(__file__).resolve().parent.parent)]


def git_sync(push: bool) -> None:
    """每轮后把 docs 报告与状态镜像提交；推送自迭代产物（tuning/审计）跨运行时生效。

    push 时先 rebase 拉远端避免覆盖云端运行。data 下仅这两个文件被强制跟踪：
    低频小文件，且 editor 不会在 burn 循环内并发写。
    """
    for args in (["add", "docs/"], ["add", "-f", "data/tuning.yaml", "data/editor_audit.jsonl"],
                 ["-c", "user.name=intelhub-bot",
                  "-c", "user.email=bot@intelhub.local",
                  "commit", "-m", f"docs: burn 周期报告 {time.strftime('%m%d-%H%M')}"]):
        subprocess.run(_GIT + args, capture_output=True, timeout=60, check=False)
    if push:
        subprocess.run(_GIT + ["pull", "--rebase", "--autostash", "origin", "main"],
                       capture_output=True, timeout=90, check=False)
        subprocess.run(_GIT + ["push"], capture_output=True, timeout=90, check=False)


def _parse_until(until: str) -> float:
    return datetime.fromisoformat(until).timestamp()


def _totals(usage: dict) -> tuple[int, int, int]:
    prompt = sum(int(v.get("prompt_tokens", 0)) for v in usage.values() if isinstance(v, dict))
    completion = sum(int(v.get("completion_tokens", 0)) for v in usage.values() if isinstance(v, dict))
    total = sum(int(v.get("total_tokens", 0)) for v in usage.values() if isinstance(v, dict))
    return prompt, completion, total


def run_burn(cfg: dict, client: LLMClient | None = None) -> dict:
    """循环执行管线直到 burn.until；返回本次 burn 会话的用量统计。"""
    burn_cfg = cfg.get("burn", {})
    if not burn_cfg.get("enabled", False):
        raise RuntimeError("burn 未启用：请设置 config.burn.enabled=true")
    client = client or build_client(cfg)
    until_ts = _parse_until(str(burn_cfg.get("until", "1970-01-01T00:00:00")))
    interval = int(burn_cfg.get("interval_minutes", 40)) * 60
    deep_count = int(burn_cfg.get("deep_dives_per_cycle", 1))
    start_usage = _usage_snapshot()
    p0, c0, t0 = _totals(start_usage)
    logger.info("burn 启动：截止 %s，间隔 %d 分钟，每循环深度分析 %d 个主题",
                burn_cfg.get("until"), interval // 60, deep_count)
    cycles = 0
    while time.time() < until_ts:
        try:
            record = pipeline_cycle(cfg, client, deep_count=deep_count)
            cycles += 1
            p1, c1, t1 = _totals(_usage_snapshot())
            logger.info("第 %d 轮完成：采集 %d/新增 %d/精选 %d，本轮累计 prompt=%d completion=%d total=%d",
                        cycles, record["collected"], record["fresh"], record["selected"],
                        p1 - p0, c1 - c0, t1 - t0)
            git_sync(push=(cycles % 2 == 0))
        except Exception as exc:  # noqa: BLE001 - burn 循环级兜底，单轮失败不终止整夜
            logger.error("burn 单轮失败（继续下一轮）：%r", exc)
        remain = until_ts - time.time()
        if remain <= 0:
            break
        time.sleep(min(interval, remain))
    git_sync(push=True)
    p1, c1, t1 = _totals(_usage_snapshot())
    summary = {
        "cycles": cycles,
        "session_prompt_tokens": p1 - p0,
        "session_completion_tokens": c1 - c0,
        "session_total_tokens": t1 - t0,
        "ended": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    logger.info("burn 结束：%s", summary)
    return summary
