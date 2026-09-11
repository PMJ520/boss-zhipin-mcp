"""BOSS 招聘者 UI 自动化会话测试。

守的是三条「写错就掉线」的不变量：只复用不导航、风控/掉线即停手、
滚动有上限且不匀速。
"""

from __future__ import annotations

import random

import pytest

from boss_agent_cli.automation.boss_browser import (
	MAX_SCROLL_ROUNDS,
	SURFACE_RECOMMEND,
	SURFACE_SEARCH,
	BossRecruiterUiSession,
	BossRiskPageDetected,
	BossSessionLoggedOut,
	BossUiSurfaceUnavailable,
	POINTER_STEPS_RANGE,
	find_surface_page,
	find_surface_page_in_contexts,
	preferred_context,
)
from boss_agent_cli.automation.boss_selectors import BossRecruiterSelectors


DEFAULT_FRAME_BOX = {"x": 0.0, "y": 80.0, "width": 900.0, "height": 700.0}


class FakeLocator:
	def __init__(self, count: int, *, box: dict[str, float] | None = None) -> None:
		self._count = count
		self._box = box
		self.direct_clicks = 0

	def count(self) -> int:
		return self._count

	def bounding_box(self) -> dict[str, float] | None:
		return self._box

	def click(self) -> None:
		self.direct_clicks += 1


class FakeElement:
	def __init__(self, box: dict[str, float] | None) -> None:
		self._box = box

	def bounding_box(self) -> dict[str, float] | None:
		return self._box


class FakeMouse:
	"""记录指针动作；滚轮事件驱动 frame 露出下一批卡片。"""

	def __init__(self, on_wheel=None) -> None:
		self.moves: list[tuple[float, float, int]] = []
		self.clicks: list[tuple[float, float]] = []
		self.wheels: list[float] = []
		self._on_wheel = on_wheel

	def move(self, x: float, y: float, *, steps: int = 1) -> None:
		self.moves.append((x, y, steps))

	def click(self, x: float, y: float) -> None:
		self.clicks.append((x, y))

	def wheel(self, delta_x: float, delta_y: float) -> None:
		self.wheels.append(delta_y)
		if self._on_wheel is not None:
			self._on_wheel()


class FakeFrame:
	"""推荐流 iframe：每次滚动之后多出一批卡片。"""

	def __init__(
		self,
		url: str,
		*,
		batches: list[list[dict[str, str]]] | None = None,
		counts: dict[str, int] | None = None,
		box: dict[str, float] | None = DEFAULT_FRAME_BOX,
	) -> None:
		self.url = url
		self._batches = batches or []
		self._counts = counts or {}
		self.js_scrolls: list[str] = []
		# 默认值走常量而不是 None，这样 box=None 能表达「拿不到 iframe 位置」。
		self._box = box
		self._round = 0

	def locator(self, selector: str) -> FakeLocator:
		return FakeLocator(self._counts.get(selector, 0))

	def frame_element(self) -> FakeElement:
		return FakeElement(self._box)

	def advance(self) -> None:
		self._round += 1

	def evaluate(self, expression: str) -> object:
		if "scrollBy" in expression:
			self.js_scrolls.append(expression)
			self.advance()
			return None
		visible: list[dict[str, str]] = []
		for batch in self._batches[: self._round + 1]:
			visible.extend(batch)
		return visible


class FakePage:
	def __init__(
		self, url: str, *, frames: list[FakeFrame] | None = None, content: str = "", title: str = "BOSS"
	) -> None:
		self.url = url
		self.frames = frames or []
		self._content = content
		self._title = title
		self.mouse = FakeMouse(on_wheel=self._advance_frames)

	def _advance_frames(self) -> None:
		for frame in self.frames:
			frame.advance()

	def content(self) -> str:
		return self._content

	def title(self) -> str:
		return self._title

	def locator(self, selector: str) -> FakeLocator:
		return FakeLocator(0)

	def evaluate(self, expression: str) -> object:
		return None


class NoWaitPacer:
	"""不真的 sleep，只记录每类动作的节流调用——测试要快。"""

	def __init__(self) -> None:
		self.waits: list[str] = []
		self.marks: list[str] = []

	def wait(self, kind: str) -> None:
		self.waits.append(kind)

	def mark(self, kind: str) -> None:
		self.marks.append(kind)


CARD_SELECTOR = "li.card-item"
RECOMMEND_FRAME = "https://www.zhipin.com/web/frame/recommend/?jobid=abc"
INTERACTION_FRAME = "https://www.zhipin.com/web/frame/recommend/interaction?status=9"


def _session(
	page: FakePage, surface: str = SURFACE_RECOMMEND, *, pacer: NoWaitPacer | None = None, seed: int = 1234
) -> BossRecruiterUiSession:
	return BossRecruiterUiSession(
		page,
		surface=surface,
		pacer=pacer or NoWaitPacer(),  # type: ignore[arg-type]
		rng=random.Random(seed),
		sleep_fn=lambda _: None,
	)


def _scroll_count(page: FakePage, frame: FakeFrame) -> int:
	"""滚动次数 = 真实滚轮事件 + JS 回落。"""
	return len(page.mouse.wheels) + len(frame.js_scrolls)


def _cards(prefix: str, count: int) -> list[dict[str, str]]:
	return [{"id": f"{prefix}{i}", "name": f"候选人{i}", "gender": "", "text": f"卡片 {i}"} for i in range(count)]


# ── 只复用不导航 ────────────────────────────────────────────────


def test_find_surface_page_matches_url_fragment_ignoring_query():
	selectors = BossRecruiterSelectors()
	pages = [
		FakePage("https://www.zhipin.com/web/chat/index"),
		FakePage("https://www.zhipin.com/web/chat/recommend?jobid=xyz"),
	]

	found = find_surface_page(pages, SURFACE_RECOMMEND, selectors)

	assert found is pages[1]


def test_find_surface_page_returns_none_when_surface_not_open():
	selectors = BossRecruiterSelectors()
	pages = [FakePage("https://www.zhipin.com/web/chat/index")]

	assert find_surface_page(pages, SURFACE_RECOMMEND, selectors) is None


def test_search_and_recommend_surfaces_do_not_collide():
	selectors = BossRecruiterSelectors()
	pages = [FakePage("https://www.zhipin.com/web/chat/search")]

	assert find_surface_page(pages, SURFACE_SEARCH, selectors) is pages[0]
	assert find_surface_page(pages, SURFACE_RECOMMEND, selectors) is None


# ── frame 选择：推荐流必须排除收藏互动页 ─────────────────────────


def test_recommend_frame_excludes_interaction_frame():
	page = FakePage(
		"https://www.zhipin.com/web/chat/recommend",
		frames=[FakeFrame(INTERACTION_FRAME), FakeFrame(RECOMMEND_FRAME)],
	)

	frame = _session(page).surface_frame()

	assert frame is not None
	assert frame.url == RECOMMEND_FRAME


def test_surface_frame_returns_none_when_only_interaction_frame_present():
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[FakeFrame(INTERACTION_FRAME)])

	assert _session(page).surface_frame() is None


# ── 风控 / 掉线即停手 ───────────────────────────────────────────


def test_guard_raises_on_risk_url():
	page = FakePage("https://www.zhipin.com/verify.html?code=36")

	with pytest.raises(BossRiskPageDetected):
		_session(page).guard()


def test_guard_raises_on_security_check_url():
	page = FakePage("https://www.zhipin.com/web/chat/recommend?_security_check=1")

	with pytest.raises(BossRiskPageDetected):
		_session(page).guard()


def test_guard_raises_on_risk_keyword_when_url_looks_normal():
	page = FakePage("https://www.zhipin.com/web/chat/recommend", content="<div>账号可能存在异常访问行为</div>")

	with pytest.raises(BossRiskPageDetected):
		_session(page).guard()


def test_guard_raises_when_session_logged_out():
	page = FakePage("https://www.zhipin.com/web/user/login")

	with pytest.raises(BossSessionLoggedOut):
		_session(page).guard()


def test_guard_passes_on_healthy_page():
	page = FakePage("https://www.zhipin.com/web/chat/recommend", content="<div>推荐牛人</div>")

	_session(page).guard()  # 不抛异常即通过


def test_collect_stops_immediately_when_risk_page_appears():
	frame = FakeFrame(RECOMMEND_FRAME, batches=[_cards("g", 5)], counts={CARD_SELECTOR: 5})
	page = FakePage("https://www.zhipin.com/verify.html?code=36", frames=[frame])

	with pytest.raises(BossRiskPageDetected):
		_session(page).collect_recommend_cards(max_cards=50)

	assert _scroll_count(page, frame) == 0  # 一次都没滚


# ── 抓取上限与去重 ──────────────────────────────────────────────


def test_collect_respects_max_cards_and_stops_scrolling():
	frame = FakeFrame(
		RECOMMEND_FRAME,
		batches=[_cards("a", 10), _cards("b", 10), _cards("c", 10), _cards("d", 10)],
		counts={CARD_SELECTOR: 10},
	)
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	cards = _session(page).collect_recommend_cards(max_cards=15)

	assert len(cards) == 15
	# 拿够就停：不会为了「滚到不再增长」把整个推荐池翻完
	assert _scroll_count(page, frame) < MAX_SCROLL_ROUNDS


def test_collect_deduplicates_by_geek_id_across_scrolls():
	repeated = _cards("same", 3)
	frame = FakeFrame(RECOMMEND_FRAME, batches=[repeated, repeated, repeated], counts={CARD_SELECTOR: 3})
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	cards = _session(page).collect_recommend_cards(max_cards=50)

	assert [c["id"] for c in cards] == ["same0", "same1", "same2"]


def test_collect_stops_when_card_count_stops_growing():
	frame = FakeFrame(RECOMMEND_FRAME, batches=[_cards("a", 4)], counts={CARD_SELECTOR: 4})
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	cards = _session(page).collect_recommend_cards(max_cards=100, stable_rounds=2)

	assert len(cards) == 4
	assert _scroll_count(page, frame) <= 3


def test_collect_with_zero_max_cards_does_nothing():
	frame = FakeFrame(RECOMMEND_FRAME, batches=[_cards("a", 5)], counts={CARD_SELECTOR: 5})
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	assert _session(page).collect_recommend_cards(max_cards=0) == []
	assert _scroll_count(page, frame) == 0


def test_collect_raises_when_recommend_frame_missing():
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[])

	with pytest.raises(BossUiSurfaceUnavailable):
		_session(page).collect_recommend_cards(max_cards=5)


# ── 滚动节奏：走节流且距离随机 ──────────────────────────────────


def test_every_scroll_goes_through_the_pacer():
	pacer = NoWaitPacer()
	frame = FakeFrame(
		RECOMMEND_FRAME,
		batches=[_cards("a", 3), _cards("b", 3), _cards("c", 3)],
		counts={CARD_SELECTOR: 3},
	)
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	_session(page, pacer=pacer).collect_recommend_cards(max_cards=100)

	assert pacer.waits == ["scroll"] * _scroll_count(page, frame)
	assert pacer.waits  # 确实滚过


def test_scroll_distance_is_randomised_not_constant():
	frame = FakeFrame(
		RECOMMEND_FRAME,
		batches=[_cards(chr(97 + i), 2) for i in range(12)],
		counts={CARD_SELECTOR: 2},
	)
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	_session(page).collect_recommend_cards(max_cards=100)

	# 匀速定距滚动本身就是自动化特征，这里要求实际产生了多种位移
	assert len(set(page.mouse.wheels)) > 1


def test_scrolling_uses_real_wheel_events_not_js_scrollby():
	"""window.scrollBy 直接改 scrollTop，不产生 wheel 事件序列，页面侧能分辨。"""
	frame = FakeFrame(
		RECOMMEND_FRAME,
		batches=[_cards("a", 2), _cards("b", 2), _cards("c", 2)],
		counts={CARD_SELECTOR: 2},
	)
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	_session(page).collect_recommend_cards(max_cards=100)

	assert page.mouse.wheels
	assert frame.js_scrolls == []


def test_scrolling_falls_back_to_js_when_frame_box_unknown():
	"""拿不到 iframe 位置时不能放弃滚动，回落 JS。"""
	frame = FakeFrame(
		RECOMMEND_FRAME,
		batches=[_cards("a", 2), _cards("b", 2)],
		counts={CARD_SELECTOR: 2},
		box=None,
	)
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	_session(page).collect_recommend_cards(max_cards=100)

	assert page.mouse.wheels == []
	assert frame.js_scrolls


def test_scroll_occasionally_looks_back_up():
	"""一路向下是机器特征；真人翻列表会回看。"""
	frame = FakeFrame(
		RECOMMEND_FRAME,
		batches=[_cards(chr(97 + i), 1) for i in range(30)],
		counts={CARD_SELECTOR: 1},
	)
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	_session(page, seed=7).collect_recommend_cards(max_cards=500, max_scroll_rounds=30)

	assert any(d < 0 for d in page.mouse.wheels), "30 轮滚动里应当出现回滚"


# ── 选择器体检 ──────────────────────────────────────────────────


def test_health_report_ok_when_cards_present():
	frame = FakeFrame(RECOMMEND_FRAME, counts={CARD_SELECTOR: 12})
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	report = _session(page).health_report()

	assert report.ok
	assert report.reason == "ok"


def test_health_report_flags_missing_selectors_before_work_starts():
	frame = FakeFrame(RECOMMEND_FRAME, counts={})
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	report = _session(page).health_report()

	assert not report.ok
	assert "recommend_card" in report.missing


def test_health_report_reports_risk_page_before_selector_check():
	frame = FakeFrame(RECOMMEND_FRAME, counts={CARD_SELECTOR: 12})
	page = FakePage("https://www.zhipin.com/verify.html", frames=[frame])

	report = _session(page).health_report()

	assert not report.ok
	assert "风控" in report.reason


def test_health_report_flags_missing_frame():
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[])

	report = _session(page).health_report()

	assert not report.ok
	assert "iframe" in report.reason


# ── 多子 profile：一个 Chrome 进程会暴露多个 context ─────────────


class FakeContext:
	def __init__(self, pages: list[FakePage]) -> None:
		self.pages = pages
		self.new_pages: list[FakePage] = []

	def new_page(self) -> FakePage:
		page = FakePage("about:blank")
		self.new_pages.append(page)
		self.pages.append(page)
		return page


def test_surface_page_found_in_a_later_context():
	"""contexts[0] 未必是登录着招聘者身份的那个 profile。"""
	selectors = BossRecruiterSelectors()
	target = FakePage("https://www.zhipin.com/web/chat/recommend?jobid=1")
	contexts = [
		FakeContext([FakePage("https://mail.example.com")]),
		FakeContext([FakePage("about:blank"), target]),
	]

	assert find_surface_page_in_contexts(contexts, SURFACE_RECOMMEND, selectors) is target


def test_surface_page_missing_across_all_contexts():
	selectors = BossRecruiterSelectors()
	contexts = [FakeContext([FakePage("about:blank")]), FakeContext([FakePage("https://example.com")])]

	assert find_surface_page_in_contexts(contexts, SURFACE_RECOMMEND, selectors) is None


def test_preferred_context_picks_the_one_already_on_zhipin():
	selectors = BossRecruiterSelectors()
	other = FakeContext([FakePage("https://example.com")])
	logged_in = FakeContext([FakePage("https://www.zhipin.com/web/chat/index")])

	assert preferred_context([other, logged_in], selectors) is logged_in


def test_preferred_context_falls_back_to_first_when_no_zhipin_page():
	selectors = BossRecruiterSelectors()
	first = FakeContext([FakePage("https://example.com")])
	second = FakeContext([FakePage("about:blank")])

	assert preferred_context([first, second], selectors) is first


# ── 与 API 通道的风控体系打通 ───────────────────────────────────


def test_ui_risk_shares_the_platform_risk_base_class():
	"""按 PlatformRiskError 捕获的执行器，也要能在「页面上看到风控」时终止。"""
	from boss_agent_cli.api.client import PlatformRiskError

	assert issubclass(BossRiskPageDetected, PlatformRiskError)


def test_ui_risk_carries_the_same_code_as_account_risk():
	from boss_agent_cli.api.client import AccountRiskError

	assert BossRiskPageDetected.code == AccountRiskError.code == "ACCOUNT_RISK"


def test_ui_risk_resolves_to_the_shared_recovery_contract():
	"""UI 通道与 API 通道给用户的恢复动作必须逐字一致，真源是 display。"""
	from boss_agent_cli.display import risk_error_contract

	page = FakePage("https://www.zhipin.com/verify.html?code=36")
	try:
		_session(page).guard()
	except BossRiskPageDetected as exc:
		recovery, hints = risk_error_contract(exc.code)
	else:  # pragma: no cover - guard 必须抛
		raise AssertionError("guard 应当抛出风控异常")

	assert "停止自动化访问" in recovery
	assert hints["next_actions"]


def test_logged_out_is_not_a_risk_error():
	"""掉线是登录态问题，不该被执行器当成风控停批。"""
	from boss_agent_cli.api.client import PlatformRiskError

	assert not issubclass(BossSessionLoggedOut, PlatformRiskError)


# ── 点击带指针轨迹 ──────────────────────────────────────────────

BUTTON_BOX = {"x": 200.0, "y": 300.0, "width": 120.0, "height": 40.0}


def test_human_click_moves_the_pointer_before_clicking():
	"""零位移的点击是最廉价的自动化破绽。"""
	page = FakePage("https://www.zhipin.com/web/chat/recommend")
	locator = FakeLocator(1, box=BUTTON_BOX)

	assert _session(page).human_click(locator) is True

	assert page.mouse.moves, "点击前应当有指针移动"
	assert len(page.mouse.clicks) == 1
	assert locator.direct_clicks == 0


def test_click_lands_inside_the_box_but_not_dead_center():
	"""每次都精准命中正中心也是自动化特征。"""
	page = FakePage("https://www.zhipin.com/web/chat/recommend")
	centre = (BUTTON_BOX["x"] + BUTTON_BOX["width"] / 2, BUTTON_BOX["y"] + BUTTON_BOX["height"] / 2)

	landings = []
	for seed in range(12):
		local_page = FakePage("https://www.zhipin.com/web/chat/recommend")
		_session(local_page, seed=seed).human_click(FakeLocator(1, box=BUTTON_BOX))
		landings.append(local_page.mouse.clicks[0])

	for x, y in landings:
		assert BUTTON_BOX["x"] <= x <= BUTTON_BOX["x"] + BUTTON_BOX["width"]
		assert BUTTON_BOX["y"] <= y <= BUTTON_BOX["y"] + BUTTON_BOX["height"]
	assert len(set(landings)) > 1, "落点应当分散"
	assert centre not in landings
	assert page.mouse.clicks == []


def test_pointer_moves_in_steps_not_one_jump():
	page = FakePage("https://www.zhipin.com/web/chat/recommend")

	_session(page).human_click(FakeLocator(1, box=BUTTON_BOX))

	low, high = POINTER_STEPS_RANGE
	assert all(low <= steps <= high for _, _, steps in page.mouse.moves)


def test_human_click_uses_the_write_pace_for_outreach():
	"""打招呼这类触达要走最慢的档位。"""
	pacer = NoWaitPacer()
	page = FakePage("https://www.zhipin.com/web/chat/recommend")

	_session(page, pacer=pacer).human_click(FakeLocator(1, box=BUTTON_BOX), kind="write")

	assert pacer.waits == ["write"]
	assert pacer.marks == ["write"]


def test_human_click_falls_back_when_element_has_no_box():
	"""元素不可见时不能假装点过了。"""
	page = FakePage("https://www.zhipin.com/web/chat/recommend")
	locator = FakeLocator(1, box=None)

	assert _session(page).human_click(locator) is False

	assert locator.direct_clicks == 1
	assert page.mouse.clicks == []


def test_human_click_refuses_to_act_on_a_risk_page():
	page = FakePage("https://www.zhipin.com/verify.html?code=36")
	locator = FakeLocator(1, box=BUTTON_BOX)

	with pytest.raises(BossRiskPageDetected):
		_session(page).human_click(locator)

	assert locator.direct_clicks == 0
	assert page.mouse.clicks == []


def test_pointer_position_carries_over_between_clicks():
	"""每次都从 (0,0) 起步比瞬移更显眼。"""
	page = FakePage("https://www.zhipin.com/web/chat/recommend")
	session = _session(page)

	session.human_click(FakeLocator(1, box=BUTTON_BOX))
	first_end = page.mouse.moves[-1][:2]
	session.human_click(FakeLocator(1, box={"x": 600.0, "y": 700.0, "width": 80.0, "height": 30.0}))
	second_start = page.mouse.moves[len(page.mouse.moves) - 1][:2]

	assert first_end != (0.0, 0.0)
	assert second_start != first_end
