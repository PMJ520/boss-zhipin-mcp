"""平台无关的选择器容器与健康报告。

`zhilian_selectors` 与 `boss_selectors` 共用这两个结构：选择器外置的收益是
页面改版时只改一个文件、且能在开工前体检出「结构变了」，而不是跑到一半才发现
点不动——这一点两个平台没有差别，故抽到基类避免重复定义。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SelectorGroup:
	"""一组等价选择器，按优先级排列，命中第一个可用的即可。

	多写几个候选是刻意的：平台前端改版通常只动其中一层（class 名换了但
	data 属性还在，或反之），有备选就不会一次改版全线瘫痪。
	"""

	name: str
	selectors: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SelectorHealthReport:
	ok: bool
	reason: str
	missing: tuple[str, ...] = ()
	url: str = ""
	title: str = ""
	screenshot_path: str = ""
