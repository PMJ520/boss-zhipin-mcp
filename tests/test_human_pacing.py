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
	sample_delay,
	scroll_delta,
)

BOX = {"x": 100.0, "y": 200.0, "width": 80.0, "height": 40.0}


# ── 间隔采样：右偏 + 硬边界 ────────────────────────────────────


def test_outreach_is_paced_slower_than_reading():
	"""触达不可撤回，慢比快值钱。"""
	assert ACTION_DELAYS["write"][0] > ACTION_DELAYS["click"][0] > ACTION_DELAYS["read"][0]


def test_delay_never_leaves_the_declared_span():
	"""两端都是硬边界——这正是改用区间采样要解决的问题。"""
	rng = random.Random(21)
	for kind, span in ACTION_DELAYS.items():
		samples = [sample_delay(span, rng) for _ in range(20000)]
		assert min(samples) >= span[0], kind
		assert max(samples) <= span[1], kind


def test_delay_is_right_skewed_not_uniform():
	"""均匀分布是平的：等 11 秒和等 49 秒一样常见，没人这样操作。"""
	rng = random.Random(22)
	span = ACTION_DELAYS["write"]
	samples = sorted(sample_delay(span, rng) for _ in range(20000))

	median = samples[len(samples) // 2]
	midpoint = (span[0] + span[1]) / 2
	assert median < midpoint, "右偏意味着中位数应当落在区间中点左侧"


def test_delay_still_reaches_the_long_tail():
	"""偶尔的长停顿要保留——走神、认真读、被打断。"""
	rng = random.Random(23)
	span = ACTION_DELAYS["write"]
	samples = [sample_delay(span, rng) for _ in range(20000)]

	assert max(samples) > span[0] + (span[1] - span[0]) * 0.8


def test_delay_is_not_constant():
	rng = random.Random(24)
	span = ACTION_DELAYS["click"]

	assert len({round(sample_delay(span, rng), 6) for _ in range(500)}) > 450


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


# ── 节律：间隔约束，不是固定睡眠 ────────────────────────────────


class FakeClock:
	def __init__(self) -> None:
		self.t = 0.0

	def now(self) -> float:
		return self.t

	def sleep(self, seconds: float) -> None:
		self.t += max(0.0, seconds)

	def advance(self, seconds: float) -> None:
		"""模拟调用方在两次动作之间自己花掉的时间。"""
		self.t += seconds


def _paced(clock: FakeClock, seed: int = 0) -> ActionPacer:
	return ActionPacer(rng=random.Random(seed), time_fn=clock.now, sleep_fn=clock.sleep)


def test_first_action_of_a_kind_is_not_delayed():
	"""没有「上一次」可比时凭空等待只是浪费。"""
	clock = FakeClock()

	_paced(clock).wait("write")

	assert clock.t == 0.0


def test_gap_between_two_actions_respects_the_lower_bound():
	clock = FakeClock()
	pacer = _paced(clock)
	low = ACTION_DELAYS["write"][0]

	pacer.mark("write")
	start = clock.t
	pacer.wait("write")

	assert clock.t - start >= low


def test_gap_never_breaches_the_bounds_across_many_actions():
	"""旧实现（高斯 + 事后补地板）这里会有约 2% 的样本跌破下限。"""
	clock = FakeClock()
	pacer = _paced(clock, seed=99)
	low, high = ACTION_DELAYS["write"]

	gaps = []
	previous = None
	for _ in range(500):
		pacer.wait("write")
		pacer.mark("write")
		if previous is not None:
			gaps.append(clock.t - previous)
		previous = clock.t

	assert min(gaps) >= low
	assert max(gaps) <= high


def test_time_already_spent_by_the_caller_counts():
	"""AI 评估卡片花了很久就不该再白等——约束的是间隔，不是额外睡眠。"""
	clock = FakeClock()
	pacer = _paced(clock)

	pacer.mark("write")
	clock.advance(ACTION_DELAYS["write"][1] + 10)  # 比上限还久
	start = clock.t
	pacer.wait("write")

	assert clock.t == start, "已经隔得够久了，不该再睡"


def test_partial_wait_only_tops_up_the_difference():
	clock = FakeClock()
	pacer = _paced(clock, seed=3)
	low, high = ACTION_DELAYS["write"]

	pacer.mark("write")
	clock.advance(low / 2)
	start = clock.t
	pacer.wait("write")

	slept = clock.t - start
	assert 0 < slept <= high - low / 2


def test_each_kind_keeps_its_own_clock():
	"""滚动的节奏不该被触达的节奏拖慢，反之亦然。"""
	clock = FakeClock()
	pacer = _paced(clock)

	pacer.mark("write")
	start = clock.t
	pacer.wait("scroll")  # scroll 档还没有过动作

	assert clock.t == start


def test_unknown_kind_falls_back_to_read_not_to_zero():
	"""未登记的动作类型宁可慢，不可不等。"""
	clock = FakeClock()
	pacer = _paced(clock)

	pacer.mark("never-registered")
	start = clock.t
	pacer.wait("never-registered")

	assert clock.t - start >= ACTION_DELAYS["read"][0]
	assert pacer.span_for("never-registered") == ACTION_DELAYS["read"]


def test_span_for_reports_the_declared_bounds():
	pacer = ActionPacer()

	for kind, span in ACTION_DELAYS.items():
		assert pacer.span_for(kind) == span
