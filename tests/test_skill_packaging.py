"""上传用压缩包的结构校验。

第三方技能平台要求包内是「根目录/SKILL.md」——**恰好一层**。压错层级是最常见的
上传失败原因，且报错信息只说「需包含 根目录/SKILL.md」，不说你错在深了还是浅了。
"""

from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "install_skills.py"


def _load_script_module():
	spec = importlib.util.spec_from_file_location("install_skills", _SCRIPT)
	assert spec and spec.loader, "spec 加载失败"
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


@pytest.fixture
def packer():
	return _load_script_module()


def _make_skill(root: Path, name: str, *, extra: dict[str, str] | None = None) -> Path:
	skill = root / name
	skill.mkdir(parents=True, exist_ok=True)
	(skill / "SKILL.md").write_text(f"---\nname: {name}\n---\n\n# {name}\n", encoding="utf-8")
	for rel, body in (extra or {}).items():
		target = skill / rel
		target.parent.mkdir(parents=True, exist_ok=True)
		target.write_text(body, encoding="utf-8")
	return skill


def _names(archive: Path) -> list[str]:
	with zipfile.ZipFile(archive) as zf:
		return [n for n in zf.namelist() if not n.endswith("/")]


# ── 打包结构 ────────────────────────────────────────────────────


def test_package_puts_skill_md_exactly_one_level_deep(packer, tmp_path):
	# 刻意用不在 BUNDLED_FILES 里的名字，隔离出「最小包」的形状。
	skill = _make_skill(tmp_path, "plain-skill")

	archive = packer.package_skill(skill, tmp_path / "out")

	assert _names(archive) == ["plain-skill/SKILL.md"]


def test_package_keeps_reference_files_under_the_same_root(packer, tmp_path):
	skill = _make_skill(tmp_path, "demo-skill", extra={"reference/checklist.md": "x"})

	names = _names(packer.package_skill(skill, tmp_path / "out"))

	assert set(names) == {"demo-skill/SKILL.md", "demo-skill/reference/checklist.md"}


def test_package_excludes_macos_and_editor_junk(packer, tmp_path):
	"""Finder 压缩会塞 __MACOSX / .DS_Store，有校验器把它当成第二个根目录。"""
	skill = _make_skill(tmp_path, "demo-skill", extra={".DS_Store": "junk", "._SKILL.md": "junk"})
	(skill / "notes.pyc").write_bytes(b"\x00")

	names = _names(packer.package_skill(skill, tmp_path / "out"))

	assert names == ["demo-skill/SKILL.md"]


def test_package_suffix_is_configurable(packer, tmp_path):
	"""部分平台只收 .skill 后缀。"""
	skill = _make_skill(tmp_path, "demo-skill")

	archive = packer.package_skill(skill, tmp_path / "out", suffix=".skill")

	assert archive.name == "demo-skill.skill"
	assert _names(archive) == ["demo-skill/SKILL.md"]


def test_every_repo_skill_packages_cleanly(packer, tmp_path):
	"""仓库里现有的 skill 都必须能打出合格包。"""
	for skill in packer.discover_skills():
		archive = packer.package_skill(skill, tmp_path / "out")
		ok, detail = packer.verify_package(archive)
		assert ok, f"{skill.name}: {detail}"


# ── 校验器能认出错误的压法 ──────────────────────────────────────


def _zip_with(tmp_path: Path, entries: dict[str, str], name: str = "bad.zip") -> Path:
	archive = tmp_path / name
	with zipfile.ZipFile(archive, "w") as zf:
		for arcname, body in entries.items():
			zf.writestr(arcname, body)
	return archive


def test_verify_rejects_skill_md_nested_too_deep(packer, tmp_path):
	"""压了 skills/<名称> 这个路径——最常见的错法。"""
	archive = _zip_with(tmp_path, {"skills/boss-assistant/SKILL.md": "x"})

	ok, detail = packer.verify_package(archive)

	assert not ok
	assert "SKILL.md" in detail


def test_verify_rejects_skill_md_at_the_archive_root(packer, tmp_path):
	"""进到目录里压内容——少了一层。"""
	archive = _zip_with(tmp_path, {"SKILL.md": "x"})

	ok, detail = packer.verify_package(archive)

	assert not ok


def test_verify_rejects_multiple_top_level_dirs(packer, tmp_path):
	"""一次压了多个 skill，或 Finder 塞进了 __MACOSX。"""
	archive = _zip_with(tmp_path, {"a/SKILL.md": "x", "__MACOSX/a/._SKILL.md": "y"})

	ok, detail = packer.verify_package(archive)

	assert not ok
	assert "顶层目录不止一个" in detail


def test_verify_rejects_archive_without_skill_md(packer, tmp_path):
	archive = _zip_with(tmp_path, {"demo-skill/README.md": "x"})

	ok, detail = packer.verify_package(archive)

	assert not ok
	assert "没有 SKILL.md" in detail


def test_verify_accepts_the_required_shape(packer, tmp_path):
	archive = _zip_with(tmp_path, {"demo-skill/SKILL.md": "x", "demo-skill/reference/a.md": "y"})

	ok, detail = packer.verify_package(archive)

	assert ok
	assert detail == "demo-skill/SKILL.md"


# ── 随包携带的依赖文件 ──────────────────────────────────────────


def test_entry_skill_bundles_its_runtime_dependencies(packer, tmp_path):
	"""只有 SKILL.md 的包起不了调试浏览器，也查不了排障记录。"""
	skills = {s.name: s for s in packer.discover_skills()}
	archive = packer.package_skill(skills["boss-assistant"], tmp_path / "out")

	names = set(_names(archive))

	assert "boss-assistant/scripts/launch_boss_browser.py" in names
	assert "boss-assistant/reference/field-notes-2026-09.md" in names


def test_bundled_files_keep_the_single_root(packer, tmp_path):
	"""携带文件不能破坏「根目录/SKILL.md」结构。"""
	skills = {s.name: s for s in packer.discover_skills()}
	archive = packer.package_skill(skills["boss-assistant"], tmp_path / "out")

	ok, detail = packer.verify_package(archive)

	assert ok, detail
	assert {n.split("/")[0] for n in _names(archive)} == {"boss-assistant"}


def test_missing_bundled_source_fails_loudly(packer, tmp_path, monkeypatch):
	"""被携带的仓库文件改名/删除时要打包即报，而不是悄悄少一个文件。"""
	skill = _make_skill(tmp_path, "demo-skill")
	monkeypatch.setitem(packer.BUNDLED_FILES, "demo-skill", {"scripts/x.py": "scripts/does-not-exist.py"})

	with pytest.raises(FileNotFoundError):
		packer.package_skill(skill, tmp_path / "out")


def test_entry_skill_carries_a_real_clone_url(packer):
	"""clone 地址是占位符的话，技能包安装后第一步就走不下去。"""
	skills = {s.name: s for s in packer.discover_skills()}
	body = (skills["boss-assistant"] / "SKILL.md").read_text(encoding="utf-8")

	assert "<仓库地址>" not in body
	assert "https://github.com/PMJ520/boss-zhipin-mcp" in body
