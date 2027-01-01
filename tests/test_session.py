"""Deterministic safety tests. No Win32 bindings, game, screenshots or real sleeps."""

import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch


SRC = Path(__file__).resolve().parents[1] / "src"


def load_source(name, **dependencies):
    """Substitute the OS and vision modules before any application imports run."""
    spec = importlib.util.spec_from_file_location(f"offline_{name}", SRC / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, dependencies):
        spec.loader.exec_module(module)
    return module


def forbidden(*args, **kwargs):
    raise AssertionError("Unexpected OS or vision call in an offline test")


window = SimpleNamespace(user=object(), api=lambda *args: forbidden,
                         active=forbidden, key_state=forbidden)
controls = load_source("controls", window=window)
vision = SimpleNamespace(pose=forbidden, prompt=forbidden, flash=forbidden,
                         visible=forbidden, strike=forbidden, glow_distance=forbidden)
fishing = load_source("fishing", controls=controls, vision=vision,
                      terrain=SimpleNamespace(deck=forbidden),
                      bite=SimpleNamespace(transient=lambda frame, prev, stance: 0),
                      anchor=SimpleNamespace(Anchor=forbidden), cv2=object(), numpy=object())


class Clock:
    """Advance only when the application waits on its stop event."""

    def __init__(self):
        self.now = 0.0
        self.cancelled = False

    def monotonic(self):
        return self.now

    def wait(self, seconds):
        self.now += seconds
        if self.now > 90:
            raise AssertionError("Session did not terminate within the test budget")

    def is_set(self):
        return self.cancelled


def stance(name="stand", x=480):
    return SimpleNamespace(name=name, score=.96, x=x, foot=400, facing=1)


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.focused = True
        self.physical = set()
        self.emit = Mock()
        self.enterContext(patch.multiple(
            controls, time=self.clock, active=lambda hwnd: self.focused,
            key_state=lambda vk: 0x8000 if vk in self.physical else 0,
            emit=self.emit,
        ))
        self.prompt = Mock(return_value=(0., 480))
        self.flash = Mock(return_value=0)
        self.glow = Mock(return_value=None)
        self.pose = Mock(return_value=stance())
        self.enterContext(patch.multiple(
            fishing, monotonic=self.clock.monotonic, visible=lambda frame: True,
            pose=self.pose, prompt=self.prompt, flash=self.flash, glow_distance=self.glow,
        ))
        self.keys = controls.Keys(1, self.clock)
        self.screen = Mock()
        settings = dict(modifier="S", cast="H", distance="远", reel="H", rate=12, minutes=1,
                        pickup=True, left="A", right="D", collect="W")
        self.session = fishing.Session(settings, self.keys, self.screen, Mock())
        self.session.home = stance()
        self.session.side = 1
        self.session.anchor = Mock()
        self.session.anchor.shift.return_value = 0
        self.enterContext(patch.object(fishing, "Anchor", return_value=self.session.anchor))

    def assert_taps(self, sequence):
        self.assertEqual(self.emit.call_args_list, [
            call(ord(key), release) for key in sequence for release in (False, True)
        ])
        self.assertEqual(self.keys.held, [])

    def collect(self):
        self.session.collect(object(), self.session.home, self.session.home)

    def test_float_outside_view_requests_a_move_without_reeling_or_changing_settings(self):
        for direction, x in ((1, 600), (-1, 360)):
            with self.subTest(direction=direction):
                self.session.side = direction
                self.pose.return_value = stance("wait", x=x)
                with patch.object(fishing, "strike", return_value=0):
                    with self.assertRaisesRegex(fishing.Reposition, "屏外"):
                        self.session.wait_bite()
                self.assertEqual(self.session.cfg["distance"], "远")
                self.assertEqual(self.session.bites, 0)
                self.assert_taps("")
        self.assertLess(self.clock.now, 4)

    def test_obscured_edge_times_out_without_guessing_or_walking(self):
        self.pose.return_value = stance("wait", x=414)
        with patch.object(fishing, "strike", return_value=0):
            with self.assertRaisesRegex(fishing.Reposition, "遮挡"):
                self.session.wait_bite()
        self.assertTrue(35 <= self.clock.now < 36)
        self.assert_taps("")

    def test_untrackable_ground_still_allows_prompted_pickup_without_walking(self):
        self.session.anchor.shift.return_value = None
        self.prompt.side_effect = lambda *_: (float(not self.emit.called), 480)
        self.flash.return_value = 2000
        self.collect()
        self.assert_taps("W")
        self.assertEqual(self.session.catches, 1)
        self.session.anchor.shift.assert_not_called()
        self.glow.assert_called()

    def test_first_cast_does_not_require_a_trackable_floor_or_a_walkable_route(self):
        self.session.anchor.shift.return_value = None
        with patch.object(fishing, "deck", side_effect=forbidden), \
             patch.object(self.session, "wait_bite", side_effect=controls.Halt("first cast done")):
            with self.assertRaisesRegex(controls.Halt, "first cast done"):
                self.session.run()
        self.assertEqual(self.emit.call_args_list, [
            call(ord("S"), False), call(ord("H"), False),
            call(ord("H"), True), call(ord("S"), True),
        ])
        self.assertEqual(self.keys.held, [])

    def test_focus_loss_during_capture_rejects_stale_frame(self):
        def read(_):
            self.focused = False
            return object()

        self.screen.read.side_effect = read
        with self.assertRaises(controls.Halt):
            self.collect()
        self.prompt.assert_not_called()
        self.assert_taps("")

    def test_interrupt_during_charge_releases_both_keys_in_reverse_order(self):
        def interrupt(vk, up):
            if vk == ord("H") and not up:
                self.focused = False

        self.emit.side_effect = interrupt
        with self.assertRaises(controls.Halt):
            self.session.cast()
        self.assertEqual(self.emit.call_args_list, [
            call(ord("S"), False), call(ord("H"), False),
            call(ord("H"), True), call(ord("S"), True),
        ])
        self.assertEqual(self.keys.held, [])

    def test_cancel_before_cast_releases_the_modifier(self):
        self.keys.deadline = .016
        with self.assertRaises(controls.Halt):
            self.session.cast()
        self.assert_taps("S")

    def test_timer_cuts_short_a_held_key(self):
        self.keys.deadline = .031
        with self.assertRaises(controls.Halt):
            self.keys.tap("H", 2)
        self.assertAlmostEqual(self.clock.now, .031)
        self.assert_taps("H")

    def test_stop_event_and_emergency_keys_cancel_a_tap(self):
        for trigger in (None, controls.ESC, controls.F9):
            with self.subTest(trigger=trigger):
                self.clock.cancelled = False
                self.physical.clear()
                self.emit.reset_mock()

                def stop(vk, up):
                    if trigger is None:
                        self.clock.cancelled = True
                    else:
                        self.physical.add(trigger)

                self.emit.side_effect = stop
                with self.assertRaises(controls.Halt):
                    self.keys.tap("D", .4)
                self.assert_taps("D")

    def test_held_physical_key_is_neither_pressed_nor_released(self):
        self.physical.add(ord("S"))
        with self.assertRaises(controls.Halt):
            self.session.cast()
        self.keys.release_all()
        self.assert_taps("")

    def test_release_failure_does_not_leave_other_keys_untried(self):
        self.keys.press("S")
        self.keys.press("H")
        self.focused = False
        self.emit.reset_mock()
        self.emit.side_effect = [controls.Halt(), None]
        with self.assertRaises(controls.Halt):
            self.keys.release_all()
        self.assertEqual(self.emit.call_args_list, [call(ord("H"), True), call(ord("S"), True)])
        self.assertEqual(self.keys.held, [ord("H")])
        self.emit.side_effect = None
        self.keys.release_all()
        self.assertEqual(self.keys.held, [])

    def test_initial_splash_does_not_trigger_reeling(self):
        self.pose.side_effect = lambda *a, **kw: stance("wait" if self.clock.now < 1.5 else "stand")
        with patch.object(fishing, "strike", lambda *_: int(self.clock.now < .25)):
            self.assertIsNone(self.session.wait_bite())
        self.assertEqual((self.session.casts, self.session.bites), (1, 0))
        self.assert_taps("")

    def test_one_brief_streak_is_seen_after_a_quiet_wait(self):
        self.pose.return_value = stance("wait")
        def bite(*_):
            return 220 if .97 <= self.clock.now <= 1.03 else 0

        with patch.object(fishing, "strike", bite):
            self.assertEqual(self.session.wait_bite().name, "wait")
        self.assertLessEqual(self.screen.read.call_count, 24)
        self.assertEqual((self.session.casts, self.session.bites), (1, 1))
        self.assert_taps("")

    def test_opposite_slope_streak_with_a_weak_wait_pose_is_not_a_bite(self):
        weak = stance("wait")
        weak.score = .81
        self.pose.side_effect = lambda *a, **kw: weak if self.clock.now < 1.5 else stance()
        with patch.object(fishing, "strike", lambda *_: 300 if self.clock.now >= 1 else 0):
            self.assertIsNone(self.session.wait_bite())
        self.assertGreaterEqual(self.clock.now, 1.5)
        self.assertEqual((self.session.casts, self.session.bites), (1, 0))
        self.assert_taps("")

    def test_new_flash_during_steady_wait_can_trigger_without_a_static_streak(self):
        self.pose.return_value = stance("wait")
        self.screen.read.side_effect = lambda _: object()

        def flash(frame, prev, player):
            if 1 <= self.clock.now < 1.1 and prev is not None and frame is not prev:
                return 420
            return 0

        with patch.object(fishing, "strike", return_value=0), patch.object(fishing, "transient", flash):
            self.assertEqual(self.session.wait_bite().name, "wait")
        self.assertTrue(1 <= self.clock.now < 1.1)
        self.assertEqual((self.session.casts, self.session.bites), (1, 1))
        self.assert_taps("")

    def test_reel_stops_when_the_landing_pose_appears(self):
        self.pose.return_value = stance("land")
        self.assertTrue(self.session.reel(stance("wait")))
        self.assert_taps("H")

    def test_three_stationary_casts_ignore_moving_water_and_missing_landmarks(self):
        self.session.anchor.shift.side_effect = forbidden
        with patch.object(self.session, "wait_bite", side_effect=[
                 stance("wait"), stance("wait"), controls.Halt("third cast")]), \
             patch.object(self.session, "reel", return_value=True):
            with self.assertRaisesRegex(controls.Halt, "third cast"):
                self.session.run()
        self.session.anchor.shift.assert_not_called()
        self.assertEqual([c.args[0] for c in self.emit.call_args_list if not c.args[1]],
                         [ord(k) for k in "SHSHSH"])
        self.assertEqual(self.session.catches, 0)

    def test_stationary_alignment_uses_hero_instead_of_wave_motion(self):
        self.session.anchor.shift.return_value = 190
        self.session.collect(object(), self.session.home, stance(x=484))
        self.session.anchor.shift.assert_not_called()
        self.assertGreater(self.glow.call_count, 2)
        self.assertTrue(all(c.args[3] == 4 for c in self.glow.call_args_list))
        self.assert_taps("")

    def test_short_glint_and_separate_sparks_do_not_trigger_a_walk(self):
        self.glow.side_effect = lambda *_: 123 if self.clock.now < .06 else (
            195 if .2 < self.clock.now < .26 else None)
        self.collect()
        self.assert_taps("")

    def test_changed_stance_after_landing_does_not_start_a_walk(self):
        dropped = stance()
        dropped.foot += 31
        with self.assertRaisesRegex(fishing.Reposition, "收竿后"):
            self.session.collect(object(), self.session.home, dropped)
        self.assert_taps("")
        self.glow.assert_not_called()

    def test_walking_on_slope_updates_feet_and_rechecks_camera_before_return(self):
        slope = stance()
        slope.facing, slope.foot = -1, 384
        self.pose.side_effect = lambda *a, **kw: slope if self.emit.call_count == 2 else stance()
        self.glow.side_effect = lambda *_: 115 if not self.emit.called else None
        route = Mock()
        route.shift.side_effect = [None, 218, 84, 84]
        self.session.anchor.shift.side_effect = [None, None, 0]
        with patch.object(fishing, "Anchor", return_value=route), patch.object(fishing, "deck", return_value=True):
            self.collect()
        self.assert_taps("AD")
        self.assertEqual(self.prompt.call_args.args[-1], 384)
        self.assertEqual(self.session.catches, 0)

    def test_two_steps_uphill_prompt_flash_and_return_in_either_direction(self):
        for side in (-1, 1):
            with self.subTest(side=side):
                self.emit.reset_mock()
                self.session.catches = 0
                self.session.side = self.session.home.facing = side
                def standing(*args, **kwargs):
                    p = stance()
                    walked = self.emit.call_count // 2
                    p.foot -= [0, 12, 30, 30, 0][walked]
                    p.facing = side if walked in (0, 4) else -side
                    return p

                self.pose.side_effect = standing
                self.prompt.side_effect = lambda *_: (float(self.emit.call_count == 4), 480 - 22*side)
                self.glow.side_effect = lambda *_: 186 if not self.emit.called else None
                self.flash.return_value = 2000
                self.session.anchor.shift.side_effect = [84*side, 160*side, 160*side, 0]
                with patch.object(fishing, "deck", return_value=True) as path:
                    self.collect()
                self.assertEqual([c.args[2] for c in path.call_args_list], [400, 388])
                self.assert_taps("AAWD" if side == 1 else "DDWA")
                self.assertEqual(self.session.catches, 1)

    def test_only_a_clear_short_step_can_bring_the_prompt_into_range(self):
        self.glow.side_effect = lambda *_: 83 if not self.emit.called else None
        self.prompt.side_effect = lambda *_: (float(self.emit.call_count == 2), 451)
        self.flash.return_value = 1900
        self.session.anchor.shift.side_effect = [20, 20, 0]
        with patch.object(fishing, "deck", side_effect=lambda *a: a[-1] <= 20) as path:
            self.collect()
        self.assertEqual([c.args[-1] for c in path.call_args_list], [76, 36, 20])
        self.assert_taps("AWD")

    def test_second_step_gets_its_own_retries_after_a_wave(self):
        self.glow.side_effect = lambda *_: 170 if self.emit.call_count < 4 else None
        self.session.anchor.shift.side_effect = [84, 166, 166, 0]
        # First step succeeds, then two frames block all three step lengths.
        with patch.object(fishing, "deck", side_effect=[True] + [False] * 6 + [True]):
            self.collect()
        self.assert_taps("AAD")

    def test_current_cast_guides_return_until_original_mark_is_visible_again(self):
        route = Mock()
        route.shift.return_value = 242
        self.session.anchor.shift.side_effect = [None, 80, 0]
        self.session.return_home(242, route, self.session.home)
        self.assert_taps("DD")
        self.assertEqual(route.shift.call_count, 1)

    def test_route_check_uses_foot_height_from_the_frame_being_checked(self):
        self.glow.side_effect = lambda *_: 80 if not self.emit.called else None
        self.session.anchor.shift.side_effect = [74, 74, 0]
        new = stance()
        new.foot -= 4
        self.pose.side_effect = lambda *a, **kw: new if not self.emit.called else stance()
        with patch.object(fishing, "deck", side_effect=lambda f, x, y, d, n: y == 396):
            self.collect()
        self.assert_taps("AD")

    def test_prompt_after_step_takes_priority_over_missing_landmarks(self):
        self.session.anchor.shift.return_value = None
        self.glow.return_value = 175
        self.prompt.side_effect = lambda *_: (float(self.emit.call_count == 2), 458)
        self.flash.return_value = 2000
        with patch.object(fishing, "deck", return_value=True):
            with self.assertRaisesRegex(fishing.Reposition, "走动后"):
                self.collect()
        self.assert_taps("AW")
        self.assertEqual(self.session.catches, 1)

    def test_first_landmark_recovers_an_obscured_cast_after_pickup(self):
        route = Mock()
        route.shift.return_value = None
        # Camera moved 6 pixels between casts and 38 more during the pickup.
        self.session.anchor.shift.side_effect = [6, 44, 44, 0]
        self.prompt.side_effect = lambda *_: (float(self.emit.call_count == 2), 450)
        self.flash.return_value = 1900
        self.glow.side_effect = lambda *_: 65 if not self.emit.called else None
        with patch.object(fishing, "Anchor", return_value=route), patch.object(fishing, "deck", return_value=True):
            self.collect()
        self.assert_taps("AWD")
        self.assertEqual(self.glow.call_args.args[3], 38)
        self.assertEqual(self.session.catches, 1)

    def test_no_second_step_when_camera_motion_cannot_be_confirmed(self):
        self.session.anchor.shift.return_value = None
        self.glow.return_value = 175
        with patch.object(fishing, "deck", return_value=True):
            with self.assertRaisesRegex(fishing.Reposition, "走动后"):
                self.collect()
        self.assert_taps("A")

    def test_no_prompt_or_glow_means_no_input(self):
        self.collect()
        self.assertEqual(self.session.catches, 0)
        self.assert_taps("")

    def test_glow_alone_cannot_authorize_pickup(self):
        self.glow.return_value = 22
        with self.assertRaises(controls.Halt):
            self.collect()
        self.assert_taps("")

    def test_prompt_disappears_before_first_press(self):
        self.prompt.side_effect = lambda *_: (float(self.prompt.call_count == 1), 480)
        self.collect()
        self.assert_taps("")
        self.assertEqual(self.session.catches, 0)

    def test_prompt_disappears_before_retry_and_no_flash_is_not_a_catch(self):
        self.prompt.side_effect = lambda *_: (float(not self.emit.called), 480)
        self.collect()
        self.assert_taps("W")
        self.assertEqual(self.session.catches, 0)

    def test_persistent_prompt_without_flash_stops_after_bounded_retries(self):
        self.prompt.return_value = (1., 480)
        with self.assertRaises(controls.Halt):
            self.collect()
        retries = self.emit.call_count // 2
        self.assertGreater(retries, 0)
        self.assertLessEqual(retries, 6)
        self.assert_taps("W" * retries)
        self.assertEqual(self.session.catches, 0)

    def test_unsafe_ground_blocks_movement_toward_a_drop(self):
        self.glow.return_value = 95
        with patch.object(fishing, "deck", return_value=False):
            with self.assertRaises(controls.Halt):
                self.collect()
        self.assert_taps("")

    def test_after_pickup_scan_again_for_another_drop_before_returning_home(self):
        # One drop at the starting spot and another 90 pixels behind the player.
        drops = {480, 390}
        x = 480

        def simulate(vk, up):
            nonlocal x
            if not up:
                return
            if vk == ord("W"):
                drops.remove(x)
            elif vk == ord("A"):
                x -= 90
            elif vk == ord("D"):
                x += 90

        self.emit.side_effect = simulate
        self.prompt.side_effect = lambda *_: (float(x in drops), x)
        self.flash.return_value = 2000
        self.glow.side_effect = lambda *_: 90 if 390 in drops else None
        self.pose.side_effect = lambda *a, **kw: stance(x=x)
        with patch.object(fishing, "deck", return_value=True):
            self.collect()
        self.assert_taps("WAWD")
        self.assertEqual(x, 480)
        self.assertFalse(drops)
        self.assertEqual(self.session.catches, 2)
        self.session.update.assert_any_call(catches=1)
        self.session.update.assert_any_call(catches=2)


if __name__ == "__main__":
    unittest.main()
