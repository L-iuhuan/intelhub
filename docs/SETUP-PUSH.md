# 推送通道 5 分钟接入指南

系统已就绪三个手机推送通道（**均未配置 token 时自动跳过，不影响运行**）。任选其一，把对应的 token/webhook 配好后，下一轮推送自动生效，无需改代码。

## 方式一：PushPlus（推荐，推到微信）

1. 手机微信扫码登录 <https://www.pushplus.plus/>
2. 「一对一推送」页面复制你的 **token**
3. 本机（项目根目录）创建 `.env` 文件，写入一行：
   ```
   ZHIPU_API_KEY=（可选，留空会自动读本机 opencode 凭据）
   PUSHPLUS_TOKEN=你的token
   ```
4. 云端推送：GitHub 仓库 → Settings → Secrets and variables → Actions → 新增 secret `PUSHPLUS_TOKEN`

每天 07:30 / 12:30 / 17:30（北京时间）会收到微信服务号消息：当天精选 6 条 + 评分 + 完整报告链接。

## 方式二：钉钉机器人

1. 钉钉建一个群（只有你也行）→ 群设置 → 智能群助手 → 添加「自定义」机器人
2. 安全设置勾「自定义关键词」，填 `情报`（推送标题含"情报速递"即可通过）
3. 复制 Webhook 地址，写入 `.env`：`DINGTALK_WEBHOOK=webhook地址`（云端则设 secret）

## 方式三：飞书机器人

1. 飞书群 → 设置 → 群机器人 → 添加「Custom Bot」
2. 复制 Webhook，写入 `.env`：`FEISHU_WEBHOOK=webhook地址`（云端则设 secret）

## 优先级说明

多通道同时配置时全部都会发送。只想用一个就只配一个。

## 烧额度说明（12/16 上午 10 点后）

`config.yaml` 的 `burn` 段控制集中消耗模式：`enabled: true` + `until: 2026-12-16T09:30` 表示本地循环跑到 09:30 自动停。之后改成 `enabled: false` 即恢复常规节奏（云端 Actions 每天三次）。
