"""Exercise the live dashboard without creating a Tk interpreter or window."""

import unittest
from unittest.mock import Mock

from src.ui import App, DEFAULTS


class DashboardTest(unittest.TestCase):
    def setUp(self):
        app = self.app = App.__new__(App)
        app.tk = Mock()
        app._begin = Mock(return_value=None)
        app._values = {key: Mock(get=Mock(return_value=value if key == "pickup" else str(value)))
                       for key, value in DEFAULTS.items()}
        app._running, app._status, app._error = False, {}, ""
        app._inputs, app._sync_pickup = {}, Mock()
        app._reset, app._action = Mock(), Mock()
        app._view, app._progress, app._scale = Mock(), 1, 1
        app._set = Mock()

    def test_start_leaves_window_visible_and_in_place(self):
        self.app.start()
        self.app._begin.assert_called_once_with(DEFAULTS)
        self.assertTrue(self.app._running)
        # Tk routes iconify, withdraw and geometry changes through this interpreter.
        self.app.tk.call.assert_not_called()

    def test_attention_stays_on_screen_with_counters_until_restart(self):
        self.app.refresh(dict(running=False, attention=True, detail="请收竿，缩短抛竿距离。",
                              casts=3, bites=2, catches=1))
        view = self.app._view.itemconfigure
        view.assert_any_call("reason", text="请收竿，缩短抛竿距离。")
        view.assert_any_call("notice", state="normal")
        self.app._set.assert_any_call("catches", "1")
        self.app.start()
        self.app.refresh(dict(running=True, attention=False, remaining=60))
        view.assert_any_call("notice", state="hidden")
        self.app.tk.call.assert_not_called()

    def test_running_dashboard_updates_stage_time_and_independent_counters(self):
        self.app.start()
        for stage, seconds, clock, counts in (
            ("等待咬钩", 129.3, "02:10", (7, 5, 4)),
            ("检查地面", 58, "00:58", (8, 6, 5)),
        ):
            self.app._set.reset_mock()
            self.app.refresh(dict(running=True, focused=True, stage=stage, remaining=seconds,
                                  casts=counts[0], bites=counts[1], catches=counts[2]))
            labels = {c.args[0]: c.args[1] for c in self.app._set.call_args_list}
            self.assertEqual(labels["stage"], stage)
            self.assertEqual(labels["time_title"], "剩余时间")
            self.assertEqual(labels["clock"], clock)
            self.assertEqual([labels[k] for k in ("casts", "bites", "catches")], list(map(str, counts)))
        self.app.tk.call.assert_not_called()
