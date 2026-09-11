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
from typing import Callable

__all__ = [
	"ACTION_DELAYS",
	"DELAY_SHAPE",
	"ActionPacer",
	"BACKTRACK_CHANCE",
	"SCROLL_BACKTRACK_RANGE",
	"SCROLL_FORWARD_RANGE",
	"Point",
	"aim_pause_seconds",
	"point_in_box",
	"pointer_path",
	"sample_delay",
	"scroll_delta",
]

Point = tuple[float, float]

#: 各类动作的间隔档位 ``(下限, 上限)``，秒。两端都是**硬边界**，由采样方式保证。
#:
#: 取值按「真人做这件事要花多久」定：扫一眼卡片几秒，展开抽屉再点收藏十几秒，
#: 读完卡片决定要不要打招呼则明显更久。``write`` 最慢——触达不可撤回，慢比快值钱。
ACTION_DELAYS: dict[str, tuple[float, float]] = {
	"read": (3.0, 15.0),
	"scroll": (4.0, 18.0),
	"click": (6.0, 25.0),
	"write": (10.0, 50.0),
}

#: 间隔分布的形状参数。``betavariate(2, 5)`` 是右偏的：多数样本偏短，偶尔拖出一个
#: 长停顿——真人就是这样（走神、认真读、被打断）。
#:
#: 为什么不用均匀分布：均匀是**平的**，等 11 秒和等 49 秒一样常见，没有人这样操作，
#: 平本身就是一种可测的规整。为什么不用高斯：高斯有尾巴、没有硬边界，
#: 实测 2.2% 的样本会跌破下限（20 万次里最短 0.8 秒），而两次触达隔 0.8 秒
#: 比匀速还糟——随机的意义是「不规整」，不是「偶尔很快」。
#: beta 映射到区间上同时给到：右偏形状 + 两端硬边界（无需事后补地板）。
DELAY_SHAPE = (2.0, 5.0)

#: 正向滚动的距离范围（像素）。
SCROLL_FORWARD_RANGE = (600, 2000)

#: 回滚（往上看一眼）的距离范围。人翻列表会来回看，一路向下是机器特征。
SCROLL_BACKTRACK_RANGE = (150, 400)

#: 每次滚动有多大概率是回滚。
BACKTRACK_CHANCE = 0.15

#: 点击前的瞄准停顿范围（秒）。指针到位后人还要认一下再按。
AIM_PAUSE_RANGE = (0.12, 0.45)


def sample_delay(span: tuple[float, float], rng: random.Random | None = None) -> float:
	"""在 ``span`` 内采一个右偏的间隔，两端都不越界。"""
	r = rng or random
	low, high = span
	return low + (high - low) * r.betavariate(*DELAY_SHAPE)


class ActionPacer:
	"""按动作类型分档的节律器。

	每个档位独立记账：``wait`` 采一个目标间隔，减去调用方在两次动作之间**已经**
	花掉的时间，只补差额。所以 AI 评估卡片花了 30 秒的话不会再白等一轮——
	节律约束的是「两次动作之间至少隔多久」，不是「每次都额外睡多久」。

	某档位的第一次动作不等待：没有「上一次」可比，凭空等待只是浪费。
	未登记的档位回落到 ``read``，而不是不等待——宁可慢，不可漏。
	"""

	def __init__(
		self,
		delays: dict[str, tuple[float, float]] | None = None,
		*,
		rng: random.Random | None = None,
		time_fn: Callable[[], float] = time.monotonic,
		sleep_fn: Callable[[float], None] = time.sleep,
	) -> None:
		self._delays = dict(delays or ACTION_DELAYS)
		self._rng = rng or random.Random()
		self._now = time_fn
		self._sleep = sleep_fn
		# 单调时钟：系统时间被改（NTP 校正、跨时区）不该让节律失效。
		self._last_action: dict[str, float] = {}

	def _resolve(self, kind: str) -> str:
		if kind in self._delays:
			return kind
		return "read" if "read" in self._delays else next(iter(self._delays))

	def span_for(self, kind: str) -> tuple[float, float]:
		"""该档位的间隔区间，两端均为硬边界。"""
		return self._delays[self._resolve(kind)]

	def wait(self, kind: str) -> None:
		"""阻塞到该类动作可以执行。"""
		name = self._resolve(kind)
		last = self._last_action.get(name)
		if last is None:
			return
		target = sample_delay(self._delays[name], self._rng)
		shortfall = target - (self._now() - last)
		if shortfall > 0:
			self._sleep(shortfall)

	def mark(self, kind: str) -> None:
		"""记录该类动作刚刚发生。"""
		self._last_action[self._resolve(kind)] = self._now()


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
