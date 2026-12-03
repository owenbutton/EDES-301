"""
--------------------------------------------------------------------------
Beer Bike Pit Console - I2C devices: BH1750 light gate + 7-segment display
--------------------------------------------------------------------------
License:
Copyright 2026 Owen Button

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
this list of conditions and the following disclaimer in the documentation
and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its contributors
may be used to endorse or promote products derived from this software without
specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
--------------------------------------------------------------------------

Two course-list parts share one I2C bus (P2_09 = SCL, P2_11 = SDA):

  BH1750 light sensor (0x23)  -> LightGate
      A laser pointer or bright LED shines across the track finish line onto
      the sensor.  When a bike blocks the light the reading drops, and a
      "BEAM" event is queued (exactly like an IR break-beam would), so it is
      merged with the LAP button and subject to the same lockout.
      Low-resolution continuous mode gives a new reading every ~16 ms.

  HT16K33 4-digit 7-segment backpack (0x70)  -> SevenSegment
      A second, bright display on the back of the case facing the pit crew:
      shows the live chug / pit time (or lap time while riding).

I2C is done with plain Linux /dev/i2c-N + ioctl, so no extra Python
packages are needed.  Everything is optional: if a device is missing the
console keeps running and says so.
--------------------------------------------------------------------------
"""
import fcntl
import os
import threading
import time

I2C_SLAVE = 0x0703


# ========================================================================
# Raw I2C access
# ========================================================================
class I2CDevice(object):
    """One device on /dev/i2c-<bus> at a 7-bit address."""

    def __init__(self, bus, address):
        self.bus = bus
        self.address = address
        self.fd = os.open("/dev/i2c-%d" % bus, os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE, address)

    def write(self, data):
        os.write(self.fd, bytes(data))

    def read(self, n):
        return os.read(self.fd, n)

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


def find_device(address, buses, probe):
    """Return the first bus where `probe(I2CDevice)` succeeds, else None."""
    for bus in buses:
        if not os.path.exists("/dev/i2c-%d" % bus):
            continue
        dev = None
        try:
            dev = I2CDevice(bus, address)
            probe(dev)
            dev.close()
            return bus
        except (IOError, OSError):
            if dev is not None:
                dev.close()
    return None


# ========================================================================
# BH1750 light sensor
# ========================================================================
BH1750_ADDR = 0x23
_BH_POWER_ON = 0x01
_BH_CONT_LOW_RES = 0x13          # 4 lx resolution, ~16 ms per reading


class BH1750(object):
    def __init__(self, bus, address=BH1750_ADDR):
        self.dev = I2CDevice(bus, address)
        self.dev.write([_BH_POWER_ON])
        self.dev.write([_BH_CONT_LOW_RES])
        time.sleep(0.03)

    def lux(self):
        hi, lo = bytearray(self.dev.read(2))
        return ((hi << 8) | lo) / 1.2

    def close(self):
        self.dev.close()


class GateDetector(object):
    """Turns a stream of lux readings into 'beam broken' events.

    Keeps a slowly-updated baseline of the lit level.  A reading below
    baseline * drop_ratio = blocked.  It re-arms only once the light comes
    back above baseline * rearm_ratio (hysteresis, so one bike = one event).
    `min_lux`: below this the light source is missing / misaligned and no
    events are produced (status "nolight").
    """

    def __init__(self, drop_ratio=0.5, rearm_ratio=0.75, min_lux=40.0, alpha=0.02):
        self.drop_ratio = drop_ratio
        self.rearm_ratio = rearm_ratio
        self.min_lux = min_lux
        self.alpha = alpha
        self.baseline = None
        self.blocked = False
        self.last_lux = 0.0

    def status(self):
        if self.baseline is None or self.baseline < self.min_lux:
            return "nolight"
        return "blocked" if self.blocked else "ready"

    def update(self, lux):
        """Feed one reading.  Returns True on the reading that breaks the beam."""
        self.last_lux = lux
        if self.baseline is None:
            self.baseline = lux
            return False
        if not self.blocked:
            if self.baseline >= self.min_lux and lux < self.baseline * self.drop_ratio:
                self.blocked = True
                return True
            # Track slow changes (clouds, sun moving) only while unblocked.
            self.baseline += self.alpha * (lux - self.baseline)
        elif lux >= self.baseline * self.rearm_ratio:
            self.blocked = False
        return False


class LightGate(object):
    """Background thread: reads the BH1750 and queues ("BEAM", t) events."""

    def __init__(self, event_queue, buses, sample_s=0.018, **detector_kw):
        self.queue = event_queue
        self.buses = buses
        self.sample_s = sample_s
        self.detector = GateDetector(**detector_kw)
        self.error = None
        self.bus = None
        self._sensor = None
        self._stop = threading.Event()
        self._thread = None

    def status(self):
        if self._sensor is None:
            return "missing"
        return self.detector.status()

    def _connect(self):
        bus = find_device(BH1750_ADDR, self.buses, lambda d: d.write([_BH_POWER_ON]))
        if bus is None:
            self.error = "BH1750 not found on /dev/i2c-%s" % "/".join(str(b) for b in self.buses)
            return False
        self._sensor = BH1750(bus)
        self.bus = bus
        self.error = None
        return True

    def start(self):
        self._thread = threading.Thread(target=self._run, name="lightgate")
        self._thread.daemon = True
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(1.0)

    def _run(self):
        while not self._stop.is_set():
            if self._sensor is None:
                try:
                    if not self._connect():
                        time.sleep(2.0)            # retry: sensor may be plugged in later
                        continue
                except (IOError, OSError) as err:
                    self.error = str(err)
                    time.sleep(2.0)
                    continue
            try:
                lux = self._sensor.lux()
            except (IOError, OSError) as err:
                self.error = str(err)
                self._sensor.close()
                self._sensor = None
                continue
            t = time.monotonic()
            if self.detector.update(lux):
                self.queue.put(("BEAM", t))
            time.sleep(self.sample_s)


# ========================================================================
# HT16K33 4-digit 7-segment backpack (Adafruit 0.56")
# ========================================================================
SEG_ADDR = 0x70
_DIGITS = {
    "0": 0x3F, "1": 0x06, "2": 0x5B, "3": 0x4F, "4": 0x66,
    "5": 0x6D, "6": 0x7D, "7": 0x07, "8": 0x7F, "9": 0x6F,
    "-": 0x40, " ": 0x00, "P": 0x73, "E": 0x79, "n": 0x54, "d": 0x5E,
    "O": 0x3F, "F": 0x71,
}
_DP = 0x80
_COLON = 0x02


def _rotate180(seg):
    """Segments of a digit turned upside down: a<->d, b<->e, c<->f, g stays."""
    out = seg & 0x40                          # g (middle bar)
    for a, b in ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20)):
        if seg & a:
            out |= b
        if seg & b:
            out |= a
    return out


def seg_buffer(text, flip=False):
    """'12:34', '23.4', '----' -> 16-byte HT16K33 display RAM image.

    Up to 4 characters, plus an optional ':' in the middle and '.' after
    any digit.  Digit positions in RAM: 0, 2, 6, 8; colon at 4.
    flip=True: for a display mounted upside down (digits reversed and
    turned; a decimal point then shows high, between the digits).
    """
    chars, dps, colon = [], [], False
    for ch in text:
        if ch == ":":
            colon = True
        elif ch == ".":
            if dps:
                dps[-1] = True
        else:
            chars.append(ch)
            dps.append(False)
    chars = ([" "] * 4 + chars)[-4:]
    dps = ([False] * 4 + dps)[-4:]
    ram = [0] * 16
    if flip:
        # Character k shows in slot 3-k, turned.  A point after character k
        # lights the point of the NEXT character's slot, which (upside down)
        # sits between the two.
        for k, ch in enumerate(chars):
            pos = (8, 6, 2, 0)[k]
            point = k > 0 and dps[k - 1]
            ram[pos] = _rotate180(_DIGITS.get(ch, 0x00)) | (_DP if point else 0)
    else:
        for pos, ch, dp in zip((0, 2, 6, 8), chars, dps):
            ram[pos] = _DIGITS.get(ch, 0x00) | (_DP if dp else 0)
    ram[4] = _COLON if colon else 0
    return ram


def seg_time_text(seconds):
    """Time for a 4-digit display: '23.45' under a minute, '1:23' / '12:34' after."""
    if seconds is None:
        return "----"
    if seconds < 0:
        seconds = 0
    if seconds < 60:
        return "%5.2f" % (int(seconds * 100 + 1e-6) / 100.0)
    whole = int(seconds)
    if whole < 6000:
        return "%2d:%02d" % (whole // 60, whole % 60)
    return "%2d:%02d" % (whole // 3600, (whole // 60) % 60)


class SevenSegment(object):
    def __init__(self, bus, address=SEG_ADDR, brightness=10, flip=False):
        self.flip = flip
        self.dev = I2CDevice(bus, address)
        self.dev.write([0x21])                         # oscillator on
        self.dev.write([0x81])                         # display on, no blink
        self.dev.write([0xE0 | (brightness & 0x0F)])  # brightness 0..15
        self._last = None

    def show(self, text):
        if text == self._last:
            return
        self.dev.write([0x00] + seg_buffer(text, self.flip))
        self._last = text

    def close(self):
        try:
            self.show("    ")
        finally:
            self.dev.close()
