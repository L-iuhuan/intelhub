"""多通道推送：按 config push 段分发到已配置通道，console 通道永远执行。"""

import logging
import os
from typing import Protocol

from . import console, dingtalk, feishu, pushplus

logger = logging.getLogger("intelhub.push")


class _Channel(Protocol):
    """统一通道接口：send(title, markdown, url) -> bool。"""

    def send(self, title: str, markdown: str, url: str | None = None,
             timeout: int = 15) -> bool: ...


# 通道名 -> (模块, config 键名, 默认环境变量名)
CHANNELS: dict[str, tuple[_Channel, str, str]] = {
    "pushplus": (pushplus, "pushplus_token_env", pushplus.TOKEN_ENV),
    "dingtalk": (dingtalk, "dingtalk_webhook_env", dingtalk.WEBHOOK_ENV),
    "feishu": (feishu, "feishu_webhook_env", feishu.WEBHOOK_ENV),
}


def send_all(push_cfg: dict, title: str, markdown: str, url: str | None) -> dict[str, bool]:
    """按 push 配置分发推送；未配置凭据的通道跳过并记日志。

    返回 {通道名: 是否成功}；console 通道永远执行。
    """
    results: dict[str, bool] = {}
    cfg = push_cfg if isinstance(push_cfg, dict) else {}
    for name, (module, cfg_key, default_env) in CHANNELS.items():
        env_name = str(cfg.get(cfg_key, default_env))
        if not os.environ.get(env_name):
            logger.info("通道 %s 未配置环境变量 %s，跳过", name, env_name)
            continue
        results[name] = module.send(title, markdown, url)
    results["console"] = console.send(title, markdown, url)
    return results
