"""把自动化动作的**形状**收敛到真人工作流：节律、指针轨迹、滚动量。

这不是指纹伪装，也不绕任何检测——是去掉「自动化把人类工作流做糙了」留下的伪影：
匀速定距的滚动、零位移的点击、毫秒级的连续动作。真人看、想、点都有抖动，
而这些伪影恰恰是平台最容易拿来判定的特征。

纯函数 + 可注入 ``random.Random``，便于确定性测试；真正碰浏览器的部分在
``boss_browser``。
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass
from typing import Callable

from boss_agent_cli.api.throttle import RequestThrottle

__all__ = [
	"ACTION_DELAYS",
	"ActionPacer",
	"FLOOR_JITTER",
	"BACKTRACK_CHANCE",
	"SCROLL_BACKTRACK_RANGE",
	"SCROLL_FORWARD_RANGE",
	"Point",
	"aim_pause_seconds",
	"point_in_box",
	"pointer_path",
	"scroll_delta",
]

Point = tuple[float, float]

#: 各类动作的间隔档位 ``(硬下限, 上界)``，秒。
#:
#: ``RequestThrottle`` 把这个区间当成**均值与标准差**（mean=中点、std=区间/4），
#: 所以采样是一条有尾巴的钟形曲线——实测 ``write`` 档均值 14.2s，但约 2.2% 的样本
#: 低于 8s，20 万次采样里出现过 0.8s。两次触达之间偶尔隔 0.8 秒比匀速 8 秒更糟，
#: 所以 ``ActionPacer`` 在高斯之上再压一道**硬地板**（见 ``FLOOR_JITTER``）：
#: 随机保留，但永远不会比下限更快。
#:
#: 比 API 通道的 (1.5, 3.0) 明显放慢：UI 动作对应真人的看、想、点。
#: ``write`` 最慢——触达不可撤回，慢比快值钱。
ACTION_DELAYS: dict[str, tuple[float, float]] = {
	"scroll": (3.0, 8.0),
	"read": (2.0, 6.0),
	"click": (5.0, 12.0),
	"write": (8.0, 20.0),
}

#: 正向滚动的距离范围（像素）。
SCROLL_FORWARD_RANGE = (600, 2000)

#: 回滚（往上看一眼）的距离范围。人翻列表会来回看，一路向下是机器特征。
SCROLL_BACKTRACK_RANGE = (150, 400)

#: 每次滚动有多大概率是回滚。
BACKTRACK_CHANCE = 0.15

#: 点击前的瞄准停顿范围（秒）。指针到位后人还要认一下再按。
AIM_PAUSE_RANGE = (0.12, 0.45)

#: 触地反弹的抖动上限（秒）。被地板截断的样本如果一律补到恰好等于下限，
#: 会在下限处堆出一根尖峰（比如一堆精确的 8.000s）——那本身就是可测的伪影。
#: 把它们摊到 ``[下限, 下限+FLOOR_JITTER]`` 上，分布仍然平滑。
FLOOR_JITTER = 1.5


@dataclass(frozen=True)
class _Kind:
	"""动作类型的节流器句柄，仅内部使用。"""

	name: str
	throttle: RequestThrottle


class ActionPacer:
	"""按动作类型分档的节律器，高斯随机 + 硬地板。

	每个 kind 有独立的 ``RequestThrottle``（高斯延迟 + 突发惩罚 + 5% 长停顿），
	所以「连点三次」和「滚三屏」各自累积各自的突发惩罚，不会互相抵消。
	未登记的 kind 回落到 ``read`` 档，而不是不等待——宁可慢，不可漏。

	地板是必须的：高斯分布有尾巴，``write`` 档实测约 2.2% 的样本会落到 8s 以下、
	极端能到 1s 内。随机的意义是「不规整」，不是「偶尔很快」——两次触达之间隔
	0.8 秒比匀速 8 秒更像机器。所以同类动作的实际间隔不足下限时补足，
	并叠一个 ``FLOOR_JITTER`` 抖动，免得在下限处堆出一根尖峰。
	"""

	def __init__(
		self,
		delays: dict[str, tuple[float, float]] | None = None,
		*,
		throttle_factory=RequestThrottle,
		rng: random.Random | None = None,
		time_fn: Callable[[], float] = time.monotonic,
		sleep_fn: Callable[[float], None] = time.sleep,
	) -> None:
		self._delays = dict(delays or ACTION_DELAYS)
		self._kinds: dict[str, _Kind] = {
			name: _Kind(name, throttle_factory(span)) for name, span in self._delays.items()
		}
		self._rng = rng or random.Random()
		self._now = time_fn
		self._sleep = sleep_fn
		# 单调时钟：系统时间被改（NTP 校正、跨时区）不该让地板失效。
		self._last_action: dict[str, float] = {}

	def _kind(self, name: str) -> _Kind:
		kind = self._kinds.get(name)
		if kind is None:
			kind = self._kinds.get("read") or next(iter(self._kinds.values()))
		return kind

	def floor_for(self, kind: str) -> float:
		"""该档位的硬下限，即声明区间的下界。"""
		return self._delays[self._kind(kind).name][0]

	def wait(self, kind: str) -> None:
		"""阻塞到该类动作可以执行：先高斯，再补足地板。"""
		resolved = self._kind(kind)
		resolved.throttle.wait()

		last = self._last_action.get(resolved.name)
		if last is None:
			# 该档位的第一次动作，没有「上一次」可比，不补。
			return
		target = self._delays[resolved.name][0] + self._rng.uniform(0.0, FLOOR_JITTER)
		shortfall = target - (self._now() - last)
		if shortfall > 0:
			self._sleep(shortfall)

	def mark(self, kind: str) -> None:
		"""记录该类动作刚刚发生。"""
		resolved = self._kind(kind)
		resolved.throttle.mark()
		self._last_action[resolved.name] = self._now()


def point_in_box(box: dict[str, float], rng: random.Random | None = None) -> Point:
	"""在元素框内取一个落点。

	刻意避开正中心与边缘：每次都精准点中心是自动化最显眼的特征之一，
	而贴边容易点空。取 25%-75% 的内区。
	"""
	r = rng or random
	x = float(box.get("x", 0.0))
	y = float(box.get("y", 0.0))
	width = float(box.get("width", 0.0))
	height = float(box.get("height", 0.0))
	return (
		x + width * r.uniform(0.25, 0.75),
		y + height * r.uniform(0.25, 0.75),
	)


def pointer_path(start: Point, end: Point, rng: random.Random | None = None, *, max_points: int = 3) -> list[Point]:
	"""生成从 ``start`` 到 ``end`` 的带抖动指针轨迹。

	真人移动鼠标是一条略带弧度、偶尔过冲再回修的曲线，不是瞬移也不是直线。
	中间点沿法线方向偏移，偏移量按总距离取比例——短距离不该甩出大弧。
	返回的最后一个点一定是 ``end``。
	"""
	r = rng or random
	dx = end[0] - start[0]
	dy = end[1] - start[1]
	distance = math.hypot(dx, dy)
	if distance < 1.0:
		return [end]

	# 单位法向量，用来把中间点推离直线。
	nx, ny = -dy / distance, dx / distance
	amplitude = distance * r.uniform(0.04, 0.14)

	count = r.randint(1, max(1, max_points))
	path: list[Point] = []
	for i in range(1, count + 1):
		t = i / (count + 1)
		# sin 包络：两端贴合起止点，中段偏离最大。
		offset = amplitude * math.sin(math.pi * t) * r.uniform(-1.0, 1.0)
		path.append((start[0] + dx * t + nx * offset, start[1] + dy * t + ny * offset))

	# 偶尔过冲一点再回修——人手停不准。
	if distance > 80 and r.random() < 0.2:
		overshoot = r.uniform(4.0, 14.0)
		path.append((end[0] + dx / distance * overshoot, end[1] + dy / distance * overshoot))

	path.append(end)
	return path


def scroll_delta(rng: random.Random | None = None) -> int:
	"""下一次滚动的位移，负值表示往回看一眼。

	匀速定距的一路向下是采集特征；真人翻列表会时快时慢、偶尔回看。
	"""
	r = rng or random
	if r.random() < BACKTRACK_CHANCE:
		return -r.randint(*SCROLL_BACKTRACK_RANGE)
	return r.randint(*SCROLL_FORWARD_RANGE)


def aim_pause_seconds(rng: random.Random | None = None) -> float:
	"""指针到位后、按下前的停顿。"""
	r = rng or random
	return r.uniform(*AIM_PAUSE_RANGE)
