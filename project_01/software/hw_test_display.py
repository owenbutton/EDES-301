#!/usr/bin/env python3
"""
--------------------------------------------------------------------------
Beer Bike Pit Console - display test
--------------------------------------------------------------------------
Copyright 2026 Owen Button  (BSD 3-Clause, see pit_console.py)

Run on the PocketBeagle after ./configure_pins.sh :

    sudo python3 hw_test_display.py

Expected: the screen shows RED, GREEN, BLUE full screens (1 s each), then a
test card with the text "DISPLAY OK" and a counter that ticks for 10 s.
The terminal prints how long a full-screen update takes.

Set DISPLAY_TYPE in config.py first ("ILI9486" = Inland 3.5" Pi screen,
"ILI9341" = Adafruit 2.8", "HX8357D" = Adafruit 3.5").
If the Inland stays white, try "ILI9486_8BIT"; if mirrored, TFT_ROTATION 3.
If the colours come out red<->blue swapped, set TFT_BGR = False in config.py.
If the picture is upside down, set TFT_ROTATION = 3 in config.py.
--------------------------------------------------------------------------
"""
import time

from PIL import Image, ImageDraw, ImageFont

import config
from ili9341 import SpiPort, make_display
from inputs import make_gpio_backend


def main():
    gpio = make_gpio_backend()
    spi = SpiPort(config.SPI_CANDIDATES, config.SPI_HZ)
    print("GPIO backend: %s" % gpio.name)
    print("SPI: %s via %s @ %d Hz" % (spi.path, spi.backend, config.SPI_HZ))
    print("Display type: %s" % config.DISPLAY_TYPE)
    tft = make_display(config.DISPLAY_TYPE, spi, gpio, config.PIN_TFT_DC,
                       config.PIN_TFT_RST, rotation=config.TFT_ROTATION,
                       bgr=config.TFT_BGR)

    for name, color in (("RED", (255, 0, 0)), ("GREEN", (0, 255, 0)), ("BLUE", (0, 0, 255))):
        t0 = time.monotonic()
        tft.fill(color)
        print("%-5s full screen in %.0f ms" % (name, 1000 * (time.monotonic() - t0)))
        time.sleep(1)

    font = ImageFont.truetype(config.FONT_BOLD, 36)
    small = ImageFont.truetype(config.FONT_REG, 18)
    img = Image.new("RGB", (tft.width, tft.height), (10, 10, 30))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, tft.width - 1, tft.height - 1), outline=(255, 255, 0))
    d.text((40, 40), "DISPLAY OK", font=font, fill=(255, 255, 255))
    d.text((40, 95), "top-left corner is here", font=small, fill=(200, 200, 200))
    end = time.monotonic() + 10
    n = 0
    while time.monotonic() < end:
        d.rectangle((40, 150, 300, 200), fill=(10, 10, 30))
        d.text((40, 150), "count %d" % n, font=font, fill=(0, 255, 120))
        t0 = time.monotonic()
        tft.show(img)
        if n % 10 == 0:
            print("partial update %.0f ms" % (1000 * (time.monotonic() - t0)))
        n += 1
        time.sleep(0.1)
    print("Display test finished.")


if __name__ == "__main__":
    main()
