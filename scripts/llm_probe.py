"""LLM 端点连通性探针：读本地凭据调用 chat/completions，只打印响应与用量，不回显 key。"""

import json
import pathlib
import sys
import urllib.request

BASE_URL = "https://open.bigmodel.cn/api/coding/paas/v4"


def load_key() -> str:
    env_key = ""  # 环境变量优先
    import os
    env_key = os.environ.get("ZHIPU_API_KEY", "")
    if env_key:
        return env_key
    auth = json.loads(
        pathlib.Path.home().joinpath(".local/share/opencode/auth.json").read_text(encoding="utf-8")
    )
    return auth["zhipuai-coding-plan"]["key"]


def main() -> int:
    payload = {
        "model": "glm-5.3",
        "messages": [{"role": "user", "content": "回复两个字：正常"}],
        "max_tokens": 512,
    }
    req = urllib.request.Request(
        BASE_URL + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {load_key()}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # 探针脚本允许宽捕获并完整报告
        print(f"调用失败: {exc!r}")
        return 1
    content = body["choices"][0]["message"]["content"]
    usage = body.get("usage", {})
    print(f"content: {content!r}")
    print(f"usage: {json.dumps(usage, ensure_ascii=False)}")
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
