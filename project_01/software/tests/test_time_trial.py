"""
Tests for the Mens / Womens Time Trial modes.

    START (setup, TT mode)  -> session opens
    RIDER OUT               -> adds a rider (staged)
    RIDER OUT again         -> that rider starts
    LAP x laps              -> final LAP ends the run
    START (between riders)  -> saves and ends the session
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import config                                      # noqa: E402
import race_model as rm                            # noqa: E402
from feedback import lap_led_pattern               # noqa: E402
from pit_console import PitConsoleApp              # noqa: E402

MODE_KEYS = [m["key"] for m in config.RACE_MODES]


class TestTimeTrial(unittest.TestCase):

    def setUp(self):
        self._saved = config.RESULTS_DIR
        config.RESULTS_DIR = tempfile.mkdtemp()
        self.app = PitConsoleApp(size=(480, 320))
        self.app.mode_idx = MODE_KEYS.index("MENS_TT")        # 3 laps
        self.app.roster = {}

    def tearDown(self):
        config.RESULTS_DIR = self._saved

    def run_rider(self, t, lap_s):
        a = self.app
        a.handle("RIDER_OUT", t)            # add
        a.handle("RIDER_OUT", t + 5)        # start
        t += 5
        for s in lap_s:
            t += s
            a.handle("LAP", t)
        return t

    def test_full_session(self):
        a = self.app
        self.assertEqual(a.frame(0).size, (480, 320))           # TT setup screen
        a.handle("START", 1)
        m = a.model
        self.assertTrue(m.time_trial)
        self.assertEqual(m.phase, rm.TT_IDLE)
        a.handle("RIDER_OUT", 2)
        self.assertEqual(m.phase, rm.TT_STAGED)
        self.assertEqual(m.legs[0].name, "Rider 1")
        self.assertEqual(a.frame(3).size, (480, 320))
        a.handle("RIDER_OUT", 10)
        self.assertEqual(m.phase, rm.RIDING)
        self.assertEqual(lap_led_pattern(m, 11), (True, False, False))
        for t in (70, 131, 193):
            a.handle("LAP", t)
        self.assertEqual(m.phase, rm.TT_IDLE)                   # final lap ends the run
        self.assertEqual(m.legs[0].leg_time(999), 183)
        t = self.run_rider(200, [55, 56, 57])                  # rider 2 is faster
        self.assertEqual(m.ranks(), {1: 2, 2: 1})
        self.assertEqual(m.best().position, 2)
        self.assertEqual(a.frame(t + 1).size, (480, 320))
        a.handle("START", t + 2)                                # save + end
        self.assertEqual(m.phase, rm.FINISHED)
        text = open(a.race_file).read()
        self.assertIn("Mens Time Trial, 3 laps per rider, 2 riders", text)
        self.assertRegex(text, r"TOTAL,2,Rider 2,,168\.000,1,")
        self.assertEqual(a.frame(t + 3).size, (480, 320))
        a.handle("START", t + 4)                                # back to setup
        self.assertIsNone(a.model)

    def test_start_ignored_mid_run_and_dnf(self):
        a = self.app
        a.handle("START", 0)
        a.handle("RIDER_OUT", 1)
        a.handle("RIDER_OUT", 2)
        a.handle("LAP", 60)
        a.handle("START", 61)                                   # ignored mid-run
        self.assertEqual(a.model.phase, rm.RIDING)
        a.handle("RIDER_OUT_HOLD", 80)                          # DNF on lap 2
        self.assertEqual(a.model.phase, rm.TT_IDLE)
        self.assertTrue(a.model.legs[0].dnf)
        self.assertEqual(a.model.legs[0].dnf_lap_time, 20)
        self.assertEqual(a.model.ranks(), {})
        self.assertEqual(a.frame(81).size, (480, 320))

    def test_undo_and_staged_rider_dropped_at_end(self):
        a = self.app
        a.handle("START", 0)
        a.handle("RIDER_OUT", 1)
        a.handle("START_LONG", 3)                               # undo the add
        self.assertEqual(a.model.phase, rm.TT_IDLE)
        self.assertEqual(len(a.model.legs), 0)
        a.handle("RIDER_OUT", 4)                                # add, never started
        a.handle("START", 6)
        self.assertEqual(a.model.phase, rm.FINISHED)
        self.assertEqual(len(a.model.legs), 0)

    def test_roster_names_and_many_riders(self):
        a = self.app
        a.roster = {"MENS_TT": {1: "Owen Button"}}
        a.handle("START", 0)
        t = 1
        for _ in range(12):                                     # more than fit on screen
            t = self.run_rider(t, [50, 50, 50]) + 1
        self.assertEqual(a.model.legs[0].name, "Owen Button")
        self.assertEqual(a.model.legs[1].name, "Rider 2")
        self.assertEqual(a.frame(t).size, (480, 320))

    def test_womens_tt_two_laps(self):
        a = self.app
        a.mode_idx = MODE_KEYS.index("WOMENS_TT")
        a.handle("START", 0)
        self.run_rider(1, [60, 61])
        self.assertEqual(a.model.phase, rm.TT_IDLE)
        self.assertEqual(len(a.model.legs[0].lap_times), 2)


if __name__ == "__main__":
    unittest.main()
