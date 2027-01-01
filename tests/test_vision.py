"""Offline tests using only synthetic geometry in 960 × 540 BGR frames."""

import unittest
from unittest.mock import patch

import cv2
import numpy as np

from src import vision
from src.anchor import Anchor


def blank():
    return np.zeros((540, 960, 3), dtype=np.uint8)


def translate(frame, dx, dy=0):
    transform = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(frame, transform, (960, 540))


def texture(seed=42):
    # Irregular tiles with reproducible edges at several spatial scales.
    tiles = np.random.default_rng(seed).integers(0, 180, (135, 240), dtype=np.uint8)
    gray = cv2.resize(tiles, (960, 540), interpolation=cv2.INTER_LINEAR)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


class LandmarkTests(unittest.TestCase):
    def test_asymmetric_marker_reports_position_and_facing(self):
        marker = np.zeros((52, 42), np.uint8)
        marker[3:47, 4:10] = 255
        marker[24:31, 4:36] = 255
        cv2.circle(marker, (33, 8), 5, 255, -1)
        with patch.dict(vision.FEATURES, {"stand": marker}):
            for facing in (-1, 1):
                with self.subTest(facing=facing):
                    frame = blank()
                    symbol = marker if facing == -1 else cv2.flip(marker, 1)
                    glyph = cv2.resize(symbol, (84, 104), interpolation=cv2.INTER_NEAREST)
                    frame[244:348, 478:562] = glyph[:, :, None]
                    p = vision.pose(frame, ("stand",), near=(480, 370))
                    self.assertEqual((p.x, p.foot, p.facing), (520, 360, facing))
                    self.assertGreater(p.score, .99)

    def test_green_lighting_keeps_the_cloak_distinct_from_foliage(self):
        colors = np.array([[(94, 117, 185), (85, 79, 164), (72, 158, 84),
                            (112, 150, 159), (164, 110, 158), (233, 249, 233)]], np.uint8)
        self.assertEqual(vision.colors(colors).tolist(), [[191, 191, 0, 0, 0, 255]])

    def test_tinted_cloak_preserves_wait_pose_and_cast_direction(self):
        for facing in (-1, 1):
            frame = np.full_like(blank(), (86, 149, 98))
            symbol = vision.FEATURES["wait"]
            if facing == 1:
                symbol = cv2.flip(symbol, 1)
            glyph = cv2.resize(symbol, (84, 104), interpolation=cv2.INTER_NEAREST)
            patch = frame[290:394, 506:590]
            patch[glyph == 255] = (230, 245, 234)
            patch[glyph == 191] = (92, 121, 192)
            p = vision.pose(frame, ("stand", "wait"), near=(480, 406))
            self.assertEqual((p.name, p.facing, p.x, p.foot), ("wait", facing, 548, 406))
            self.assertGreater(p.score, .87)

    def test_pickup_marker_is_local_to_the_player(self):
        frame = blank()
        mark = np.zeros((72, 72), np.uint8)
        cv2.rectangle(mark, (14, 12), (58, 44), 210, 4)
        cv2.line(mark, (36, 28), (36, 66), 255, 6)
        pattern = cv2.resize(mark, (54, 54), interpolation=cv2.INTER_AREA)
        frame[175:247, 402:474] = mark[:, :, None]
        with patch.dict(vision.FEATURES, {"pick": pattern}):
            score, x = vision.prompt(frame, 480, 400)
            self.assertGreater(score, .98)
            self.assertAlmostEqual(x, 438, delta=1)
            self.assertLess(vision.prompt(frame, 700, 400)[0], .1)

    def test_hud_and_pickup_flash_are_separate_regions(self):
        frame = blank()
        frame[340:386, 460:508] = 255
        self.assertFalse(vision.visible(frame))
        self.assertEqual(vision.flash(frame, 480, 400), 46 * 48)
        frame[340:386, 460:508] = 0
        frame[40:65, 80:105] = 255
        self.assertTrue(vision.visible(frame))
        self.assertEqual(vision.flash(frame, 480, 400), 0)


class StrikeTests(unittest.TestCase):
    left = vision.Pose("wait", 1., 480, 380, -1)
    right = vision.Pose("wait", 1., 479, 380, 1)

    def test_diagonal_on_cast_side_triggers_in_both_directions(self):
        frame = blank()
        cv2.line(frame, (184, 330), (220, 382), (180, 212, 250), 7)
        self.assertGreater(vision.strike(frame, self.left), 0)
        self.assertEqual(vision.strike(frame, self.right), 0)
        self.assertGreater(vision.strike(cv2.flip(frame, 1), self.right), 0)

    def test_a_lit_plant_does_not_hide_a_new_streak_or_trigger_on_camera_shake(self):
        plant = blank()
        cv2.line(plant, (304, 392), (320, 417), (175, 190, 190), 7)
        self.assertGreater(vision.strike(plant, self.left), 0)
        frame = translate(plant, 2)
        self.assertEqual(vision.strike(frame, self.left, plant), 0)
        cv2.line(frame, (104, 372), (136, 416), (185, 220, 251), 7)
        self.assertGreater(vision.strike(frame, self.left, plant), 0)

    def test_bright_diagonal_above_the_water_is_not_a_strike(self):
        frame = blank()
        cv2.line(frame, (184, 278), (220, 330), (180, 212, 250), 7)
        self.assertEqual(vision.strike(frame, self.left), 0)
        self.assertEqual(vision.strike(cv2.flip(frame, 1), self.right), 0)

    def test_splash_droplets_and_pulling_line_do_not_trigger(self):
        frame = blank()
        cv2.line(frame, (110, 409), (152, 359), (250, 250, 250), 7)
        cv2.circle(frame, (214, 417), 16, (244, 244, 244), -1)
        for x, y in [(192, 368), (246, 387), (273, 356), (254, 341)]:
            cv2.circle(frame, (x, y), 4, (255, 255, 255), -1)
        self.assertEqual(vision.strike(frame, self.left), 0)
        self.assertEqual(vision.strike(cv2.flip(frame, 1), self.right), 0)


class GlowTests(unittest.TestCase):
    def test_distance_follows_ground_and_disappears_with_glow(self):
        for facing, shift in [(-1, 87), (1, -73)]:
            with self.subTest(facing=facing):
                player = vision.Pose("stand", 1., 480, 400, facing)
                before = blank()
                warm = (136, 152, 175)
                # A larger, pre-existing light should be ignored after camera motion.
                cv2.circle(before, (480 - facing * 80, 378), 25, warm, -1)
                ground = translate(before, shift)
                after = ground.copy()
                cv2.circle(after, (480 - facing * 190 + shift, 378), 20, warm, -1)
                distance = vision.glow_distance(before, after, player, shift)
                self.assertAlmostEqual(distance, 190, delta=2)
                self.assertIsNone(vision.glow_distance(before, ground, player, shift))

    def test_uphill_pickup_ignores_water_and_distant_scenery_after_walking(self):
        for facing in (-1, 1):
            with self.subTest(facing=facing):
                p = vision.Pose("stand", 1., 480, 462, facing)
                shift = 160 * facing
                near = 480 - 26 * facing
                frame = blank()
                warm = (136, 152, 175)
                # The shoreline brightens at boot level as the camera moves.
                frame[430:456, near-28:near+28] = warm
                cv2.circle(frame, (480 - 145 * facing, 410), 21, warm, -1)
                self.assertIsNone(vision.glow_distance(blank(), frame, p, shift, 434, 186))
                cv2.circle(frame, (near, 409), 16, warm, -1)
                spot = vision.glow_distance(blank(), frame, p, shift, 434, 186)
                self.assertAlmostEqual(spot, 186, delta=4)

    def test_dark_shell_on_bright_bank_only_counts_as_a_new_object(self):
        before = np.full_like(blank(), (170, 152, 120))
        player = vision.Pose("stand", 1., 480, 462, 1)
        after = before.copy()
        for radius in (18, 12, 6):
            cv2.circle(after, (300, 419), radius, (60, 42, 20), 3)
        self.assertAlmostEqual(vision.glow_distance(before, after, player, 0), 180, delta=5)
        self.assertIsNone(vision.glow_distance(after, after, player, 0))
        self.assertIsNone(vision.glow_distance(after, before, player, 0))
        self.assertIsNone(vision.glow_distance(before, after, player, 0, 450, 180))

    def test_brightening_of_a_warm_shoreline_is_not_a_new_drop(self):
        player = vision.Pose("stand", 1., 480, 400, 1)
        before = blank()
        before[373:395, 345:401] = (96, 98, 110)
        after = before.copy()
        after[373:395, 345:401] = (122, 125, 154)
        self.assertIsNone(vision.glow_distance(before, after, player, 0))

    def test_wrong_side_cool_light_and_red_marks_are_ignored(self):
        player = vision.Pose("stand", 1., 480, 400, 1)
        after = blank()
        cv2.circle(after, (590, 376), 22, (139, 155, 178), -1)
        cv2.circle(after, (300, 376), 22, (235, 173, 127), -1)
        cv2.circle(after, (202, 376), 22, (65, 34, 193), -1)
        cv2.circle(after, (402, 376), 4, (139, 155, 178), -1)
        self.assertIsNone(vision.glow_distance(blank(), after, player, 0))


class AnchorTests(unittest.TestCase):
    def test_translation_with_shake_and_partial_occlusion_does_not_accumulate(self):
        origin = texture()
        anchor = Anchor(origin, 480, 380)
        for dx, dy in [(241, -25), (-187, 19), (53, 6), (0, 0)]:
            with self.subTest(dx=dx, dy=dy):
                moved = translate(origin, dx, dy)
                moved[320:455, 417:550] = 255
                self.assertAlmostEqual(anchor.shift(moved), dx, delta=1)

    def test_unreliable_ground_returns_unknown_instead_of_zero(self):
        flat = blank()
        flat[360:440:6] = 195
        self.assertIsNone(Anchor(flat, 480, 380).shift(flat))
        periodic = np.tile(texture()[:, :32], (1, 30, 1))
        self.assertIsNone(Anchor(periodic, 480, 380).shift(periodic))
        anchor = Anchor(texture(), 480, 380)
        self.assertIsNone(anchor.shift(blank()))
        self.assertIsNone(anchor.shift(texture(seed=15)))

    def test_a_single_visible_patch_is_insufficient_to_infer_motion(self):
        origin = blank()
        origin[382:422, 456:504] = texture()[382:422, 456:504]
        self.assertIsNone(Anchor(origin, 480, 380).shift(translate(origin, 66)))
