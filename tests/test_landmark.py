"""Synthetic shoreline and occlusion tests without a camera or game."""

import unittest

import cv2
import numpy as np

from src.anchor import Anchor


def scene(seed=36):
    frame = np.zeros((540, 960, 3), np.uint8)
    tiles = np.random.default_rng(seed).integers(0, 180, (13, 240), dtype=np.uint8)
    frame[348:400] = cv2.resize(tiles, (960, 52))[:, :, None]
    return frame


def move(frame, dx, dy=0):
    return cv2.warpAffine(frame, np.float32([[1, 0, dx], [0, 1, dy]]), (960, 540))


class LandmarkTests(unittest.TestCase):
    def test_land_motion_survives_water_and_character_changes(self):
        initial = scene()
        initial[400:] = 240
        initial[280:400, 438:522] = 200
        mark = Anchor(initial, 480, 400)
        for dx, dy in [(85, -5), (-101, 6), (222, 2), (0, 0)]:
            with self.subTest(dx=dx, dy=dy):
                current = move(scene(), dx, dy)
                current[400:] = 15
                current[400::4] = 220
                current[260:400, 414:550] = 0
                self.assertAlmostEqual(mark.shift(current), dx, delta=1)

    def test_one_visible_bank_enough_despite_smaller_moving_foreground(self):
        initial = scene()
        initial[:, 420:] = 0
        mark = Anchor(initial, 480, 400)
        moved = move(initial, 82)
        moved[:, 70:208] = move(initial, 13)[:, 70:208]
        self.assertAlmostEqual(mark.shift(moved), 82, delta=1)

    def test_blank_occluded_or_repeated_details_are_not_stationary_evidence(self):
        empty = np.zeros_like(scene())
        self.assertIsNone(Anchor(empty, 480, 400).shift(empty))
        mark = Anchor(scene(), 480, 400)
        self.assertIsNone(mark.shift(empty))
        self.assertIsNone(mark.shift(scene(seed=79)))
        repeating = np.tile(scene()[:, :32], (1, 30, 1))
        self.assertIsNone(Anchor(repeating, 480, 400).shift(repeating))

    def test_a_single_object_and_the_player_cannot_decide_the_shift(self):
        frame = scene()
        frame[:, :170] = 0
        frame[:, 218:410] = 0
        frame[:, 550:] = 0
        frame[400:] = 210
        self.assertIsNone(Anchor(frame, 480, 400).shift(move(frame, 20)))

    def test_conflicting_banks_do_not_produce_an_average(self):
        initial = scene()
        current = move(initial, 45)
        current[:, 480:] = move(initial, -45)[:, 480:]
        self.assertIsNone(Anchor(initial, 480, 400).shift(current))

    def test_shore_wins_when_water_texture_moves_independently(self):
        initial = scene()
        initial[402:454] = scene(seed=71)[348:400]
        current = move(initial, 83)
        current[402:454] = move(initial, -41)[402:454]
        self.assertAlmostEqual(Anchor(initial, 480, 400).shift(current), 83, delta=1)

    def test_pier_still_tracks_when_shore_disappears(self):
        initial = scene()
        initial[402:454] = scene(seed=71)[348:400]
        current = move(initial, -133)
        current[:400] = 0
        self.assertAlmostEqual(Anchor(initial, 480, 400).shift(current), -133, delta=1)

    def test_higher_bank_remains_visible_when_waves_cover_the_lower_bank(self):
        initial = scene()
        initial[320:352] = scene(seed=91)[348:380]
        current = move(initial, 160)
        current[352:] = 0
        self.assertAlmostEqual(Anchor(initial, 480, 400).shift(current), 160, delta=1)

    def test_near_bank_takes_precedence_over_slower_moving_background(self):
        initial = scene()
        initial[320:352] = scene(seed=91)[348:380]
        current = move(initial, 160)
        current[:352] = move(initial, 125)[:352]
        self.assertAlmostEqual(Anchor(initial, 480, 400).shift(current), 160, delta=1)
