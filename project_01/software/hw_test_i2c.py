#!/usr/bin/env python3
"""
--------------------------------------------------------------------------
Beer Bike Pit Console - light gate + 7-segment display test
--------------------------------------------------------------------------
Copyright 2026 Owen Button  (BSD 3-Clause, see pit_console.py)

Run on the PocketBeagle after ./configure_pins.sh :

    sudo python3 hw_test_i2c.py

1. Looks for the BH1750 (0x23) and the 7-segment backpack (0x70) on the
   I2C buses in config.I2C_BUSES and says where it found them.
2. Shows the light level live on the terminal AND on the 7-segment display.
   Aim your laser / LED at the sensor: the number should jump up.  Put your
   hand in the beam: it should drop, and "BEAM BROKEN" prints once per pass.
Ctrl+C to stop.
--------------------------------------------------------------------------
"""
import time

import config
from i2c_devices import (BH1750, BH1750_ADDR, SEG_ADDR, GateDetector, SevenSegment,
                         find_device)


def main():
    light_bus = find_device(BH1750_ADDR, config.I2C_BUSES, lambda d: d.write([0x01]))
    seg_bus = find_device(SEG_ADDR, config.I2C_BUSES, lambda d: d.write([0x21]))
    print("BH1750 light sensor: %s" % ("/dev/i2c-%d" % light_bus if light_bus is not None
                                        else "NOT FOUND (check SDA/SCL, 3.3 V, GND)"))
    print("7-segment display:   %s" % ("/dev/i2c-%d" % seg_bus if seg_bus is not None
                                        else "NOT FOUND (check SDA/SCL, 3.3 V, GND)"))
    seg = (SevenSegment(seg_bus, flip=getattr(config, "SEVEN_SEG_FLIP", False))
           if seg_bus is not None else None)
    if seg is not None:
        for text in ("8.8.:8.8.", "12:34", "----"):
            seg.show(text)
            time.sleep(0.7)
    if light_bus is None:
        return
    sensor = BH1750(light_bus)
    gate = GateDetector(drop_ratio=config.GATE_DROP_RATIO, min_lux=config.GATE_MIN_LUX)
    last_print = 0
    try:
        while True:
            lux = sensor.lux()
            if gate.update(lux):
                print("   >>> BEAM BROKEN  (lux %.0f, lit level %.0f)" % (lux, gate.baseline))
            now = time.monotonic()
            if now - last_print > 0.25:
                print("lux %7.1f   lit level %7.1f   %s" % (lux, gate.baseline, gate.status()))
                if seg is not None:
                    seg.show("%4d" % min(9999, int(lux)))
                last_print = now
            time.sleep(config.GATE_SAMPLE_S)
    except KeyboardInterrupt:
        pass
    finally:
        sensor.close()
        if seg is not None:
            seg.close()


if __name__ == "__main__":
    main()
