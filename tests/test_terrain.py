"""Test pickup routes with generated surfaces and gaps, without a running game."""

import unittest

import cv2
import numpy as np

from src.terrain import deck


def walkway():
    frame = np.zeros((540, 960, 3), dtype=np.uint8)
    tiles = np.random.default_rng(98).integers(15, 125, (16, 480), dtype=np.uint8)
    frame[392:424] = cv2.resize(tiles, (960, 32))[:, :, None]
    return frame


class TerrainTests(unittest.TestCase):
    def test_clear_route_in_either_direction(self):
        frame = walkway()
        for direction in (-1, 1):
            for distance in (12, 42, 92, 106):
                with self.subTest(direction=direction, distance=distance):
                    self.assertTrue(deck(frame, 480, 400, direction, distance))

    def test_small_boot_height_changes_on_the_same_path(self):
        frame = walkway()
        for foot in (386, 421):
            self.assertTrue(deck(frame, 480, foot, 1, 82))
        frame[:, 512:522] = 0
        for foot in (386, 400, 421):
            self.assertFalse(deck(frame, 480, foot, 1, 82))

    def test_gently_sloped_low_contrast_layers(self):
        frame = walkway()
        y, x = np.indices((32, 960))
        slope = 85 + 16 * np.sin(1.1 * (y + x / 12)) + 3 * np.sin(.8 * x)
        frame[392:424] = slope.astype(np.uint8)[:, :, None]
        for direction in (-1, 1):
            self.assertTrue(deck(frame, 480, 400, direction, 92))

    def test_shallow_texture_needs_a_short_step_and_continuous_support(self):
        frame = np.zeros_like(walkway())
        # Nine vertical changes in each column, with a clear horizontal pattern.
        ramp = np.clip(np.arange(540) - 395, 0, 8) * 23
        texture = 20 + 13 * (np.arange(960) % 4 < 2)
        frame[:] = (ramp[:, None] + texture)[..., None]
        for direction in (-1, 1):
            with self.subTest(direction=direction):
                self.assertTrue(deck(frame, 480, 400, direction, 36))
                self.assertFalse(deck(frame, 480, 400, direction, 37))
                for width in (8, 14):
                    gap = frame.copy()
                    x = 480 + 20 * direction
                    gap[:, x:x+width] = 0
                    self.assertFalse(deck(gap, 480, 400, direction, 36))

    def test_hole_between_start_and_endpoint_even_with_bright_edges(self):
        for direction in (-1, 1):
            for offset in (6, 18, 31, 48, 74, 87):
                with self.subTest(direction=direction, offset=offset):
                    frame = walkway()
                    gap = 480 + direction * offset
                    frame[:, gap-5:gap+5] = 255
                    frame[:, gap-4:gap+4] = 0
                    self.assertFalse(deck(frame, 480, 400, direction, 92))
                    self.assertTrue(deck(frame, 480, 400, -direction, 92))

    def test_short_step_stops_before_the_waterline(self):
        frame = walkway()
        frame[:, 520:] = (100, 70, 40)
        x = np.arange(520, 960)
        wave = 402 + np.rint(3 * np.sin(x / 6)).astype(int)
        frame[wave, x] = 255
        frame[wave + 1, x] = 192
        self.assertTrue(deck(frame, 480, 400, 1, 24))
        self.assertFalse(deck(frame, 480, 400, 1, 40))
        self.assertFalse(deck(frame, 480, 400, 1, 92))

    def test_uniform_and_single_axis_surfaces_are_inconclusive(self):
        frame = np.zeros_like(walkway())
        self.assertFalse(deck(frame, 480, 400, 1, 92))
        frame[::3] = 200
        self.assertFalse(deck(frame, 480, 400, 1, 92))
        frame[:] = 0
        frame[:, ::3] = 200
        self.assertFalse(deck(frame, 480, 400, 1, 92))

    def test_offscreen_route_or_invalid_step(self):
        frame = walkway()
        for args in [(64, 400, -1, 60), (906, 400, 1, 50), (480, 4, 1, 20),
                     (480, 536, 1, 20), (480, 400, 0, 20), (480, 400, -1, 0)]:
            with self.subTest(args=args):
                self.assertFalse(deck(frame, *args))
