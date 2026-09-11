"""动作节律与指针轨迹的纯逻辑测试。

守的是「别把自动化做得比真人还规整」——匀速、定距、正中心、瞬移，
这些规整本身就是伪影。
"""

from __future__ import annotations

import math
import random

from boss_agent_cli.automation.human_pacing import (
	ACTION_DELAYS,
	SCROLL_FORWARD_RANGE,
	ActionPacer,
	aim_pause_seconds,
	point_in_box,
	pointer_path,
	scroll_delta,
)

BOX = {"x": 100.0, "y": 200.0, "width": 80.0, "height": 40.0}


class RecordingThrottle:
	def __init__(self, span: tuple[float, float]) -> None:
		self.span = span
		self.waits = 0
		self.marks = 0

	def wait(self) -> None:
		self.waits += 1

	def mark(self) -> None:
		self.marks += 1


# ── 节律分档 ────────────────────────────────────────────────────


def test_outreach_is_paced_slower_than_reading():
	"""触达不可撤回，慢比快值钱。"""
	assert ACTION_DELAYS["write"][0] > ACTION_DELAYS["click"][0] > ACTION_DELAYS["read"][0]


def test_each_kind_gets_its_own_throttle():
	"""连点三次和滚三屏应各自累积突发惩罚，不互相抵消。"""
	made: list[RecordingThrottle] = []

	def factory(span):
		throttle = RecordingThrottle(span)
		made.append(throttle)
		return throttle

	pacer = ActionPacer(throttle_factory=factory)
	pacer.wait("scroll")
	pacer.wait("scroll")
	pacer.wait("write")

	by_span = {t.span: t for t in made}
	assert by_span[ACTION_DELAYS["scroll"]].waits == 2
	assert by_span[ACTION_DELAYS["write"]].waits == 1


def test_unknown_kind_still_waits():
	"""未登记的动作类型宁可慢，不可不等。"""
	made: list[RecordingThrottle] = []
	pacer = ActionPacer(throttle_factory=lambda span: made.append(RecordingThrottle(span)) or made[-1])

	pacer.wait("never-registered")

	assert sum(t.waits for t in made) == 1


def test_mark_records_on_the_same_kind():
	made: dict[tuple[float, float], RecordingThrottle] = {}

	def factory(span):
		made[span] = RecordingThrottle(span)
		return made[span]

	pacer = ActionPacer(throttle_factory=factory)
	pacer.mark("click")

	assert made[ACTION_DELAYS["click"]].marks == 1


# ── 落点 ────────────────────────────────────────────────────────


def test_point_stays_inside_the_box():
	rng = random.Random(3)
	for _ in range(200):
		x, y = point_in_box(BOX, rng)
		assert BOX["x"] <= x <= BOX["x"] + BOX["width"]
		assert BOX["y"] <= y <= BOX["y"] + BOX["height"]


def test_point_avoids_the_exact_centre_and_the_edges():
	rng = random.Random(11)
	centre = (BOX["x"] + BOX["width"] / 2, BOX["y"] + BOX["height"] / 2)
	points = [point_in_box(BOX, rng) for _ in range(200)]

	assert centre not in points
	# 25%-75% 内区：不贴边，点不空
	assert all(BOX["x"] + BOX["width"] * 0.25 <= x <= BOX["x"] + BOX["width"] * 0.75 for x, _ in points)


def test_points_are_spread_not_constant():
	rng = random.Random(5)
	assert len({point_in_box(BOX, rng) for _ in range(50)}) > 40


# ── 指针轨迹 ────────────────────────────────────────────────────


def test_path_always_ends_on_target():
	rng = random.Random(9)
	for _ in range(50):
		end = (rng.uniform(0, 1200), rng.uniform(0, 800))
		assert pointer_path((0.0, 0.0), end, rng)[-1] == end


def test_path_has_intermediate_points_not_a_teleport():
	rng = random.Random(2)
	path = pointer_path((0.0, 0.0), (600.0, 400.0), rng)

	assert len(path) > 1


def test_path_bends_off_the_straight_line():
	"""完全笔直的移动也是机器特征。"""
	rng = random.Random(4)
	start, end = (0.0, 0.0), (500.0, 0.0)

	deviations = []
	for _ in range(20):
		for x, y in pointer_path(start, end, rng)[:-1]:
			if 0 < x < 500:
				deviations.append(abs(y))

	assert any(d > 1.0 for d in deviations), "中间点应当偏离直线"


def test_tiny_moves_do_not_generate_a_detour():
	"""目标就在指针脚下时不该绕一圈。"""
	rng = random.Random(1)
	end = (10.0, 10.5)

	assert pointer_path((10.0, 10.0), end, rng) == [end]


def test_path_length_is_finite_and_reasonable():
	"""抖动不能大到把指针甩出屏幕。"""
	rng = random.Random(6)
	start, end = (0.0, 0.0), (400.0, 300.0)
	straight = math.dist(start, end)

	for _ in range(30):
		path = pointer_path(start, end, rng)
		travelled = sum(math.dist(a, b) for a, b in zip([start, *path], path))
		assert travelled < straight * 2.5


# ── 滚动位移 ────────────────────────────────────────────────────


def test_scroll_is_mostly_forward():
	rng = random.Random(8)
	deltas = [scroll_delta(rng) for _ in range(500)]

	assert sum(1 for d in deltas if d > 0) > len(deltas) * 0.7


def test_scroll_sometimes_looks_back_up():
	rng = random.Random(8)
	deltas = [scroll_delta(rng) for _ in range(500)]

	assert any(d < 0 for d in deltas)


def test_forward_scroll_stays_in_range():
	rng = random.Random(12)
	low, high = SCROLL_FORWARD_RANGE

	assert all(low <= d <= high for d in (scroll_delta(rng) for _ in range(300)) if d > 0)


def test_scroll_distance_is_not_constant():
	rng = random.Random(13)

	assert len({scroll_delta(rng) for _ in range(100)}) > 50


# ── 瞄准停顿 ────────────────────────────────────────────────────


def test_aim_pause_is_short_but_present():
	rng = random.Random(14)
	pauses = [aim_pause_seconds(rng) for _ in range(100)]

	assert all(0.05 < p < 1.0 for p in pauses)
	assert len(set(pauses)) > 50


# ── 硬地板：随机不等于偶尔很快 ──────────────────────────────────


class FakeClock:
	def __init__(self) -> None:
		self.t = 0.0

	def now(self) -> float:
		return self.t

	def sleep(self, seconds: float) -> None:
		self.t += max(0.0, seconds)


class FixedThrottle:
	"""每次固定睡 ``amount`` 秒，用来构造「高斯采样过快」的情形。"""

	def __init__(self, span: tuple[float, float], clock: FakeClock, amount: float) -> None:
		self.span = span
		self._clock = clock
		self._amount = amount

	def wait(self) -> None:
		self._clock.sleep(self._amount)

	def mark(self) -> None:
		return None


def _floored_pacer(clock: FakeClock, amount: float, seed: int = 0) -> ActionPacer:
	return ActionPacer(
		throttle_factory=lambda span: FixedThrottle(span, clock, amount),
		rng=random.Random(seed),
		time_fn=clock.now,
		sleep_fn=clock.sleep,
	)


def test_floor_tops_up_a_too_fast_sample():
	"""高斯有尾巴，两次触达之间隔 0.8 秒比匀速 8 秒更像机器。"""
	clock = FakeClock()
	pacer = _floored_pacer(clock, amount=0.8)

	pacer.wait("write")
	pacer.mark("write")
	start = clock.t
	pacer.wait("write")

	assert clock.t - start >= ACTION_DELAYS["write"][0]


def test_floor_never_breached_across_many_actions():
	clock = FakeClock()
	pacer = _floored_pacer(clock, amount=0.5, seed=99)
	floor = ACTION_DELAYS["write"][0]

	gaps = []
	previous = None
	for _ in range(300):
		pacer.wait("write")
		pacer.mark("write")
		if previous is not None:
			gaps.append(clock.t - previous)
		previous = clock.t

	assert min(gaps) >= floor


def test_floor_does_not_pile_up_exactly_on_the_boundary():
	"""一律补到恰好等于下限会堆出尖峰，那本身就是可测的伪影。"""
	clock = FakeClock()
	pacer = _floored_pacer(clock, amount=0.5, seed=7)

	gaps = []
	previous = None
	for _ in range(200):
		pacer.wait("write")
		pacer.mark("write")
		if previous is not None:
			gaps.append(round(clock.t - previous, 6))
		previous = clock.t

	assert len(set(gaps)) > len(gaps) * 0.9, "补足后的间隔应当仍然分散"


def test_slow_samples_are_left_alone():
	"""已经够慢的就不该再补——地板是下限，不是目标值。"""
	clock = FakeClock()
	pacer = _floored_pacer(clock, amount=40.0)

	pacer.wait("write")
	pacer.mark("write")
	start = clock.t
	pacer.wait("write")

	assert clock.t - start == 40.0


def test_first_action_of_a_kind_is_not_delayed():
	"""没有「上一次」可比时不该凭空等待。"""
	clock = FakeClock()
	pacer = _floored_pacer(clock, amount=0.5)

	pacer.wait("write")

	assert clock.t == 0.5


def test_floors_are_tracked_per_kind():
	"""滚动的地板不该被触达的地板拖慢，反之亦然。"""
	clock = FakeClock()
	pacer = _floored_pacer(clock, amount=0.5)

	pacer.wait("write")
	pacer.mark("write")
	start = clock.t
	pacer.wait("scroll")  # 另一档的首次动作，不受 write 的地板影响

	assert clock.t - start == 0.5


def test_floor_matches_the_declared_lower_bound():
	pacer = ActionPacer()

	for kind, span in ACTION_DELAYS.items():
		assert pacer.floor_for(kind) == span[0]
