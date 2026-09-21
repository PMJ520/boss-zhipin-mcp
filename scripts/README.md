# scripts/

仓库辅助脚本目录。

## smoke_p0.py
P0 冒烟测试：以子进程依次运行 `boss doctor/status/search/detail` 四步，并校验 stdout JSON 信封契约（恰好含 `ok/schema_version/command/data/pagination/error/hints` 七键、exit code 与 `ok` 一致、错误信封含 `code`/`recoverable`/`recovery_action`）。已登录时 search/detail 步骤会真实触网。CI 与本地排障复用。

```bash
uv run python scripts/smoke_p0.py
BOSS_SMOKE_DRY_RUN=1 uv run python scripts/smoke_p0.py   # 只打印步骤不执行，完全离线
```

支持 `BOSS_SMOKE_PLATFORM` / `BOSS_SMOKE_QUERY` / `BOSS_SMOKE_SECURITY_ID` / `BOSS_SMOKE_TIMEOUT` 环境变量定制步骤。

## launch_boss_browser.py
启动专用调试浏览器：持久 Profile（`~/.boss-agent/manual-browser-profile`）+ CDP 只绑 `127.0.0.1:9222`。跨平台自动定位 Chrome / Edge / Chromium；端口已监听时复用现有实例而不重复启动。招聘 SOP 的前置依赖。

**子 profile**：所有 profile 共用同一个 user-data-dir（Chrome 的 `--profile-directory`），因此**共用 CDP 端口 9222**，SOP 里的 `--cdp-url` 不随 profile 变化。每个 profile 有独立 Cookie —— 会话被平台判失效时可以另起一个干净的，而不必污染原来那个。启动时若检测到多个已有 profile 会列出并让你选（按最近使用排序），只有真正被 Chrome 用过（目录里有 `Preferences`）的才算数。

```bash
python scripts/launch_boss_browser.py                # 有多个 profile 时交互选择
python scripts/launch_boss_browser.py --list-profiles # 只列出，不启动
python scripts/launch_boss_browser.py --profile "Profile 1"
python scripts/launch_boss_browser.py --new-profile   # 直接新开一个，全新登录态
python scripts/launch_boss_browser.py --no-prompt     # 非交互：用最近使用过的
python scripts/launch_boss_browser.py --print-only    # 只打印启动命令
python scripts/launch_boss_browser.py --port 9223 --no-open-url
```

## install_skills.py
把仓库 `skills/` 下的 Agent Skill 分发到本机 AI 宿主（Claude Code / 千问办公 / Codex / Cursor）。仓库内的 `SKILL.md` 是唯一真源，脚本只负责复制；Cursor 不读 SKILL.md，会转成 `.mdc` 规则。

```bash
python scripts/install_skills.py --list              # 只探测宿主
python scripts/install_skills.py                     # 部署到探测到的宿主
python scripts/install_skills.py --host cursor --project .
python scripts/install_skills.py --dry-run
python scripts/install_skills.py --package dist/skills   # 打成可上传的压缩包
```

`--package` 用于第三方技能平台：平台要求包内是「根目录/SKILL.md」恰好一层，手工压极易错层级（压 `skills/<名称>` 会深一层，进目录压内容会少一层）。脚本按 skill 目录名建唯一顶层目录、剔除 macOS 压缩垃圾，并逐个校验后才算通过。`--package-suffix .skill` 可换后缀。

## probe_recruiter_chat_frontend.py
issue #217 — 探测 BOSS 招聘者 chat 页前端 sendMessage JS 入口。脚本注入 WebSocket
spy + Vuex 探测，需在 CDP Chrome 中手动配合操作。

```bash
# 1. 启动 CDP Chrome 并登录招聘者账号
boss-chrome

# 2. 跑脚本（friend_id 来自已沟通候选人，可在 boss hr chat 输出中拿到）
uv run python scripts/probe_recruiter_chat_frontend.py --friend-id 12345 --output report.json

# 3. 按脚本提示在 Chrome 中手动发一条「探测消息」
# 4. 把 report.json 内容粘贴到 issue #217 评论
```

`--dry-run` 仅打印将执行的 JS payload 用于审阅，不连 CDP。
