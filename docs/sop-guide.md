# BOSS 招聘 SOP 总说明

> 本仓库把 BOSS 直聘招聘者侧的实战工作流沉淀成 4 个 Agent Skill，覆盖
> 「找人 → 筛选 → 触达 → 收简历 → 答复」全漏斗。Skill 随代码分发，clone 即得。

## 仓库内的相关资产

```
skills/
├── README.md                          ← 安装、宿主适配、平台支持
├── boss-assistant/SKILL.md            ← 「Boss 专用助手」总入口：安装 + 登录 + 安全红线 + 通用约定
├── boss-candidate-screening/SKILL.md  ← SOP①：搜索 → 评估 → 收藏（零触达）
├── boss-recommend-greet/SKILL.md      ← SOP②：推荐流 → 评估 → 达阈值打招呼
└── boss-resume-intake/SKILL.md        ← SOP③：附件简历巡检 → 下载 → 评估 → 答复

scripts/
├── install_skills.py                  ← 把 skills/ 分发到各 AI 宿主
└── launch_boss_browser.py             ← 启动 CDP 调试浏览器（跨平台）

src/boss_agent_cli/automation/
├── boss_browser.py                    ← UI 动作代码层：只复用不导航、风控检测、节流滚动
└── boss_selectors.py                  ← 选择器外置，页面改版只改这里

docs/
├── sop-guide.md                       ← 本文档
└── field-notes-2026-09.md             ← 10 项实测记录与已合入的修复说明
```

## 安装

一句话交给 AI 助手即可，它会按 `boss-assistant` 的一站式流程逐步执行，
每步验证通过再进行下一步：

> **「帮我安装下这个仓库并配置初始化约束」**

```
环境探测 → 装 uv / CLI → 装 chromium 内核 → 部署 4 个 Skill → 起调试浏览器
→ 【你登录 + 切招聘者身份，唯一人工步骤】→ 三连验证 → 收尾报告
```

手动安装 Skill、以及打包上传到第三方技能平台（压缩包需为「根目录/SKILL.md」恰好一层，
用 `python scripts/install_skills.py --package <目录>` 生成）见 [skills/README.md](../skills/README.md)。仓库版 CLI 含
`docs/field-notes-2026-09.md` 记录的 4 项实测修复（读后验证仲裁假失败、确认弹层轮询、
自动打开沟通页、失败信封证据），装法：

```bash
python -m uv tool install --force .   # 在仓库根目录执行
boss --version
```

注意 `uv tool upgrade boss-agent-cli` 会用 PyPI 版覆盖仓库版；恢复方式是回到仓库根目录
重新执行上面这条命令。

## 三条 SOP 一览

| | ① 搜索 + 收藏 | ② 推荐流 + 打招呼 | ③ 简历巡检 |
|---|---|---|---|
| **触发语** | 「按工作流搜 N 个人收藏出报告」 | 「看下推荐牛人，85 分的打招呼」 | 「巡检简历 / 收简历并评估」 |
| **候选源** | 人才库关键词搜索（API） | 推荐牛人信息流（UI 滚动抓取） | 主动投递 / 已建会话者 |
| **评估依据** | 在线简历（`hr resume`，需 securityId） | 推荐卡片文本（无 securityId，卡片即证据） | 附件简历 PDF（宿主的 PDF 提取能力） |
| **核心动作** | UI 免费收藏（四重校验防误操作） | 点「打招呼」（VIP 免费额度） | 索要话术 → 点同意 → 下载 PDF |
| **触达？** | ❌ 零触达零付费 | ✅ 执行前需授权 | ✅ 批量前需授权份数 / 截止 / 答复口径 |
| **产物** | Markdown（可选 PDF）筛选报告 | 会话清单 + 打招呼名单 | 简历 PDF 库 + 评估 + 进度文件 |
| **可定时** | — | — | ✅ 含定时巡检规则 |

## 通用约定（三条 SOP 共享，完整版见 boss-assistant）

1. **前置体检四连**：CDP 存活 → 登录态 → 招聘者身份 → 风控页三查
   （`verify.html` / `_security_check` 出现即停手转人工）。
2. **硬过滤跟 JD 走**：学历、年限、行业等由任务指定，不写死在 SOP 里；
   **性别、年龄、婚育等歧视性条件不作为默认过滤项**，仅在用户显式提出且有合规依据时执行。
3. **防风控节奏**：每轮写操作 ≤ 3、动作间隔 ≥ 5 秒（推荐流打招呼 ≥ 8 秒、单轮 ≤ 5 个）；
   抓取有上限，不为"抓全"翻完整个列表。
4. **UI 动作走 `boss_browser`**：只复用用户已打开的页签（不自动导航——冷启动会触发
   鉴权握手导致掉线）、动作前后检风控、滚动节流且随机。不要手写 patchright。
5. **防重复铁律**：`hr reply` 发送后即使命令报错也要按消息内容计数核验，存在即不重发
   （平台消息不可撤回）。
6. **付费红线**：搜索页「联系Ta」是付费畅聊卡，绝不触碰绝不代付；
   免费通道 = 收藏 / 推荐流打招呼 / 已建会话的 `reply`。
7. **数据留存**：候选人简历按最小必要收集，任务结束汇报留存位置，
   可用 `boss clean --privacy` 清理。

## 遇到问题时

- **命令报错 / 行为异常** → [docs/field-notes-2026-09.md](field-notes-2026-09.md)（症状对照表）
- **CLI 通用排障** → [docs/troubleshooting.md](troubleshooting.md)
- **Cookie / CDP / patchright / 请求频率 / 接口漂移** → [docs/platform-risk.md](platform-risk.md)
- **重装环境** → `boss-assistant` 的一站式安装流程
