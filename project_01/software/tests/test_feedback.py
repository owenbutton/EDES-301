"""
Tests for the lap LEDs and buzzer (feedback.py) with fake GPIO.

    cd software
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import config                                      # noqa: E402
config.START_TWICE = False   # these tests press START once to start
import race_model as rm                            # noqa: E402
from feedback import LapLeds, lap_led_pattern, make_buzzer   # noqa: E402
from pit_console import PitConsoleApp              # noqa: E402
from test_hardware_mocks import FakeGPIO           # noqa: E402

MENS = {"key": "MENS", "label": "Men's", "riders": 2, "laps": 3}
WOMENS = {"key": "WOMENS", "label": "Women's", "riders": 2, "laps": 2}


class RecordingBuzzer(object):
    def __init__(self):
        self.sounds = []

    def play(self, sound):
        self.sounds.append(sound)


class TestLapLeds(unittest.TestCase):

    def setUp(self):
        self._saved = (config.RUN_IN_LAP, config.PIT_FINISH_LINE)

    def tearDown(self):
        config.RUN_IN_LAP, config.PIT_FINISH_LINE = self._saved

    def test_pattern_follows_laps(self):
        m = rm.RaceModel(MENS, pit_line=True)
        self.assertEqual(lap_led_pattern(None, 0), (False, False, False))
        m.record(rm.START, 0)
        self.assertEqual(lap_led_pattern(m, 1), (False, False, False))   # pit
        m.record(rm.RIDER_OUT, 10)
        self.assertEqual(lap_led_pattern(m, 11), (True, False, False))   # lap 1
        m.record(rm.LAP, 70)
        self.assertEqual(lap_led_pattern(m, 71), (True, True, False))    # lap 2
        m.record(rm.LAP, 130)
        self.assertEqual(lap_led_pattern(m, 131), (True, True, True))    # lap 3
        m.record(rm.LAP, 190)                                           # to pit: blink
        seen = {lap_led_pattern(m, 190 + i * 0.25) for i in range(4)}
        self.assertEqual(seen, {(True, True, True), (False, False, False)})
        m.record(rm.RIDER_IN, 200)
        self.assertEqual(lap_led_pattern(m, 201), (False, False, False))  # pit again

    def test_two_lap_race_uses_two_leds_and_finish_all_on(self):
        m = rm.RaceModel(WOMENS, pit_line=True)
        m.record(rm.START, 0)
        m.record(rm.RIDER_OUT, 1)
        m.record(rm.LAP, 60)
        self.assertEqual(lap_led_pattern(m, 61), (True, True, False))
        m.record(rm.LAP, 120)
        blink = {lap_led_pattern(m, 120 + i * 0.25) for i in range(4)}
        self.assertIn((True, True, False), blink)       # 3rd LED never used
        m.record(rm.RIDER_IN, 130)
        m.record(rm.RIDER_OUT, 140)
        m.record(rm.LAP, 200)
        m.record(rm.LAP, 260)                           # last rider: race ends
        self.assertEqual(m.phase, rm.FINISHED)
        self.assertEqual(lap_led_pattern(m, 261), (True, True, True))

    def test_leds_only_write_changes(self):
        gpio = FakeGPIO()
        leds = LapLeds(gpio, config.PIN_LAP_LEDS)
        gpio.log = []
        leds.show((True, False, False))
        leds.show((True, False, False))
        self.assertEqual(gpio.log, [("P2_17", 1)])
        leds.off()
        self.assertEqual(gpio.levels["P2_17"], 0)


class TestBuzzer(unittest.TestCase):

    def test_active_buzzer_beeps(self):
        gpio = FakeGPIO()
        bz = make_buzzer("ACTIVE", gpio, config.PIN_BUZZER)
        bz.play("lap")
        time.sleep(0.3)
        bz.close()
        self.assertIn(("P2_01", 1), gpio.log)
        self.assertEqual(gpio.levels["P2_01"], 0)

    def test_passive_falls_back_without_pwm(self):
        gpio = FakeGPIO()
        bz = make_buzzer("PASSIVE", gpio, config.PIN_BUZZER)   # no Adafruit_BBIO here
        self.assertIn("passive", bz.name)
        bz.play("click")
        time.sleep(0.2)
        bz.close()

    def test_none_and_unknown_sounds_are_silent(self):
        gpio = FakeGPIO()
        bz = make_buzzer("NONE", gpio, config.PIN_BUZZER)
        bz.play("lap")
        bz.play("no_such_sound")
        bz.close()
        self.assertNotIn("P2_01", gpio.levels)


class TestAppSounds(unittest.TestCase):

    def setUp(self):
        self._saved = (config.RESULTS_DIR, config.RUN_IN_LAP, config.PIT_FINISH_LINE)
        config.RESULTS_DIR = tempfile.mkdtemp()
        config.RUN_IN_LAP = False
        config.PIT_FINISH_LINE = True

    def tearDown(self):
        config.RESULTS_DIR, config.RUN_IN_LAP, config.PIT_FINISH_LINE = self._saved

    def test_sound_for_each_event(self):
        app = PitConsoleApp(size=(320, 240))
        app.mode_idx = 1                       # LAP below -> alumni (6 x 2 laps)
        bz = app.buzzer = RecordingBuzzer()
        app.handle("LAP", 0)                   # setup: change mode
        app.handle("START", 1)
        app.handle("LAP", 2)                   # in the pit: rejected
        app.handle("RIDER_OUT", 3)
        app.handle("LAP", 60)
        app.handle("LAP", 120)                 # final lap -> to pit
        app.handle("RIDER_OUT", 121)           # rejected
        app.handle("RIDER_IN", 130)
        app.handle("UNDO", 131)
        self.assertEqual(bz.sounds, ["click", "start", "error", "rider_out", "lap",
                                     "final_lap", "error", "leg_done", "undo"])
        self.assertEqual(app.lap_leds(132), app.lap_leds(132))   # callable


if __name__ == "__main__":
    unittest.main()


class TestSevenSegText(unittest.TestCase):

    def setUp(self):
        self._saved = (config.RESULTS_DIR, config.START_TWICE, config.PIT_FINISH_LINE)
        config.RESULTS_DIR = tempfile.mkdtemp()
        config.START_TWICE = False
        config.PIT_FINISH_LINE = False

    def tearDown(self):
        config.RESULTS_DIR, config.START_TWICE, config.PIT_FINISH_LINE = self._saved

    def test_leg_time_while_riding_pit_time_in_pit(self):
        app = PitConsoleApp(size=(320, 240))
        self.assertEqual(app.seg_text(0), "----")
        app.handle("START", 0)
        self.assertEqual(app.seg_text(12.5), "12.50")          # opening chug
        app.handle("RIDER_OUT", 20)
        app.handle("LAP", 80)
        self.assertEqual(app.seg_text(100), " 1:20")           # leg, not lap (0:20)
