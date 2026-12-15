"""诊断：单批 analyze 调用，输出 finish_reason / usage / 响应长度。"""

import json
import pathlib
import sys
import time

import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import load_config, resolve_api_key  # noqa: E402

BASE = "https://open.bigmodel.cn/api/coding/paas/v4"

SYSTEM = "你是内容编辑，对条目做批量评分。输出严格 JSON。"
USER = """## 待分析条目（12 条）
""" + json.dumps(
    [
        {
            "id": f"a{i}",
            "title": f"测试条目{i}号：AI与半导体行业进展与市场影响分析报告",
            "summary": (
                "据报道，该领域近期取得显著进展。受人工智能需求持续增长带动，产业链上下游企业加快布局，"
                "相关产品出货量环比提升明显。分析人士指出，随着先进制程产能逐步释放与新兴应用场景落地，"
                "行业景气度有望延续。同时，市场也关注供应链波动风险与地缘政策变化带来的不确定性，"
                "多家机构预计下季度业绩表现将好于此前预期。测试内容用于模拟真实摘要长度行为。"
            ),
        }
        for i in range(12)
    ],
    ensure_ascii=False,
) + """

对每条输出 {"id","title_zh","summary_zh","relevance","importance","novelty_score"}，summary_zh 为 80-150 字中文摘要。最终 {"items": [...]}"""


def main() -> int:
    cfg = load_config()
    key = resolve_api_key()
    payload = {
        "model": cfg["llm"]["model"],
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": USER}],
        "temperature": 0.3,
        "max_tokens": 16384,
        "thinking": {"type": "disabled"},
    }
    t0 = time.time()
    resp = requests.post(BASE + "/chat/completions", json=payload,
                         headers={"Authorization": f"Bearer {key}"}, timeout=240)
    body = resp.json()
    choice = body["choices"][0]
    content = choice.get("message", {}).get("content") or ""
    print("finish_reason:", choice.get("finish_reason"))
    print("usage:", json.dumps(body.get("usage", {}), ensure_ascii=False))
    print("seconds:", round(time.time() - t0, 1))
    print("content_len:", len(content))
    print("content_tail:", repr(content[-120:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
