"""
--------------------------------------------------------------------------
Beer Bike Pit Console - lap LEDs and buzzer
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

Operator feedback that doesn't need the screen:

  * Lap LEDs: one LED per lap.  While a rider is out on lap 2, two LEDs
    are lit.  After the final lap (rider heading to the pit) the LEDs
    blink.  Off in the pit and in setup; all on when the race is finished.
  * Buzzer: a short chirp for every accepted press, a different pattern
    for each kind of event, and a low buzz when a press is rejected.

Buzzer types (config.BUZZER_TYPE):
  "PASSIVE"  piezo / passive buzzer.  Driven with a PWM tone on P2_01
             (Adafruit_BBIO.PWM).  If PWM isn't available, a rougher
             software tone is used instead.
  "ACTIVE"   active buzzer (makes its own tone): simply on / off.
  "NONE"     no buzzer.
--------------------------------------------------------------------------
"""
import queue
import subprocess
import threading
import time

import race_model as rm

# --------------------------------------------------------------------------
# Lap LEDs
# --------------------------------------------------------------------------
BLINK_HZ = 2.0


def lap_led_pattern(model, now, n_leds=3):
    """Which LEDs should be on, as a tuple of booleans."""
    off = (False,) * n_leds
    if model is None or model.phase in (rm.SETUP, rm.PIT, rm.TT_IDLE, rm.TT_STAGED):
        return off
    if model.phase == rm.FINISHED:
        return (True,) * n_leds
    laps = min(model.mode["laps"], n_leds)
    if model.phase == rm.RETURNING:
        on = int(now * BLINK_HZ * 2) % 2 == 0
        return tuple(on and i < laps for i in range(n_leds))
    if model.in_run_in():
        # Run-in (only if RUN_IN_LAP = True): first LED blinks.
        on = int(now * BLINK_HZ * 2) % 2 == 0
        return tuple(on and i == 0 for i in range(n_leds))
    leg = model.current_leg()
    lap_now = min(len(leg.lap_times) + 1, n_leds)
    return tuple(i < lap_now for i in range(n_leds))


class LapLeds(object):
    """Three LEDs on GPIO outputs (through 330 ohm - 1 k resistors to GND)."""

    def __init__(self, gpio, pins):
        self.gpio = gpio
        self.pins = list(pins)
        self._state = [None] * len(self.pins)
        for pin in self.pins:
            gpio.setup_output(pin, 0)
        self._state = [0] * len(self.pins)

    def show(self, pattern):
        for i, pin in enumerate(self.pins):
            v = 1 if (i < len(pattern) and pattern[i]) else 0
            if v != self._state[i]:
                self.gpio.write(pin, v)
                self._state[i] = v

    def off(self):
        self.show(())


# --------------------------------------------------------------------------
# Buzzer
# --------------------------------------------------------------------------
HI, MID, LO = 2700, 2000, 600       # Hz (most piezos are loudest near 2-4 kHz)

# Each sound = list of (frequency Hz, on seconds, off seconds)
SOUNDS = {
    "click":     [(HI, 0.03, 0)],                                   # accepted press
    "start":     [(MID, 0.12, 0.06), (HI, 0.25, 0)],                 # race started
    "rider_out": [(HI, 0.06, 0.06), (HI, 0.06, 0)],                  # rider released
    "lap":       [(HI, 0.10, 0)],                                    # lap recorded
    "final_lap": [(HI, 0.08, 0.05), (HI, 0.08, 0.05), (HI, 0.30, 0)],  # go to pit
    "leg_done":  [(MID, 0.08, 0.05), (HI, 0.15, 0)],                 # rider in
    "finish":    [(MID, 0.15, 0.05), (HI, 0.15, 0.05), (MID, 0.15, 0.05), (HI, 0.5, 0)],
    "undo":      [(LO, 0.12, 0)],
    "error":     [(LO, 0.10, 0.06), (LO, 0.10, 0)],                  # rejected press
    "ended":     [(LO, 0.40, 0)],                                    # race ended early
    "dnf":       [(LO, 0.25, 0.08), (MID, 0.25, 0)],                 # rider DNF
}


class _NullDriver(object):
    name = "none"

    def tone(self, freq):
        pass

    def quiet(self):
        pass

    def close(self):
        pass


class _ActiveDriver(object):
    """Active buzzer: on/off GPIO, it makes its own tone."""

    name = "active (GPIO)"

    def __init__(self, gpio, pin):
        self.gpio, self.pin = gpio, pin
        gpio.setup_output(pin, 0)

    def tone(self, freq):
        self.gpio.write(self.pin, 1)

    def quiet(self):
        self.gpio.write(self.pin, 0)

    def close(self):
        self.quiet()


class _PwmDriver(object):
    """Passive buzzer on a PWM pin through Adafruit_BBIO.PWM.

    Volume = duty cycle: 50 % is loudest; a short pulse is much quieter.
    """

    name = "passive (PWM)"

    def __init__(self, pin, volume=100):
        self.duty = max(1.0, min(50.0, 50.0 * volume / 100.0))
        import Adafruit_BBIO.PWM as PWM       # ImportError if missing
        self.PWM = PWM
        header, num = pin[0].split("_")
        last_err = None
        for name in (pin[0], "%s_%d" % (header, int(num))):
            try:
                PWM.start(name, 0, 2000)
                self.name_bbio = name
                break
            except Exception as err:          # noqa: BLE001
                last_err = err
        else:
            raise RuntimeError("PWM on %s failed: %s" % (pin[0], last_err))

    def tone(self, freq):
        self.PWM.set_frequency(self.name_bbio, freq)
        self.PWM.set_duty_cycle(self.name_bbio, self.duty)

    def quiet(self):
        self.PWM.set_duty_cycle(self.name_bbio, 0)

    def close(self):
        try:
            self.quiet()
            self.PWM.stop(self.name_bbio)
        except Exception:                     # noqa: BLE001
            pass


class _SoftToneDriver(object):
    """Passive buzzer without PWM: toggles a GPIO in a thread (rough tone)."""

    name = "passive (software tone)"

    def __init__(self, gpio, pin):
        self.gpio, self.pin = gpio, pin
        gpio.setup_output(pin, 0)
        self._freq = 0
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        level = 0
        while not self._stop:
            f = self._freq
            if f <= 0:
                if level:
                    self.gpio.write(self.pin, 0)
                    level = 0
                time.sleep(0.005)
                continue
            level ^= 1
            self.gpio.write(self.pin, level)
            time.sleep(0.5 / f)

    def tone(self, freq):
        self._freq = min(freq, 1500)          # Python can't toggle much faster

    def quiet(self):
        self._freq = 0

    def close(self):
        self._freq = 0
        self._stop = True


class Buzzer(object):
    """Plays named sounds in a background thread, never blocking the app."""

    def __init__(self, driver, enabled=True):
        self.driver = driver
        self.enabled = enabled
        self._q = queue.Queue(maxsize=4)
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    @property
    def name(self):
        return self.driver.name

    def play(self, sound):
        if not self.enabled or sound not in SOUNDS:
            return
        try:
            self._q.put_nowait(sound)
        except queue.Full:
            pass                              # don't let sounds pile up

    def _run(self):
        while not self._stop:
            try:
                sound = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            for freq, on_s, off_s in SOUNDS[sound]:
                try:
                    self.driver.tone(freq)
                    time.sleep(on_s)
                    self.driver.quiet()
                except (IOError, OSError, RuntimeError):
                    pass
                if off_s:
                    time.sleep(off_s)

    def close(self):
        self._stop = True
        self._thread.join(timeout=1.0)
        self.driver.close()


def _config_pin(pin, mode):
    """Set a header pin's mode with config-pin (quietly; may not exist)."""
    try:
        subprocess.call(["config-pin", pin[0], mode],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def make_buzzer(kind, gpio, pin, enabled=True, volume=100):
    """Build the buzzer for config.BUZZER_TYPE.  Never raises."""
    kind = (kind or "NONE").upper()
    driver = _NullDriver()
    try:
        if kind == "ACTIVE":
            _config_pin(pin, "gpio")
            driver = _ActiveDriver(gpio, pin)
        elif kind == "PASSIVE":
            try:
                _config_pin(pin, "pwm")
                driver = _PwmDriver(pin, volume)
            except (ImportError, RuntimeError) as err:
                print("Buzzer PWM unavailable (%s); using software tone" % err)
                _config_pin(pin, "gpio")
                driver = _SoftToneDriver(gpio, pin)
    except Exception as err:                  # noqa: BLE001
        print("Buzzer disabled: %s" % err)
        driver = _NullDriver()
    return Buzzer(driver, enabled=enabled and kind != "NONE")
