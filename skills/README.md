# 招聘 SOP Agent Skill

本目录随仓库分发 4 个 Agent Skill，把 BOSS 直聘招聘者侧的实战流程固化成可复用的 SOP。
入口是 **「Boss 专用助手」**（`boss-assistant`）—— 装好后对 AI 说「用 Boss 专用助手」
即可；它负责环境与安全边界，再按任务转到三条业务 SOP。
`skills/<名称>/SKILL.md` 是唯一真源，各 AI 宿主的副本由 `scripts/install_skills.py` 分发。

## 四个 Skill

| Skill | 层次 | 职责 | 含触达动作 |
|---|---|---|:--:|
| [`boss-assistant`](boss-assistant/SKILL.md)<br>**Boss 专用助手** | 总入口 / 环境层 | 安装、登录、CDP、安全红线，以及三条 SOP 共享的通用约定 | — |
| [`boss-candidate-screening`](boss-candidate-screening/SKILL.md) | SOP ① | 关键词搜索 → 评估打分 → UI 免费收藏 → 报告 | ❌ 零触达零付费 |
| [`boss-recommend-greet`](boss-recommend-greet/SKILL.md) | SOP ② | 推荐流滚动抓取 → 卡片评估 → 达阈值打招呼 | ✅ 需授权 |
| [`boss-resume-intake`](boss-resume-intake/SKILL.md) | SOP ③ | 会话巡检 → 索要简历 → 同意 → 下载 PDF → 评估 → 答复 | ✅ 需授权 |

三条业务 SOP 都以 `boss-assistant` 为前置：前置体检、硬过滤口径、防风控节奏、
防重复铁律、付费边界、数据留存这些共享约定只写在 ops 里，SOP 只写各自的差异。

**触发语**：

| SOP | 说给 AI 的话 |
|---|---|
| ① 搜索 + 收藏 | 「按招聘工作流搜 N 个人，收藏并出报告」 |
| ② 推荐流 + 打招呼 | 「看下推荐牛人，85 分以上的打招呼」 |
| ③ 简历巡检 | 「巡检简历 / 收简历并评估」 |

## 安装

```bash
python scripts/install_skills.py --list      # 先看本机探测到哪些宿主
python scripts/install_skills.py             # 部署到探测到的全部宿主
```

支持的宿主与安装位置：

| 宿主 | 位置 | 说明 |
|---|---|---|
| Claude Code | `~/.claude/skills/`，或 `--project <目录>` 装到 `.claude/skills/` | 原样复制 SKILL.md |
| 千问办公 | `~/.qwenworkcn/skills/` | 原样复制；也可压成 `.skill`（zip 改后缀）在对话里保存 |
| Codex / OpenCode | `~/.agents/skills/` | 原样复制 |
| Cursor | `--project <目录>` → `.cursor/rules/*.mdc` | Cursor 不读 SKILL.md，脚本会转成 `.mdc` 规则 |

常用参数：`--host <key>` 只装单个宿主、`--all` 连未探测到的也建目录、`--dry-run` 只打印路径。

### 打包上传（第三方技能平台）

平台通常要求压缩包内是 **`根目录/SKILL.md`——恰好一层**，自己压很容易错层级：

```bash
python scripts/install_skills.py --package dist/skills                    # 出 .zip
python scripts/install_skills.py --package dist/skills --package-suffix .skill
```

每个 skill 打一个包，自动剔除 macOS 的 `.DS_Store` / `__MACOSX`（有的校验器会把
`__MACOSX` 当成第二个根目录而判不合格），打完逐个校验结构并打印结果。

**入口包会随包携带依赖文件**，否则只有 SKILL.md 的包起不了调试浏览器、也查不了排障记录：

```
boss-assistant/
├── SKILL.md
├── scripts/launch_boss_browser.py        ← 起 CDP 调试浏览器
└── reference/field-notes-2026-09.md      ← 10 项实测记录与排障索引
```

所以**只上传技能包也能用**：装 PyPI 版 CLI → 用包内脚本起浏览器 → 登录 → 干活。
只有两种情况才需要 clone 仓库：要装含实测修复的仓库版 CLI，或页面改版后要改
`boss_selectors.py` 里的选择器。三条业务 SOP 不携带额外文件——它们调用的
`boss_agent_cli.automation.boss_browser` 在 CLI 的 wheel 里，装完就有。

手工压的话注意这两种常见错法：

| 做法 | 包内路径 | 结果 |
|---|---|---|
| 在仓库根压 `skills/boss-assistant` | `skills/boss-assistant/SKILL.md` | ✗ 深一层 |
| 进入目录压里面的内容 | `SKILL.md` | ✗ 少一层 |
| 进入 `skills/` 再压 `boss-assistant` | `boss-assistant/SKILL.md` | ✓ |

其他宿主：直接把 `SKILL.md` 的内容放进该工具的规则 / 技能目录即可，流程本身与平台无关。

## UI 动作由代码层承担

SOP 里的浏览器动作**不由 AI 现写 patchright**，统一走
`src/boss_agent_cli/automation/boss_browser.py`：

| 模块 | 职责 |
|---|---|
| `boss_browser.py` | 挂载会话（只复用用户已开的页签，不导航）、风控/掉线检测、节流随机滚动 |
| `boss_selectors.py` | 选择器外置：页面改版只改这一个文件，开工前 `health_report()` 提前报红 |

三条固化下来的规则（自己写 patchright 极易漏掉，且漏掉就掉线）：

1. **只复用，不导航** —— `new_context()` 不共享 Cookie，`page.goto()` 是整页冷启动会
   触发完整鉴权握手。实测手动点侧边栏正常、自动导航掉线，所以默认要求**用户先手动
   打开目标页**，自动化只挂上去干活
2. **动作前后 `guard()`** —— 命中风控页或掉线立刻抛异常停手，不给继续跑的机会
3. **抓取有上限、滚动不匀速** —— 一次拉全量推荐池是采集行为，匀速定距滚动是自动化特征

## 平台支持

| 项目 | Windows | macOS | Linux |
|---|:--:|:--:|:--:|
| `boss` CLI 本体 | ✅ | ✅ | ✅ |
| `scripts/launch_boss_browser.py` | ✅ | ✅ | ✅ |
| `scripts/install_skills.py` | ✅ | ✅ | ✅ |
| SOP 中的浏览器自动化（patchright + CDP） | ✅ | ✅ | ✅ |

路径一律用 `~/.boss-agent/`（Windows PowerShell 下等价写法 `$env:USERPROFILE\.boss-agent\`）。
uv 工具目录不写死，用 `uv tool dir` 的输出定位。

**实测覆盖度说明**：`docs/field-notes-2026-09.md` 的 10 项记录来自 Windows 10 +
Python 3.14 的实机验证。macOS / Linux 上 CLI 与脚本逻辑相同，但招聘者链路的
UI 选择器与风控行为未做等量实测，首次在非 Windows 环境跑 SOP 时请留意断言失败并回报。

## 前提条件

1. 已安装 `boss` CLI 并装好浏览器内核（见 `boss-assistant` 的一站式安装流程）。
2. 调试浏览器已启动且 CDP 就绪：`curl http://127.0.0.1:9222/json/version`。
3. 已登录 BOSS 且切换到**招聘者身份**：`boss --role recruiter hr jobs list` 能列出职位。

## 使用边界

- 默认只读。发消息、同意附件、上下架职位、改配置等写动作逐次获得用户明确授权。
- **不得设置歧视性筛选条件**：性别、年龄、民族、婚育状况等不作为默认过滤项；
  《妇女权益保障法》《网络招聘服务管理规定》与平台规则均禁止歧视性招聘限制。
- 绝不触碰付费入口（搜索页「联系Ta」的畅聊卡收银台），绝不绕验证码或风控。
- 出现验证页（`verify.html` / URL 带 `_security_check`）立即停手转人工。
- 候选人简历等个人信息只按当前招聘任务的最小必要收集，任务结束后向用户汇报留存位置，
  可用 `boss clean --privacy` 清理。

## 相关文档

- [docs/sop-guide.md](../docs/sop-guide.md) —— SOP 总说明与三条流程对比
- [docs/field-notes-2026-09.md](../docs/field-notes-2026-09.md) —— 实测坑位与修复记录
- [docs/troubleshooting.md](../docs/troubleshooting.md) —— CLI 通用排障
