"""intelhub CLI 入口。

用法：
  python run.py run      # 单轮完整管线（采集→分析→报告→推送）
  python run.py burn     # 烧额度循环（到 config.burn.until 自动停）
  python run.py editor   # 自迭代调优（复盘近期运行，写 tuning.yaml）
  python run.py deep     # 仅对全部主题各做一次深度分析（用最近一期数据）
  python run.py usage    # 查看累计 token 用量
"""

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.burn import run_burn  # noqa: E402
from src.config import load_config  # noqa: E402
from src.editor import run_editor  # noqa: E402
from src.llm import LLMClient  # noqa: E402
from src.run_pipeline import build_client, pipeline_cycle  # noqa: E402


def setup_logging() -> None:
    log_dir = ROOT / "data"
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = "%(asctime)s %(levelname)s %(name)s %(message)s"
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        handlers.append(logging.FileHandler(log_dir / "intelhub.log", encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=handlers)


def main() -> int:
    setup_logging()
    parser = argparse.ArgumentParser(description="intelhub 个人情报中心")
    parser.add_argument("command", choices=["run", "burn", "editor", "deep", "usage"], help="子命令")
    args = parser.parse_args()
    cfg = load_config()
    if args.command == "usage":
        from src.run_pipeline import _usage_snapshot

        print(_usage_snapshot())
        return 0
    client: LLMClient | None = None
    if args.command == "burn":
        summary = run_burn(cfg)
        print(summary)
        return 0
    client = build_client(cfg)
    if args.command == "run":
        record = pipeline_cycle(cfg, client)
        print(record)
        return 0
    if args.command == "editor":
        result = run_editor(cfg, client)
        print(result)
        return 0
    if args.command == "deep":
        topics = cfg.get("interests", {}).get("topics", [])
        from src.deep import run_deep_dive

        for topic in topics:
            result = run_deep_dive(cfg, client, topic, [])
            print({"topic": result.get("topic"), "ok": result.get("ok"), "reason": result.get("reason", "")})
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
