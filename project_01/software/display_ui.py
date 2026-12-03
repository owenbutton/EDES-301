"""
--------------------------------------------------------------------------
Beer Bike Pit Console - screen layouts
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

Draws each screen (setup, pit, riding, finished) into a 320 x 240 Pillow
image.  Knows nothing about hardware: the same images go to the TFT on the
PocketBeagle and to the simulator window on a laptop.

Written to work with old Pillow (5.x on Debian 10) and new Pillow (10+).
--------------------------------------------------------------------------
"""
from PIL import Image, ImageDraw, ImageFont

import race_model as rm
from race_model import fmt_time

# All layout below is written in "design units" for a 320 x 240 screen.
# _ScaledDraw stretches it to the real panel (e.g. 480 x 320 for the 3.5"),
# and fonts are rendered at the real size, so text stays sharp.
W, H = 320, 240

BG = (12, 14, 20)
FG = (235, 238, 242)
DIM = (140, 148, 160)
PHASE_COLORS = {
    rm.SETUP: (70, 78, 92),
    rm.PIT: (214, 120, 20),
    rm.RIDING: (22, 150, 70),
    rm.RETURNING: (20, 140, 160),
    rm.FINISHED: (40, 90, 200),
}
# Race-screen accent (titles, live times, highlighted scoreboard row): gold
ACCENT = (212, 175, 55)
ACCENT_LIVE = (240, 208, 100)
ACCENT_ROW = (66, 54, 16)
GOOD = (40, 190, 90)
BAD = (220, 50, 50)


# Layout was designed around DejaVu Sans: capitals start 0.20 em below the
# text origin and are 0.73 em tall.  Other fonts (Titillium Web) are scaled
# and shifted to match, so every screen keeps its spacing.
_REF_CAP_TOP, _REF_CAP_H = 0.20, 0.73


def _cap_metrics(font):
    """(top, height) of a capital H in pixels, on old and new Pillow."""
    if hasattr(font, "getbbox"):
        x0, y0, x1, y1 = font.getbbox("H")
        return y0, y1 - y0
    off = font.getoffset("H")
    return off[1], font.getsize("H")[1] - off[1]


def _load(path, size):
    try:
        return ImageFont.truetype(path, size)
    except (IOError, OSError):
        fallback = path.replace("TitilliumWeb-Bold", "DejaVuSans-Bold") \
                       .replace("TitilliumWeb-Regular", "DejaVuSans")
        try:
            return ImageFont.truetype(fallback, size)
        except (IOError, OSError):
            return ImageFont.load_default()


def _font(path, size):
    """Load a font whose capitals match DejaVu's size and position."""
    size = max(1, int(round(size)))
    font = _load(path, size)
    try:
        top, cap = _cap_metrics(font)
        if cap > 0:
            scaled = max(1, int(round(size * size * _REF_CAP_H / float(cap))))
            if abs(scaled - size) >= 1:
                font = _load(path, scaled)
                top, cap = _cap_metrics(font)
            font.dy = top - _REF_CAP_TOP * size      # pixels to move text up
        else:
            font.dy = 0
    except Exception:                          # noqa: BLE001 (bitmap default font)
        try:
            font.dy = 0
        except Exception:                      # noqa: BLE001
            pass
    return font


def text_size(draw, text, font):
    """(width, height) of text, on old and new Pillow."""
    if hasattr(draw, "textbbox"):
        x0, y0, x1, y1 = draw.textbbox((0, 0), text, font=font)
        return x1 - x0, y1 - y0
    return draw.textsize(text, font=font)


class _ScaledDraw(object):
    """ImageDraw wrapper: takes design-unit coordinates, draws real pixels."""

    def __init__(self, draw, kx, ky):
        self.d, self.kx, self.ky = draw, kx, ky

    def _pt(self, x, y):
        return (int(round(x * self.kx)), int(round(y * self.ky)))

    def _box(self, box):
        x0, y0 = self._pt(box[0], box[1])
        x1, y1 = self._pt(box[2], box[3])
        return (x0, y0, x1, y1)

    def text(self, xy, text, **kw):
        x, y = self._pt(*xy)
        dy = getattr(kw.get("font"), "dy", 0)
        self.d.text((x, int(round(y - dy))), text, **kw)

    def rectangle(self, box, **kw):
        self.d.rectangle(self._box(box), **kw)

    def ellipse(self, box, **kw):
        self.d.ellipse(self._box(box), **kw)

    def line(self, box, **kw):
        self.d.line(self._box(box), **kw)

    def size(self, text, font):
        """Text size converted back to design units."""
        w, h = text_size(self.d, text, font)
        return w / self.kx, h / self.ky


class Screen(object):
    """Renders the console UI at any size (320x240 for the 2.8", 480x320 for 3.5")."""

    def __init__(self, font_bold, font_reg, width=W, height=H):
        self.width, self.height = width, height
        self.kx, self.ky = width / float(W), height / float(H)

        def f(path, size):
            return _font(path, int(round(size * self.ky)))
        self.f_huge = f(font_bold, 66)
        self.f_big = f(font_bold, 30)
        self.f_mid = f(font_bold, 21)
        self.f_reg = f(font_reg, 17)
        self.f_small = f(font_reg, 14)
        self.f_small_b = f(font_bold, 14)
        self.f_sub = f(font_reg, 13)
        self.f_roster = f(font_reg, 11)
        self.f_roster_b = f(font_bold, 11)
        # Race screens (compact, with the scoreboard)
        self.f_hdr = f(font_bold, 16)
        self.f_title = f(font_bold, 14)
        self.f_name = f(font_reg, 12)
        self.f_timer = f(font_bold, 41)
        self.f_info = f(font_reg, 11)
        self.f_info_b = f(font_bold, 11)
        self.f_sb = f(font_reg, 9.5)
        self.f_sb_b = f(font_bold, 9.5)
        self.f_tiny = f(font_reg, 7.5)
        self.f_tiny_b = f(font_bold, 7.5)

    # ------------------------------------------------------------ helpers
    def _center(self, d, y, text, font, fill=FG, x0=0, x1=W):
        w, _h = d.size(text, font)
        d.text((x0 + (x1 - x0 - w) / 2.0, y), text, font=font, fill=fill)

    def _right(self, d, x, y, text, font, fill=FG):
        w, _h = d.size(text, font)
        d.text((x - w, y), text, font=font, fill=fill)

    @staticmethod
    def _race_color(mode):
        return tuple(mode.get("color", (70, 78, 92)))

    @staticmethod
    def _ink(bg):
        """Dark text on light colours (gold), white text on dark ones."""
        lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
        return (25, 20, 10) if lum > 140 else (255, 255, 255)

    FOOT_Y = 227        # footer strip (sensor dot + messages), design units

    def _footer(self, d, ui):
        y = self.FOOT_Y
        d.line((0, y - 2, W, y - 2), fill=(45, 50, 60))
        # Finish-line sensor: a small dot + tiny label (left)
        name = ui.get("sensor_name", "BEAM")
        state = ui.get("sensor_state", "ready")
        if state == "none":
            txt, col = "BUTTONS", DIM
        elif state == "off":
            txt, col = name + " OFF", DIM
        elif state == "blocked":
            txt, col = name + " BLOCKED", BAD
        elif state == "nolight":
            txt, col = name + " NO LIGHT", (255, 170, 40)
        elif state == "missing":
            txt, col = name + " NO SENSOR", (255, 170, 40)
        else:
            txt, col = name, GOOD
        d.ellipse((5, y + 2.5, 12, y + 9.5), fill=col)
        d.text((15, y + 1.5), txt.upper(), font=self.f_tiny_b, fill=col)
        # Hold-START progress, or a flash message (right)
        if ui.get("hold_frac", 0) > 0:
            frac = min(1.0, ui["hold_frac"])
            d.rectangle((170, y + 1, 314, y + 11), outline=DIM)
            d.rectangle((170, y + 1, 170 + int(144 * frac), y + 11), fill=BAD)
            self._center(d, y + 1.5, (ui.get("hold_text") or "hold = end race").upper(),
                         self.f_tiny_b, FG, 170, 314)
        elif ui.get("message"):
            self._right(d, W - 5, y + 1.5, ui["message"].upper(), self.f_tiny_b, fill=FG)

    # ------------------------------------------------------------ screens
    def render(self, model, ui, now):
        """model: RaceModel or None (setup).  ui: dict of display flags."""
        img = Image.new("RGB", (self.width, self.height), BG)
        d = _ScaledDraw(ImageDraw.Draw(img), self.kx, self.ky)
        phase = model.phase if model else rm.SETUP
        if ui.get("shutdown"):
            self._shutdown(d)
            return img
        if model is not None and getattr(model, "time_trial", False):
            self._tt(d, model, ui, now)
        elif model is not None and phase == rm.SETUP:
            self._ready(d, model, now)            # race picked, clock not started
        elif phase == rm.SETUP:
            self._setup(d, ui)
        elif phase == rm.PIT:
            self._pit(d, model, now)
        elif phase == rm.RIDING:
            self._riding(d, model, now, ui)
        elif phase == rm.RETURNING:
            self._returning(d, model, now, ui)
        else:
            self._finished(d, model, ui, now)
        self._footer(d, ui)
        return img

    def _setup(self, d, ui):
        mode = ui["mode"]
        bg = self._race_color(mode)
        d.rectangle((0, 0, W, 30), fill=bg)
        self._center(d, 5, ui.get("team", "Brown College Bike Team").upper(),
                     self.f_hdr, self._ink(bg))
        self._center(d, 44, "BEER BIKE", self.f_small_b, DIM)
        self._center(d, 62, mode["label"].upper(), self.f_big, FG)
        extra = " + RUN-IN" if ui.get("run_in") else ""
        if mode.get("time_trial"):
            sub = "%d LAPS PER RIDER" % mode["laps"]
        else:
            sub = u"%d RIDERS \u00d7 %d LAPS%s" % (mode["riders"], mode["laps"], extra)
        self._center(d, 98, sub, self.f_sub, DIM)
        if mode.get("time_trial"):
            self._tt_setup(d, mode)
            return
        # Loaded roster for this race, in two columns (alternates last)
        roster = ui.get("roster") or {}
        alts = ui.get("alternates", 0)
        total = mode["riders"] + alts
        per_col = (total + 1) // 2
        top, step = 126, min(15, 78.0 / per_col)
        col_w, x0 = 136, 26                    # compact block, centred
        for i in range(total):
            pos = i + 1
            col, row = divmod(i, per_col)
            x = x0 + col * col_w
            y = top + row * step
            alt = pos > mode["riders"]
            name = roster.get(pos, "Rider %d" % pos)
            self._right(d, x + 12, y, "%d" % pos, self.f_roster_b, DIM if alt else ACCENT)
            width = 108 - (18 if alt else 0)
            d.text((x + 17, y), self._fit(d, name, self.f_roster, width), font=self.f_roster,
                   fill=DIM if alt else FG)
            if alt:
                self._right(d, x + 126, y + 1.5, "ALT", self.f_tiny_b, DIM)
        self._center(d, 213, u"LAP = RACE TYPE  \u00b7  RIDER OUT = SENSOR  \u00b7  START = OPEN RACE",
                     self.f_tiny, DIM)

    # ------------------------------------------------------------ race layout
    # Design units (320 x 240, scaled to the real screen):
    #   0-24   header: race type | RACE clock
    #   27     rider / lap  (or pit title)
    #   44     rider name
    #   55     big timer (current lap, or pit)
    #   103    leg time / last lap
    #   117+   scoreboard: every rider's laps, leg and pit
    #   211+   footer (sensor status, messages)
    SB_TOP, SB_BOTTOM = 117, 223

    def _race_header(self, d, phase, model, now, right=None):
        bg = self._race_color(model.mode)
        ink = self._ink(bg)
        d.rectangle((0, 0, W, 24), fill=bg)
        d.text((6, 3), model.mode["label"].upper(), font=self.f_hdr, fill=ink)
        if right is None:
            right = "RACE " + fmt_time(model.race_clock(now))
        self._right(d, W - 6, 3, right, self.f_hdr, fill=ink)

    def _fit(self, d, text, font, width):
        """Shorten text with an ellipsis until it fits in width design units."""
        if d.size(text, font)[0] <= width:
            return text
        while text and d.size(text + u"\u2026", font)[0] > width:
            text = text[:-1]
        return text.rstrip() + u"\u2026"

    def _scoreboard(self, d, model, now, highlight=None, hl_color=None):
        """Every rider: #, name, lap times, leg time, pit before their launch."""
        mode = model.mode
        laps = mode["laps"]
        n = model.total_legs()
        top, bottom = self.SB_TOP, self.SB_BOTTOM
        head_h = 9
        row_h = min(14.0, (bottom - top - head_h) / float(n))
        lap_x = [162, 200, 238][-laps:] if laps <= 3 else [162, 200, 238]
        leg_x, pit_x = 278, 316
        name_w = lap_x[0] - 31 - 15
        dash = u"\u2013"

        d.rectangle((0, top, W, top + head_h), fill=(28, 32, 42))
        hy = top + 0.5
        d.text((3, hy), "#", font=self.f_sb_b, fill=DIM)
        d.text((15, hy), "RIDER", font=self.f_sb_b, fill=DIM)
        for i, x in enumerate(lap_x):
            self._right(d, x, hy, "LAP %d" % (i + 1), self.f_sb_b, DIM)
        self._right(d, leg_x, hy, "LEG", self.f_sb_b, DIM)
        self._right(d, pit_x, hy, "PIT", self.f_sb_b, DIM)

        legs = dict((leg.position, leg) for leg in model.legs)
        pits = dict((p.index, p) for p in model.pits)
        live_leg = model.current_leg()
        riding_now = model.phase == rm.RIDING and not model.in_run_in()
        live = ACCENT_LIVE

        for pos in range(1, n + 1):
            y = top + head_h + (pos - 1) * row_h
            ty = y + (row_h - 11) / 2.0
            leg = legs.get(pos)
            pit = pits.get(pos - 1)
            if pos == highlight:
                d.rectangle((0, y, W, y + row_h - 0.5), fill=hl_color)
            elif pos % 2 == 0:
                d.rectangle((0, y, W, y + row_h - 0.5), fill=(20, 23, 31))
            done = leg is not None and leg.end_t is not None
            base = FG if (leg is not None or pos == highlight) else DIM
            d.text((3, ty), "%d" % pos, font=self.f_sb_b, fill=base)
            label = model.rider_name(pos)
            if model.is_alternate(pos):
                label += " (ALT)"
            d.text((15, ty), self._fit(d, label, self.f_sb, name_w),
                   font=self.f_sb, fill=base)
            for i, x in enumerate(lap_x):
                txt, col = dash, DIM
                if leg is not None and i < len(leg.lap_times):
                    txt, col = fmt_time(leg.lap_times[i]), FG
                elif (leg is not None and getattr(leg, "dnf_lap_time", None) is not None
                      and i == len(leg.lap_times)):
                    txt, col = fmt_time(leg.dnf_lap_time), BAD     # lap cut short by the DNF
                elif leg is live_leg and riding_now and i == len(leg.lap_times):
                    txt, col = fmt_time(model.current_interval(now)), live
                self._right(d, x, ty, txt, self.f_sb, col)
            if leg is not None and getattr(leg, "dnf", False):
                self._right(d, leg_x, ty, "DNF", self.f_sb_b, BAD)
            elif leg is not None:
                self._right(d, leg_x, ty, fmt_time(leg.leg_time(now)), self.f_sb_b,
                            FG if done else live)
            else:
                self._right(d, leg_x, ty, dash, self.f_sb, DIM)
            if pit is not None:
                self._right(d, pit_x, ty, fmt_time(pit.duration(now)), self.f_sb,
                            FG if pit.end_t is not None else live)
            else:
                self._right(d, pit_x, ty, dash, self.f_sb, DIM)

    def _ready(self, d, model, now):
        """Race screen shown after the first START: waits for START to go."""
        mode = model.mode
        self._race_header(d, rm.SETUP, model, now)
        self._center(d, 27, "READY  \u00b7  PRESS START TO GO", self.f_title, ACCENT)
        self._center(d, 44, model.rider_name(1), self.f_name)
        self._center(d, 55, fmt_time(0), self.f_timer, DIM)
        self._center(d, 103, "FIRST OUT 1/%d  \u00b7  HOLD START = BACK TO SETUP" % mode["riders"],
                     self.f_info, DIM)
        self._scoreboard(d, model, now)

    def _pit(self, d, model, now):
        mode = model.mode
        pit = model.current_pit()
        self._race_header(d, rm.PIT, model, now)
        nxt = pit.index + 1
        title = "OPENING CHUG" if pit.index == 0 else "PIT %d" % pit.index
        self._center(d, 27, "%s   NEXT OUT %d/%d" % (title, nxt, model.total_legs()),
                     self.f_title, ACCENT)
        nxt_name = model.rider_name(nxt) + ("  (ALTERNATE)" if model.is_alternate(nxt) else "")
        self._center(d, 44, nxt_name, self.f_name)
        self._center(d, 55, fmt_time(model.current_interval(now)), self.f_timer)
        if model.legs and model.legs[-1].dnf:
            leg = model.legs[-1]
            info = "RIDER %d DNF  (%s)" % (leg.position, leg.name)
            self._center(d, 103, info, self.f_info_b, BAD)
            self._scoreboard(d, model, now, highlight=nxt, hl_color=ACCENT_ROW)
            return
        if model.legs:
            leg = model.legs[-1]
            info = "LAST LEG %s  (%s)" % (fmt_time(leg.leg_time(now)), leg.name)
        else:
            info = "RIDER OUT AT THE PIT START LINE"
        self._center(d, 103, info, self.f_info, DIM)
        self._scoreboard(d, model, now, highlight=nxt, hl_color=ACCENT_ROW)

    def _riding(self, d, model, now, ui=None):
        ui = ui or {}
        mode = model.mode
        leg = model.current_leg()
        self._race_header(d, rm.RIDING, model, now)
        lap_no = len(leg.lap_times) + 1
        final = lap_no == mode["laps"] and not model.in_run_in()
        if model.in_run_in():
            title = "RIDER %d/%d   RUN-IN" % (leg.position, model.total_legs())
        elif final:
            title = "RIDER %d/%d   FINAL LAP %d/%d" % (leg.position, model.total_legs(),
                                                      lap_no, mode["laps"])
        else:
            title = "RIDER %d/%d   LAP %d/%d" % (leg.position, model.total_legs(),
                                                lap_no, mode["laps"])
        self._center(d, 27, title, self.f_title,
                     ACCENT)
        self._center(d, 44, leg.name, self.f_name)
        self._center(d, 55, fmt_time(model.current_interval(now)), self.f_timer)
        if leg.lap_times:
            last = "LAST LAP " + fmt_time(leg.lap_times[-1])
        elif leg.run_in_time is not None:
            last = "RUN-IN " + fmt_time(leg.run_in_time)
        else:
            last = u"LAST LAP \u2013"
        info = "LEG %s     %s" % (fmt_time(leg.leg_time(now)), last)
        if final:
            if model.pit_line and (model.finish_at_pit or not model.is_last_rider(leg)):
                cue = "THEN %s AT PIT LINE" % ("LAP" if ui.get("lap_rider_in") else "RIDER IN")
            elif model.is_last_rider(leg):
                cue = "LAP = RACE FINISH"
            else:
                cue = "LAP AT PIT ENTRY"
            d.text((6, 103), info, font=self.f_info, fill=DIM)
            self._right(d, W - 6, 103, cue, self.f_info_b, ACCENT)
        else:
            self._center(d, 103, info, self.f_info, DIM)
        self._scoreboard(d, model, now, highlight=leg.position, hl_color=ACCENT_ROW)

    def _returning(self, d, model, now, ui=None):
        ui = ui or {}
        mode = model.mode
        leg = model.current_leg()
        self._race_header(d, rm.RETURNING, model, now)
        self._center(d, 27, "RIDER %d/%d   TO PIT" % (leg.position, model.total_legs()),
                     self.f_title, ACCENT)
        self._center(d, 44, leg.name, self.f_name)
        self._center(d, 55, fmt_time(model.current_interval(now)), self.f_timer)
        key = "LAP" if ui.get("lap_rider_in") else "RIDER IN"
        d.text((6, 103), "LEG %s" % fmt_time(leg.leg_time(now)), font=self.f_info, fill=DIM)
        self._right(d, W - 6, 103, "%s AT THE PIT FINISH LINE" % key, self.f_info_b,
                    ACCENT)
        self._scoreboard(d, model, now, highlight=leg.position, hl_color=ACCENT_ROW)

    def _finished(self, d, model, ui, now):
        self._race_header(d, rm.FINISHED, model, now, right="FINISHED")
        self._center(d, 27, "TOTAL TIME", self.f_title, ACCENT)
        self._center(d, 55, fmt_time(model.race_clock(now)), self.f_timer)
        saved = ui.get("saved_name")
        info = (u"RESULTS SAVED  \u00b7  " if saved else "") + "START = NEW RACE"
        self._center(d, 103, info, self.f_info, DIM)
        self._scoreboard(d, model, now)

    # ------------------------------------------------------------ time trial
    def _shutdown(self, d):
        d.rectangle((0, 0, W, H), fill=BG)
        self._center(d, 70, "SHUTTING DOWN", self.f_big, ACCENT)
        self._center(d, 120, "SWITCH THE POWER OFF ONCE THE", self.f_info, FG)
        self._center(d, 136, u"POCKETBEAGLE\u2019S BLUE LIGHTS STOP (~20 S)", self.f_info, FG)
        self._center(d, 176, "RESULTS ARE SAVED ON THE SD CARD", self.f_tiny, DIM)

    def _tt_setup(self, d, mode):
        steps = [
            ("RIDER OUT", "ADD A RIDER, PRESS AGAIN TO START"),
            ("LAP", "LAP  (FINAL LAP = FINISH)"),
            ("HOLD RIDER OUT", "DNF"),
            ("START", "SAVE + END THE SESSION"),
        ]
        y = 128
        for key, what in steps:
            self._right(d, 112, y, key, self.f_roster_b, ACCENT)
            d.text((120, y), what, font=self.f_roster, fill=FG)
            y += 17
        self._center(d, 213, u"LAP = RACE TYPE  \u00b7  RIDER OUT = SENSOR  \u00b7  START = OPEN SESSION",
                     self.f_tiny, DIM)

    def _tt(self, d, model, ui, now):
        mode = model.mode
        laps = mode["laps"]
        started = [r for r in model.legs if r.out_t is not None]
        right = "FINISHED" if model.phase == rm.FINISHED else "RIDERS %d" % len(started)
        self._race_header(d, model.phase, model, now, right=right)
        run = model.legs[-1] if model.legs else None
        best = model.best()
        if model.phase == rm.RIDING:
            lap_no = len(run.lap_times) + 1
            final = lap_no == laps
            title = "RIDER %d   %sLAP %d/%d" % (run.position, "FINAL " if final else "",
                                               lap_no, laps)
            self._center(d, 27, title, self.f_title, ACCENT)
            self._center(d, 44, run.name, self.f_name)
            self._center(d, 55, fmt_time(model.current_interval(now)), self.f_timer)
            last = ("LAST LAP " + fmt_time(run.lap_times[-1])) if run.lap_times else u"LAST LAP \u2013"
            info = "TOTAL %s     %s" % (fmt_time(run.leg_time(now)), last)
            if final:
                d.text((6, 103), info, font=self.f_info, fill=DIM)
                self._right(d, W - 6, 103, "LAP = FINISH", self.f_info_b, ACCENT)
            else:
                self._center(d, 103, info, self.f_info, DIM)
        elif model.phase == rm.TT_STAGED:
            self._center(d, 27, "RIDER %d READY  \u00b7  RIDER OUT TO START" % run.position,
                         self.f_title, ACCENT)
            self._center(d, 44, run.name, self.f_name)
            self._center(d, 55, fmt_time(0), self.f_timer, DIM)
            self._center(d, 103, "HOLD START = REMOVE RIDER", self.f_info, DIM)
        elif model.phase == rm.FINISHED:
            self._center(d, 27, "TIME TRIAL RESULTS", self.f_title, ACCENT)
            self._center(d, 44, ("FASTEST  " + best.name) if best else "NO FINISHERS",
                         self.f_name)
            self._center(d, 55, fmt_time(best.leg_time(now)) if best else fmt_time(0),
                         self.f_timer, FG if best else DIM)
            self._center(d, 103, u"RESULTS SAVED  \u00b7  START = NEW SESSION", self.f_info, DIM)
        else:                                        # idle: between riders
            self._center(d, 27, "RIDER OUT = ADD THE NEXT RIDER", self.f_title, ACCENT)
            if run is not None and run.end_t is not None:
                self._center(d, 44, run.name + ("  DNF" if run.dnf else ""), self.f_name)
                self._center(d, 55, fmt_time(run.leg_time(now)), self.f_timer,
                             BAD if run.dnf else FG)
            else:
                self._center(d, 44, "NO RIDERS YET", self.f_name, DIM)
                self._center(d, 55, fmt_time(0), self.f_timer, DIM)
            if best is not None:
                info = u"FASTEST %s (%s)  \u00b7  START = SAVE + END" % (
                    fmt_time(best.leg_time(now)), best.name)
            else:
                info = "START = SAVE + END SESSION"
            self._center(d, 103, info, self.f_info, DIM)
        self._tt_scoreboard(d, model, now)

    def _tt_scoreboard(self, d, model, now):
        """# | rider | laps | total | place.  Shows the latest 10 riders."""
        laps = model.mode["laps"]
        top, bottom = self.SB_TOP, self.SB_BOTTOM
        head_h = 9
        max_rows = 10
        rows = model.legs[-max_rows:]
        row_h = min(14.0, (bottom - top - head_h) / float(max(len(rows), 8)))
        lap_x = [162, 200, 238][-laps:]
        tot_x, rank_x = 278, 314
        name_w = lap_x[0] - 31 - 15
        dash = u"\u2013"
        ranks = model.ranks()
        best = model.best()

        d.rectangle((0, top, W, top + head_h), fill=(28, 32, 42))
        hy = top + 0.5
        d.text((3, hy), "#", font=self.f_sb_b, fill=DIM)
        d.text((15, hy), "RIDER", font=self.f_sb_b, fill=DIM)
        for i, x in enumerate(lap_x):
            self._right(d, x, hy, "LAP %d" % (i + 1), self.f_sb_b, DIM)
        self._right(d, tot_x, hy, "TOTAL", self.f_sb_b, DIM)
        self._right(d, rank_x, hy, "POS", self.f_sb_b, DIM)

        live_run = model.legs[-1] if (model.legs and model.phase in
                                      (rm.RIDING, rm.TT_STAGED)) else None
        for k, run in enumerate(rows):
            y = top + head_h + k * row_h
            ty = y + (row_h - 11) / 2.0
            if run is live_run:
                d.rectangle((0, y, W, y + row_h - 0.5), fill=ACCENT_ROW)
            elif k % 2 == 1:
                d.rectangle((0, y, W, y + row_h - 0.5), fill=(20, 23, 31))
            d.text((3, ty), "%d" % run.position, font=self.f_sb_b, fill=FG)
            d.text((15, ty), self._fit(d, run.name, self.f_sb, name_w), font=self.f_sb, fill=FG)
            riding = run is live_run and model.phase == rm.RIDING
            for i, x in enumerate(lap_x):
                txt, col = dash, DIM
                if i < len(run.lap_times):
                    txt, col = fmt_time(run.lap_times[i]), FG
                elif run.dnf_lap_time is not None and i == len(run.lap_times):
                    txt, col = fmt_time(run.dnf_lap_time), BAD
                elif riding and i == len(run.lap_times):
                    txt, col = fmt_time(model.current_interval(now)), ACCENT_LIVE
                self._right(d, x, ty, txt, self.f_sb, col)
            if run.dnf:
                self._right(d, tot_x, ty, "DNF", self.f_sb_b, BAD)
            elif run.out_t is not None:
                self._right(d, tot_x, ty, fmt_time(run.leg_time(now)), self.f_sb_b,
                            ACCENT_LIVE if riding else FG)
            else:
                self._right(d, tot_x, ty, dash, self.f_sb, DIM)
            rank = ranks.get(run.position)
            self._right(d, rank_x, ty, "P%d" % rank if rank else dash, self.f_sb_b,
                        ACCENT if (best is not None and run is best) else (FG if rank else DIM))
