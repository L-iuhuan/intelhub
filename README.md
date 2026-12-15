# intelhub — 自我迭代的个人情报中心

> 采集多源信息（RSS / GitHub Trending / Hacker News）→ GLM 批量分析与评分 → 生成手机友好的 HTML 日报 → 推送（PushPlus/钉钉/飞书）。
> 内置自迭代：编辑器复盘每期选题质量，自动微调兴趣画像权重与关键词（幅度受限、可回滚）。

## 快速开始

```bash
# 本地运行（需要 Python 3.10+）
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
set ZHIPU_API_KEY=你的智谱key     # 或留空自动读 ~/.local/share/opencode/auth.json
python run.py run                  # 单轮：采集→分析→报告→推送
python run.py burn                 # 烧额度循环（到 config.burn.until 自动停）
python run.py editor               # 自迭代调优
python run.py usage                # 查看 token 用量统计
```

## 配置

- `config.yaml`：信息源、兴趣画像、LLM、推送、烧额度参数。
- 推送 token 走环境变量：`PUSHPLUS_TOKEN` / `DINGTALK_WEBHOOK` / `FEISHU_WEBHOOK`（未配置的通道自动跳过）。
- API key 只从环境变量或 `.env` 读取，永不入库。

## 部署（GitHub Actions）

fork 或自建后，在仓库 Settings → Secrets 添加 `ZHIPU_API_KEY`，开启 Pages（main 分支 `/docs`）。
Actions 每天 07:30 / 12:30 / 17:30（北京时间）自动运行，报告发布在 Pages 首页。

## 目录速览

- `src/sources/` 采集器 · `src/analyze.py` LLM 批量分析 · `src/deep.py` 深度主题报告
- `src/report.py` HTML 报告 · `src/push/` 多通道推送 · `src/editor.py` 自迭代调优
- `docs/` GitHub Pages 根（报告与状态镜像）

## 免责声明

信息由 AI 自动聚合生成，仅供参考，不构成任何投资建议。
