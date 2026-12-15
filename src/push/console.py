"""控制台通道：永远可用，推送内容追加落盘 data/push_log.txt（含时间戳）。"""

import logging
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
LOG_PATH = ROOT / "data" / "push_log.txt"
logger = logging.getLogger("intelhub.push.console")


def send(title: str, markdown: str, url: str | None = None, timeout: int = 15) -> bool:
    """追加写入推送日志并打印标题；写盘失败返回 False。"""
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{timestamp}] {title}\n"
    if url is not None:
        entry = f"{entry}链接：{url}\n"
    entry = f"{entry}{markdown}\n{'-' * 40}\n"
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(entry)
    except OSError as exc:
        logger.error("控制台通道写日志失败：%s", exc)
        return False
    print(f"[push][{timestamp}] {title}")
    return True
