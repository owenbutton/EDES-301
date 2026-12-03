"""
Tests for the 3-button layout:
    Button 1 START  (tap = start / new race, hold 1.5 s + let go = UNDO,
                     hold 5 s = end race early)
    Button 2 RIDER OUT
    Button 3 LAP    (after the final lap, the next press = RIDER IN)

    cd software
    python3 -m unittest discover -s tests -v
"""
import os
import queue
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import config                                      # noqa: E402
config.START_TWICE = False   # these tests press START once to start
import race_model as rm                            # noqa: E402
from inputs import InputMonitor                    # noqa: E402
from pit_console import PitConsoleApp              # noqa: E402
from test_hardware_mocks import FakeGPIO           # noqa: E402

PIN = ("P2_06", 57)


def press(mon, ch, start, length, step=0.004):
    """Simulate holding a button for `length` seconds, then releasing."""
    t = start
    while t < start + length:
        mon._step(ch, 0, t)
        t += step
    end = t
    while t < end + 0.05:
        mon._step(ch, 1, t)
        t += step
    return t


class TestTapLongHold(unittest.TestCase):

    def make(self):
        q = queue.Queue()
        mon = InputMonitor(FakeGPIO(), q)
        mon.add("START", PIN, debounce_s=0.025, hold_s=5.0, long_s=1.5)
        return q, mon, mon.channels[0]

    def drain(self, q):
        out = []
        while not q.empty():
            out.append(q.get_nowait())
        return out

    def test_tap_sends_start_with_press_time(self):
        q, mon, ch = self.make()
        press(mon, ch, 10.0, 0.2)
        events = self.drain(q)
        self.assertEqual([e[0] for e in events], ["START"])
        self.assertAlmostEqual(events[0][1], 10.0, places=2)   # press time, not release

    def test_long_press_is_undo(self):
        q, mon, ch = self.make()
        press(mon, ch, 0.0, 2.0)
        self.assertEqual([e[0] for e in self.drain(q)], ["START_ARMED", "START_LONG"])

    def test_very_long_hold_ends_race_without_undo(self):
        q, mon, ch = self.make()
        press(mon, ch, 0.0, 5.5)
        self.assertEqual([e[0] for e in self.drain(q)], ["START_ARMED", "START_HOLD"])


class TestThreeButtonApp(unittest.TestCase):

    def setUp(self):
        self._saved = (config.RESULTS_DIR, config.RUN_IN_LAP, config.PIT_FINISH_LINE,
                       config.LAP_ALSO_RIDER_IN)
        config.RESULTS_DIR = tempfile.mkdtemp()
        config.RUN_IN_LAP = False
        config.PIT_FINISH_LINE = True
        config.LAP_ALSO_RIDER_IN = True

    def tearDown(self):
        (config.RESULTS_DIR, config.RUN_IN_LAP, config.PIT_FINISH_LINE,
         config.LAP_ALSO_RIDER_IN) = self._saved

    def new_app(self):
        app = PitConsoleApp(size=(480, 320))
        app.mode_idx = [m["key"] for m in config.RACE_MODES].index("WOMENS")   # 2 laps
        app.handle("START", 0)
        app.handle("RIDER_OUT", 10)
        return app

    def test_lap_after_final_lap_is_rider_in(self):
        app = self.new_app()
        app.handle("LAP", 70)
        app.handle("LAP", 130)                       # final lap
        self.assertEqual(app.model.phase, rm.RETURNING)
        app.handle("LAP", 131)                       # accidental double press
        self.assertEqual(app.model.phase, rm.RETURNING)
        app.handle("LAP", 150)                       # rider reaches the pit line
        self.assertEqual(app.model.phase, rm.PIT)
        leg = app.model.legs[0]
        self.assertAlmostEqual(leg.leg_time(999), 140.0)
        self.assertAlmostEqual(leg.pit_entry_time(), 20.0)
        self.assertEqual(app.model.events[-1][0], rm.RIDER_IN)

    def test_last_rider_final_lap_ends_race(self):
        app = self.new_app()
        t = 10
        for rider in range(1, 9):
            if rider > 1:
                t += 10
                app.handle("RIDER_OUT", t)
            for _ in range(2):
                t += 60
                app.handle("LAP", t)
            if rider < 8:
                t += 15
                app.handle("LAP", t)                 # pit finish line
        self.assertEqual(app.model.phase, rm.FINISHED)

    def test_long_press_start_undoes_and_tap_in_race_is_ignored(self):
        app = self.new_app()
        app.handle("LAP", 70)
        app.handle("START", 75)                      # tap mid-race: ignored
        self.assertEqual(len(app.model.legs[0].lap_times), 1)
        app.handle("START_LONG", 80)                 # undo the lap
        self.assertEqual(len(app.model.legs[0].lap_times), 0)
        self.assertEqual(app.model.phase, rm.RIDING)

    def test_returning_screen_says_press_lap(self):
        app = self.new_app()
        app.handle("LAP", 70)
        app.handle("LAP", 130)
        ui = app.ui_state(131)
        self.assertTrue(ui["lap_rider_in"])
        self.assertEqual(app.frame(131).size, (480, 320))


if __name__ == "__main__":
    unittest.main()


class TestStartTwice(unittest.TestCase):
    """First START opens the READY race screen; the second starts the clock."""

    def setUp(self):
        self._saved = (config.RESULTS_DIR, config.START_TWICE)
        config.RESULTS_DIR = tempfile.mkdtemp()
        config.START_TWICE = True

    def tearDown(self):
        config.RESULTS_DIR, config.START_TWICE = self._saved

    def test_ready_then_go(self):
        app = PitConsoleApp(size=(480, 320))
        app.handle("START", 1.0)
        self.assertEqual(app.model.phase, rm.SETUP)          # READY screen
        self.assertEqual(app.model.race_clock(50), 0.0)
        self.assertEqual(app.frame(2).size, (480, 320))
        app.handle("LAP", 3.0)                                # ignored
        self.assertEqual(app.model.phase, rm.SETUP)
        app.handle("START", 5.0)
        self.assertEqual(app.model.phase, rm.PIT)             # opening chug
        self.assertEqual(app.model.race_clock(7.0), 2.0)      # clock from 2nd press
        self.assertIsNotNone(app.race_file)

    def test_hold_start_on_ready_goes_back(self):
        app = PitConsoleApp(size=(480, 320))
        app.handle("START", 1.0)
        app.handle("START_LONG", 3.0)
        self.assertIsNone(app.model)
        app.handle("LAP", 4.0)                                # setup again: change race
        self.assertEqual(app.mode_idx, 1)
