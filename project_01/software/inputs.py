"""
--------------------------------------------------------------------------
Beer Bike Pit Console - GPIO access and debounced inputs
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

Two layers:

  GPIO backends   - read / write one pin.  Adafruit_BBIO is used when it is
                    installed (the class standard).  Otherwise the Linux
                    sysfs interface (/sys/class/gpio) is used directly.

  InputMonitor    - a background thread that samples every input every few
                    milliseconds, debounces it, and puts timestamped events
                    on a queue.  The timestamp is the moment the press (or
                    beam break) STARTED, so screen redraws never delay or
                    blur the recorded times.

All inputs are active-LOW (pressed / beam broken = 0).
--------------------------------------------------------------------------
"""
import os
import threading
import time


# ========================================================================
# GPIO backends
# ========================================================================
def _name_variants(pin_name):
    """"P2_02" -> ["P2_02", "P2_2"]  (Adafruit_BBIO versions differ)."""
    header, num = pin_name.split("_")
    variants = [pin_name, "%s_%d" % (header, int(num))]
    out = []
    for v in variants:
        if v not in out:
            out.append(v)
    return out


def _pull_up(pin):
    """Make sure an input pin has its internal pull-up on (config-pin)."""
    import subprocess
    try:
        subprocess.call(["config-pin", pin[0], "gpio_pu"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass                                # not on a BeagleBone (tests)


class BBIOBackend(object):
    """GPIO through Adafruit_BBIO.

    If Adafruit_BBIO refuses a pin (some versions don't know every
    PocketBeagle pin name), that one pin quietly falls back to sysfs.
    """

    name = "Adafruit_BBIO"

    def __init__(self):
        import Adafruit_BBIO.GPIO as GPIO   # raises ImportError if missing
        self.GPIO = GPIO
        self._resolved = {}                 # pin name -> BBIO name
        self._sysfs = None                  # created only if needed

    def _setup(self, pin, direction):
        pin_name, _gpio = pin
        for candidate in _name_variants(pin_name):
            try:
                if direction == self.GPIO.IN:
                    # Without pull_up_down, Adafruit_BBIO switches the pin to
                    # plain "gpio" mode and the internal pull-up is lost.
                    try:
                        self.GPIO.setup(candidate, direction,
                                        pull_up_down=self.GPIO.PUD_UP)
                    except TypeError:
                        self.GPIO.setup(candidate, direction)
                else:
                    self.GPIO.setup(candidate, direction)
                self._resolved[pin_name] = candidate
                return True
            except Exception:                   # noqa: BLE001 (lib raises various)
                pass
        print("Adafruit_BBIO could not use %s; using sysfs for it" % pin_name)
        if self._sysfs is None:
            self._sysfs = SysfsBackend()
        return False

    def setup_input(self, pin):
        if not self._setup(pin, self.GPIO.IN):
            self._sysfs.setup_input(pin)
        _pull_up(pin)

    def setup_output(self, pin, value=0):
        if self._setup(pin, self.GPIO.OUT):
            self.write(pin, value)
        else:
            self._sysfs.setup_output(pin, value)

    def read(self, pin):
        name = self._resolved.get(pin[0])
        if name is None:
            return self._sysfs.read(pin)
        return 1 if self.GPIO.input(name) else 0

    def write(self, pin, value):
        name = self._resolved.get(pin[0])
        if name is None:
            self._sysfs.write(pin, value)
        else:
            self.GPIO.output(name, self.GPIO.HIGH if value else self.GPIO.LOW)


class SysfsBackend(object):
    """GPIO through /sys/class/gpio (works on any BeagleBoard Debian image)."""

    name = "sysfs"
    ROOT = "/sys/class/gpio"

    def __init__(self):
        if not os.path.isdir(self.ROOT):
            raise RuntimeError("No %s - not running on a BeagleBoard?" % self.ROOT)
        self._files = {}

    def _export(self, gpio):
        path = "%s/gpio%d" % (self.ROOT, gpio)
        if not os.path.isdir(path):
            with open(self.ROOT + "/export", "w") as f:
                f.write(str(gpio))
            for _ in range(50):                 # udev may take a moment
                if os.path.exists(path + "/value"):
                    break
                time.sleep(0.02)
        return path

    def setup_input(self, pin):
        path = self._export(pin[1])
        with open(path + "/direction", "w") as f:
            f.write("in")
        self._files[pin[0]] = open(path + "/value", "r")
        _pull_up(pin)

    def setup_output(self, pin, value=0):
        path = self._export(pin[1])
        with open(path + "/direction", "w") as f:
            f.write("high" if value else "low")
        self._files[pin[0]] = open(path + "/value", "r+")

    def read(self, pin):
        f = self._files[pin[0]]
        f.seek(0)
        return 1 if f.read(1) == "1" else 0

    def write(self, pin, value):
        f = self._files[pin[0]]
        f.seek(0)
        f.write("1" if value else "0")
        f.flush()


def make_gpio_backend():
    """Prefer Adafruit_BBIO; fall back to sysfs."""
    try:
        return BBIOBackend()
    except ImportError:
        return SysfsBackend()


# ========================================================================
# Debounced input monitor
# ========================================================================
class _Channel(object):
    def __init__(self, name, pin, debounce_s, hold_s=None, long_s=None):
        self.name = name
        self.pin = pin
        self.debounce_s = debounce_s
        self.hold_s = hold_s
        self.long_s = long_s       # set = "tap / long-press" button (see InputMonitor)
        self.armed_sent = False
        self.stable = 1            # 1 = released / beam clear
        self.candidate = 1
        self.cand_since = 0.0
        self.press_t = None
        self.hold_sent = False


class InputMonitor(object):
    """Samples inputs in a thread and posts (event_name, timestamp) tuples.

    Events posted:
        "<NAME>"        - channel went active (button pressed / beam broken)
        "<NAME>_HOLD"   - channel held active for hold_s (only if hold_s set)

    Tap / long-press buttons (long_s set), used for START in the
    3-button layout:
        "<NAME>"        - released before long_s (a tap).  The timestamp is
                          the moment it was PRESSED, so timing stays exact.
        "<NAME>_ARMED"  - still held at long_s (time to beep: "let go now")
        "<NAME>_LONG"   - released between long_s and hold_s (long press)
        "<NAME>_HOLD"   - still held at hold_s (very long press)
    """

    def __init__(self, backend, event_queue, poll_s=0.004):
        self.backend = backend
        self.queue = event_queue
        self.poll_s = poll_s
        self.channels = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    def add(self, name, pin, debounce_s, hold_s=None, long_s=None):
        self.backend.setup_input(pin)
        ch = _Channel(name, pin, debounce_s, hold_s, long_s)
        ch.stable = ch.candidate = self.backend.read(pin)   # start from real state
        self.channels.append(ch)

    def is_active(self, name):
        """True while the button is held / the beam is blocked."""
        with self._lock:
            for ch in self.channels:
                if ch.name == name:
                    return ch.stable == 0
        return False

    def held_for(self, name, now):
        """Seconds the named channel has been active (0 if released)."""
        with self._lock:
            for ch in self.channels:
                if ch.name == name and ch.stable == 0 and ch.press_t is not None:
                    return now - ch.press_t
        return 0.0

    def start(self):
        self._thread = threading.Thread(target=self._run, name="inputs")
        self._thread.daemon = True
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(1.0)

    def _run(self):
        while not self._stop.is_set():
            now = time.monotonic()
            for ch in self.channels:
                try:
                    raw = self.backend.read(ch.pin)
                except Exception:                   # noqa: BLE001
                    continue
                self._step(ch, raw, now)
            time.sleep(self.poll_s)

    def _step(self, ch, raw, now):
        with self._lock:
            if raw != ch.stable:
                if raw != ch.candidate:
                    ch.candidate = raw
                    ch.cand_since = now
                elif now - ch.cand_since >= ch.debounce_s:
                    ch.stable = raw
                    if raw == 0:
                        ch.press_t = ch.cand_since
                        ch.hold_sent = False
                        ch.armed_sent = False
                        if ch.long_s is None:
                            self.queue.put((ch.name, ch.cand_since))
                    else:
                        if ch.long_s is not None and ch.press_t is not None:
                            held = ch.cand_since - ch.press_t
                            if held < ch.long_s:
                                self.queue.put((ch.name, ch.press_t))
                            elif not ch.hold_sent:
                                self.queue.put((ch.name + "_LONG", ch.cand_since))
                        ch.press_t = None
            else:
                ch.candidate = ch.stable
            if (ch.long_s and ch.stable == 0 and not ch.armed_sent
                    and ch.press_t is not None and now - ch.press_t >= ch.long_s):
                ch.armed_sent = True
                self.queue.put((ch.name + "_ARMED", now))
            if (ch.hold_s and ch.stable == 0 and not ch.hold_sent
                    and ch.press_t is not None and now - ch.press_t >= ch.hold_s):
                ch.hold_sent = True
                self.queue.put((ch.name + "_HOLD", now))
