"""
--------------------------------------------------------------------------
Beer Bike Pit Console - ILI9341 TFT driver (SPI, user space)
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

Small, dependency-light driver for SPI TFT displays:
  * ILI9341: Adafruit 2.8" TFT breakout (product 1770), Adafruit 2.4" (2478)
    and generic 2.8" red-PCB modules              (320 x 240)
  * HX8357D: Adafruit 3.5" TFT breakout (product 2050)   (480 x 320)
  * ILI9486: Inland / Keyestudio KS0214 / Waveshare "3.5inch RPi LCD (A)"
    Raspberry Pi hat (480 x 320).  These boards put a 16-bit shift
    register in front of the panel, so every command and parameter byte
    is sent as a 16-bit word (0x00, byte).  Pixel data is plain RGB565.
    "ILI9486_8BIT" is the same panel on an ordinary 8-bit SPI breakout.
Pick one with DISPLAY_TYPE in config.py.

  * SPI goes through the "spidev" Python module if it is installed, and
    through Adafruit_BBIO.SPI otherwise.
  * D/C and RESET are ordinary GPIO outputs (see inputs.py backends).
  * Images are Pillow (PIL) images.  Conversion to the panel's 16-bit
    RGB565 format is done with Pillow's own C routines, so numpy is not
    needed.
  * show(image) only sends the horizontal bands of the screen that changed
    since the last frame.  A ticking clock therefore costs a few
    milliseconds instead of a full-screen refresh.
--------------------------------------------------------------------------
"""
import os
import time

from PIL import Image, ImageChops

# ILI9341 commands
_SWRESET = 0x01
_SLPOUT = 0x11
_GAMMASET = 0x26
_DISPON = 0x29
_CASET = 0x2A
_PASET = 0x2B
_RAMWR = 0x2C
_MADCTL = 0x36
_VSCRSADD = 0x37
_PIXFMT = 0x3A
_FRMCTR1 = 0xB1
_DFUNCTR = 0xB6
_PWCTR1 = 0xC0
_PWCTR2 = 0xC1
_VMCTR1 = 0xC5
_VMCTR2 = 0xC7
_GMCTRP1 = 0xE0
_GMCTRN1 = 0xE1

# MADCTL bits
_MY, _MX, _MV, _BGR = 0x80, 0x40, 0x20, 0x08

# Power-on sequence used by Adafruit's ILI9341 libraries
_INIT = [
    (0xEF, [0x03, 0x80, 0x02]),
    (0xCF, [0x00, 0xC1, 0x30]),
    (0xED, [0x64, 0x03, 0x12, 0x81]),
    (0xE8, [0x85, 0x00, 0x78]),
    (0xCB, [0x39, 0x2C, 0x00, 0x34, 0x02]),
    (0xF7, [0x20]),
    (0xEA, [0x00, 0x00]),
    (_PWCTR1, [0x23]),
    (_PWCTR2, [0x10]),
    (_VMCTR1, [0x3E, 0x28]),
    (_VMCTR2, [0x86]),
    (_VSCRSADD, [0x00]),
    (_PIXFMT, [0x55]),                 # 16 bits per pixel
    (_FRMCTR1, [0x00, 0x18]),
    (_DFUNCTR, [0x08, 0x82, 0x27]),
    (0xF2, [0x00]),
    (_GAMMASET, [0x01]),
    (_GMCTRP1, [0x0F, 0x31, 0x2B, 0x0C, 0x0E, 0x08, 0x4E, 0xF1,
                0x37, 0x07, 0x10, 0x03, 0x0E, 0x09, 0x00]),
    (_GMCTRN1, [0x00, 0x0E, 0x14, 0x03, 0x11, 0x07, 0x31, 0xC1,
                0x48, 0x08, 0x0F, 0x0C, 0x31, 0x36, 0x0F]),
]

# Lookup tables for RGB888 -> RGB565 (big-endian) using Pillow point()
_LUT_R_HI = [v & 0xF8 for v in range(256)]
_LUT_G_HI = [v >> 5 for v in range(256)]
_LUT_G_LO = [(v & 0x1C) << 3 for v in range(256)]
_LUT_B_LO = [v >> 3 for v in range(256)]


def rgb565_bytes(img):
    """Pillow RGB image -> bytes in ILI9341 RGB565 big-endian order."""
    r, g, b = img.convert("RGB").split()
    hi = ImageChops.add(r.point(_LUT_R_HI), g.point(_LUT_G_HI))
    lo = ImageChops.add(g.point(_LUT_G_LO), b.point(_LUT_B_LO))
    return Image.merge("LA", (hi, lo)).tobytes()


class _RawSpidev(object):
    """Write-only SPI straight through /dev/spidevB.D (no Python package).

    Uses the kernel spidev driver's plain write() call; speed and mode are
    set with ioctl.  Each write is at most 4096 bytes (the driver's default
    buffer size).
    """

    SPI_IOC_WR_MODE = 0x40016B01           # _IOW('k', 1, __u8)
    SPI_IOC_WR_BITS_PER_WORD = 0x40016B03  # _IOW('k', 3, __u8)
    SPI_IOC_WR_MAX_SPEED_HZ = 0x40046B04   # _IOW('k', 4, __u32)

    def __init__(self, path, hz):
        import fcntl
        import struct
        self.fd = os.open(path, os.O_RDWR)
        fcntl.ioctl(self.fd, self.SPI_IOC_WR_MODE, struct.pack("B", 0))
        fcntl.ioctl(self.fd, self.SPI_IOC_WR_BITS_PER_WORD, struct.pack("B", 8))
        fcntl.ioctl(self.fd, self.SPI_IOC_WR_MAX_SPEED_HZ, struct.pack("I", hz))

    def writebytes(self, data):
        view = memoryview(bytes(data))
        while len(view):
            n = os.write(self.fd, view)
            view = view[n:]


class SpiPort(object):
    """Minimal write-only SPI wrapper.

    Tries, in order: the spidev Python package, raw /dev/spidev writes,
    then Adafruit_BBIO.SPI (which only takes 1024 bytes per call).
    """

    CHUNK = 4096

    def __init__(self, candidates, hz):
        self.path = None
        for bus, dev in candidates:
            if os.path.exists("/dev/spidev%d.%d" % (bus, dev)):
                self.path = "/dev/spidev%d.%d" % (bus, dev)
                break
        if self.path is None:
            raise RuntimeError(
                "No SPI device found (tried %s). Did configure_pins.sh run?"
                % ", ".join("/dev/spidev%d.%d" % c for c in candidates))
        bus, dev = [int(x) for x in self.path[len("/dev/spidev"):].split(".")]
        try:
            import spidev
            self._spi = spidev.SpiDev()
            self._spi.open(bus, dev)
            self._spi.max_speed_hz = hz
            self._spi.mode = 0
            self.backend = "spidev"
            if hasattr(self._spi, "writebytes2"):
                self._write = self._spi.writebytes2
            else:
                self._write = self._write_chunked
            return
        except ImportError:
            pass
        try:
            self._spi = _RawSpidev(self.path, hz)
            self.backend = "raw /dev/spidev"
            self._raw = True
            self._write = self._write_chunked
            return
        except (IOError, OSError) as err:
            print("Raw spidev unavailable (%s); trying Adafruit_BBIO.SPI" % err)
        from Adafruit_BBIO.SPI import SPI
        self._spi = SPI(bus, dev)
        self._spi.msh = hz
        self._spi.mode = 0
        self.backend = "Adafruit_BBIO.SPI"
        self.CHUNK = 1024                   # Adafruit_BBIO limit per call
        self._write = self._write_chunked

    def _write_chunked(self, data):
        raw = getattr(self, "_raw", False)
        for i in range(0, len(data), self.CHUNK):
            part = data[i:i + self.CHUNK]
            self._spi.writebytes(part if raw else list(part))

    def write(self, data):
        if data:
            self._write(data)


class ILI9341(object):
    """ILI9341 panel (Adafruit 1770 2.8").  Landscape by default (320 x 240)."""

    NATIVE_W, NATIVE_H = 240, 320          # portrait size of the glass

    def __init__(self, spi, gpio, dc_pin, rst_pin=None, rotation=1, bgr=True):
        self.spi = spi
        self.gpio = gpio
        self.dc = dc_pin
        self.rst = rst_pin
        self.rotation = rotation % 4
        self.bgr = bgr
        if self.rotation in (1, 3):
            self.width, self.height = self.NATIVE_H, self.NATIVE_W
        else:
            self.width, self.height = self.NATIVE_W, self.NATIVE_H
        self._last = None

        gpio.setup_output(dc_pin, 0)
        if rst_pin is not None:
            gpio.setup_output(rst_pin, 1)
        self.reset()
        self.init()

    # -------------------------------------------------------------- low level
    def command(self, cmd, data=None):
        self.gpio.write(self.dc, 0)
        self.spi.write(bytes([cmd]))
        if data:
            self.gpio.write(self.dc, 1)
            self.spi.write(bytes(data))

    def reset(self):
        if self.rst is not None:
            self.gpio.write(self.rst, 1)
            time.sleep(0.005)
            self.gpio.write(self.rst, 0)
            time.sleep(0.02)
            self.gpio.write(self.rst, 1)
            time.sleep(0.15)
        else:
            self.command(_SWRESET)
            time.sleep(0.15)

    def init(self):
        for cmd, data in _INIT:
            self.command(cmd, data)
        madctl = [_MX, _MV, _MY, _MX | _MY | _MV][self.rotation]
        if self.bgr:
            madctl |= _BGR
        self.command(_MADCTL, [madctl])
        self.command(_SLPOUT)
        time.sleep(0.12)
        self.command(_DISPON)
        time.sleep(0.02)
        self._last = None

    def set_window(self, x0, y0, x1, y1):
        self.command(_CASET, [x0 >> 8, x0 & 0xFF, x1 >> 8, x1 & 0xFF])
        self.command(_PASET, [y0 >> 8, y0 & 0xFF, y1 >> 8, y1 & 0xFF])
        self.gpio.write(self.dc, 0)
        self.spi.write(bytes([_RAMWR]))
        self.gpio.write(self.dc, 1)

    def blit(self, img, x, y):
        """Send a Pillow image to the panel with its top-left at (x, y)."""
        w, h = img.size
        self.set_window(x, y, x + w - 1, y + h - 1)
        self.spi.write(rgb565_bytes(img))

    # -------------------------------------------------------------- high level
    def show(self, img, band_h=24):
        """Display a full-screen image, sending only the bands that changed."""
        if img.size != (self.width, self.height):
            img = img.resize((self.width, self.height))
        img = img.convert("RGB")
        if self._last is None:
            self.blit(img, 0, 0)
        else:
            diff = ImageChops.difference(img, self._last)
            for top in range(0, self.height, band_h):
                bottom = min(top + band_h, self.height)
                box = diff.crop((0, top, self.width, bottom)).getbbox()
                if box:
                    x0, y0, x1, y1 = box
                    region = (x0, top + y0, x1, top + y1)
                    self.blit(img.crop(region), region[0], region[1])
        self._last = img.copy()

    def fill(self, color=(0, 0, 0)):
        self.show(Image.new("RGB", (self.width, self.height), color))


# ==========================================================================
# HX8357D: Adafruit 3.5" 320x480 breakout (product 2050)
# Init sequence from Adafruit's MIT-licensed HX8357 drivers
# (Adafruit_CircuitPython_RGB_Display, (c) 2019 Melissa LeBlanc-Williams).
# ==========================================================================
_HX_SETOSC, _HX_SETPWR1, _HX_SETRGB, _HX_SETCYC = 0xB0, 0xB1, 0xB3, 0xB4
_HX_SETCOM, _HX_SETC, _HX_SETSTBA, _HX_SETPANEL = 0xB6, 0xB9, 0xC0, 0xCC
_HX_SETGAMMA, _HX_COLMOD, _HX_TEON, _HX_TEARLINE = 0xE0, 0x3A, 0x35, 0x44

_HX_INIT = [
    (_HX_SETC, [0xFF, 0x83, 0x57], 0.30),
    (_HX_SETRGB, [0x80, 0x00, 0x06, 0x06], 0),
    (_HX_SETCOM, [0x25], 0),
    (_HX_SETOSC, [0x68], 0),
    (_HX_SETPANEL, [0x05], 0),
    (_HX_SETPWR1, [0x00, 0x15, 0x1C, 0x1C, 0x83, 0xAA], 0),
    (_HX_SETSTBA, [0x50, 0x50, 0x01, 0x3C, 0x1E, 0x08], 0),
    (_HX_SETCYC, [0x02, 0x40, 0x00, 0x2A, 0x2A, 0x0D, 0x78], 0),
    (_HX_SETGAMMA, [0x02, 0x0A, 0x11, 0x1D, 0x23, 0x35, 0x41, 0x4B, 0x4B, 0x42,
                    0x3A, 0x27, 0x1B, 0x08, 0x09, 0x03, 0x02, 0x0A, 0x11, 0x1D,
                    0x23, 0x35, 0x41, 0x4B, 0x4B, 0x42, 0x3A, 0x27, 0x1B, 0x08,
                    0x09, 0x03, 0x00, 0x01], 0),
    (_HX_COLMOD, [0x55], 0),               # 16 bits per pixel
    (_HX_TEON, [0x00], 0),
    (_HX_TEARLINE, [0x00, 0x02], 0),
]


class HX8357D(ILI9341):
    """HX8357D panel (Adafruit 2050 3.5").  Landscape by default (480 x 320).

    Same SPI protocol as the ILI9341 (CASET / PASET / RAMWR, RGB565), only
    the power-on sequence and rotation bits differ.  Colour order is set by
    SETPANEL, so `bgr` is ignored.
    """

    NATIVE_W, NATIVE_H = 320, 480

    def reset(self):
        if self.rst is not None:
            ILI9341.reset(self)
        self.command(_SWRESET)
        time.sleep(0.01)

    def init(self):
        for cmd, data, delay in _HX_INIT:
            self.command(cmd, data)
            if delay:
                time.sleep(delay)
        madctl = [_MX | _MY, _MV | _MY, 0x00, _MX | _MV][self.rotation]
        self.command(_MADCTL, [madctl])
        self.command(_SLPOUT)
        time.sleep(0.15)
        self.command(_DISPON)
        time.sleep(0.05)
        self._last = None


# ==========================================================================
# ILI9486: Inland 3.5" Raspberry Pi TFT (Keyestudio KS0214), Waveshare
# "3.5inch RPi LCD (A)" and clones.  Init sequence from the Linux fbtft
# "waveshare35a" overlay.
# ==========================================================================
_ILI9486_INIT = [
    (0xB0, [0x00], 0),                     # interface mode control
    (_SLPOUT, None, 0.255),                # sleep out, wait for power-up
    (_PIXFMT, [0x55], 0),                  # 16 bits per pixel
    (0xC2, [0x44], 0),                     # power control 3
    (_VMCTR1, [0x00, 0x00, 0x00, 0x00], 0),
    (0xE0, [0x0F, 0x1F, 0x1C, 0x0C, 0x0F, 0x08, 0x48, 0x98,
            0x37, 0x0A, 0x13, 0x04, 0x11, 0x0D, 0x00], 0),
    (0xE1, [0x0F, 0x32, 0x2E, 0x0B, 0x0D, 0x05, 0x47, 0x75,
            0x37, 0x06, 0x10, 0x03, 0x24, 0x20, 0x00], 0),
    (0xE2, [0x0F, 0x32, 0x2E, 0x0B, 0x0D, 0x05, 0x47, 0x75,
            0x37, 0x06, 0x10, 0x03, 0x24, 0x20, 0x00], 0),
]


class ILI9486(ILI9341):
    """ILI9486 3.5" Pi hat (Inland / Waveshare 35a).  Landscape 480 x 320.

    WORD16 = True: each command/parameter byte goes out as two bytes
    (0x00, byte) because the board's shift register latches 16 bits at a
    time.  If the screen stays white, try DISPLAY_TYPE = "ILI9486_8BIT".
    If the picture is mirrored, try TFT_ROTATION = 3 (or 0 / 2).
    """

    NATIVE_W, NATIVE_H = 320, 480
    WORD16 = True

    def _pack(self, values):
        if not self.WORD16:
            return bytes(values)
        out = bytearray()
        for v in values:
            out += bytes([0x00, v & 0xFF])
        return bytes(out)

    def command(self, cmd, data=None):
        self.gpio.write(self.dc, 0)
        self.spi.write(self._pack([cmd]))
        if data:
            self.gpio.write(self.dc, 1)
            self.spi.write(self._pack(data))

    def reset(self):
        if self.rst is not None:
            ILI9341.reset(self)
        else:
            self.command(_SWRESET)
            time.sleep(0.15)

    def init(self):
        for cmd, data, delay in _ILI9486_INIT:
            self.command(cmd, data)
            if delay:
                time.sleep(delay)
        madctl = [_MY, _MV, _MX, _MY | _MX | _MV][self.rotation]
        if self.bgr:
            madctl |= _BGR
        self.command(_MADCTL, [madctl])
        self.command(_SLPOUT)
        time.sleep(0.12)
        self.command(_DISPON)
        time.sleep(0.05)
        self._last = None

    def set_window(self, x0, y0, x1, y1):
        self.command(_CASET, [x0 >> 8, x0 & 0xFF, x1 >> 8, x1 & 0xFF])
        self.command(_PASET, [y0 >> 8, y0 & 0xFF, y1 >> 8, y1 & 0xFF])
        self.gpio.write(self.dc, 0)
        self.spi.write(self._pack([_RAMWR]))
        self.gpio.write(self.dc, 1)          # pixel data: plain RGB565


class ILI9486_8BIT(ILI9486):
    """Same panel on a plain 8-bit SPI breakout (no shift register)."""
    WORD16 = False


# ILI9481 (Keyestudio's docs name this controller for the Inland KS0214).
# Init sequence as used by common ILI9481 libraries (UTFT / TFT_eSPI).
_ILI9481_INIT = [
    (_SLPOUT, None, 0.02),
    (0xD0, [0x07, 0x42, 0x18], 0),                  # power setting
    (0xD1, [0x00, 0x07, 0x10], 0),                  # VCOM
    (0xD2, [0x01, 0x02], 0),                        # power, normal mode
    (0xC0, [0x10, 0x3B, 0x00, 0x02, 0x11], 0),      # panel driving
    (0xC5, [0x03], 0),                              # frame rate
    (0xC8, [0x00, 0x32, 0x36, 0x45, 0x06, 0x16, 0x37, 0x75,
            0x77, 0x54, 0x0C, 0x00], 0),            # gamma
    (_PIXFMT, [0x55], 0),
]


class ILI9481(ILI9486):
    """ILI9481 behind the same 16-bit shift-register interface."""

    def init(self):
        for cmd, data, delay in _ILI9481_INIT:
            self.command(cmd, data)
            if delay:
                time.sleep(delay)
        # ILI9481 MADCTL: bit5 = row/column exchange, bit3 = BGR,
        # bit1 = horizontal flip, bit0 = vertical flip.
        madctl = [0x02, 0x20, 0x01, 0x23][self.rotation]
        if self.bgr:
            madctl |= _BGR
        self.command(_MADCTL, [madctl])
        time.sleep(0.12)
        self.command(_DISPON)
        time.sleep(0.05)
        self._last = None


class ILI9481_8BIT(ILI9481):
    WORD16 = False


DISPLAYS = {
    "ILI9341": ILI9341,      # Adafruit 1770  2.8"  320 x 240
    "HX8357D": HX8357D,      # Adafruit 2050  3.5"  480 x 320
    "ILI9486": ILI9486,      # Inland / Waveshare 3.5" Pi hat  480 x 320
    "ILI9486_8BIT": ILI9486_8BIT,
    "ILI9481": ILI9481,      # same Pi hat if its controller is an ILI9481
    "ILI9481_8BIT": ILI9481_8BIT,
}


def make_display(kind, spi, gpio, dc_pin, rst_pin=None, rotation=1, bgr=True):
    """Create the right driver for config.DISPLAY_TYPE."""
    try:
        cls = DISPLAYS[kind.upper()]
    except KeyError:
        raise ValueError("Unknown DISPLAY_TYPE %r (use one of %s)"
                         % (kind, ", ".join(sorted(DISPLAYS))))
    return cls(spi, gpio, dc_pin, rst_pin, rotation=rotation, bgr=bgr)
