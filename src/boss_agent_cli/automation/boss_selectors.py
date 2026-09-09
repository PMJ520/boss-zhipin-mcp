"""BOSS 直聘招聘者侧 UI 自动化的选择器定义。

这些选择器此前散落在三份 SOP 的散文里，每轮任务由 AI 现写进 patchright 代码。
外置到这里有两个收益：页面改版时只改本文件、以及能在开工前做一次选择器体检
（把「跑到一半点不动」提前成「开工前红灯」）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from boss_agent_cli.automation.selectors_base import SelectorGroup, SelectorHealthReport

__all__ = [
	"SURFACE_CHAT",
	"SURFACE_RECOMMEND",
	"SURFACE_SEARCH",
	"BossRecruiterSelectors",
	"SelectorGroup",
	"SelectorHealthReport",
]

#: 三个招聘者工作面，与三条 SOP 一一对应。
SURFACE_RECOMMEND = "recommend"
SURFACE_SEARCH = "search"
SURFACE_CHAT = "chat"


@dataclass(frozen=True, slots=True)
class BossRecruiterSelectors:
	"""BOSS 招聘者页面的选择器与 URL 片段。

	URL 用「片段包含」判断而非全等：页面 URL 常带 jobid / lid 等查询参数，
	全等匹配会漏。
	"""

	#: 各工作面的 URL 片段。用于识别用户已经打开的页签属于哪个面。
	surface_url_fragments: dict[str, tuple[str, ...]] = field(
		default_factory=lambda: {
			SURFACE_RECOMMEND: ("/web/chat/recommend",),
			SURFACE_SEARCH: ("/web/chat/search",),
			SURFACE_CHAT: ("/web/chat/index",),
		}
	)

	#: 各工作面的 iframe URL 片段。BOSS 把列表渲染在 iframe 里，操作要落到 frame 上。
	surface_frame_fragments: dict[str, tuple[str, ...]] = field(
		default_factory=lambda: {
			SURFACE_RECOMMEND: ("/web/frame/recommend/",),
			SURFACE_SEARCH: ("/web/frame/search/",),
			SURFACE_CHAT: ("/web/frame/chat/",),
		}
	)

	#: 推荐流 frame 必须排除的片段——收藏互动页的 frame URL 是推荐 frame 的前缀，
	#: 不排除会选错 frame（实测踩过，见 SOP「常见坑」）。
	recommend_frame_excludes: tuple[str, ...] = ("/web/frame/recommend/interaction",)

	#: 风控页特征：URL 片段命中任一即判定为风控拦截。
	risk_url_fragments: tuple[str, ...] = ("verify.html", "_security_check")

	#: 风控页特征：正文关键词。URL 未变但页面已换成验证内容时兜底。
	risk_keywords: tuple[str, ...] = (
		"安全验证",
		"账号可能存在异常访问行为",
		"操作过于频繁",
		"请完成验证",
	)

	#: 掉线特征：出现即说明会话已失效，必须立刻停手而不是继续操作。
	logged_out_url_fragments: tuple[str, ...] = ("/web/user/?ka=header-login", "/web/user/login")
	logged_out_keywords: tuple[str, ...] = ("请先登录", "登录后查看")

	recommend_card: SelectorGroup = SelectorGroup(
		"recommend_card",
		(
			"li.card-item",
			"[data-geek]",
			"li[class*='card']",
		),
	)
	recommend_greet_button: SelectorGroup = SelectorGroup(
		"recommend_greet_button",
		(
			"button:has-text('打招呼')",
			"[class*='btn'][class*='greet']",
		),
	)
	search_card: SelectorGroup = SelectorGroup(
		"search_card",
		(
			".search-geek-avatar img",
			".geek-item .name",
			"[class*='geek'][class*='card']",
		),
	)
	favorite_button: SelectorGroup = SelectorGroup(
		"favorite_button",
		(
			".like-icon-and-text",
			"[class*='like'][class*='text']",
			"button:has-text('收藏')",
		),
	)
	chat_conversation_item: SelectorGroup = SelectorGroup(
		"chat_conversation_item",
		(
			"li.geek-item",
			"[class*='chat'][class*='item']",
			".conversation-item",
		),
	)
	consent_button: SelectorGroup = SelectorGroup(
		"consent_button",
		(
			"button:text-is('同意')",
			"text=同意",
		),
	)

	#: 推荐流卡片的性别图标。BOSS 推荐流没有 API 的 gender 字段，只能读头像图标。
	#: 仅在用户显式要求且有合规依据时才使用——默认不按性别过滤，见 SOP 安全红线。
	gender_icon_female: str = "#icon-icon-woman"
	gender_icon_male: str = "#icon-icon-man"

	def frame_fragments(self, surface: str) -> tuple[str, ...]:
		return self.surface_frame_fragments.get(surface, ())

	def url_fragments(self, surface: str) -> tuple[str, ...]:
		return self.surface_url_fragments.get(surface, ())

	def required_groups(self, surface: str) -> tuple[SelectorGroup, ...]:
		"""某个工作面开工前必须存在的选择器组。"""
		if surface == SURFACE_RECOMMEND:
			return (self.recommend_card,)
		if surface == SURFACE_SEARCH:
			return (self.search_card,)
		if surface == SURFACE_CHAT:
			return (self.chat_conversation_item,)
		return ()
