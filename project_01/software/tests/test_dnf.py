"""
Tests for DNF + alternates: hold RIDER OUT mid-leg -> leg ends (DNF), the
pit timer starts, and the next alternate is added to the end of the race.

    cd software
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import config                                      # noqa: E402
import race_model as rm                            # noqa: E402
from pit_console import PitConsoleApp              # noqa: E402

WOMENS = {"key": "WOMENS", "label": "Womens", "riders": 3, "laps": 2}


def ride(m, t, laps=2, gap=60):
    for _ in range(laps):
        t += gap
        m.record(rm.LAP, t)
    return t


class TestDnfModel(unittest.TestCase):

    def test_dnf_adds_alternate_and_extends_race(self):
        m = rm.RaceModel(WOMENS, {"WOMENS": {4: "Alt One"}}, alternates=2)
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 10)
        m.record(rm.LAP, 70)
        self.assertTrue(m.record(rm.DNF, 100))         # rider 1 crashes on lap 2
        self.assertEqual(m.phase, rm.PIT)
        self.assertTrue(m.legs[0].dnf)
        self.assertEqual(m.legs[0].leg_time(999), 90)
        self.assertEqual(m.legs[0].lap_times, [60])
        self.assertEqual(m.legs[0].dnf_lap_time, 30)  # lap 2 up to the crash
        self.assertEqual(m.total_legs(), 4)
        t = 100
        for _ in range(3):                             # riders 2, 3, then alternate
            t += 10
            m.record(rm.RIDER_OUT, t)
            t = ride(m, t)
        self.assertEqual(m.legs[-1].position, 4)
        self.assertEqual(m.legs[-1].name, "Alt One")
        self.assertTrue(m.is_alternate(4))
        self.assertEqual(m.phase, rm.FINISHED)         # ends on the alternate's last lap

    def test_unnamed_alternate_and_limit(self):
        m = rm.RaceModel(WOMENS, {}, alternates=2)
        m.record(rm.START, 0)
        t = 0
        for _ in range(3):                             # three DNFs, only 2 alternates
            t += 10
            m.record(rm.RIDER_OUT, t)
            t += 5
            m.record(rm.DNF, t)
        self.assertEqual(m.total_legs(), 5)
        self.assertEqual(m.rider_name(5), "Rider 5")
        self.assertEqual(m.phase, rm.PIT)              # 2 riders still to go

    def test_dnf_can_be_undone(self):
        m = rm.RaceModel(WOMENS, alternates=2)
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 10)
        m.record(rm.DNF, 30)
        self.assertEqual(m.undo(), rm.DNF)
        self.assertEqual(m.phase, rm.RIDING)
        self.assertEqual(m.total_legs(), 3)
        self.assertFalse(m.legs[0].dnf)
        self.assertIsNone(m.legs[0].dnf_lap_time)

    def test_dnf_only_mid_leg(self):
        m = rm.RaceModel(WOMENS)
        m.record(rm.START, 0)
        self.assertFalse(m.record(rm.DNF, 5))         # in the pit: refused

    def test_csv_marks_dnf(self):
        m = rm.RaceModel(WOMENS, alternates=2)
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 10)
        m.record(rm.DNF, 30)
        path = os.path.join(tempfile.mkdtemp(), "r.csv")
        m.save_csv(path, now=40)
        text = open(path).read()
        self.assertIn("1 DNF (1 alternate used)", text)
        self.assertRegex(text, r"LAP,1,[^,]*,1,20\.000,30\.000,DNF")
        self.assertRegex(text, r"LEG,1,[^,]*,,20\.000,30\.000,DNF")


class TestDnfApp(unittest.TestCase):

    def setUp(self):
        self._saved = (config.RESULTS_DIR, config.START_TWICE, config.PIT_FINISH_LINE)
        config.RESULTS_DIR = tempfile.mkdtemp()
        config.START_TWICE = False
        config.PIT_FINISH_LINE = False

    def tearDown(self):
        config.RESULTS_DIR, config.START_TWICE, config.PIT_FINISH_LINE = self._saved

    def test_hold_rider_out_mid_leg_is_dnf(self):
        app = PitConsoleApp(size=(480, 320))
        app.handle("START", 0)
        app.handle("RIDER_OUT", 10)
        app.handle("RIDER_OUT_HOLD", 12.0)            # same press still held: ignored
        self.assertEqual(app.model.phase, rm.RIDING)
        app.handle("RIDER_OUT", 40)                   # tap mid-leg: hint only
        self.assertEqual(app.model.phase, rm.RIDING)
        app.handle("RIDER_OUT_HOLD", 42)              # held mid-leg: DNF
        self.assertEqual(app.model.phase, rm.PIT)
        self.assertEqual(app.model.total_legs(), 9)
        self.assertEqual(app.frame(45).size, (480, 320))      # pit screen with DNF
        app.handle("RIDER_OUT", 50)
        self.assertEqual(app.frame(55).size, (480, 320))      # 9 scoreboard rows

    def test_setup_screen_lists_roster(self):
        app = PitConsoleApp(size=(480, 320))
        ui = app.ui_state(0)
        self.assertEqual(ui["alternates"], config.ALTERNATES)
        self.assertEqual(app.frame(0).size, (480, 320))


if __name__ == "__main__":
    unittest.main()


class TestShutdownScreen(unittest.TestCase):

    def test_shutdown_screen_and_combo_rules(self):
        app = PitConsoleApp(size=(480, 320))
        self.assertTrue(app.shutdown_combo_ok())              # setup: allowed
        app.shutting_down = True
        self.assertEqual(app.frame(0).size, (480, 320))
        app.shutting_down = False
        saved = (config.RESULTS_DIR, config.START_TWICE)
        config.RESULTS_DIR, config.START_TWICE = tempfile.mkdtemp(), False
        try:
            app.handle("START", 0)
            self.assertFalse(app.shutdown_combo_ok())         # mid-race: blocked
        finally:
            config.RESULTS_DIR, config.START_TWICE = saved
