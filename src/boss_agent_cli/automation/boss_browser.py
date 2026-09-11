"""BOSS 直聘招聘者侧 UI 自动化会话（CDP 复用用户已登录的浏览器）。

存在的理由：BOSS 侧的 UI 动作（收藏 / 打招呼 / 同意附件）此前完全没有代码支撑，
由 AI 每轮现写 patchright，只有 SOP 散文在约束——而恰恰是这条通道风险最高。
项目里那套节流与 context 复用只作用在低风险的 API 通道上。

本模块把三件「写错就掉线」的机械动作固化下来：

1. **只复用，不导航**。连上 CDP 后在用户已有的全部 context 里找已打开的页签
   （同一 user-data-dir 下开了多个子 profile 时会有多个 context，顺序不保证）。
   ``new_context()`` 建的是隔离上下文、不共享 Cookie，在里面打开招聘页等于未登录
   会话；而 ``page.goto()`` 是整页冷启动，会触发一次完整鉴权握手，凭据稍有不一致
   就被判失效并踢下线（实测：手动点侧边栏正常，自动化导航必掉线）。
   默认找不到页签就报错让用户自己点开，只有显式 ``allow_open`` 才在**同一
   context**里新开页签——同 profile 共享 Cookie，等价于用户手动开新标签。
2. **每个动作前后检风控与掉线**，命中即抛异常停手，而不是继续往下跑。
3. **滚动走节流且随机、且有硬上限**。固定 1s 一次的匀速滚动是采集特征；
   一次拉全量推荐池（实测约 195 张）是采集行为而非浏览行为。
"""

from __future__ import annotations

import random
import time
from pathlib import Path
from typing import Any, Callable, Protocol, cast

from boss_agent_cli.api.client import PlatformRiskError
from boss_agent_cli.automation.human_pacing import (
	ActionPacer,
	aim_pause_seconds,
	point_in_box,
	pointer_path,
	scroll_delta,
)
from boss_agent_cli.automation.boss_selectors import (
	SURFACE_CHAT,
	SURFACE_RECOMMEND,
	SURFACE_SEARCH,
	BossRecruiterSelectors,
	SelectorGroup,
	SelectorHealthReport,
)

__all__ = [
	"SURFACE_CHAT",
	"SURFACE_RECOMMEND",
	"SURFACE_SEARCH",
	"BossRecruiterUiSession",
	"BossRiskPageDetected",
	"BossSessionLoggedOut",
	"BossUiSurfaceUnavailable",
	"attach_recruiter_surface",
	"find_surface_page",
	"find_surface_page_in_contexts",
	"preferred_context",
]

#: 滚动轮次硬上限，防止页面异常时无限滚。
MAX_SCROLL_ROUNDS = 40

#: 指针移动的分步数范围，交给 Playwright 的 ``steps`` 参数。
#: 一步到位 = 瞬移，是零成本就能避免的自动化伪影。
POINTER_STEPS_RANGE = (8, 24)


class LocatorLike(Protocol):
	def count(self) -> int: ...


class MouseLike(Protocol):
	def move(self, x: float, y: float, *, steps: int = 1) -> None: ...
	def click(self, x: float, y: float) -> None: ...
	def wheel(self, delta_x: float, delta_y: float) -> None: ...


class FrameLike(Protocol):
	url: str

	def locator(self, selector: str) -> LocatorLike: ...
	def evaluate(self, expression: str) -> Any: ...


class PageLike(Protocol):
	url: str

	@property
	def frames(self) -> list[Any]: ...
	@property
	def mouse(self) -> MouseLike: ...
	def title(self) -> str: ...
	def content(self) -> str: ...
	def locator(self, selector: str) -> LocatorLike: ...
	def evaluate(self, expression: str) -> Any: ...


class BossUiSurfaceUnavailable(RuntimeError):
	"""目标工作面没有已打开的页签，且未获准自行打开。"""


class BossRiskPageDetected(PlatformRiskError):
	"""命中平台风控页。调用方必须停手转人工，绝不自动重试或绕过。

	继承 ``PlatformRiskError`` 是为了让 UI 通道与 API 通道的风控走同一条终止分支：
	按基类捕获的执行器（福利筛选线程池、batch-greet、wizard runner）不必再为
	「页面上看到风控」单独加分支。``code`` 取 ``ACCOUNT_RISK``——BOSS 的风控页
	URL 本身就是 ``verify.html?code=36``，与账号风控是同一个码。
	恢复动作文案由 ``display.risk_error_contract(exc.code)` 给出，与 API 通道逐字一致。
	"""

	code = "ACCOUNT_RISK"


class BossSessionLoggedOut(RuntimeError):
	"""会话已失效（页面跳到登录态）。停手，等用户重新登录。"""


_CARD_EXTRACT_JS = """
() => {
	const out = [];
	document.querySelectorAll(%(selector)s).forEach((el) => {
		// 遍历取 xlink:href：`use[xlink:href]` 这个 CSS 选择器在 evaluate 里非法。
		let gender = '';
		el.querySelectorAll('use').forEach((u) => {
			const href = u.getAttribute('xlink:href') || u.getAttribute('href') || '';
			if (href.indexOf(%(female)s) >= 0) { gender = 'female'; }
			else if (href.indexOf(%(male)s) >= 0) { gender = 'male'; }
		});
		const img = el.querySelector('.avatar img');
		out.push({
			id: el.getAttribute('data-geek') || '',
			name: img ? (img.getAttribute('alt') || '') : '',
			gender: gender,
			text: el.innerText || '',
		});
	});
	return out;
}
"""


def attach_recruiter_surface(
	*,
	cdp_url: str | None,
	surface: str,
	allow_open: bool = False,
	selectors: BossRecruiterSelectors | None = None,
	diagnostics_dir: Path | None = None,
) -> "BossRecruiterUiSession":
	"""连上用户的 CDP 浏览器，复用已打开的目标页签。

	``allow_open`` 只在无人值守（定时巡检）时才该开启：它会在**同一 context**
	里新开页签，共享用户的登录 Cookie；任何情况下都不会创建新 context。
	"""
	from patchright.sync_api import sync_playwright

	from boss_agent_cli.auth.browser import probe_cdp

	config = selectors or BossRecruiterSelectors()
	endpoint = cdp_url or "http://127.0.0.1:9222"
	ws_url = probe_cdp(endpoint) or endpoint
	pw = sync_playwright().start()
	try:
		browser = pw.chromium.connect_over_cdp(ws_url)
	except Exception as exc:
		pw.stop()
		raise BossUiSurfaceUnavailable(f"无法连接 CDP 浏览器 {endpoint}：{exc}") from exc

	if not browser.contexts:
		pw.stop()
		raise BossUiSurfaceUnavailable("CDP 浏览器没有可用 context；请确认调试浏览器已启动并已登录")

	# 只用用户已有的 context：new_context() 不共享 Cookie，在里面开招聘页 = 未登录会话。
	# 遍历全部 context 而不是取 contexts[0]：同一 user-data-dir 下开了多个子 profile 时，
	# 一个 Chrome 进程会暴露多个 context，contexts[0] 未必是登录着招聘者身份的那个。
	page = find_surface_page_in_contexts(browser.contexts, surface, config)
	if page is None:
		if not allow_open:
			pw.stop()
			raise BossUiSurfaceUnavailable(_surface_hint(surface, config))
		context = preferred_context(browser.contexts, config)
		page = context.new_page()
		page.goto(_surface_url(surface, config), wait_until="domcontentloaded", timeout=20000)

	return BossRecruiterUiSession(
		_as_page_like(page), surface=surface, selectors=config, diagnostics_dir=diagnostics_dir, _pw=pw
	)


def _as_page_like(page: Any) -> PageLike:
	"""patchright 的 Page 结构上满足 PageLike，但 mypy 认不出属性 vs property 的等价。"""
	return cast("PageLike", page)


def find_surface_page(pages: list[Any], surface: str, selectors: BossRecruiterSelectors) -> Any | None:
	"""在已打开的页签里找到属于该工作面的那个。"""
	fragments = selectors.url_fragments(surface)
	if not fragments:
		return None
	for page in pages:
		url = getattr(page, "url", "") or ""
		if any(fragment in url for fragment in fragments):
			return page
	return None


def find_surface_page_in_contexts(contexts: list[Any], surface: str, selectors: BossRecruiterSelectors) -> Any | None:
	"""在所有 context 的所有页签里找目标工作面。

	多子 profile 场景下 context 不止一个，且顺序不保证登录态在前，所以要全扫。
	"""
	for context in contexts:
		page = find_surface_page(getattr(context, "pages", None) or [], surface, selectors)
		if page is not None:
			return page
	return None


def preferred_context(contexts: list[Any], selectors: BossRecruiterSelectors) -> Any:
	"""allow_open 时该在哪个 context 里开页签。

	优先选已经有 zhipin 页面的那个——它大概率就是用户登录着的 profile；
	都没有才回落第一个。
	"""
	known_fragments = tuple(
		fragment for fragments in selectors.surface_url_fragments.values() for fragment in fragments
	)
	for context in contexts:
		for page in getattr(context, "pages", None) or []:
			url = getattr(page, "url", "") or ""
			if "zhipin.com" in url or any(fragment in url for fragment in known_fragments):
				return context
	return contexts[0]


def _surface_url(surface: str, selectors: BossRecruiterSelectors) -> str:
	fragments = selectors.url_fragments(surface)
	path = fragments[0] if fragments else "/web/chat/index"
	return f"https://www.zhipin.com{path}"


def _surface_hint(surface: str, selectors: BossRecruiterSelectors) -> str:
	label = {
		SURFACE_RECOMMEND: "推荐牛人",
		SURFACE_SEARCH: "搜索牛人",
		SURFACE_CHAT: "沟通",
	}.get(surface, surface)
	return (
		f"浏览器里没有打开的「{label}」页签。请在调试浏览器中手动点开该页面后重试"
		f"（自动导航会触发整页冷启动，实测可能导致掉线，故默认不自动跳转）。"
		f"页面地址：{_surface_url(surface, selectors)}"
	)


class BossRecruiterUiSession:
	"""挂在用户已登录页面上的招聘者 UI 会话。"""

	def __init__(
		self,
		page: PageLike,
		*,
		surface: str,
		selectors: BossRecruiterSelectors | None = None,
		pacer: ActionPacer | None = None,
		rng: random.Random | None = None,
		sleep_fn: Callable[[float], None] = time.sleep,
		diagnostics_dir: Path | None = None,
		_pw: Any = None,
	) -> None:
		self._page = page
		self._surface = surface
		self._selectors = selectors or BossRecruiterSelectors()
		self._pacer = pacer or ActionPacer()
		self._rng = rng or random.Random()
		self._sleep = sleep_fn
		self._diagnostics_dir = diagnostics_dir
		self._pw = _pw
		# 指针当前位置。Playwright 不暴露它，自己记账才能生成连续轨迹
		# ——每次都从 (0,0) 起步是比瞬移更显眼的伪影。
		self._pointer: tuple[float, float] = (0.0, 0.0)

	@property
	def page(self) -> PageLike:
		return self._page

	@property
	def selectors(self) -> BossRecruiterSelectors:
		return self._selectors

	def detect_risk_page(self) -> str | None:
		"""命中平台风控页返回原因，否则 None。"""
		url = getattr(self._page, "url", "") or ""
		for fragment in self._selectors.risk_url_fragments:
			if fragment in url:
				return f"命中风控页（URL 含 {fragment}）：停手转人工，绝不自动重试"
		content = _safe_content(self._page)
		for keyword in self._selectors.risk_keywords:
			if keyword in content:
				return f"命中风控页（页面含「{keyword}」）：停手转人工，绝不自动重试"
		return None

	def detect_logged_out(self) -> str | None:
		"""会话已失效返回原因，否则 None。"""
		url = getattr(self._page, "url", "") or ""
		for fragment in self._selectors.logged_out_url_fragments:
			if fragment in url:
				return f"会话已失效（URL 跳到 {fragment}）：请重新登录后再继续"
		content = _safe_content(self._page)
		for keyword in self._selectors.logged_out_keywords:
			if keyword in content:
				return f"会话已失效（页面含「{keyword}」）：请重新登录后再继续"
		return None

	def guard(self) -> None:
		"""每个动作前后调用：风控或掉线立刻抛异常，不给调用方继续跑的机会。"""
		risk = self.detect_risk_page()
		if risk:
			raise BossRiskPageDetected(risk)
		logged_out = self.detect_logged_out()
		if logged_out:
			raise BossSessionLoggedOut(logged_out)

	def health_report(self) -> SelectorHealthReport:
		"""开工前体检：风控 / 掉线 / 目标 frame / 必需选择器。"""
		risk = self.detect_risk_page()
		if risk:
			return self._report(False, risk)
		logged_out = self.detect_logged_out()
		if logged_out:
			return self._report(False, logged_out)
		frame = self.surface_frame()
		if frame is None:
			fragments = self._selectors.frame_fragments(self._surface)
			return self._report(False, f"未找到工作面 iframe（应含 {'/'.join(fragments) or '?'}）")
		missing = [group.name for group in self._selectors.required_groups(self._surface) if _count(frame, group) == 0]
		if missing:
			return self._report(False, f"选择器体检未通过，缺失：{', '.join(missing)}", tuple(missing))
		return self._report(True, "ok")

	def surface_frame(self) -> FrameLike | None:
		"""取该工作面的 iframe。

		推荐流要额外排除收藏互动页——它的 frame URL 是推荐 frame URL 的前缀，
		不排除就会选错（实测踩过）。
		"""
		fragments = self._selectors.frame_fragments(self._surface)
		if not fragments:
			return None
		excludes = self._selectors.recommend_frame_excludes if self._surface == SURFACE_RECOMMEND else ()
		for frame in getattr(self._page, "frames", None) or []:
			url = getattr(frame, "url", "") or ""
			if any(bad in url for bad in excludes):
				continue
			if any(fragment in url for fragment in fragments):
				return frame
		return None

	def collect_recommend_cards(
		self,
		*,
		max_cards: int,
		stable_rounds: int = 2,
		max_scroll_rounds: int = MAX_SCROLL_ROUNDS,
	) -> list[dict[str, str]]:
		"""滚动抓取推荐流卡片，按 ``max_cards`` 上限停止。

		有上限是关键：一次拉全量推荐池是采集行为，不是浏览行为。挑 5 个人
		不需要看完 195 张卡。卡片按 encryptGeekId 去重——滚动会让同一张卡
		重复进 DOM，按文本做 key 会因截断撞车。
		"""
		if max_cards <= 0:
			return []
		frame = self.surface_frame()
		if frame is None:
			raise BossUiSurfaceUnavailable("未找到推荐流 iframe；请确认浏览器停在推荐牛人页")

		selector = _first_present_selector(frame, self._selectors.recommend_card)
		collected: dict[str, dict[str, str]] = {}
		stable = 0

		for _ in range(max_scroll_rounds):
			self.guard()
			before = len(collected)
			for card in self._extract_cards(frame, selector):
				key = card.get("id") or card.get("text", "")[:64]
				if key:
					collected.setdefault(key, card)
			if len(collected) >= max_cards:
				break
			if len(collected) == before:
				stable += 1
				if stable >= stable_rounds:
					break
			else:
				stable = 0
			self._pacer.wait("scroll")
			self._scroll_once(frame, scroll_delta(self._rng))
			self._pacer.mark("scroll")

		return list(collected.values())[:max_cards]

	def human_click(self, locator: Any, *, kind: str = "click") -> bool:
		"""把指针移过去再点，而不是凭空触发点击。

		零位移的点击是自动化最廉价的破绽：真人要先把鼠标挪过来、落点有偏差、
		按下前还有一瞬的停顿。拿不到元素框（元素不可见 / 已脱离文档）时回落到
		locator 自己的 click，并返回 False 让调用方知道没走指针路径。
		"""
		self.guard()
		self._pacer.wait(kind)
		try:
			box = locator.bounding_box()
		except Exception:
			box = None

		moved = False
		if box:
			target = point_in_box(box, self._rng)
			moved = self._move_pointer(target)
			self._sleep(aim_pause_seconds(self._rng))
		if moved:
			mouse = self._mouse()
			if mouse is not None:
				mouse.click(*self._pointer)
			else:
				moved = False
		if not moved:
			locator.click()

		self._pacer.mark(kind)
		self.guard()
		return moved

	def pause(self, kind: str = "read") -> None:
		"""按动作档位停一拍。调用方在两个动作之间显式留白时用。"""
		self._pacer.wait(kind)
		self._pacer.mark(kind)

	def _mouse(self) -> MouseLike | None:
		mouse = getattr(self._page, "mouse", None)
		return cast("MouseLike", mouse) if mouse is not None else None

	def _move_pointer(self, target: tuple[float, float]) -> bool:
		"""沿带抖动的轨迹把指针移到目标，成功返回 True。"""
		mouse = self._mouse()
		if mouse is None:
			return False
		try:
			for point in pointer_path(self._pointer, target, self._rng):
				mouse.move(point[0], point[1], steps=self._rng.randint(*POINTER_STEPS_RANGE))
				self._pointer = point
		except Exception:
			return False
		self._pointer = target
		return True

	def _scroll_once(self, frame: FrameLike, delta: int) -> None:
		"""优先用真实滚轮事件；拿不到指针或 frame 位置时回落 JS 滚动。

		``window.scrollBy`` 是直接改 scrollTop，不产生 wheel 事件序列——页面侧
		能分辨。滚轮作用于指针下方的元素，所以要先把指针落进 frame 区域内。
		"""
		mouse = self._mouse()
		if mouse is not None:
			box = self._frame_box(frame)
			if box and self._move_pointer(point_in_box(box, self._rng)):
				try:
					mouse.wheel(0, delta)
					return
				except Exception:
					pass
		try:
			frame.evaluate(f"() => window.scrollBy(0, {delta})")
		except Exception:
			pass

	@staticmethod
	def _frame_box(frame: FrameLike) -> dict[str, float] | None:
		"""iframe 元素在页面里的位置，用于把指针落进去。"""
		try:
			element = frame.frame_element()  # type: ignore[attr-defined]
			box = element.bounding_box()
		except Exception:
			return None
		return box if isinstance(box, dict) else None

	def close(self) -> None:
		"""只断开自动化连接，不关用户的浏览器和页签。"""
		if self._pw is not None:
			try:
				self._pw.stop()
			except Exception:
				pass
			self._pw = None

	def _extract_cards(self, frame: FrameLike, selector: str) -> list[dict[str, str]]:
		script = _CARD_EXTRACT_JS % {
			"selector": _js_string(selector),
			"female": _js_string(self._selectors.gender_icon_female),
			"male": _js_string(self._selectors.gender_icon_male),
		}
		try:
			raw = frame.evaluate(script)
		except Exception:
			return []
		if not isinstance(raw, list):
			return []
		return [item for item in raw if isinstance(item, dict)]

	def _report(self, ok: bool, reason: str, missing: tuple[str, ...] = ()) -> SelectorHealthReport:
		return SelectorHealthReport(
			ok=ok,
			reason=reason,
			missing=missing,
			url=getattr(self._page, "url", "") or "",
			title=_safe_title(self._page),
		)


def _first_present_selector(frame: FrameLike, group: SelectorGroup) -> str:
	for selector in group.selectors:
		if _count_selector(frame, selector) > 0:
			return selector
	return group.selectors[0]


def _count(frame: FrameLike, group: SelectorGroup) -> int:
	return max((_count_selector(frame, selector) for selector in group.selectors), default=0)


def _count_selector(frame: FrameLike, selector: str) -> int:
	try:
		return int(frame.locator(selector).count())
	except Exception:
		return 0


def _js_string(value: str) -> str:
	return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _safe_content(page: Any) -> str:
	try:
		return str(page.content())
	except Exception:
		return ""


def _safe_title(page: Any) -> str:
	try:
		return str(page.title())
	except Exception:
		return ""
