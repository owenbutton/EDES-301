#!/usr/bin/env python3
"""
--------------------------------------------------------------------------
Beer Bike Pit Console - display probe (which driver setting works?)
--------------------------------------------------------------------------
Copyright 2026 Owen Button  (BSD 3-Clause, see pit_console.py)

Use this when hw_test_display.py leaves the screen white.

    sudo python3 hw_probe_display.py              # try every setting
    sudo python3 hw_probe_display.py ILI9481      # one setting, test pattern
    sudo python3 hw_probe_display.py ILI9481 4000000 bgr

With a setting given, it draws a test pattern and holds it on screen:
    left third RED, middle GREEN, right third BLUE,
    a white square in the TOP-LEFT corner, and a yellow border.
Good = the whole screen is covered, the border is complete, and the
colours and corner match.  Then copy the setting into config.py.
--------------------------------------------------------------------------
"""
import sys
import time

from PIL import Image, ImageDraw, ImageFont

import config
from ili9341 import SpiPort, make_display
from inputs import make_gpio_backend

TRIES = [
    ("ILI9486",      4000000, (255, 0, 0),   "RED"),
    ("ILI9481",      4000000, (0, 255, 0),   "GREEN"),
    ("ILI9486_8BIT", 4000000, (0, 0, 255),   "BLUE"),
    ("ILI9481_8BIT", 4000000, (255, 255, 0), "YELLOW"),
    ("ILI9341",      4000000, (255, 0, 255), "MAGENTA"),
    ("ILI9486",      1000000, (0, 255, 255), "CYAN"),
    ("ILI9481",      1000000, (255, 128, 0), "ORANGE"),
]


def pattern(w, h):
    img = Image.new("RGB", (w, h), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w // 3, h), fill=(255, 0, 0))
    d.rectangle((w // 3, 0, 2 * w // 3, h), fill=(0, 255, 0))
    d.rectangle((2 * w // 3, 0, w, h), fill=(0, 0, 255))
    d.rectangle((0, 0, 70, 70), fill=(255, 255, 255))
    d.rectangle((0, 0, w - 1, h - 1), outline=(255, 255, 0), width=6)
    font = ImageFont.truetype(config.FONT_BOLD, 28)
    d.text((80, 20), "TOP LEFT", font=font, fill=(255, 255, 255))
    return img


def one(kind, hz, bgr):
    gpio = make_gpio_backend()
    spi = SpiPort(config.SPI_CANDIDATES, hz)
    tft = make_display(kind, spi, gpio, config.PIN_TFT_DC, config.PIN_TFT_RST,
                       rotation=config.TFT_ROTATION, bgr=bgr)
    tft.show(pattern(tft.width, tft.height))
    print("%s @ %d Hz, bgr=%s, rotation=%d: pattern drawn (%dx%d)."
          % (kind, hz, bgr, config.TFT_ROTATION, tft.width, tft.height))
    print("Expect: RED | GREEN | BLUE thirds, white square + 'TOP LEFT' at the")
    print("top-left, yellow border all the way round.  Ctrl+C to quit.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


def main():
    if len(sys.argv) > 1:
        kind = sys.argv[1].upper()
        hz = int(sys.argv[2]) if len(sys.argv) > 2 else 4000000
        bgr = len(sys.argv) > 3 and sys.argv[3].lower() == "bgr"
        one(kind, hz, bgr)
        return
    gpio = make_gpio_backend()
    for i, (kind, hz, color, cname) in enumerate(TRIES, 1):
        spi = SpiPort(config.SPI_CANDIDATES, hz)
        print("%d) DISPLAY_TYPE = %-13s SPI_HZ = %-8d -> screen should turn %s"
              % (i, '"%s"' % kind, hz, cname))
        try:
            tft = make_display(kind, spi, gpio, config.PIN_TFT_DC,
                               config.PIN_TFT_RST, rotation=1, bgr=False)
            tft.fill(color)
        except Exception as err:            # noqa: BLE001
            print("   error: %s" % err)
        time.sleep(4)
    print("Done.  Which colour (if any) did the screen turn?")


if __name__ == "__main__":
    main()
