"""Synthetic tests for frame-to-frame fishing signals without game assets."""

import unittest
from types import SimpleNamespace

import cv2
import numpy as np

from src.bite import transient


def stance(side=1, score=.95, name="wait"):
    return SimpleNamespace(name=name, score=score, x=415 if side == 1 else 544, foot=433, facing=side)


def scene():
    return np.full((540, 960, 3), (55, 39, 24), np.uint8)


def fan(frame, x, y, color, direction):
    for dx, dy in [(52, 42), (37, 46), (42, 28)]:
        cv2.line(frame, (x, y), (x + direction * dx, y - dy), color, 5)


class TransientTests(unittest.TestCase):
    def test_dim_fan_on_either_diagonal_and_mirrored_cast(self):
        for direction in (-1, 1):
            with self.subTest(direction=direction):
                frame = scene()
                fan(frame, 727, 452, (141, 158, 183), direction)
                score = transient(frame, scene(), stance())
                self.assertGreater(score, 0)
                self.assertEqual(transient(cv2.flip(frame, 1), scene(), stance(-1)), score)
                self.assertEqual(transient(frame, scene(), stance(-1)), 0)

    def test_high_flash_is_ignored_while_a_simultaneous_water_flash_is_seen(self):
        before = np.full_like(scene(), (68, 112, 49))
        frame = before.copy()
        fan(frame, 621, 396, (164, 196, 191), 1)
        self.assertEqual(transient(frame, before, stance()), 0)
        fan(frame, 850, 485, (148, 158, 175), 1)
        self.assertGreater(transient(frame, before, stance()), 0)
        self.assertGreater(transient(cv2.flip(frame, 1), before, stance(-1)), 0)

    def test_green_tinted_fan_on_dark_water_is_distinct_from_saturated_green(self):
        before = np.full_like(scene(), (52, 83, 28))
        frame = before.copy()
        fan(frame, 812, 468, (141, 176, 148), 1)
        self.assertGreater(transient(frame, before, stance()), 0)
        self.assertGreater(transient(cv2.flip(frame, 1), before, stance(-1)), 0)
        fan(frame, 812, 468, (141, 205, 148), 1)
        self.assertEqual(transient(frame, before, stance()), 0)

    def test_partial_streak_at_client_edge(self):
        frame = scene()
        fan(frame, 937, 422, (108, 130, 150), 1)
        self.assertGreater(transient(frame, scene(), stance()), 0)
        self.assertGreater(transient(cv2.flip(frame, 1), scene(), stance(-1)), 0)

    def test_line_glints_water_and_color_changes_do_not_trigger(self):
        frame = scene()
        cv2.line(frame, (510, 396), (765, 475), (190, 215, 246), 3)
        cv2.line(frame, (625, 339), (667, 388), (210, 223, 249), 7)
        cv2.ellipse(frame, (818, 457), (12, 25), 0, 0, 360, (245, 245, 255), -1)
        for x in range(690, 761, 14):
            cv2.circle(frame, (x, 389 - x % 19), 4, (255, 255, 255), -1)
        fan(frame, 794, 389, (240, 170, 147), 1)
        self.assertEqual(transient(frame, scene(), stance()), 0)

    def test_camera_shake_and_stationary_objects_do_not_trigger(self):
        original = scene()
        fan(original, 876, 466, (201, 220, 255), 1)
        self.assertEqual(transient(original, original, stance()), 0)
        moved = cv2.warpAffine(original, np.float32([[1, 0, -2], [0, 1, 2]]), (960, 540))
        self.assertEqual(transient(moved, original, stance()), 0)

    def test_needs_a_reference_and_steady_wait(self):
        frame = scene()
        fan(frame, 717, 438, (194, 207, 246), 1)
        self.assertEqual(transient(frame, None, stance()), 0)
        self.assertEqual(transient(frame, scene(), stance(score=.87)), 0)
        self.assertEqual(transient(frame, scene(), stance(name="stand")), 0)
