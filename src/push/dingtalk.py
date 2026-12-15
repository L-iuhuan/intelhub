"""钉钉机器人通道：markdown 消息，表格不做转换原样发送。"""

import logging
import os

import requests

WEBHOOK_ENV = "DINGTALK_WEBHOOK"
logger = logging.getLogger("intelhub.push.dingtalk")


def send(title: str, markdown: str, url: str | None = None, timeout: int = 15) -> bool:
    """发送钉钉 markdown 推送；webhook 从环境变量读取，成功返回 True。"""
    webhook = os.environ.get(WEBHOOK_ENV, "")
    if not webhook:
        logger.warning("钉钉未配置环境变量 %s，跳过推送", WEBHOOK_ENV)
        return False
    text = markdown if url is None else f"{markdown}\n\n{url}"
    payload = {
        "msgtype": "markdown",
        "markdown": {"title": title, "text": text},
    }
    try:
        resp = requests.post(webhook, json=payload, timeout=timeout)
        data = resp.json()
    except requests.RequestException as exc:
        logger.error("钉钉请求失败：%s", exc)
        return False
    except ValueError as exc:
        logger.error("钉钉响应不是合法 JSON：%s", exc)
        return False
    if data.get("errcode") == 0:
        return True
    logger.error("钉钉返回失败 errcode=%s errmsg=%s", data.get("errcode"), data.get("errmsg"))
    return False
