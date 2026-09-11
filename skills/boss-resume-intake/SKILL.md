---
name: boss-resume-intake
description: BOSS 直聘「附件简历接收巡检」工作流：盘点沟通会话 → 对新候选人发索要话术 → 收到附件弹窗点「同意」→ 下载 PDF → 评估打分 →（可选）拟答复。当用户说"巡检简历 / 收简历 / 接收简历并评估 / 简历巡检"或需批量收集附件简历时应用。含触达与接收动作，批量执行前需用户授权。
---

# BOSS 附件简历接收巡检（索要 → 同意 → 下载 → 评估 → 答复）

**版本 1.0.0**

执行前必须先加载并遵守 `boss-agent-cli-ops`（环境、安全红线、通用约定、宿主能力对照）。
本 SOP 只写与其他流程的差异部分。

> **本流程含触达动作。** 批量索要开始前需用户明确授权：目标份数 `GOAL`、截止时间
> `DEADLINE`、是否答复及答复口径。

## 参数

- `GOAL`：目标份数；`DEADLINE`：截止时间。
- 硬过滤：由任务指定，跟当前 JD 走（口径见 ops「硬过滤条件口径」）。
- 索要话术（唯一，不加多余内容）：`您好，方便发一份完整简历（附件）吗？谢谢`
- 进度文件：`~/.boss-agent/resume_goal_<日期>.json`，字段
  `count_new` / `received_new`（姓名 = 分数）/ `done_fids` / `requested_pending`（已索待回）/
  `excluded_fids`（不触达名单）/ `consent_pending_fids`。
- 简历保存：`~/.boss-agent/collected_resumes/` + 工作目录各一份。
  留存约定见 ops「候选人数据留存」——任务结束时汇报位置并提示清理方式。

## 步骤

### 1. 前置体检

执行 ops 的**前置体检四连**。风控页出现即本轮中止转人工，不碰任何东西。

### 2. 盘点会话

`hr chat` 按 label 0 / 1 / 2（含 `--page 2`）拉取全部会话，
找出不在 `done_fids` / `requested_pending` / `excluded_fids` 中的新 friend_id。

### 3. 硬条件核验

对新会话 `hr chatmsg <fid>` 取简历卡字段（`body.resume` 下的学历、年限等）核验。
不符合 JD 硬条件者写入 `excluded_fids`，**不发消息、不评估、不处理其附件**。

### 4. 索要（对通过核验且未索要过的）

```bash
boss --role recruiter hr reply <fid> "您好，方便发一份完整简历（附件）吗？谢谢"
```

- **防重复铁律**（见 ops）：发送后即使命令报错，也必须 `hr chatmsg` 按话术内容计数核验，
  ≥ 1 条即视为已发，**严禁重发**。
- 写入 `requested_pending`。

### 5. 接收（轮询附件弹窗）

- 检查所有会话是否出现 `bizType=14` 且 `dialog.operated != true` 的附件请求。
- **浏览器必须已停在沟通页**，自动化不做页面导航：

```python
from boss_agent_cli.automation.boss_browser import SURFACE_CHAT, attach_recruiter_surface

session = attach_recruiter_surface(cdp_url="http://127.0.0.1:9222", surface=SURFACE_CHAT)
report = session.health_report()
if not report.ok:
    raise SystemExit(report.reason)
```

- 逐会话：`session.human_click(列表条目)` → `session.human_click(同意按钮, kind="write")`
  （多个同名按钮时取最后一个可见且文本恰为「同意」者，选择器见
  `session.selectors.consent_button`）→ 确认待同意计数减少。
- **一律用 `human_click`**：内部已含 `guard()`、节律等待、指针轨迹。同意是写动作，用
  `write` 档。不要自己 sleep。
- **每轮写操作总数 ≤ 3**，一次一个会话。

### 6. 下载

- 同意后从 `hr chatmsg` 消息 `body.hyperLink.extraJson` 解析：
  `resumePreviewH5Url`（`bosszp://` 深链）→ 其 query 的 `url` 参数（预览页 URL）→
  再解析该 URL query 的 `name` 参数 = PDF 直链。
- 用带浏览器 cookie 的请求获取直链（`ctx.request.get(...)`），校验文件头为 `%PDF`，
  存为 `姓名_简历.pdf`（两个目录各一份）。
- 消息入库有秒级延迟，直链未出现时轮询（间隔 ≥ 15 秒，≤ 12 次）。

### 7. 评估

- 按 ops「宿主能力对照」调用当前宿主的 **PDF 文本提取**能力取正文。
- 按 JD 维度评分 x/100 + 3 条优点 + 2-3 条风险 + 面试追问清单。
- 更新进度文件：`count_new` +1、`received_new`、`done_fids`。

### 8. 答复（可选，需用户确认口径）

- 高分者：约面或定制跟进话术；低分者：婉拒或静默（由用户决定）。
- 所有答复话术**拟稿后逐次确认再发**，发送走 `hr reply` 并遵守防重复铁律。

### 9. 收尾

输出本轮简报：新增 x 份（累计 N / GOAL）、待回复名单、异常（风控 / 未送达）、
简历留存位置与清理方式。达到 `GOAL` 或过 `DEADLINE` → 写最终汇总并停止。

## 定时巡检模式（用户要求"挂自动巡检"时）

- 无人值守时没人能手动点开沟通页，这是**唯一**可以传
  `attach_recruiter_surface(..., allow_open=True)` 的场景 —— 它仍在用户已有的
  context 内新开页签（共享登录 Cookie），不会新建 context。有人值守时不要用。
- 定时任务 payload 要点：引用本 SOP + `boss-agent-cli-ops`；读进度文件增量执行；
  每轮写操作 ≤ 3、间隔 ≥ 5 秒；每轮每人最多 1 条消息；风控页出现即中止并在日志写
  「需人工验证」；满额或过截止自动禁用任务。
- 风控页长期挂起时任务会连续中止 —— 这是预期行为，日志会持续提示人工验证，
  **不要为了推进而绕过**。

## 验证

① 体检四连通过；② `health_report().ok` 为真；③ 新会话全部核验（无硬条件不符者被触达）；④ 每个索要话术计数 = 1；
⑤ 附件同意有 toast 或计数断言；⑥ PDF `%PDF` 头校验通过；⑦ 评估覆盖每份新简历；
⑧ 简历留存位置已告知用户；⑨ 全程零付费、无风控触发。
