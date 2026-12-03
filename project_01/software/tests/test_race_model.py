"""
Unit tests for the Pit Console timing logic.  No hardware needed.

    cd software
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import config                     # noqa: E402
config.START_TWICE = False   # these tests press START once to start
import race_model as rm           # noqa: E402
from pit_console import PitConsoleApp   # noqa: E402

MENS, WOMENS, ALUMNI = config.RACE_MODES[:3]


def run_full_race(model, t0=0.0, lap=60.0, pit=10.0):
    t = t0
    model.record(rm.START, t)
    for _ in range(model.mode["riders"]):
        t += pit
        assert model.record(rm.RIDER_OUT, t)
        for _ in range(model.mode["laps"]):
            t += lap
            assert model.record(rm.LAP, t)
    return t


class TestRaceModel(unittest.TestCase):

    def test_full_race_each_mode(self):
        for mode in [m for m in config.RACE_MODES if not m.get("time_trial")]:
            m = rm.RaceModel(mode)
            end = run_full_race(m)
            self.assertEqual(m.phase, rm.FINISHED, mode["key"])
            self.assertEqual(len(m.legs), mode["riders"])
            self.assertTrue(all(len(l.lap_times) == mode["laps"] for l in m.legs))
            self.assertAlmostEqual(m.race_clock(end + 999), end)   # clock stops
            # pits: opening chug + one between each pair of riders
            self.assertEqual(len(m.pits), mode["riders"])

    def test_alumni_is_6_by_2(self):
        m = rm.RaceModel(ALUMNI)
        run_full_race(m)
        self.assertEqual(len(m.legs), 6)
        self.assertEqual(sum(len(l.lap_times) for l in m.legs), 12)

    def test_illegal_events_ignored(self):
        m = rm.RaceModel(WOMENS)
        self.assertFalse(m.record(rm.LAP, 1))          # not started
        self.assertFalse(m.record(rm.RIDER_OUT, 1))
        m.record(rm.START, 0)
        self.assertFalse(m.record(rm.LAP, 2))          # nobody riding yet
        self.assertTrue(m.record(rm.RIDER_OUT, 5))
        self.assertFalse(m.record(rm.RIDER_OUT, 6))    # already riding
        self.assertFalse(m.record(rm.START, 7))

    def test_last_lap_opens_pit_and_splits(self):
        m = rm.RaceModel(WOMENS)                       # 2 laps
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 12)
        m.record(rm.LAP, 72)
        self.assertEqual(m.phase, rm.RIDING)
        m.record(rm.LAP, 135)
        self.assertEqual(m.phase, rm.PIT)
        self.assertEqual(m.legs[0].lap_times, [60, 63])
        self.assertEqual(m.legs[0].leg_time(999), 123)
        self.assertEqual(m.pits[0].duration(999), 12)  # opening chug
        self.assertAlmostEqual(m.current_interval(140), 5)

    def test_undo_restores_exact_state(self):
        m = rm.RaceModel(MENS)
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 10)
        m.record(rm.LAP, 70)
        m.record(rm.LAP, 130)
        m.record(rm.LAP, 190)                          # leg ends -> pit
        self.assertEqual(m.phase, rm.PIT)
        self.assertEqual(m.undo(), rm.LAP)
        self.assertEqual(m.phase, rm.RIDING)
        self.assertEqual(m.legs[0].lap_times, [60, 60])
        self.assertAlmostEqual(m.current_interval(200), 70)   # lap 3 still running
        self.assertAlmostEqual(m.race_clock(200), 200)        # race clock untouched

    def test_undo_never_removes_start(self):
        m = rm.RaceModel(MENS)
        m.record(rm.START, 0)
        self.assertIsNone(m.undo())
        self.assertEqual(m.phase, rm.PIT)

    def test_undo_after_finish(self):
        m = rm.RaceModel(ALUMNI)
        end = run_full_race(m)
        m.undo()
        self.assertEqual(m.phase, rm.RIDING)
        m.record(rm.LAP, end + 1)
        self.assertEqual(m.phase, rm.FINISHED)

    def test_time_never_runs_backwards(self):
        m = rm.RaceModel(MENS)
        m.record(rm.START, 100)
        m.record(rm.RIDER_OUT, 90)                     # late / out-of-order stamp
        self.assertGreaterEqual(m.events[-1][1], 100)

    def test_csv(self):
        m = rm.RaceModel(MENS, {"MENS": {1: "Alex"}})
        run_full_race(m)
        path = os.path.join(tempfile.mkdtemp(), "r.csv")
        m.save_csv(path)
        text = open(path).read()
        self.assertIn("TOTAL", text)
        self.assertIn("Alex", text)
        self.assertIn("Rider 8", text)

    def test_fmt_time(self):
        self.assertEqual(rm.fmt_time(0), "0:00.00")
        self.assertEqual(rm.fmt_time(61.257), "1:01.25")
        self.assertEqual(rm.fmt_time(2097.3), "34:57.30")
        self.assertEqual(rm.fmt_time(3725.0), "1:02:05.00")
        self.assertEqual(rm.fmt_time(0.07), "0:00.07")
        self.assertEqual(rm.fmt_time(5, tenths=False), "0:05")


class TestRunIn(unittest.TestCase):
    """Start line (pit exit) different from the finish line."""

    def test_first_crossing_is_run_in(self):
        m = rm.RaceModel(WOMENS, run_in=True)          # 2 laps
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 10)
        self.assertTrue(m.in_run_in())
        m.record(rm.LAP, 35)                           # reaches finish line
        self.assertFalse(m.in_run_in())
        self.assertEqual(m.legs[0].run_in_time, 25)
        self.assertEqual(m.legs[0].lap_times, [])
        m.record(rm.LAP, 95)
        self.assertEqual(m.phase, rm.RIDING)
        m.record(rm.LAP, 157)
        self.assertEqual(m.phase, rm.PIT)
        self.assertEqual(m.legs[0].lap_times, [60, 62])
        self.assertEqual(m.legs[0].leg_time(999), 147)   # run-in included

    def test_full_race_with_run_in(self):
        for mode in [m for m in config.RACE_MODES if not m.get("time_trial")]:
            m = rm.RaceModel(mode, run_in=True)
            t = 0
            m.record(rm.START, t)
            for _ in range(mode["riders"]):
                t += 10
                m.record(rm.RIDER_OUT, t)
                for _ in range(mode["laps"] + 1):      # run-in + laps
                    t += 60
                    m.record(rm.LAP, t)
            self.assertEqual(m.phase, rm.FINISHED, mode["key"])
            rows = m.results_rows(t)
            self.assertEqual(sum(1 for r in rows if r["segment"] == "RUN_IN"), mode["riders"])

    def test_undo_run_in(self):
        m = rm.RaceModel(MENS, run_in=True)
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 10)
        m.record(rm.LAP, 30)
        m.undo()
        self.assertTrue(m.in_run_in())

    def test_app_flash_after_run_in(self):
        config.RESULTS_DIR = tempfile.mkdtemp()
        config.RUN_IN_LAP = True
        a = PitConsoleApp()
        a.handle("START", 0)
        a.handle("RIDER_OUT", 5)
        a.handle("LAP", 30)
        self.assertTrue(a.message.startswith("Run-in"))
        a.frame(31)
        self.assertRegex(open(a.race_file).read(), r"RUN_IN,1,[^,]+,")
        config.RUN_IN_LAP = False


class TestPitFinishLine(unittest.TestCase):
    """Leg ends at a separate pit finish line (RIDER_IN)."""

    def test_returning_then_rider_in(self):
        m = rm.RaceModel(WOMENS, pit_line=True)        # 2 laps
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 10)
        m.record(rm.LAP, 70)
        m.record(rm.LAP, 131)                          # final track crossing
        self.assertEqual(m.phase, rm.RETURNING)
        self.assertFalse(m.record(rm.LAP, 133))        # no extra laps
        self.assertFalse(m.record(rm.RIDER_OUT, 134))  # must come back in first
        self.assertAlmostEqual(m.current_interval(140), 9)
        m.record(rm.RIDER_IN, 145)
        self.assertEqual(m.phase, rm.PIT)
        leg = m.legs[0]
        self.assertEqual(leg.pit_entry_time(), 14)
        self.assertEqual(leg.leg_time(999), 135)       # pit start -> pit finish
        self.assertEqual(m.pits[-1].start_t, 145)      # pit starts at pit line

    def test_rider_in_only_when_returning(self):
        m = rm.RaceModel(MENS, pit_line=True)
        m.record(rm.START, 0)
        self.assertFalse(m.record(rm.RIDER_IN, 1))
        m.record(rm.RIDER_OUT, 2)
        self.assertFalse(m.record(rm.RIDER_IN, 3))

    def test_last_rider_finishes_on_track_by_default(self):
        m = rm.RaceModel(ALUMNI, pit_line=True)
        t = 0
        m.record(rm.START, t)
        for pos in range(1, 7):
            t += 10
            m.record(rm.RIDER_OUT, t)
            for _ in range(2):
                t += 60
                m.record(rm.LAP, t)
            if pos < 6:
                self.assertEqual(m.phase, rm.RETURNING)
                t += 12
                m.record(rm.RIDER_IN, t)
        self.assertEqual(m.phase, rm.FINISHED)
        self.assertEqual(m.finish_t, t)

    def test_last_rider_finishes_at_pit_line_option(self):
        m = rm.RaceModel(ALUMNI, pit_line=True, finish_at_pit=True)
        t = 0
        m.record(rm.START, t)
        for _ in range(6):
            t += 10
            m.record(rm.RIDER_OUT, t)
            for _ in range(2):
                t += 60
                m.record(rm.LAP, t)
            t += 12
            m.record(rm.RIDER_IN, t)
        self.assertEqual(m.phase, rm.FINISHED)
        rows = m.results_rows(t)
        self.assertEqual(sum(1 for r in rows if r["segment"] == "PIT_ENTRY"), 6)

    def test_undo_rider_in(self):
        m = rm.RaceModel(WOMENS, pit_line=True)
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 10)
        m.record(rm.LAP, 70)
        m.record(rm.LAP, 130)
        m.record(rm.RIDER_IN, 140)
        self.assertEqual(m.undo(), rm.RIDER_IN)
        self.assertEqual(m.phase, rm.RETURNING)

    def test_all_options_full_race(self):
        for mode in [m for m in config.RACE_MODES if not m.get("time_trial")]:
            m = rm.RaceModel(mode, run_in=True, pit_line=True)
            t = 0
            m.record(rm.START, t)
            for pos in range(1, mode["riders"] + 1):
                t += 10
                self.assertTrue(m.record(rm.RIDER_OUT, t))
                for _ in range(mode["laps"] + 1):
                    t += 60
                    self.assertTrue(m.record(rm.LAP, t))
                if pos < mode["riders"]:
                    t += 12
                    self.assertTrue(m.record(rm.RIDER_IN, t))
            self.assertEqual(m.phase, rm.FINISHED, mode["key"])


class TestRedundancy(unittest.TestCase):
    """IR beam and LAP button back each other up at the track line."""

    def setUp(self):
        config.RESULTS_DIR = tempfile.mkdtemp()
        config.RUN_IN_LAP = False
        config.PIT_FINISH_LINE = True
        self.app = PitConsoleApp()
        self.app.beam_enabled = True
        self.app.handle("START", 0)
        self.app.handle("RIDER_OUT", 10)

    def tearDown(self):
        config.RUN_IN_LAP = False
        config.PIT_FINISH_LINE = False         # back to the default

    def laps(self):
        return [e for e in self.app.model.events if e[0] == rm.LAP]

    def test_beam_then_button_is_one_lap(self):
        self.app.handle("BEAM", 70.0)
        self.app.handle("LAP", 70.8)
        self.assertEqual(len(self.laps()), 1)
        self.assertEqual(self.laps()[0][1], 70.0)               # beam time kept
        self.assertEqual(self.laps()[0][2], "BEAM+BUTTON")

    def test_button_then_beam_is_one_lap_with_beam_time(self):
        self.app.handle("LAP", 69.7)
        self.app.handle("BEAM", 70.0)
        self.assertEqual(len(self.laps()), 1)
        self.assertEqual(self.laps()[0][1], 70.0)
        self.assertEqual(self.laps()[0][2], "BUTTON+BEAM")
        self.assertAlmostEqual(self.app.model.legs[0].lap_times[0], 60.0)

    def test_beam_missed_button_still_counts(self):
        self.app.handle("LAP", 70.0)
        self.app.handle("LAP", 131.0)
        self.assertEqual(len(self.laps()), 2)

    def test_late_beam_after_button_is_ignored(self):
        self.app.handle("LAP", 70.0)
        self.app.handle("BEAM", 75.0)          # outside merge, inside lockout
        self.assertEqual(len(self.laps()), 1)
        self.assertEqual(self.laps()[0][1], 70.0)

    def test_backup_press_on_final_lap(self):
        for t in (70, 130):
            self.app.handle("BEAM", t)
        self.app.handle("BEAM", 190)           # final lap (men's = 3)
        self.assertEqual(self.app.model.phase, rm.RETURNING)
        self.app.handle("LAP", 190.5)          # backup press merges, no error
        self.assertEqual(len(self.laps()), 3)
        self.app.handle("RIDER_OUT", 195)      # wrong button: refused
        self.assertEqual(self.app.model.phase, rm.RETURNING)
        self.app.handle("RIDER_IN", 204)
        self.assertEqual(self.app.model.phase, rm.PIT)
        self.assertIn("BEAM+BUTTON", open(self.app.race_file).read())


class TestBeerBikeDefaults(unittest.TestCase):
    """The defaults in config.py match the Beer Bike rules."""

    def test_rules(self):
        self.assertFalse(config.RUN_IN_LAP)             # pit exit -> 1st crossing = lap 1
        self.assertFalse(config.PIT_FINISH_LINE)        # final lap ends at pit entry
        self.assertFalse(config.RACE_ENDS_AT_PIT_LINE)  # race ends on the track line

    def test_default_race_flow(self):
        config.RESULTS_DIR = tempfile.mkdtemp()
        a = PitConsoleApp()                             # Men's, real defaults
        a.handle("START", 0)
        a.handle("RIDER_OUT", 10)
        a.handle("LAP", 90)                             # first crossing = lap 1
        self.assertEqual(a.model.legs[0].lap_times, [80])
        a.handle("LAP", 170)
        a.handle("LAP", 262)                            # final lap ends at pit entry
        self.assertEqual(a.model.phase, rm.PIT)         # no "TO PIT" segment
        self.assertEqual(a.model.legs[0].leg_time(999), 252)
        self.assertEqual(a.model.legs[0].lap_times, [80, 80, 92])
        t = 262
        for _ in range(7):                              # riders 2..8
            t += 10
            a.handle("RIDER_OUT", t)
            for _ in range(3):
                t += 80
                a.handle("LAP", t)
            if a.model.phase == rm.RETURNING:
                t += 12
                a.handle("RIDER_IN", t)
        self.assertEqual(a.model.phase, rm.FINISHED)    # rider 8's final lap
        self.assertEqual(a.model.finish_t, t)


class TestApp(unittest.TestCase):

    def setUp(self):
        config.RESULTS_DIR = tempfile.mkdtemp()
        config.RUN_IN_LAP = False
        config.PIT_FINISH_LINE = False
        self.app = PitConsoleApp()

    def tearDown(self):
        config.RUN_IN_LAP = False
        config.PIT_FINISH_LINE = False         # back to the default

    def test_setup_buttons(self):
        a = self.app
        self.assertEqual(a.mode["key"], "MENS")
        a.handle("LAP", 0)
        self.assertEqual(a.mode["key"], "WOMENS")
        a.handle("LAP", 0)
        self.assertEqual(a.mode["key"], "ALUMNI")
        a.handle("LAP", 0)
        self.assertEqual(a.mode["key"], "MENS_TT")
        a.handle("LAP", 0)
        self.assertEqual(a.mode["key"], "WOMENS_TT")
        a.handle("LAP", 0)
        self.assertEqual(a.mode["key"], "MENS")             # wraps around
        on = a.beam_enabled
        a.handle("RIDER_OUT", 0)
        self.assertEqual(a.beam_enabled, not on)

    def test_beam_lockout(self):
        a = self.app
        a.beam_enabled = True
        a.handle("START", 0)
        a.handle("BEAM", 2)                      # pit: beam ignored
        self.assertEqual(len(a.model.events), 1)
        a.handle("RIDER_OUT", 10)
        a.handle("BEAM", 12)                     # rider leaving through the beam
        self.assertEqual(len(a.model.events), 2)
        a.handle("BEAM", 10 + config.BEAM_LOCKOUT_S + 50)   # real lap
        self.assertEqual(len(a.model.events), 3)
        self.assertEqual(a.model.events[-1][2], "BEAM")
        a.handle("BEAM", 10 + config.BEAM_LOCKOUT_S + 51)   # same bike again
        self.assertEqual(len(a.model.events), 3)

    def test_beam_disabled(self):
        a = self.app
        a.beam_enabled = False
        a.handle("START", 0)
        a.handle("RIDER_OUT", 10)
        a.handle("BEAM", 100)
        self.assertEqual(len(a.model.events), 2)

    def test_hold_start_ends_race_and_saves(self):
        a = self.app
        a.handle("START", 0)
        a.handle("RIDER_OUT", 5)
        path = a.race_file
        a.handle("START", 6)                     # short press mid-race: ignored
        self.assertIsNotNone(a.model)
        a.handle("START_HOLD", 9)
        self.assertIsNone(a.model)
        self.assertIn("ENDED EARLY", open(path).read())

    def test_results_saved_every_event(self):
        a = self.app
        a.handle("START", 0)
        a.handle("RIDER_OUT", 5)
        a.handle("LAP", 65)
        text = open(a.race_file).read()
        self.assertRegex(text, r"LAP,1,[^,]+,1,60\.000")

    def test_finished_then_new_race(self):
        a = self.app
        a.mode_idx = 2                            # alumni
        t = 0
        a.handle("START", t)
        for _ in range(6):
            t += 10
            a.handle("RIDER_OUT", t)
            for _ in range(2):
                t += 60
                a.handle("LAP", t)
        self.assertEqual(a.model.phase, rm.FINISHED)
        self.assertIn("FINISHED", open(a.race_file).read())
        a.handle("START", t + 5)
        self.assertIsNone(a.model)
        a.frame(t + 6)                            # setup screen renders


if __name__ == "__main__":
    unittest.main()
