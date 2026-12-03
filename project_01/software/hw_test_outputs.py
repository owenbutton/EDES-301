"""
--------------------------------------------------------------------------
Beer Bike Pit Console - lap LED and buzzer test
--------------------------------------------------------------------------
Copyright 2026 Owen Button  (BSD 3-Clause, see pit_console.py)

Run on the PocketBeagle after configure_pins.sh:
    sudo python3 hw_test_outputs.py            # uses BUZZER_TYPE from config.py
    sudo python3 hw_test_outputs.py ACTIVE     # try the other buzzer type

1. Lights LED 1, then 1+2, then 1+2+3 (like laps 1, 2, 3).
2. Plays every buzzer sound once.
If an LED stays dark: flip it around (long leg goes to the PocketBeagle pin).
If the buzzer clicks or is very quiet, try the other type (ACTIVE / PASSIVE).
--------------------------------------------------------------------------
"""
import sys
import time

import config
from feedback import SOUNDS, LapLeds, make_buzzer
from inputs import make_gpio_backend


def main():
    kind = sys.argv[1].upper() if len(sys.argv) > 1 else config.BUZZER_TYPE
    gpio = make_gpio_backend()
    print("GPIO backend: %s" % gpio.name)

    leds = LapLeds(gpio, config.PIN_LAP_LEDS)
    for n in range(1, len(config.PIN_LAP_LEDS) + 1):
        print("Lap %d: %d LED(s) on  (%s)" % (
            n, n, ", ".join(p[0] for p in config.PIN_LAP_LEDS[:n])))
        leds.show([i < n for i in range(len(config.PIN_LAP_LEDS))])
        time.sleep(1.0)
    print("Blink (final lap done)")
    for i in range(6):
        leds.show([i % 2 == 0] * len(config.PIN_LAP_LEDS))
        time.sleep(0.25)
    leds.off()

    buzzer = make_buzzer(kind, gpio, config.PIN_BUZZER,
                         volume=getattr(config, "BUZZER_VOLUME", 100))
    print("Buzzer on %s as %s" % (config.PIN_BUZZER[0], buzzer.name))
    for name in ["click", "lap", "rider_out", "final_lap", "leg_done",
                 "start", "finish", "undo", "error"]:
        print("  sound: %s" % name)
        buzzer.play(name)
        time.sleep(sum(on + off for _f, on, off in SOUNDS[name]) + 0.6)
    buzzer.close()
    print("Done.")


if __name__ == "__main__":
    main()
