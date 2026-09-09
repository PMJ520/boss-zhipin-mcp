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
"""

import argparse
import shutil
import sys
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


def main() -> int:
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--list", action="store_true", help="只探测宿主并列出，不写入任何文件")
	parser.add_argument("--host", action="append", help="只部署到指定宿主（可重复），默认全部探测到的")
	parser.add_argument("--project", type=Path, help="项目级宿主（Cursor / 项目内 Claude Code）的项目根目录")
	parser.add_argument("--all", action="store_true", help="连未探测到的宿主也一并创建目录并部署")
	parser.add_argument("--dry-run", action="store_true", help="打印将写入的路径，不实际写入")
	args = parser.parse_args()

	skills = discover_skills()
	if not skills:
		print(f"未在 {SKILLS_DIR} 找到任何 skill（需要 <名称>/SKILL.md 结构）。", file=sys.stderr)
		return 1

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
