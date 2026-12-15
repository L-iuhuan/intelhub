# intelhub — 自我迭代的个人情报中心

> 数据流：sources 采集 → dedup 去重 → analyze(LLM 批量分析) → report(HTML) → push(多通道)；
> editor 定期复盘内容质量并自动调优配置（自迭代）；burn 模式用于集中消耗额度。

## 环境事实（agent 必读，否则会犯无法自我恢复的错）

- Windows 11 家机（用户 17986），外网直连，GitHub/pip/npm 直达。
- Python 3.13.9。PowerShell 5.1 GBK：改含中文的文件一律用 write/edit 工具；控制台中文乱码是显示问题不是数据问题。
- 智谱 API：`https://open.bigmodel.cn/api/coding/paas/v4`（OpenAI 兼容 chat/completions）。
  - **API key 获取方式**：读 `~/.local/share/opencode/auth.json` 的 `zhipuai-coding-plan.key` 字段，或环境变量 `ZHIPU_API_KEY` / `.env` 文件。
  - 禁止把 key 写进任何源码、config.yaml、文档或 git 提交；只允许 .env（已 gitignore）与 GitHub Actions secrets。
  - glm-5.x 系列上下文 1M、输出上限 131072，适合大批量分析。
- **报错/踩坑/换方案/技术选型前，先查经验库（硬约束）**：
  `python -X utf8 "$env:USERPROFILE\.config\opencode\skills\experience-distill\scripts\consult.py" <关键词>`
  查不到再动手；踩了已入库的坑算 agent 失职。
- 代码铁律：全类型注解（禁 Any、禁 Optional，用 `X | None`）；禁宽 catch/空 catch，catch 具体异常；函数体 ≤50 行、逻辑文件 ≤250 行纯代码；错误信息中文；HTTP 用 requests，不引入 openai SDK。
- 提交纪律：commit message 用"类型: 中文描述"（feat/fix/docs/chore）。`.env`、`data/raw/` 永不进 git；`docs/data/`（仅去重 ID 与统计，无正文无 key）允许提交用于跨运行状态。
- 测试：`python -m pytest tests -q` 全绿才算收工；改动后立即跑。
