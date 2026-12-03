"""
Tests for the hardware layers using fake GPIO / SPI objects, so the
debounce, hold, and display code can be checked without a PocketBeagle.

    cd software
    python3 -m unittest discover -s tests -v
"""
import os
import queue
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PIL import Image, ImageDraw   # noqa: E402

import ili9341                     # noqa: E402
from inputs import InputMonitor    # noqa: E402


class FakeGPIO(object):
    name = "fake"

    def __init__(self):
        self.levels = {}
        self.log = []

    def setup_input(self, pin):
        self.levels.setdefault(pin[0], 1)

    def setup_output(self, pin, value=0):
        self.levels[pin[0]] = value

    def read(self, pin):
        return self.levels[pin[0]]

    def write(self, pin, value):
        self.levels[pin[0]] = value
        self.log.append((pin[0], value))


class FakeSPI(object):
    def __init__(self):
        self.bytes_sent = 0
        self.writes = []

    def write(self, data):
        self.bytes_sent += len(data)
        self.writes.append(bytes(data[:8]))


PIN = ("P2_02", 59)


class TestInputMonitor(unittest.TestCase):

    def make(self, hold_s=None):
        gpio = FakeGPIO()
        q = queue.Queue()
        mon = InputMonitor(gpio, q)
        mon.add("LAP", PIN, debounce_s=0.025, hold_s=hold_s)
        return gpio, q, mon

    def test_bounce_is_filtered_and_timestamp_is_first_edge(self):
        gpio, q, mon = self.make()
        ch = mon.channels[0]
        t = 100.0
        for lvl in (0, 1, 0, 1, 0):            # contact bounce, 1 ms apart
            mon._step(ch, lvl, t)
            t += 0.001
        self.assertTrue(q.empty())
        first_stable_low = t - 0.001
        while t < first_stable_low + 0.03:
            mon._step(ch, 0, t)
            t += 0.004
        name, stamp = q.get_nowait()
        self.assertEqual(name, "LAP")
        self.assertAlmostEqual(stamp, first_stable_low)
        self.assertTrue(q.empty())             # one press -> one event

    def test_short_glitch_ignored(self):
        gpio, q, mon = self.make()
        ch = mon.channels[0]
        mon._step(ch, 0, 1.000)
        mon._step(ch, 1, 1.010)                # released before debounce time
        mon._step(ch, 1, 1.050)
        self.assertTrue(q.empty())

    def test_hold_event(self):
        gpio, q, mon = self.make(hold_s=2.0)
        ch = mon.channels[0]
        t = 0.0
        while t < 2.5:
            mon._step(ch, 0, t)
            t += 0.004
        names = [q.get_nowait()[0] for _ in range(q.qsize())]
        self.assertEqual(names, ["LAP", "LAP_HOLD"])

    def test_thread_runs(self):
        gpio, q, mon = self.make()
        mon.start()
        gpio.levels["P2_02"] = 0
        time.sleep(0.15)
        mon.stop()
        self.assertEqual(q.get_nowait()[0], "LAP")
        self.assertTrue(mon.is_active("LAP"))


class TestILI9341(unittest.TestCase):

    def setUp(self):
        self.gpio = FakeGPIO()
        self.spi = FakeSPI()
        self.tft = ili9341.ILI9341(self.spi, self.gpio, ("P1_04", 89), ("P1_34", 26))

    def test_landscape_size_and_reset(self):
        self.assertEqual((self.tft.width, self.tft.height), (320, 240))
        resets = [v for p, v in self.gpio.log if p == "P1_34"]
        self.assertIn(0, resets)

    def test_full_then_partial_update(self):
        img = Image.new("RGB", (320, 240), (0, 0, 0))
        self.tft.show(img)
        full = self.spi.bytes_sent
        self.assertGreaterEqual(full, 320 * 240 * 2)
        self.spi.bytes_sent = 0
        d = ImageDraw.Draw(img)
        d.rectangle((100, 100, 139, 119), fill=(255, 255, 255))   # 40 x 20 change
        self.tft.show(img)
        self.assertLess(self.spi.bytes_sent, 40 * 24 * 2 * 2 + 200)
        self.spi.bytes_sent = 0
        self.tft.show(img)                                       # no change
        self.assertEqual(self.spi.bytes_sent, 0)

    def test_hx8357d_35_inch(self):
        gpio, spi = FakeGPIO(), FakeSPI()
        tft = ili9341.make_display("HX8357D", spi, gpio, ("P1_04", 89), ("P1_34", 26))
        self.assertEqual((tft.width, tft.height), (480, 320))
        self.assertIn(b"\xb9", spi.writes)               # SETC unlock command sent
        spi.bytes_sent = 0
        tft.show(Image.new("RGB", (480, 320), (0, 0, 255)))
        self.assertGreaterEqual(spi.bytes_sent, 480 * 320 * 2)

    def test_ili9486_inland_16bit_words(self):
        gpio, spi = FakeGPIO(), FakeSPI()
        tft = ili9341.make_display("ILI9486", spi, gpio, ("P1_04", 89), ("P1_34", 26))
        self.assertEqual((tft.width, tft.height), (480, 320))
        self.assertIn(b"\x00\x11", spi.writes)           # SLPOUT as a 16-bit word
        self.assertIn(b"\x00\x36", spi.writes)           # MADCTL as a 16-bit word
        self.assertIn(b"\x00\x28", spi.writes)           # landscape + BGR
        spi.bytes_sent = 0
        tft.show(Image.new("RGB", (480, 320), (255, 0, 0)))
        # pixels are plain RGB565 (2 bytes each), commands are padded words
        self.assertGreaterEqual(spi.bytes_sent, 480 * 320 * 2)
        self.assertLess(spi.bytes_sent, 480 * 320 * 2 + 64)
        tft8 = ili9341.make_display("ILI9486_8BIT", FakeSPI(), FakeGPIO(),
                                    ("P1_04", 89), ("P1_34", 26))
        self.assertFalse(tft8.WORD16)

    def test_unknown_display_type(self):
        with self.assertRaises(ValueError):
            ili9341.make_display("ST7789", FakeSPI(), FakeGPIO(), ("P1_04", 89))

    def test_ui_renders_at_both_sizes(self):
        import config
        import tempfile
        from pit_console import PitConsoleApp
        config.RESULTS_DIR = tempfile.mkdtemp()
        for size in ((320, 240), (480, 320)):
            app = PitConsoleApp(size=size)
            app.handle("START", 0)
            app.handle("RIDER_OUT", 5)
            self.assertEqual(app.frame(10).size, size)

    def test_rgb565(self):
        img = Image.new("RGB", (1, 1), (255, 0, 0))
        self.assertEqual(ili9341.rgb565_bytes(img), b"\xf8\x00")


if __name__ == "__main__":
    unittest.main()


class TestSpiChunking(unittest.TestCase):
    """Adafruit_BBIO.SPI.writebytes accepts at most 1024 values per call."""

    def test_bbio_chunks_are_at_most_1024(self):
        sizes = []

        class FakeBBIO(object):
            def writebytes(self, values):
                assert isinstance(values, list) and 1 <= len(values) <= 1024
                sizes.append(len(values))

        port = ili9341.SpiPort.__new__(ili9341.SpiPort)
        port._spi = FakeBBIO()
        port.CHUNK = 1024
        port._write = port._write_chunked
        port.write(bytes(480 * 320 * 2))
        self.assertEqual(sum(sizes), 480 * 320 * 2)
        self.assertEqual(max(sizes), 1024)


class TestBBIOPullUps(unittest.TestCase):
    """Inputs must be set up with PUD_UP, or Adafruit_BBIO drops the pull-up."""

    def test_inputs_request_pull_up(self):
        import types
        calls = []
        fake = types.ModuleType("Adafruit_BBIO.GPIO")
        fake.IN, fake.OUT, fake.PUD_UP, fake.HIGH, fake.LOW = "in", "out", "pud_up", 1, 0
        fake.setup = lambda ch, d, **kw: calls.append((ch, d, kw))
        fake.output = lambda ch, v: None
        pkg = types.ModuleType("Adafruit_BBIO")
        pkg.GPIO = fake
        saved = {k: sys.modules.get(k) for k in ("Adafruit_BBIO", "Adafruit_BBIO.GPIO")}
        sys.modules["Adafruit_BBIO"], sys.modules["Adafruit_BBIO.GPIO"] = pkg, fake
        try:
            import inputs
            be = inputs.BBIOBackend()
            be.setup_input(("P1_29", 117))
            be.setup_output(("P2_17", 65))
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        self.assertEqual(calls[0], ("P1_29", "in", {"pull_up_down": "pud_up"}))
        self.assertEqual(calls[1][2], {})
