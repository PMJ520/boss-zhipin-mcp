"""BOSS 招聘者 UI 自动化会话测试。

守的是三条「写错就掉线」的不变量：只复用不导航、风控/掉线即停手、
滚动有上限且不匀速。
"""

from __future__ import annotations

import pytest

from boss_agent_cli.automation.boss_browser import (
	MAX_SCROLL_ROUNDS,
	SURFACE_RECOMMEND,
	SURFACE_SEARCH,
	BossRecruiterUiSession,
	BossRiskPageDetected,
	BossSessionLoggedOut,
	BossUiSurfaceUnavailable,
	find_surface_page,
	find_surface_page_in_contexts,
	preferred_context,
)
from boss_agent_cli.automation.boss_selectors import BossRecruiterSelectors


class FakeLocator:
	def __init__(self, count: int) -> None:
		self._count = count

	def count(self) -> int:
		return self._count


class FakeFrame:
	"""推荐流 iframe：每次 scrollBy 之后多出一批卡片。"""

	def __init__(
		self, url: str, *, batches: list[list[dict[str, str]]] | None = None, counts: dict[str, int] | None = None
	) -> None:
		self.url = url
		self._batches = batches or []
		self._counts = counts or {}
		self.scrolls: list[str] = []
		self._round = 0

	def locator(self, selector: str) -> FakeLocator:
		return FakeLocator(self._counts.get(selector, 0))

	def evaluate(self, expression: str) -> object:
		if "scrollBy" in expression:
			self.scrolls.append(expression)
			self._round += 1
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

	def content(self) -> str:
		return self._content

	def title(self) -> str:
		return self._title

	def locator(self, selector: str) -> FakeLocator:
		return FakeLocator(0)

	def evaluate(self, expression: str) -> object:
		return None


class NoWaitThrottle:
	"""不真的 sleep，只记录调用次数——测试要快。"""

	def __init__(self) -> None:
		self.waits = 0

	def wait(self) -> None:
		self.waits += 1

	def mark(self) -> None:
		return None


CARD_SELECTOR = "li.card-item"
RECOMMEND_FRAME = "https://www.zhipin.com/web/frame/recommend/?jobid=abc"
INTERACTION_FRAME = "https://www.zhipin.com/web/frame/recommend/interaction?status=9"


def _session(page: FakePage, surface: str = SURFACE_RECOMMEND) -> BossRecruiterUiSession:
	return BossRecruiterUiSession(page, surface=surface, throttle=NoWaitThrottle())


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

	assert frame.scrolls == []  # 一次都没滚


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
	assert len(frame.scrolls) < MAX_SCROLL_ROUNDS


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
	assert len(frame.scrolls) <= 3


def test_collect_with_zero_max_cards_does_nothing():
	frame = FakeFrame(RECOMMEND_FRAME, batches=[_cards("a", 5)], counts={CARD_SELECTOR: 5})
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	assert _session(page).collect_recommend_cards(max_cards=0) == []
	assert frame.scrolls == []


def test_collect_raises_when_recommend_frame_missing():
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[])

	with pytest.raises(BossUiSurfaceUnavailable):
		_session(page).collect_recommend_cards(max_cards=5)


# ── 滚动节奏：走节流且距离随机 ──────────────────────────────────


def test_every_scroll_goes_through_the_throttle():
	throttle = NoWaitThrottle()
	frame = FakeFrame(
		RECOMMEND_FRAME,
		batches=[_cards("a", 3), _cards("b", 3), _cards("c", 3)],
		counts={CARD_SELECTOR: 3},
	)
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])
	session = BossRecruiterUiSession(page, surface=SURFACE_RECOMMEND, throttle=throttle)

	session.collect_recommend_cards(max_cards=100)

	assert throttle.waits == len(frame.scrolls)
	assert throttle.waits > 0


def test_scroll_distance_is_randomised_not_constant():
	frame = FakeFrame(
		RECOMMEND_FRAME,
		batches=[_cards(chr(97 + i), 2) for i in range(12)],
		counts={CARD_SELECTOR: 2},
	)
	page = FakePage("https://www.zhipin.com/web/chat/recommend", frames=[frame])

	_session(page).collect_recommend_cards(max_cards=100)

	distances = {expr for expr in frame.scrolls}
	# 匀速定距滚动本身就是自动化特征，这里要求实际产生了多种距离
	assert len(distances) > 1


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
