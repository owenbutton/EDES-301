#!/usr/bin/env python3
"""
--------------------------------------------------------------------------
Beer Bike Pit Console - buttons and IR beam test
--------------------------------------------------------------------------
Copyright 2026 Owen Button  (BSD 3-Clause, see pit_console.py)

Run on the PocketBeagle after ./configure_pins.sh :

    sudo python3 hw_test_inputs.py

Press each button and wave your hand through the IR beam.  Each press
should print exactly ONE line.  The raw pin levels are printed every second
(1 = released / beam clear, 0 = pressed / beam broken).  Ctrl+C to stop.
--------------------------------------------------------------------------
"""
import queue
import time

import config
from inputs import InputMonitor, make_gpio_backend

CHANNELS = [
    ("LAP", config.PIN_LAP, config.DEBOUNCE_S),
    ("RIDER_OUT", config.PIN_RIDER_OUT, config.DEBOUNCE_S),
    ("RIDER_IN", config.PIN_RIDER_IN, config.DEBOUNCE_S),
    ("START", config.PIN_START, config.DEBOUNCE_S),
    ("UNDO", config.PIN_UNDO, config.DEBOUNCE_S),
    ("BEAM", config.PIN_BEAM, config.BEAM_DEBOUNCE_S),
]


def main():
    gpio = make_gpio_backend()
    print("GPIO backend: %s" % gpio.name)
    q = queue.Queue()
    mon = InputMonitor(gpio, q, config.POLL_INTERVAL_S)
    for name, pin, deb in CHANNELS:
        if name == "START":   # tap = START, hold 1.5 s + let go = START_LONG (undo)
            mon.add(name, pin, deb, hold_s=config.HOLD_S, long_s=config.UNDO_HOLD_S)
        elif name == "RIDER_OUT":   # hold 2 s = RIDER_OUT_HOLD (DNF mid-leg)
            mon.add(name, pin, deb, hold_s=config.DNF_HOLD_S)
        else:
            mon.add(name, pin, deb)
    mon.start()
    t0 = time.monotonic()
    next_status = t0
    print("Press buttons / break the beam.  Ctrl+C to quit.")
    try:
        while True:
            try:
                name, t = q.get(timeout=0.1)
                print("%8.3f s  %s" % (t - t0, name))
            except queue.Empty:
                pass
            if time.monotonic() >= next_status:
                levels = "  ".join("%s=%d" % (n, gpio.read(p)) for n, p, _ in CHANNELS)
                print("   raw: " + levels)
                next_status += 1.0
    except KeyboardInterrupt:
        pass
    finally:
        mon.stop()


if __name__ == "__main__":
    main()
