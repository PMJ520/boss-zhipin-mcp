"""调试浏览器启动器的子 profile 探测与选择。

覆盖的是「误判会让用户莫名其妙换了登录态」的那几处：空目录不算 profile、
排序按最近使用、新 profile 命名不撞车、非交互路径不卡住。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "launch_boss_browser.py"


def _load_script_module():
	spec = importlib.util.spec_from_file_location("launch_boss_browser", _SCRIPT)
	assert spec and spec.loader, "spec 加载失败"
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


@pytest.fixture
def launcher():
	return _load_script_module()


def _make_profile(root: Path, name: str, *, display: str = "", mtime: float | None = None) -> Path:
	profile = root / name
	profile.mkdir(parents=True, exist_ok=True)
	preferences = profile / "Preferences"
	preferences.write_text(json.dumps({"profile": {"name": display or name}}), encoding="utf-8")
	if mtime is not None:
		import os

		os.utime(preferences, (mtime, mtime))
	return profile


# ── 探测 ────────────────────────────────────────────────────────


def test_missing_user_data_dir_yields_no_profiles(launcher, tmp_path):
	assert launcher.list_profiles(tmp_path / "nope") == []


def test_directory_without_preferences_is_not_a_profile(launcher, tmp_path):
	"""Chrome 用过才写 Preferences——空目录不能当成可用登录态。"""
	(tmp_path / "Default").mkdir()

	assert launcher.list_profiles(tmp_path) == []


def test_profiles_are_sorted_by_last_used_desc(launcher, tmp_path):
	_make_profile(tmp_path, "Default", mtime=1_000_000)
	_make_profile(tmp_path, "Profile 1", mtime=3_000_000)
	_make_profile(tmp_path, "Profile 2", mtime=2_000_000)

	names = [p.directory for p in launcher.list_profiles(tmp_path)]

	assert names == ["Profile 1", "Profile 2", "Default"]


def test_display_name_comes_from_chrome_preferences(launcher, tmp_path):
	_make_profile(tmp_path, "Profile 1", display="招聘号")

	profile = launcher.list_profiles(tmp_path)[0]

	assert profile.directory == "Profile 1"
	assert profile.display_name == "招聘号"


def test_corrupt_preferences_falls_back_to_directory_name(launcher, tmp_path):
	profile = tmp_path / "Default"
	profile.mkdir()
	(profile / "Preferences").write_text("{ not json", encoding="utf-8")

	assert launcher.list_profiles(tmp_path)[0].display_name == "Default"


# ── 新 profile 命名 ─────────────────────────────────────────────


def test_next_profile_is_default_when_none_exist(launcher):
	assert launcher.next_profile_directory([]) == "Default"


def test_next_profile_skips_taken_names(launcher, tmp_path):
	_make_profile(tmp_path, "Default")
	_make_profile(tmp_path, "Profile 1")

	assert launcher.next_profile_directory(launcher.list_profiles(tmp_path)) == "Profile 2"


# ── 选择 ────────────────────────────────────────────────────────


def test_explicit_profile_wins_without_prompting(launcher, tmp_path):
	_make_profile(tmp_path, "Default")

	chosen = launcher.choose_profile(
		launcher.list_profiles(tmp_path),
		requested="Profile 9",
		input_fn=_forbidden_input,
	)

	assert chosen == "Profile 9"


def test_force_new_allocates_a_fresh_profile(launcher, tmp_path):
	_make_profile(tmp_path, "Default")

	chosen = launcher.choose_profile(launcher.list_profiles(tmp_path), force_new=True, input_fn=_forbidden_input)

	assert chosen == "Profile 1"


def test_no_prompt_uses_most_recently_used(launcher, tmp_path):
	_make_profile(tmp_path, "Default", mtime=1_000_000)
	_make_profile(tmp_path, "Profile 1", mtime=5_000_000)

	chosen = launcher.choose_profile(launcher.list_profiles(tmp_path), prompt=False, input_fn=_forbidden_input)

	assert chosen == "Profile 1"


def test_empty_input_keeps_most_recently_used(launcher, tmp_path):
	_make_profile(tmp_path, "Default", mtime=1_000_000)
	_make_profile(tmp_path, "Profile 1", mtime=5_000_000)

	chosen = launcher.choose_profile(launcher.list_profiles(tmp_path), input_fn=lambda _: "")

	assert chosen == "Profile 1"


def test_choosing_the_last_option_opens_a_new_profile(launcher, tmp_path):
	_make_profile(tmp_path, "Default")
	_make_profile(tmp_path, "Profile 1")

	# 2 个已有 profile → 选项 3 是「新开一个」
	chosen = launcher.choose_profile(launcher.list_profiles(tmp_path), input_fn=lambda _: "3")

	assert chosen == "Profile 2"


def test_selecting_an_existing_profile_by_index(launcher, tmp_path):
	_make_profile(tmp_path, "Default", mtime=1_000_000)
	_make_profile(tmp_path, "Profile 1", mtime=5_000_000)

	chosen = launcher.choose_profile(launcher.list_profiles(tmp_path), input_fn=lambda _: "2")

	assert chosen == "Default"


def test_invalid_input_reprompts_until_valid(launcher, tmp_path):
	_make_profile(tmp_path, "Default")
	answers = iter(["0", "abc", "99", "1"])

	chosen = launcher.choose_profile(launcher.list_profiles(tmp_path), input_fn=lambda _: next(answers))

	assert chosen == "Default"


def test_no_existing_profiles_needs_no_prompt(launcher):
	assert launcher.choose_profile([], input_fn=_forbidden_input) == "Default"


# ── 启动参数 ────────────────────────────────────────────────────


def test_build_args_binds_cdp_to_loopback_and_selected_profile(launcher, tmp_path):
	args = launcher.build_args(Path("/usr/bin/chrome"), "Profile 1", 9222, True, tmp_path)

	assert f"--user-data-dir={tmp_path}" in args
	assert "--profile-directory=Profile 1" in args
	assert "--remote-debugging-port=9222" in args
	# CDP 绝不暴露到局域网——这条是安全红线，不是风格选择
	assert "--remote-debugging-address=127.0.0.1" in args


def test_build_args_can_skip_the_start_url(launcher, tmp_path):
	args = launcher.build_args(Path("/usr/bin/chrome"), "Default", 9222, False, tmp_path)

	assert launcher.START_URL not in args


def test_profile_and_new_profile_are_mutually_exclusive(launcher, capsys):
	assert launcher.main(["--profile", "Default", "--new-profile"]) == 2
	assert "互斥" in capsys.readouterr().err


def _forbidden_input(_prompt: str) -> str:
	raise AssertionError("这条路径不应该询问用户")
