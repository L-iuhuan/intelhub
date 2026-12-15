"""诊断脚本：分步跑采集并输出每个源的条数与耗时。"""

import logging
import sys
import time
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                    stream=sys.stdout)

from src.config import load_config, sources_enabled  # noqa: E402
from src.sources import collect_all  # noqa: E402


def main() -> int:
    cfg = load_config()
    enabled = sources_enabled(cfg)
    print(f"启用源数量: {len(enabled)}", flush=True)
    for s in enabled:
        t0 = time.time()
        try:
            items = collect_all([s])
            print(f"[{s['slug']}] {len(items)} 条, {time.time() - t0:.1f}s", flush=True)
            if items:
                sample = asdict(items[0])
                print(f"    样例: {sample['title'][:50]} | {sample['url'][:60]}", flush=True)
        except Exception as exc:  # noqa: BLE001 - 诊断脚本需完整报告单源失败
            print(f"[{s['slug']}] 失败 {time.time() - t0:.1f}s: {exc!r}", flush=True)
    t0 = time.time()
    all_items = collect_all(enabled)
    print(f"合计: {len(all_items)} 条, {time.time() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
