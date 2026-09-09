#!/usr/bin/env python3
"""启动专用调试浏览器：持久 Profile + CDP 只绑 127.0.0.1:9222。

跨平台：Windows / macOS / Linux 共用一份逻辑。
优先 Chrome，回落 Edge / Chromium；端口已监听时复用不重复启动。

用法：
    python scripts/launch_boss_browser.py
    python scripts/launch_boss_browser.py --port 9223 --no-open-url
"""

import argparse
import platform
import shutil
import socket
import subprocess
import sys
from pathlib import Path

DEFAULT_PORT = 9222
CDP_HOST = "127.0.0.1"
START_URL = "https://www.zhipin.com/"
PROFILE_DIR = Path.home() / ".boss-agent" / "manual-browser-profile"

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


def _expand(raw: str) -> Path:
	"""展开 %VAR%（Windows）与 ~（POSIX）。"""
	import os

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


def port_in_use(port: int) -> bool:
	with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
		sock.settimeout(0.5)
		return sock.connect_ex((CDP_HOST, port)) == 0


def build_args(browser: Path, port: int, open_url: bool) -> list[str]:
	args = [
		str(browser),
		f"--user-data-dir={PROFILE_DIR}",
		"--profile-directory=Default",
		f"--remote-debugging-port={port}",
		f"--remote-debugging-address={CDP_HOST}",
		"--no-first-run",
		"--no-default-browser-check",
	]
	if open_url:
		args.append(START_URL)
	return args


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"CDP 端口（默认 {DEFAULT_PORT}）")
	parser.add_argument("--no-open-url", action="store_true", help="不自动打开 BOSS 首页")
	parser.add_argument("--print-only", action="store_true", help="只打印将执行的命令，不启动")
	args = parser.parse_args()

	if port_in_use(args.port):
		print(f"端口 {args.port} 已在监听，复用现有调试浏览器（CDP: http://{CDP_HOST}:{args.port}）。")
		return 0

	browser = find_browser()
	if browser is None:
		print(
			"未找到 Chrome / Edge / Chromium。请安装其一，或用 --print-only 查看所需启动参数后手动启动。",
			file=sys.stderr,
		)
		return 1

	PROFILE_DIR.mkdir(parents=True, exist_ok=True)
	cmd = build_args(browser, args.port, not args.no_open_url)

	print(f"浏览器 : {browser}")
	print(f"Profile: {PROFILE_DIR}")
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
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
