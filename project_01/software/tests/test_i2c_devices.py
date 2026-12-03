"""
Tests for the light gate and 7-segment logic (no I2C hardware needed).

    cd software
    python3 -m unittest discover -s tests -v
"""
import os
import queue
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import config                                   # noqa: E402
config.START_TWICE = False   # these tests press START once to start
import i2c_devices as i2c                       # noqa: E402
import race_model as rm                         # noqa: E402
from pit_console import PitConsoleApp           # noqa: E402


class TestGateDetector(unittest.TestCase):

    def test_one_pass_one_event(self):
        g = i2c.GateDetector(drop_ratio=0.5, rearm_ratio=0.75, min_lux=40)
        readings = [600] * 30 + [150, 120, 130, 160] + [590] * 10 + [100, 90] + [600] * 5
        events = [g.update(x) for x in readings]
        self.assertEqual(events.count(True), 2)          # two bikes
        self.assertEqual(g.status(), "ready")

    def test_flicker_near_threshold_does_not_double_count(self):
        g = i2c.GateDetector(drop_ratio=0.5, rearm_ratio=0.75, min_lux=40)
        for _ in range(30):
            g.update(600)
        events = [g.update(x) for x in (250, 320, 280, 330, 290)]  # never back above 450
        self.assertEqual(events.count(True), 1)

    def test_no_light_source(self):
        g = i2c.GateDetector(min_lux=40)
        events = [g.update(x) for x in [10] * 20 + [1] * 5]
        self.assertEqual(events.count(True), 0)
        self.assertEqual(g.status(), "nolight")

    def test_slow_daylight_change_tracked(self):
        g = i2c.GateDetector(drop_ratio=0.5, min_lux=40, alpha=0.05)
        lux = 800.0
        events = []
        for _ in range(400):                      # sun slowly going behind a cloud
            lux *= 0.997
            events.append(g.update(lux))
        self.assertEqual(events.count(True), 0)


class TestSevenSegment(unittest.TestCase):

    def test_time_text(self):
        self.assertEqual(i2c.seg_time_text(23.456), "23.45")
        self.assertEqual(i2c.seg_time_text(5.0), " 5.00")
        self.assertEqual(i2c.seg_time_text(83.9), " 1:23")
        self.assertEqual(i2c.seg_time_text(2097.3), "34:57")
        self.assertEqual(i2c.seg_time_text(None), "----")

    def test_buffer_layout(self):
        ram = i2c.seg_buffer("12:34")
        self.assertEqual(len(ram), 16)
        self.assertEqual(ram[0], 0x06)            # 1
        self.assertEqual(ram[2], 0x5B)            # 2
        self.assertEqual(ram[4], 0x02)            # colon
        self.assertEqual(ram[6], 0x4F)            # 3
        self.assertEqual(ram[8], 0x66)            # 4
        ram = i2c.seg_buffer("23.4")
        self.assertEqual(ram[6], 0x4F | 0x80)     # "3." with decimal point
        self.assertEqual(ram[0], 0x00)            # blank leading digit


class FakeBH1750(object):
    def __init__(self, readings):
        self.readings = list(readings)

    def lux(self):
        if self.readings:
            return self.readings.pop(0)
        return 600.0

    def close(self):
        pass


class TestLightGateThread(unittest.TestCase):

    def test_thread_queues_beam_events(self):
        q = queue.Queue()
        gate = i2c.LightGate(q, [1], sample_s=0.001, min_lux=40)
        gate._sensor = FakeBH1750([600] * 40 + [100] * 5 + [600] * 20)
        gate.start()
        time.sleep(0.4)
        gate.stop()
        names = [q.get_nowait()[0] for _ in range(q.qsize())]
        self.assertEqual(names, ["BEAM"])
        self.assertEqual(gate.status(), "ready")

    def test_missing_sensor_status(self):
        gate = i2c.LightGate(queue.Queue(), [97])   # bus that doesn't exist
        self.assertEqual(gate.status(), "missing")
        self.assertFalse(gate._connect())
        self.assertIn("not found", gate.error)


class TestAppIntegration(unittest.TestCase):

    def setUp(self):
        config.RESULTS_DIR = tempfile.mkdtemp()

    def test_seg_text_follows_race(self):
        a = PitConsoleApp()
        self.assertEqual(a.seg_text(0), "----")
        a.handle("START", 0)
        self.assertEqual(a.seg_text(12.345), "12.34")        # opening chug timer
        a.handle("RIDER_OUT", 20)
        self.assertEqual(a.seg_text(105), " 1:25")         # lap timer

    def test_footer_states_render(self):
        a = PitConsoleApp()
        for state in ("ready", "blocked", "nolight", "missing", "off", "none"):
            ui = a.ui_state(0)
            ui["sensor_state"] = state
            img = a.screen.render(None, ui, 0)
            self.assertEqual(img.size, a.screen.width and (a.screen.width, a.screen.height))

    def test_gate_event_is_a_lap(self):
        a = PitConsoleApp()
        a.beam_enabled = True
        a.handle("START", 0)
        a.handle("RIDER_OUT", 10)
        a.handle("BEAM", 70)                               # light gate broken
        a.handle("LAP", 70.5)                              # operator backup press
        laps = [e for e in a.model.events if e[0] == rm.LAP]
        self.assertEqual(len(laps), 1)
        self.assertEqual(laps[0][2], "BEAM+BUTTON")


if __name__ == "__main__":
    unittest.main()


class TestSevenSegFlip(unittest.TestCase):
    """Upside-down mounting: digits reversed and each turned 180 degrees."""

    def test_digits_turned_and_reversed(self):
        ram = i2c.seg_buffer("1234", flip=True)
        # "4" is now in the leftmost slot (RAM 0), turned; "1" in the rightmost
        self.assertEqual(ram[8], i2c._rotate180(0x06))     # 1
        self.assertEqual(ram[0], i2c._rotate180(0x66))     # 4
        self.assertEqual(i2c._rotate180(i2c._rotate180(0x5B)), 0x5B)
        self.assertEqual(i2c._rotate180(0x3F), 0x3F)       # 0 looks the same
        self.assertEqual(i2c._rotate180(0x06), 0x30)       # 1 moves to the left side

    def test_point_and_colon(self):
        ram = i2c.seg_buffer("23.45", flip=True)
        # point after "3" -> lit on "4"'s slot (RAM 2), shows between 3 and 4
        self.assertTrue(ram[2] & 0x80)
        self.assertFalse(ram[6] & 0x80)
        self.assertEqual(i2c.seg_buffer("1:23", flip=True)[4], 0x02)

    def test_not_flipped_unchanged(self):
        self.assertEqual(i2c.seg_buffer("12:34"), i2c.seg_buffer("12:34", flip=False))
