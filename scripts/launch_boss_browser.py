#!/usr/bin/env python3
"""启动专用调试浏览器：持久 Profile + CDP 只绑 127.0.0.1:9222。

跨平台：Windows / macOS / Linux 共用一份逻辑。
优先 Chrome，回落 Edge / Chromium；端口已监听时复用不重复启动。

子 profile：所有 profile 都在同一个 user-data-dir 下（Chrome 的
``--profile-directory``），因此**共用同一个 CDP 端口**，SOP 里的
``--cdp-url http://127.0.0.1:9222`` 无需随 profile 变化。每个 profile 有独立的
Cookie，换 profile = 一个干净的登录态；已有会话被平台判失效时可以另起一个，
而不必污染原来那个。

用法：
    python scripts/launch_boss_browser.py                 # 有多个 profile 时交互选择
    python scripts/launch_boss_browser.py --list-profiles # 只列出，不启动
    python scripts/launch_boss_browser.py --profile "Profile 1"
    python scripts/launch_boss_browser.py --new-profile   # 直接新开一个
    python scripts/launch_boss_browser.py --no-prompt     # 非交互：用最近使用过的
"""

import argparse
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PORT = 9222
CDP_HOST = "127.0.0.1"
START_URL = "https://www.zhipin.com/"
USER_DATA_DIR = Path.home() / ".boss-agent" / "manual-browser-profile"
DEFAULT_PROFILE = "Default"

# 每个平台按优先级排列：Chrome 在前，Edge / Chromium 兜底。
_CANDIDATES: dict[str, tuple[str, ...]] = {
	"Windows": (
		r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
		r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
		r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
		r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
		r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
	),
	"Darwin": (
		"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
		"~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
		"/Applications/Chromium.app/Contents/MacOS/Chromium",
		"/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
	),
	"Linux": (
		"google-chrome",
		"google-chrome-stable",
		"chromium",
		"chromium-browser",
		"microsoft-edge",
	),
}


@dataclass(frozen=True)
class ProfileInfo:
	"""user-data-dir 下的一个子 profile。"""

	directory: str
	display_name: str
	last_used: float

	@property
	def last_used_text(self) -> str:
		if not self.last_used:
			return "未使用过"
		return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.last_used))


def _expand(raw: str) -> Path:
	"""展开 %VAR%（Windows）与 ~（POSIX）。"""
	return Path(os.path.expandvars(os.path.expanduser(raw)))


def find_browser() -> Path | None:
	system = platform.system()
	for raw in _CANDIDATES.get(system, ()):
		# Linux 候选是命令名，先走 PATH 查找。
		if "/" not in raw and "\\" not in raw:
			found = shutil.which(raw)
			if found:
				return Path(found)
			continue
		path = _expand(raw)
		if path.exists():
			return path
	# 兜底：任何平台都试一次 PATH。
	for name in ("google-chrome", "chrome", "chromium", "msedge"):
		found = shutil.which(name)
		if found:
			return Path(found)
	return None


def list_profiles(user_data_dir: Path = USER_DATA_DIR) -> list[ProfileInfo]:
	"""列出 user-data-dir 下已经存在的子 profile，最近使用的排在前面。

	判据是目录里有 ``Preferences``——Chrome 只有真正用过某个 profile 才会写它，
	因此空目录（比如被误建的）不会被当成可用 profile。
	"""
	if not user_data_dir.is_dir():
		return []
	profiles: list[ProfileInfo] = []
	for child in sorted(user_data_dir.iterdir()):
		if not child.is_dir():
			continue
		preferences = child / "Preferences"
		if not preferences.is_file():
			continue
		profiles.append(
			ProfileInfo(
				directory=child.name,
				display_name=_profile_display_name(preferences) or child.name,
				last_used=_safe_mtime(preferences),
			)
		)
	return sorted(profiles, key=lambda p: p.last_used, reverse=True)


def _profile_display_name(preferences: Path) -> str:
	"""从 Chrome 的 Preferences 里取用户可读的 profile 名。"""
	try:
		data = json.loads(preferences.read_text(encoding="utf-8", errors="ignore"))
	except (OSError, ValueError):
		return ""
	name = data.get("profile", {}).get("name") if isinstance(data, dict) else None
	return str(name) if name else ""


def _safe_mtime(path: Path) -> float:
	try:
		return path.stat().st_mtime
	except OSError:
		return 0.0


def next_profile_directory(profiles: list[ProfileInfo]) -> str:
	"""下一个可用的 profile 目录名，沿用 Chrome 自己的命名习惯。"""
	existing = {p.directory for p in profiles}
	if DEFAULT_PROFILE not in existing:
		return DEFAULT_PROFILE
	index = 1
	while f"Profile {index}" in existing:
		index += 1
	return f"Profile {index}"


def render_profiles(profiles: list[ProfileInfo]) -> str:
	if not profiles:
		return "（尚无已使用过的 profile）"
	lines = []
	for i, profile in enumerate(profiles, start=1):
		suffix = f"（{profile.display_name}）" if profile.display_name != profile.directory else ""
		lines.append(f"  {i}. {profile.directory}{suffix}  最后使用：{profile.last_used_text}")
	return "\n".join(lines)


def choose_profile(
	profiles: list[ProfileInfo],
	*,
	requested: str | None = None,
	force_new: bool = False,
	prompt: bool = True,
	input_fn=input,
) -> str:
	"""决定这次用哪个 profile 目录。

	显式参数优先；没有显式参数且存在多个候选时才询问，避免在自动化脚本里卡住。
	"""
	if force_new:
		return next_profile_directory(profiles)
	if requested:
		return requested
	if not profiles:
		return DEFAULT_PROFILE
	if not prompt:
		# 非交互：用最近使用过的那个（list_profiles 已按时间倒序）。
		return profiles[0].directory

	print(f"检测到 {len(profiles)} 个已有 profile：")
	print(render_profiles(profiles))
	new_option = len(profiles) + 1
	print(f"  {new_option}. 新开一个 profile（{next_profile_directory(profiles)}，全新登录态）")
	while True:
		raw = input_fn(f"选择 [1-{new_option}]（回车 = 1，用最近使用的）：").strip()
		if not raw:
			return profiles[0].directory
		if raw.isdigit():
			choice = int(raw)
			if 1 <= choice <= len(profiles):
				return profiles[choice - 1].directory
			if choice == new_option:
				return next_profile_directory(profiles)
		print("输入无效，请重新选择。")


def port_in_use(port: int) -> bool:
	with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
		sock.settimeout(0.5)
		return sock.connect_ex((CDP_HOST, port)) == 0


def build_args(
	browser: Path, profile: str, port: int, open_url: bool, user_data_dir: Path = USER_DATA_DIR
) -> list[str]:
	args = [
		str(browser),
		f"--user-data-dir={user_data_dir}",
		f"--profile-directory={profile}",
		f"--remote-debugging-port={port}",
		f"--remote-debugging-address={CDP_HOST}",
		"--no-first-run",
		"--no-default-browser-check",
	]
	if open_url:
		args.append(START_URL)
	return args


def main(argv: list[str] | None = None) -> int:
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"CDP 端口（默认 {DEFAULT_PORT}）")
	parser.add_argument("--profile", default=None, help="指定子 profile 目录名（如 'Profile 1'）")
	parser.add_argument("--new-profile", action="store_true", help="直接新开一个 profile，不询问")
	parser.add_argument("--list-profiles", action="store_true", help="只列出已有 profile，不启动浏览器")
	parser.add_argument("--no-prompt", action="store_true", help="非交互：直接用最近使用过的 profile")
	parser.add_argument("--no-open-url", action="store_true", help="不自动打开 BOSS 首页")
	parser.add_argument("--print-only", action="store_true", help="只打印将执行的命令，不启动")
	args = parser.parse_args(argv)

	profiles = list_profiles()

	if args.list_profiles:
		print(f"user-data-dir: {USER_DATA_DIR}")
		print(render_profiles(profiles))
		return 0

	if args.profile and args.new_profile:
		print("--profile 与 --new-profile 互斥，请只用其中一个。", file=sys.stderr)
		return 2

	explicit = bool(args.profile or args.new_profile)
	profile = choose_profile(
		profiles,
		requested=args.profile,
		force_new=args.new_profile,
		prompt=not args.no_prompt and sys.stdin.isatty(),
	)

	# 端口已在监听时：没有显式指定 profile 就复用现有浏览器；显式指定了就照常拉起
	# ——Chrome 会在同一进程里为该 profile 开一个新窗口，CDP 端点保持不变。
	if port_in_use(args.port) and not explicit:
		print(f"端口 {args.port} 已在监听，复用现有调试浏览器（CDP: http://{CDP_HOST}:{args.port}）。")
		return 0

	browser = find_browser()
	if browser is None:
		print(
			"未找到 Chrome / Edge / Chromium。请安装其一，或用 --print-only 查看所需启动参数后手动启动。",
			file=sys.stderr,
		)
		return 1

	USER_DATA_DIR.mkdir(parents=True, exist_ok=True)
	cmd = build_args(browser, profile, args.port, not args.no_open_url)

	is_new = profile not in {p.directory for p in profiles}
	print(f"浏览器 : {browser}")
	print(f"Profile: {profile}{'（新建，全新登录态）' if is_new else ''}")
	print(f"数据目录: {USER_DATA_DIR}")
	if args.print_only:
		print("命令   : " + " ".join(cmd))
		return 0

	# 与终端解耦：脚本退出后浏览器继续运行。
	kwargs: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
	if platform.system() == "Windows":
		kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0)
	else:
		kwargs["start_new_session"] = True
	subprocess.Popen(cmd, **kwargs)

	print(f"调试浏览器已启动（CDP: http://{CDP_HOST}:{args.port}）。")
	print(f"验证：curl http://{CDP_HOST}:{args.port}/json/version")
	if is_new:
		print("提示：新 profile 需要重新登录 BOSS 并切换到招聘者身份。")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
