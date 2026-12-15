"""飞书机器人通道：text 消息。"""

import logging
import os

import requests

WEBHOOK_ENV = "FEISHU_WEBHOOK"
logger = logging.getLogger("intelhub.push.feishu")


def send(title: str, markdown: str, url: str | None = None, timeout: int = 15) -> bool:
    """发送飞书 text 推送；webhook 从环境变量读取，成功返回 True。"""
    webhook = os.environ.get(WEBHOOK_ENV, "")
    if not webhook:
        logger.warning("飞书未配置环境变量 %s，跳过推送", WEBHOOK_ENV)
        return False
    text = f"{title}\n{markdown}"
    if url is not None:
        text = f"{text}\n{url}"
    payload = {"msg_type": "text", "content": {"text": text}}
    try:
        resp = requests.post(webhook, json=payload, timeout=timeout)
        data = resp.json()
    except requests.RequestException as exc:
        logger.error("飞书请求失败：%s", exc)
        return False
    except ValueError as exc:
        logger.error("飞书响应不是合法 JSON：%s", exc)
        return False
    if data.get("code") == 0 or data.get("StatusCode") == 0:
        return True
    logger.error("飞书返回失败响应：%s", data)
    return False
