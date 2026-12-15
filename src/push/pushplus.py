"""PushPlus 通道：微信公众号推送，POST https://www.pushplus.plus/send。"""

import logging
import os

import requests

PUSHPLUS_URL = "https://www.pushplus.plus/send"
TOKEN_ENV = "PUSHPLUS_TOKEN"
logger = logging.getLogger("intelhub.push.pushplus")


def send(title: str, markdown: str, url: str | None = None, timeout: int = 15) -> bool:
    """发送 PushPlus 推送；token 从环境变量读取，成功返回 True。"""
    token = os.environ.get(TOKEN_ENV, "")
    if not token:
        logger.warning("PushPlus 未配置环境变量 %s，跳过推送", TOKEN_ENV)
        return False
    payload = {
        "token": token,
        "title": title,
        "content": markdown,
        "template": "markdown",
    }
    try:
        resp = requests.post(PUSHPLUS_URL, json=payload, timeout=timeout)
        data = resp.json()
    except requests.RequestException as exc:
        logger.error("PushPlus 请求失败：%s", exc)
        return False
    except ValueError as exc:
        logger.error("PushPlus 响应不是合法 JSON：%s", exc)
        return False
    if data.get("code") == 200:
        return True
    logger.error("PushPlus 返回失败 code=%s msg=%s", data.get("code"), data.get("msg"))
    return False
