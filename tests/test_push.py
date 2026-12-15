"""推送模块测试：全部 mock requests.post，禁止真实网络请求。"""

import sys
from pathlib import Path

import requests
from _pytest.monkeypatch import MonkeyPatch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.push import console, dingtalk, feishu, pushplus  # noqa: E402
from src.push import send_all  # noqa: E402


class FakeResponse:
    """伪造 requests 响应对象，仅实现 json()。"""

    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def json(self) -> dict:
        return self._payload


def install_fake_post(monkeypatch: MonkeyPatch,
                      response: dict | Exception) -> list[dict]:
    """替换 requests.post 并记录调用参数；response 是异常时抛出。"""
    calls: list[dict] = []

    def fake_post(url: str, json: dict | None = None, timeout: int = 0,
                  **_: object) -> FakeResponse:
        calls.append({"url": url, "json": json, "timeout": timeout})
        if isinstance(response, Exception):
            raise response
        return FakeResponse(response)

    monkeypatch.setattr(requests, "post", fake_post)
    return calls


def test_pushplus_success(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv(pushplus.TOKEN_ENV, "fake-token")
    calls = install_fake_post(monkeypatch, {"code": 200, "msg": "ok"})
    assert pushplus.send("标题", "正文", "https://example.com") is True
    assert calls[0]["url"] == pushplus.PUSHPLUS_URL
    assert calls[0]["json"]["token"] == "fake-token"
    assert calls[0]["json"]["template"] == "markdown"


def test_pushplus_api_rejects(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv(pushplus.TOKEN_ENV, "fake-token")
    install_fake_post(monkeypatch, {"code": 500, "msg": "fail"})
    assert pushplus.send("标题", "正文") is False


def test_pushplus_request_exception(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv(pushplus.TOKEN_ENV, "fake-token")
    install_fake_post(monkeypatch, requests.RequestException("网络错误"))
    assert pushplus.send("标题", "正文") is False


def test_pushplus_missing_token(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.delenv(pushplus.TOKEN_ENV, raising=False)
    calls = install_fake_post(monkeypatch, {"code": 200})
    assert pushplus.send("标题", "正文") is False
    assert calls == []


def test_dingtalk_errcode_nonzero(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv(dingtalk.WEBHOOK_ENV, "https://oapi.dingtalk.com/fake")
    calls = install_fake_post(monkeypatch, {"errcode": 310000, "errmsg": "sign not match"})
    assert dingtalk.send("标题", "正文", "https://example.com") is False
    assert calls[0]["json"]["msgtype"] == "markdown"
    assert calls[0]["json"]["markdown"]["text"].endswith("https://example.com")


def test_feishu_success(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv(feishu.WEBHOOK_ENV, "https://open.feishu.cn/fake")
    calls = install_fake_post(monkeypatch, {"code": 0})
    assert feishu.send("标题", "正文", "https://example.com") is True
    assert calls[0]["json"]["msg_type"] == "text"
    assert "https://example.com" in calls[0]["json"]["content"]["text"]


def test_send_all_skips_unconfigured(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    for env in (pushplus.TOKEN_ENV, dingtalk.WEBHOOK_ENV, feishu.WEBHOOK_ENV):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setattr(console, "LOG_PATH", tmp_path / "push_log.txt")
    push_cfg = {"pushplus_token_env": pushplus.TOKEN_ENV}
    results = send_all(push_cfg, "标题", "正文", None)
    assert set(results) == {"console"}
    assert results["console"] is True


def test_send_all_all_channels(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(pushplus.TOKEN_ENV, "t")
    monkeypatch.setenv(dingtalk.WEBHOOK_ENV, "https://oapi.dingtalk.com/fake")
    monkeypatch.setenv(feishu.WEBHOOK_ENV, "https://open.feishu.cn/fake")
    install_fake_post(monkeypatch, {"code": 200, "errcode": 0, "StatusCode": 0})
    monkeypatch.setattr(console, "LOG_PATH", tmp_path / "push_log.txt")
    results = send_all({}, "标题", "正文", "https://example.com")
    assert results == {"pushplus": True, "dingtalk": True, "feishu": True, "console": True}


def test_console_writes_log(monkeypatch: MonkeyPatch, tmp_path: Path) -> None:
    log_path = tmp_path / "push_log.txt"
    monkeypatch.setattr(console, "LOG_PATH", log_path)
    assert console.send("标题", "正文", "https://example.com") is True
    text = log_path.read_text(encoding="utf-8")
    assert "标题" in text
    assert "正文" in text
    assert "https://example.com" in text
    assert text.startswith("[")  # 行首含 [时间戳]
