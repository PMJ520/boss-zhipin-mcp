#!/usr/bin/env python3
"""把仓库 `skills/` 下的 Agent Skill 部署到本机的 AI 宿主。

仓库内的 `skills/<name>/SKILL.md` 是唯一真源；本脚本负责分发，不改内容
（Cursor 例外——它不读 SKILL.md，需要转成 `.mdc` 规则）。

用法：
    python scripts/install_skills.py --list          # 只探测，不写入
    python scripts/install_skills.py                 # 部署到探测到的全部宿主
    python scripts/install_skills.py --host claude-code
    python scripts/install_skills.py --host cursor --project .
    python scripts/install_skills.py --dry-run
    python scripts/install_skills.py --package dist/skills   # 打成可上传的压缩包
"""

import argparse
import shutil
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"


@dataclass(frozen=True)
class Host:
	"""一个 AI 宿主的 skill 安装位置。

	`marker` 是判断"这个宿主装没装"的依据；目标目录本身可能还不存在。
	`scope` 为 project 的宿主装到 `--project` 指定的项目下，而非用户主目录。
	"""

	key: str
	label: str
	target: Path
	marker: Path
	scope: str = "user"
	fmt: str = "skill"  # skill = 原样复制目录；mdc = 转成 Cursor 规则


def user_hosts() -> list[Host]:
	home = Path.home()
	return [
		Host("claude-code", "Claude Code", home / ".claude" / "skills", home / ".claude"),
		Host("qwenwork", "千问办公", home / ".qwenworkcn" / "skills", home / ".qwenworkcn"),
		Host("codex", "Codex / OpenCode", home / ".agents" / "skills", home / ".agents"),
	]


def project_hosts(project: Path) -> list[Host]:
	return [
		Host(
			"claude-code-project",
			"Claude Code（项目级）",
			project / ".claude" / "skills",
			project / ".claude",
			"project",
		),
		Host(
			"codex-project",
			"Codex / OpenCode（项目级）",
			project / ".agents" / "skills",
			project / ".agents",
			"project",
		),
		Host("cursor", "Cursor", project / ".cursor" / "rules", project / ".cursor", "project", "mdc"),
	]


def discover_skills() -> list[Path]:
	if not SKILLS_DIR.is_dir():
		return []
	return sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())


def to_mdc(skill_md: Path) -> str:
	"""把 SKILL.md 转成 Cursor 的 .mdc 规则。

	Cursor 只认 `description` / `globs` / `alwaysApply` 三个 frontmatter 键，
	SKILL.md 的 `name` 由文件名承载，多余键会被忽略甚至报错，所以这里重建头部。
	"""
	text = skill_md.read_text(encoding="utf-8")
	description = ""
	body = text
	if text.startswith("---\n"):
		end = text.find("\n---\n", 4)
		if end != -1:
			front = text[4:end]
			body = text[end + 5 :]
			for line in front.splitlines():
				if line.startswith("description:"):
					description = line.split(":", 1)[1].strip()
					break
	description = description.replace('"', "'")
	return f'---\ndescription: "{description}"\nalwaysApply: false\n---\n\n{body}'


def install(host: Host, skills: list[Path], dry_run: bool) -> int:
	count = 0
	for skill in skills:
		if host.fmt == "mdc":
			dest = host.target / f"{skill.name}.mdc"
			if not dry_run:
				host.target.mkdir(parents=True, exist_ok=True)
				dest.write_text(to_mdc(skill / "SKILL.md"), encoding="utf-8")
		else:
			dest = host.target / skill.name
			if not dry_run:
				host.target.mkdir(parents=True, exist_ok=True)
				if dest.exists():
					shutil.rmtree(dest)
				shutil.copytree(skill, dest)
		print(f"    {'[dry-run] ' if dry_run else ''}{dest}")
		count += 1
	return count


#: 打包时额外带进某个 skill 的仓库文件：``{skill 名: {包内路径: 仓库内路径}}``。
#:
#: 技能包只有 SKILL.md 的话，「起调试浏览器」和「查排障记录」这两件最常用的事就必须
#: 先 clone 整个仓库。把它们随包带上，入口 skill 就能自足到「装 CLI → 起浏览器 →
#: 登录 → 干活」。仓库仍是唯一真源，这里只在打包时复制一份。
BUNDLED_FILES: dict[str, dict[str, str]] = {
	"boss-assistant": {
		"scripts/launch_boss_browser.py": "scripts/launch_boss_browser.py",
		"reference/field-notes-2026-09.md": "docs/field-notes-2026-09.md",
	},
}

#: 打包时要排除的垃圾：macOS 的 Finder 压缩会塞 __MACOSX 与 .DS_Store，
#: 有些平台的校验器把 __MACOSX 也当成一个根目录，于是判定「根目录不止一个」而报错。
_JUNK_NAMES = {".DS_Store", "Thumbs.db", "__MACOSX", "desktop.ini"}
_JUNK_SUFFIXES = {".pyc", ".pyo"}


def _is_junk(path: Path) -> bool:
	return path.name in _JUNK_NAMES or path.suffix in _JUNK_SUFFIXES or path.name.startswith("._")


def package_skill(skill: Path, out_dir: Path, *, suffix: str = ".zip") -> Path:
	"""把一个 skill 打成上传用的压缩包。

	第三方技能平台普遍要求压缩包内是 ``根目录/SKILL.md``——**恰好一层**。
	压 `skills/` 整个目录会变成 `skills/<名称>/SKILL.md`（深一层），
	进到目录里压内容又会让 SKILL.md 直接落在包根（少一层），两种都会被拒。
	这里统一以 skill 目录名作为唯一顶层目录写入，并剔除 macOS 的压缩垃圾。
	"""
	out_dir.mkdir(parents=True, exist_ok=True)
	archive = out_dir / f"{skill.name}{suffix}"
	with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
		for item in sorted(skill.rglob("*")):
			if item.is_dir() or _is_junk(item):
				continue
			zf.write(item, arcname=f"{skill.name}/{item.relative_to(skill).as_posix()}")
		for inner, repo_rel in sorted(BUNDLED_FILES.get(skill.name, {}).items()):
			source = REPO_ROOT / repo_rel
			if not source.is_file():
				raise FileNotFoundError(f"{skill.name} 要随包携带 {repo_rel}，但该文件不存在")
			zf.write(source, arcname=f"{skill.name}/{inner}")
	return archive


def verify_package(archive: Path) -> tuple[bool, str]:
	"""校验压缩包结构符合「根目录/SKILL.md」，返回 ``(是否合格, 说明)``。"""
	with zipfile.ZipFile(archive) as zf:
		names = [n for n in zf.namelist() if not n.endswith("/")]
	if not names:
		return False, "压缩包是空的"
	roots = {n.split("/")[0] for n in names}
	if len(roots) != 1:
		return False, f"顶层目录不止一个：{sorted(roots)}"
	root = roots.pop()
	if f"{root}/SKILL.md" not in names:
		depth = (
			min(n.count("/") for n in names if n.endswith("SKILL.md"))
			if any(n.endswith("SKILL.md") for n in names)
			else None
		)
		hint = f"SKILL.md 在第 {depth + 1} 层" if depth is not None else "包里没有 SKILL.md"
		return False, f"{root}/SKILL.md 不存在（{hint}）"
	return True, f"{root}/SKILL.md"


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--list", action="store_true", help="只探测宿主并列出，不写入任何文件")
	parser.add_argument("--host", action="append", help="只部署到指定宿主（可重复），默认全部探测到的")
	parser.add_argument("--project", type=Path, help="项目级宿主（Cursor / 项目内 Claude Code）的项目根目录")
	parser.add_argument("--all", action="store_true", help="连未探测到的宿主也一并创建目录并部署")
	parser.add_argument("--dry-run", action="store_true", help="打印将写入的路径，不实际写入")
	parser.add_argument("--package", type=Path, metavar="OUT_DIR", help="打成可上传的压缩包，不安装到本机")
	parser.add_argument("--package-suffix", default=".zip", help="压缩包后缀，部分平台要 .skill（默认 .zip）")
	args = parser.parse_args()

	skills = discover_skills()
	if not skills:
		print(f"未在 {SKILLS_DIR} 找到任何 skill（需要 <名称>/SKILL.md 结构）。", file=sys.stderr)
		return 1

	if args.package:
		print(f"打包 {len(skills)} 个 skill 到 {args.package.resolve()}：")
		failed = False
		for skill in skills:
			archive = package_skill(skill, args.package, suffix=args.package_suffix)
			ok, detail = verify_package(archive)
			size = archive.stat().st_size / 1024
			print(f"  {'✓' if ok else '✗'} {archive.name:<34} {size:6.1f} KB  {detail}")
			failed = failed or not ok
		if failed:
			print("\n有压缩包结构不合格，请勿上传。", file=sys.stderr)
			return 1
		print("\n每个包内均为「<技能名>/SKILL.md」一层结构，可直接上传。")
		return 0

	hosts = user_hosts()
	if args.project:
		hosts += project_hosts(args.project.resolve())

	print(f"仓库 skill（{len(skills)} 个）：" + "、".join(s.name for s in skills))
	print()

	selected: list[Host] = []
	for host in hosts:
		detected = host.marker.exists()
		mark = "✓ 已探测到" if detected else "· 未探测到"
		print(f"{mark}  {host.label:<24} {host.target}")
		if args.host:
			if host.key in args.host:
				selected.append(host)
		elif detected or args.all:
			selected.append(host)

	if args.project is None:
		print("\n提示：Cursor 与项目级安装需要 --project <项目根目录>。")

	if args.list:
		return 0

	if not selected:
		print("\n没有可部署的宿主。用 --host 指定，或 --all 强制创建目录。", file=sys.stderr)
		return 1

	print()
	total = 0
	for host in selected:
		print(f"部署到 {host.label}：")
		total += install(host, skills, args.dry_run)
	print(f"\n完成：{total} 项写入 {len(selected)} 个宿主。")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
