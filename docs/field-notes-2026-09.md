# 实测记录：Windows 环境下招聘者链路的坑与修复（2026-09）

> 来源：2026-09-01/02 在 Windows 10 + Python 3.14 + v1.19.1 + CDP Chrome（专用
> Profile）上对招聘者全链路（登录 / reply / request-resume / exchange / 附件简历）
> 的实机验证。前 4 项已在本仓库修复（见 CHANGELOG「Unreleased → Fixed」），
> 其余为使用约定或环境注意事项，供二次安装与排障参考。

## 已修复（代码级）

### 1. `hr reply` 假失败 → 重复触达风险（最高优先级）

- **症状**：`send_message_by_friend` 返回
  `no confirmed chat websocket send detected`，但消息**已实际送达**（服务端历史
  可见）。调用方按错误重试 → 候选人收到重复消息，且消息不可撤回。
- **根因**：页面动作（`geekClick` → `sendText`）成功后，CLI 仅靠 3s WS 监听窗口
  匹配发送帧确认成功；监听窗口漏帧时误判为失败。实测一次批量回复中 8 条消息
  4 条报此错、其中全部实际送达。
- **修复**：新增 `_verify_sent_via_history()` 读后验证——WS 帧未匹配时回读
  `chat_history`（最多 3 次轮询、间隔 1s），历史中找到消息文本即返回成功
  （`zpData.verified_via = "history"`）；仍找不到才报失败，并在失败 `zpData`
  中附 `history_verified: false` 证据。`exchange_request_by_friend` 同样接入。
- **调用方守则**：即便命令仍报错，重试前必须先用 `hr chatmsg <friend_id>`
  按消息内容计数核验，存在即不重发。

### 2. `hr request-resume` 报 `ExchangeResume confirm button not found`

- **症状**：`exchange_request_by_friend(type=4)` 页面组件已找到、
  `handleExChange()` 已执行，但确认按钮单次查找失败。
- **根因**：确认弹层渲染晚于固定 `preConfirmUiWaitMs`；且原选择器只覆盖
  `.exchange-tooltip / .popover / .ui-dialog` 三类容器。
- **修复**：`clickPrimaryConfirm` 改为 4s 轮询重试；容器扩展
  `el-popover / el-dialog / el-message-box / [class*=popper|dialog|modal|tooltip]`；
  确认词增加「确认 / 同意」。

### 3. `RECRUITER_CHAT_TAB_REQUIRED` 中断批量操作

- **症状**：CDP Chrome 里没有沟通页标签时，`reply` 等写操作直接抛错。
- **修复**：`_pick_chat_target_ws` 未命中时先通过 CDP `/json/new`（PUT，
  回落 GET）自动打开 `https://www.zhipin.com/web/chat/index`（**仅导航，无任何
  点击/输入**），等待 5s 重新枚举；仍失败才抛原异常（错误信息附自动重试说明）。

### 4. （随 #1 附带）失败信封缺送达证据

- 失败返回的 `zpData` 现在携带 `history_verified` / `history_note`，调用方可
  直接区分「确认未送达」与「无法确认」。

## 使用约定 / 环境注意（非代码缺陷）

| # | 事项 | 说明 |
|---|---|---|
| 5 | **安全验证页长期挂起** | 网页端高频写操作会触发 `verify.html?code=36`（"账号可能存在异常访问行为"）并在 CDP 下长期不消失。自动化每轮开工应先检查 `verify.html` 或 URL 带 `_security_check` 的标签，存在即停止本轮并转人工，**绝不自动重试**。预防：写操作放慢（每轮 ≤3 个、动作间隔 ≥5s）。 |
| 6 | **消息方向判断** | `chat_history` 消息的 `received` 字段不可靠（我方消息也可能为 `true`）；判断我方已发用消息文本匹配或 `flag == 65537`。 |
| 7 | **全局参数位置** | Click 全局参数必须在子命令前：`boss --json --cdp-url <url> --role recruiter hr reply ...`，放后面报 `No such option`。 |
| 8 | **Windows 临时文件** | Git Bash 的 `/tmp` 对 Windows 原生 Python 不可见（`FileNotFoundError`）；临时文件写工作目录。 |
| 9 | **PowerShell 5.1 编码** | 无 BOM UTF-8 中文 `.ps1` 会被按 ANSI 解析导致语法错乱；脚本消息串用纯 ASCII 或存为带 BOM。 |
| 10 | **搜索列表非确定性** | 网页端候选人列表每次刷新重排、同姓氏重复。定位特定候选人需「姓氏 + 年龄 + 学历 + 独有特征词（公司/项目/技能）」四重校验，防同名误操作。 |

## 通道选择速查（实测）

| 动作 | 通道 | 费用 |
|---|---|---|
| 查 JD / 搜索 / 在线简历 / 沟通记录 | CLI（httpx 只读） | 免费 |
| 收藏候选人 | 网页 UI（搜索页卡片 → 详情 → 收藏） | 免费 |
| 搜索页「联系Ta」 | 网页 UI | **付费**（搜索畅聊卡，与 VIP 两套权益；勿自动化） |
| 推荐流「打招呼」 | 网页 UI | VIP 免费额度（成功标志：按钮变「继续沟通」） |
| 已建会话后回复 / 求附件简历 | CLI（`hr reply` / `hr request-resume`） | 免费 |
| 附件简历下载 | 同意 bizType=14 弹窗后，从消息 `hyperLink.extraJson` 解析 `resumePreviewH5Url` → `url` → `name` 直链，带浏览器 cookie 请求（校验 `%PDF` 头） | 免费 |
