#!/usr/bin/env python3
"""
--------------------------------------------------------------------------
Beer Bike Pit Console - main program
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

Usage:
    sudo python3 pit_console.py           # on the PocketBeagle (real hardware)
    sudo python3 pit_console.py --no-display   # PocketBeagle, before the TFT is wired
    python3 pit_console.py --sim          # on a laptop: window + keyboard
    python3 pit_console.py --demo DIR     # save example screenshots to DIR

Controls (3-button layout: START, RIDER OUT, LAP)
    Any time:       hold START 1.5 s and let go = UNDO
                    hold START 5 s = end the race early (results are kept)
                    After a rider's final lap, the next LAP press = RIDER IN
                    (pit finish line).  Dedicated RIDER IN / UNDO buttons
                    can still be added on P2_19 / P2_08.
    SETUP screen:   LAP = change race type   RIDER OUT = beam on/off
                    START = start the race (clock + opening chug)
    During a race:  RIDER OUT = rider crosses the pit START line (ends the pit)
                    LAP = rider crosses the TRACK finish line
                    IR beam = same as LAP (lockout window; a beam crossing and
                              a LAP press within LAP_MERGE_S count as ONE lap)
                    RIDER IN = rider crosses the PIT finish line (ends the
                               leg, starts the next pit)
                    UNDO = remove the last recorded event
                    hold START 2 s = end the race early (results are kept)
    FINISHED:       START = back to setup for a new race

Feedback without looking at the screen
    Lap LEDs:  1 LED = rider on lap 1, 2 LEDs = lap 2, ...  Blinking = final
               lap done, rider heading to the pit.  All on = race finished.
    Buzzer:    chirp = press accepted, beep = lap, double beep = rider out,
               triple beep = final lap (go to pit), low buzz = press ignored.
    7-segment: live time of the current lap / pit stop.

Results are written to software/results/ after EVERY event, so a power
loss mid-race loses nothing that was already recorded.
--------------------------------------------------------------------------
"""
import argparse
import os
import queue
import signal
import subprocess
import sys
import time

import config
import race_model as rm
from display_ui import Screen

MESSAGE_S = 2.0   # how long a flash message stays in the footer
SCREEN_SIZES = {"ILI9341": (320, 240), "HX8357D": (480, 320),
                "ILI9486": (480, 320), "ILI9486_8BIT": (480, 320),
                "ILI9481": (480, 320), "ILI9481_8BIT": (480, 320)}   # landscape


class PitConsoleApp(object):
    """Glue between inputs, the race model and the screen."""

    def __init__(self, monitor=None, size=None):
        self.monitor = monitor            # InputMonitor or None (simulator)
        self.gate = None                  # LightGate when SENSOR_TYPE == "LIGHT_GATE"
        self.events = queue.Queue()
        if size is None:
            size = SCREEN_SIZES.get(config.DISPLAY_TYPE.upper(), (320, 240))
        self.screen = Screen(config.FONT_BOLD, config.FONT_REG, size[0], size[1])
        self.roster = rm.load_roster(config.ROSTER_FILE)
        self.mode_idx = 0
        self.model = None
        self.beam_enabled = config.BEAM_ENABLED_DEFAULT
        self.sim_beam_blocked = False     # simulator only
        self.message = ""
        self.message_until = 0.0
        self.race_file = None
        self.saved_name = None
        self.buzzer = None                # feedback.Buzzer (or a stand-in in the sim)
        self.shutting_down = False        # True once the power-off combo fired

    # ------------------------------------------------------------ helpers
    def shutdown_combo_ok(self):
        """The power-off combo only works between races (nothing to lose)."""
        return self.model is None or self.model.phase == rm.FINISHED

    def sound(self, name):
        if self.buzzer is not None:
            self.buzzer.play(name)

    def lap_leds(self, now):
        from feedback import lap_led_pattern
        return lap_led_pattern(self.model, now, len(config.PIN_LAP_LEDS))

    @property
    def mode(self):
        return config.RACE_MODES[self.mode_idx]

    def flash(self, text, now):
        self.message = text
        self.message_until = now + MESSAGE_S
        print("[%8.2f] %s" % (now, text))
        sys.stdout.flush()

    def _new_race_file(self):
        if not os.path.isdir(config.RESULTS_DIR):
            os.makedirs(config.RESULTS_DIR)
        n = 1 + len([f for f in os.listdir(config.RESULTS_DIR)
                     if f.startswith("race_") and f.endswith(".csv")])
        stamp = time.strftime("%Y%m%d-%H%M")   # no RTC: may be wrong until NTP
        name = "race_%03d_%s_%s.csv" % (n, self.mode["key"], stamp)
        return os.path.join(config.RESULTS_DIR, name)

    def _save(self, now, status=None):
        if self.model is None or self.race_file is None:
            return
        try:
            self.model.save_csv(self.race_file, now, status)
            self.saved_name = os.path.basename(self.race_file)
        except (IOError, OSError) as err:
            self.flash("SAVE FAILED: %s" % err, now)

    # ------------------------------------------------------------ events
    def _new_model(self):
        return rm.RaceModel(self.mode, self.roster,
                            run_in=config.RUN_IN_LAP,
                            pit_line=config.PIT_FINISH_LINE,
                            finish_at_pit=config.RACE_ENDS_AT_PIT_LINE,
                            alternates=getattr(config, "ALTERNATES", 2))

    def _recent_lap(self, t, source):
        """The last event if it is a LAP from `source` within LAP_MERGE_S."""
        last = self.model.last_event() if self.model else None
        if (last is not None and last[0] == rm.LAP and last[2] == source
                and abs(t - last[1]) <= config.LAP_MERGE_S):
            return last
        return None

    def handle(self, name, t, now=None):
        """Process one input event.  t = when it happened, now = current time."""
        if now is None:
            now = t
        model = self.model

        if model is not None and getattr(model, "time_trial", False):
            self._handle_tt(name, t, now)
            return

        # Race picked but not started yet (after the first START press):
        # START starts the clock, holding START goes back to setup.
        if model is not None and model.phase == rm.SETUP:
            if name == "START":
                model.record(rm.START, t)
                self.race_file = self._new_race_file()
                self._save(now)
                self.flash("Race started", now)
                self.sound("start")
            elif name in ("START_LONG", "START_HOLD", "UNDO"):
                self.model = None
                self.flash("Back to setup", now)
                self.sound("undo")
            elif name == "START_ARMED":
                self.sound("click")
            elif name in ("LAP", "RIDER_OUT", "RIDER_IN"):
                self.flash("Press START to start the race", now)
                self.sound("error")
            return

        if name == "START":
            if model is None and self.mode.get("time_trial"):
                self.model = rm.TimeTrialModel(self.mode, self.roster, t)
                self.race_file = self._new_race_file()
                self._save(now)
                self.flash("Time trial open: RIDER OUT = add rider", now)
                self.sound("start")
            elif model is None and getattr(config, "START_TWICE", True):
                # First press: open the race screen; the clock waits for
                # a second START press.
                self.model = self._new_model()
                self.flash("Press START to go", now)
                self.sound("click")
            elif model is None:
                self.model = self._new_model()
                self.handle("START", t, now)
            elif model.phase == rm.FINISHED:
                self.model = None
                self.race_file = None
                self.flash("Ready for a new race", now)
                self.sound("click")
            else:
                self.flash("Hold START 1.5 s = undo, 5 s = end race", now)
                self.sound("error")

        elif name == "START_ARMED":
            if model is not None:
                self.sound("click")        # "let go now to undo"

        elif name == "START_LONG":
            self.handle("UNDO", t, now)

        elif name == "START_HOLD":
            if model is not None and model.phase in (rm.PIT, rm.RIDING, rm.RETURNING):
                self._save(now, status="ENDED EARLY")
                self.flash("Race ended early - saved", now)
                self.sound("ended")
                self.model = None
                self.race_file = None

        elif name == "LAP":
            if model is None:
                self.mode_idx = (self.mode_idx + 1) % len(config.RACE_MODES)
                self.sound("click")
            elif self._recent_lap(t, "BEAM"):
                # Operator backed up a crossing the beam already caught.
                model.amend_last(source="BEAM+BUTTON")
                self._save(now)
                self.flash("Beam lap confirmed", now)
                self.sound("click")
            elif model.record(rm.LAP, t, "BUTTON"):
                self._after_event(now, rm.LAP)
            elif model.phase == rm.RETURNING and config.LAP_ALSO_RIDER_IN:
                # 3-button layout: after the final lap, LAP = pit finish line.
                if t - model.last_event_time() < config.RIDER_IN_GUARD_S:
                    self.flash("Final lap already counted", now)
                    self.sound("error")
                elif model.record(rm.RIDER_IN, t, "BUTTON"):
                    self._after_event(now, rm.RIDER_IN)
            elif model.phase == rm.RETURNING:
                self.flash("Final lap done - press RIDER IN", now)
                self.sound("error")
            elif model.phase == rm.PIT:
                self.flash("In the pit - press RIDER OUT", now)
                self.sound("error")

        elif name == "RIDER_IN":
            if model is not None:
                if model.record(rm.RIDER_IN, t, "BUTTON"):
                    self._after_event(now, rm.RIDER_IN)
                elif model.phase == rm.RIDING:
                    self.flash("Record the final lap first", now)
                    self.sound("error")
                else:
                    self.sound("error")

        elif name == "RIDER_OUT":
            if model is None:
                self.beam_enabled = not self.beam_enabled
                self.flash("Sensor " + ("ON" if self.beam_enabled else "OFF"), now)
                self.sound("click")
            elif model.record(rm.RIDER_OUT, t, "BUTTON"):
                self._after_event(now, rm.RIDER_OUT)
            elif model.phase in (rm.RIDING, rm.RETURNING):
                self.flash("Hold RIDER OUT %g s = DNF" % config.DNF_HOLD_S, now)
                self.sound("error")
            else:
                self.sound("error")

        elif name == "RIDER_OUT_HOLD":
            # Held mid-leg: the rider crashed / can't finish (DNF).
            leg = model.current_leg() if model is not None else None
            if leg is None:
                return
            if t - leg.out_t < config.DNF_HOLD_S + 0.5:
                return          # still the press that sent this rider out
            alts_before = min(model.dnfs, model.alternates)
            if model.record(rm.DNF, t, "BUTTON"):
                added = min(model.dnfs, model.alternates) > alts_before
                if model.phase == rm.FINISHED:
                    self._save(now, status="FINISHED")
                    self.flash("Rider %d DNF - race over" % leg.position, now)
                else:
                    self._save(now)
                    self.flash("Rider %d DNF - %s" % (
                        leg.position,
                        "alternate added" if added else "no alternates left"), now)
                self.sound("dnf")

        elif name == "BEAM":
            if not self.beam_enabled or model is None:
                return
            if self._recent_lap(t, "BUTTON"):
                # Operator pressed LAP just before the bike broke the beam:
                # keep one lap, with the beam's more precise time.
                model.amend_last(t=t, source="BUTTON+BEAM")
                self._save(now)
                self.flash("Lap time refined by beam", now)
            elif (model.phase == rm.RIDING
                    and t - model.last_event_time() >= config.BEAM_LOCKOUT_S):
                if model.record(rm.LAP, t, "BEAM"):
                    self._after_event(now, rm.LAP, "(beam)")

        elif name == "UNDO":
            if model is not None:
                undone = model.undo()
                if undone:
                    self.flash("Undid " + undone.replace("_", " ").lower(), now)
                    self._save(now)
                    self.sound("undo")
                else:
                    self.flash("Nothing to undo", now)
                    self.sound("error")

    # ------------------------------------------------------------ time trial
    def _handle_tt(self, name, t, now):
        """Buttons in a time-trial session (see race_model.TimeTrialModel)."""
        m = self.model
        run = m.legs[-1] if m.legs else None
        if name == "START":
            if m.phase == rm.FINISHED:
                self.model = None
                self.race_file = None
                self.flash("Ready", now)
                self.sound("click")
            elif m.record(rm.END, t):
                self._save(now, status="FINISHED")
                self.flash("Session saved", now)
                self.sound("finish")
            else:
                self.flash("Finish (or hold RIDER OUT = DNF) first", now)
                self.sound("error")
        elif name == "START_ARMED":
            self.sound("click")
        elif name in ("START_LONG", "UNDO"):
            undone = m.undo()
            if undone:
                self.flash("Undid " + undone.replace("_", " ").lower(), now)
                self._save(now)
                self.sound("undo")
            else:
                self.flash("Nothing to undo", now)
                self.sound("error")
        elif name == "START_HOLD":
            if m.phase == rm.RIDING:
                m.record(rm.DNF, t)
            if m.record(rm.END, t):
                self._save(now, status="FINISHED")
                self.flash("Session ended - saved", now)
                self.sound("ended")
        elif name == "RIDER_OUT":
            if m.phase == rm.TT_IDLE and m.record(rm.RIDER_OUT, t):
                self._save(now)
                self.flash("Rider %d added - RIDER OUT to start" % m.legs[-1].position, now)
                self.sound("click")
            elif m.phase == rm.TT_STAGED and m.record(rm.RIDER_OUT, t):
                self._save(now)
                self.flash("Rider %d started" % m.legs[-1].position, now)
                self.sound("rider_out")
            elif m.phase == rm.RIDING:
                self.flash("Hold RIDER OUT %g s = DNF" % config.DNF_HOLD_S, now)
                self.sound("error")
            else:
                self.sound("error")
        elif name == "RIDER_OUT_HOLD":
            if (m.phase == rm.RIDING and run is not None
                    and t - run.out_t >= config.DNF_HOLD_S + 0.5
                    and m.record(rm.DNF, t)):
                self._save(now)
                self.flash("Rider %d DNF" % run.position, now)
                self.sound("dnf")
        elif name in ("LAP", "BEAM"):
            if name == "BEAM" and not self.beam_enabled:
                return
            other = "BUTTON" if name == "BEAM" else "BEAM"
            if self._recent_lap(t, other):
                m.amend_last(t=t if name == "BEAM" else None, source="BUTTON+BEAM")
                self._save(now)
                return
            if m.phase != rm.RIDING:
                if name == "LAP":
                    self.flash("RIDER OUT = add / start a rider", now)
                    self.sound("error")
                return
            if name == "BEAM" and t - m.last_event_time() < config.BEAM_LOCKOUT_S:
                return
            if m.record(rm.LAP, t, "BUTTON" if name == "LAP" else "BEAM"):
                run = m.legs[-1]                    # replay made fresh objects
                self._save(now)
                if m.phase == rm.TT_IDLE:
                    rank = m.ranks().get(run.position)
                    self.flash("Rider %d: %s  (P%s)" % (run.position,
                               rm.fmt_time(run.leg_time(now)), rank), now)
                    self.sound("leg_done")
                else:
                    self.flash("Lap %d: %s" % (len(run.lap_times),
                               rm.fmt_time(run.lap_times[-1])), now)
                    self.sound("lap")

    def _after_event(self, now, kind, suffix=""):
        """Save results and show what just happened."""
        model = self.model
        leg = model.legs[-1] if model.legs else None
        if model.phase == rm.FINISHED:
            self.sound("finish")
        elif kind == rm.RIDER_OUT:
            self.sound("rider_out")
        elif model.phase == rm.PIT:
            self.sound("leg_done")
        elif model.phase == rm.RETURNING:
            self.sound("final_lap")
        else:
            self.sound("lap")
        if model.phase == rm.FINISHED:
            self._save(now, status="FINISHED")
            text = "FINISHED " + rm.fmt_time(model.race_clock(now))
        else:
            self._save(now)
            if kind == rm.RIDER_OUT:
                text = "Rider %d out" % leg.position
            elif model.phase == rm.PIT:
                text = "Leg %d: %s" % (leg.position, rm.fmt_time(leg.leg_time(now)))
            elif model.phase == rm.RETURNING:
                text = "Last lap %s - to pit" % rm.fmt_time(leg.lap_times[-1])
            elif not leg.lap_times:
                text = "Run-in: %s" % rm.fmt_time(leg.run_in_time)
            else:
                text = "Lap %d: %s" % (len(leg.lap_times), rm.fmt_time(leg.lap_times[-1]))
        self.flash((text + " " + suffix).strip(), now)

    def drain(self, timeout):
        """Handle every queued event; wait up to `timeout` for the first."""
        try:
            name, t = self.events.get(timeout=timeout)
        except queue.Empty:
            return
        self.handle(name, t, time.monotonic())
        while True:
            try:
                name, t = self.events.get_nowait()
            except queue.Empty:
                return
            self.handle(name, t, time.monotonic())

    # ------------------------------------------------------------ drawing
    def ui_state(self, now):
        stype = config.SENSOR_TYPE.upper()
        if self.monitor is not None:
            held = self.monitor.held_for("START", now)
        else:
            held = 0.0
        if stype == "NONE":
            sensor_state = "none"
        elif not self.beam_enabled:
            sensor_state = "off"
        elif self.gate is not None:
            sensor_state = self.gate.status()
        elif self.monitor is not None:
            sensor_state = "blocked" if self.monitor.is_active("BEAM") else "ready"
        else:
            sensor_state = "blocked" if self.sim_beam_blocked else "ready"
        in_race = self.model is not None and self.model.phase in (rm.PIT, rm.RIDING,
                                                                  rm.RETURNING)
        can_undo = self.model is not None and len(self.model.events) > 1
        hold_frac, hold_text = 0.0, ""
        if held > 0.3 and (in_race or can_undo):
            hold_frac = held / config.HOLD_S if in_race else held / config.UNDO_HOLD_S
            if held < config.UNDO_HOLD_S:
                hold_text = "hold = undo"
            elif in_race and held < config.HOLD_S:
                hold_text = "let go = UNDO"
            elif in_race:
                hold_text = "race ended"
            else:
                hold_text = "let go = UNDO"
        return {
            "mode": self.mode,
            "shutdown": self.shutting_down,
            "roster": self.roster.get(self.mode["key"], {}),
            "alternates": getattr(config, "ALTERNATES", 2),
            "team": getattr(config, "TEAM_NAME", "Brown College Bike Team"),
            "beam_enabled": self.beam_enabled,
            "sensor_name": "GATE" if stype == "LIGHT_GATE" else "BEAM",
            "sensor_state": sensor_state,
            "message": self.message if now < self.message_until else "",
            "hold_frac": hold_frac,
            "hold_text": hold_text,
            "lap_rider_in": config.LAP_ALSO_RIDER_IN,
            "saved_name": self.saved_name,
            "run_in": config.RUN_IN_LAP,
            "pit_line": config.PIT_FINISH_LINE,
        }

    def frame(self, now):
        return self.screen.render(self.model, self.ui_state(now), now)

    def seg_text(self, now):
        """What the 7-segment pit timer shows (4 digits)."""
        from i2c_devices import seg_time_text
        m = self.model
        if m is None or m.phase == rm.SETUP:
            return "----"
        tt = getattr(m, "time_trial", False)
        if m.phase == rm.FINISHED:
            if tt:
                best = m.best()
                return seg_time_text(best.leg_time(now)) if best else "----"
            return seg_time_text(m.race_clock(now))
        if m.phase in (rm.RIDING, rm.RETURNING):
            if getattr(config, "SEVEN_SEG_SHOWS", "LEG") == "LAP":
                return seg_time_text(m.current_interval(now))
            return seg_time_text(m.current_leg().leg_time(now))   # rider's leg so far
        if tt:                                    # between time-trial riders
            run = m.legs[-1] if m.legs else None
            if run is not None and run.end_t is not None and not run.dnf:
                return seg_time_text(run.leg_time(now))
            return "----"
        return seg_time_text(m.current_interval(now))          # pit / opening chug

    def status_line(self, now):
        """One-line text version of the screen (for --no-display mode)."""
        m = self.model
        if m is None:
            if self.mode.get("time_trial"):
                return "SETUP  %s (%d laps per rider)" % (self.mode["label"], self.mode["laps"])
            return "SETUP  %s (%d riders x %d laps)  sensor %s" % (
                self.mode["label"], self.mode["riders"], self.mode["laps"],
                "ON" if self.beam_enabled else "OFF")
        if m.phase == rm.SETUP:
            return "READY  %s - press START to go" % self.mode["label"]
        if getattr(m, "time_trial", False):
            run = m.legs[-1] if m.legs else None
            if m.phase == rm.RIDING:
                return "TIME TRIAL  RIDER %d  LAP %d/%d  %s  total %s" % (
                    run.position, len(run.lap_times) + 1, m.mode["laps"],
                    rm.fmt_time(m.current_interval(now)), rm.fmt_time(run.leg_time(now)))
            if m.phase == rm.TT_STAGED:
                return "TIME TRIAL  rider %d ready - RIDER OUT to start" % run.position
            if m.phase == rm.FINISHED:
                return "TIME TRIAL  saved, %d riders" % len(m.legs)
            return "TIME TRIAL  RIDER OUT = add rider, START = save + end"
        clock = rm.fmt_time(m.race_clock(now))
        cur = rm.fmt_time(m.current_interval(now))
        if m.phase == rm.PIT:
            pit = m.current_pit()
            what = "OPENING CHUG" if pit.index == 0 else "PIT %d" % pit.index
            return "RACE %s  %s  %s  next out: rider %d" % (clock, what, cur, pit.index + 1)
        if m.phase in (rm.RIDING, rm.RETURNING):
            leg = m.current_leg()
            if m.phase == rm.RETURNING:
                where = "TO PIT"
            elif m.in_run_in():
                where = "RUN-IN"
            else:
                where = "LAP %d/%d" % (len(leg.lap_times) + 1, m.mode["laps"])
            return "RACE %s  RIDER %d/%d  %s  %s" % (clock, leg.position, m.mode["riders"],
                                                     where, cur)
        return "FINISHED %s" % clock


# ========================================================================
# Hardware (PocketBeagle)
# ========================================================================
def run_hardware(no_display=False):
    """Run on the PocketBeagle.

    no_display=True: buttons, beam, timing and CSV all work, but instead of
    the TFT the screen is printed as a text line once a second (and saved to
    /tmp/pit_screen.png).  Lets you test everything before the screen arrives.
    """
    from inputs import InputMonitor, make_gpio_backend

    gpio = make_gpio_backend()
    tft = None
    if no_display:
        print("GPIO: %s   (no display: status prints below)" % gpio.name)
    else:
        from ili9341 import SpiPort, make_display
        spi = SpiPort(config.SPI_CANDIDATES, config.SPI_HZ)
        print("GPIO: %s   SPI: %s via %s   display: %s"
              % (gpio.name, spi.path, spi.backend, config.DISPLAY_TYPE))
        tft = make_display(config.DISPLAY_TYPE, spi, gpio, config.PIN_TFT_DC,
                           config.PIN_TFT_RST, rotation=config.TFT_ROTATION,
                           bgr=config.TFT_BGR)

    app = PitConsoleApp(size=(tft.width, tft.height) if tft else None)
    mon = InputMonitor(gpio, app.events, config.POLL_INTERVAL_S)
    mon.add("LAP", config.PIN_LAP, config.DEBOUNCE_S)
    mon.add("RIDER_OUT", config.PIN_RIDER_OUT, config.DEBOUNCE_S,
            hold_s=config.DNF_HOLD_S)          # hold mid-leg = DNF
    if config.PIT_FINISH_LINE:
        mon.add("RIDER_IN", config.PIN_RIDER_IN, config.DEBOUNCE_S)
    mon.add("START", config.PIN_START, config.DEBOUNCE_S, hold_s=config.HOLD_S,
            long_s=config.UNDO_HOLD_S)
    mon.add("UNDO", config.PIN_UNDO, config.DEBOUNCE_S)
    stype = config.SENSOR_TYPE.upper()
    if stype == "GPIO":
        mon.add("BEAM", config.PIN_BEAM, config.BEAM_DEBOUNCE_S)
    app.monitor = mon

    gate = None
    if stype == "LIGHT_GATE":
        from i2c_devices import LightGate
        gate = LightGate(app.events, config.I2C_BUSES, sample_s=config.GATE_SAMPLE_S,
                         drop_ratio=config.GATE_DROP_RATIO, min_lux=config.GATE_MIN_LUX)
        app.gate = gate
        gate.start()

    leds = None
    if config.LAP_LEDS_ENABLED:
        from feedback import LapLeds
        try:
            leds = LapLeds(gpio, config.PIN_LAP_LEDS)
        except (IOError, OSError, RuntimeError) as err:
            print("Lap LEDs disabled: %s" % err)
    from feedback import make_buzzer
    app.buzzer = make_buzzer(config.BUZZER_TYPE, gpio, config.PIN_BUZZER,
                             enabled=config.BUZZER_ENABLED,
                             volume=getattr(config, "BUZZER_VOLUME", 100))
    print("Buzzer: %s" % app.buzzer.name)

    seg = None
    if config.SEVEN_SEG_ENABLED:
        from i2c_devices import SEG_ADDR, SevenSegment, find_device
        bus = find_device(SEG_ADDR, config.I2C_BUSES, lambda d: d.write([0x21]))
        if bus is None:
            print("7-segment display not found (continuing without it)")
        else:
            seg = SevenSegment(bus, brightness=config.SEVEN_SEG_BRIGHTNESS,
                               flip=getattr(config, "SEVEN_SEG_FLIP", False))
            print("7-segment display on /dev/i2c-%d" % bus)

    running = {"on": True}

    def stop(_sig, _frm):
        running["on"] = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    mon.start()
    period = 1.0 / config.RENDER_HZ if tft else 0.25
    last_print = 0.0
    next_frame = time.monotonic()
    print("Pit Console running.")
    sys.stdout.flush()
    power_off = False
    try:
        while running["on"]:
            app.drain(max(0.0, next_frame - time.monotonic()))
            now = time.monotonic()
            # Power-off combo: hold START + RIDER OUT together (setup / results)
            if (getattr(config, "SHUTDOWN_COMBO", False) and app.shutdown_combo_ok()
                    and mon.held_for("START", now) >= config.SHUTDOWN_HOLD_S
                    and mon.held_for("RIDER_OUT", now) >= config.SHUTDOWN_HOLD_S):
                app.shutting_down = True
                print("Power-off combo: shutting down.")
                app.sound("ended")
                if seg is not None:
                    try:
                        seg.show("OFF ")
                    except (IOError, OSError):
                        pass
                if tft:
                    tft.show(app.frame(now))
                time.sleep(0.6)
                power_off = True
                break
            if now >= next_frame:
                if leds is not None:
                    try:
                        leds.show(app.lap_leds(now))
                    except (IOError, OSError):
                        pass
                if seg is not None:
                    try:
                        seg.show(app.seg_text(now))
                    except (IOError, OSError):
                        pass
                if tft:
                    tft.show(app.frame(now))
                elif now - last_print >= 1.0:
                    last_print = now
                    ui = app.ui_state(now)
                    msg = ui["message"]
                    lights = "".join("*" if on else "." for on in app.lap_leds(now))
                    print(app.status_line(now) + "   LEDs[%s]  [%s %s]" % (lights, ui["sensor_name"], ui["sensor_state"])
                          + (("   | " + msg) if msg else ""))
                    sys.stdout.flush()
                    try:
                        app.frame(now).save("/tmp/pit_screen.png")
                    except (IOError, OSError):
                        pass
                next_frame = now + period
    finally:
        mon.stop()
        if leds is not None:
            leds.off()
        app.buzzer.close()
        if gate is not None:
            gate.stop()
        if seg is not None:
            try:
                seg.close()
            except (IOError, OSError):
                pass
        if app.model is not None and app.model.phase != rm.FINISHED:
            app._save(time.monotonic(), status="STOPPED")
        if tft and not power_off:
            tft.fill((0, 0, 0))       # (after power-off the message stays up)
        print("Pit Console stopped.")
    if power_off:
        sys.stdout.flush()
        power_down()
        sys.exit(3)                   # tells ./run not to restart the console


def power_down():
    """Shut the board down.  Full paths: started from cron at boot, PATH has
    no /sbin, so a bare "shutdown" is not found."""
    for cmd in (["/sbin/shutdown", "-h", "now"], ["/bin/systemctl", "poweroff"],
                ["/usr/sbin/shutdown", "-h", "now"], ["shutdown", "-h", "now"]):
        try:
            if subprocess.call(cmd) == 0:
                print("Power off: %s" % " ".join(cmd))
                return True
        except OSError:
            continue
    print("Power off FAILED: no shutdown command worked")
    return False


# ========================================================================
# Laptop simulator (tkinter window, keyboard = buttons)
# ========================================================================
SIM_KEYS = """Keys:  L / Space = LAP (and RIDER IN after the final lap)   I = RIDER IN
       R / Enter = RIDER OUT    S = START    U = UNDO (= long-press START)
       A = very long START hold (end race)    D = hold RIDER OUT (DNF)
       B = beam break    X = toggle beam blocked    Q = quit"""


def run_sim(scale=2):
    import tkinter as tk
    from PIL import ImageTk

    class SimBuzzer(object):
        def play(self, sound):
            print("  (buzzer: %s)" % sound)
            sys.stdout.flush()

    app = PitConsoleApp()
    app.buzzer = SimBuzzer()
    root = tk.Tk()
    root.title("Pit Console simulator")
    label = tk.Label(root)
    label.pack()
    n_leds = len(config.PIN_LAP_LEDS)
    leds = tk.Canvas(root, width=40 * n_leds + 120, height=36, highlightthickness=0)
    leds.pack()
    leds.create_text(4, 18, text="Lap LEDs", anchor="w", font=("Helvetica", 11))
    dots = [leds.create_oval(100 + 40 * i, 6, 124 + 40 * i, 30, fill="#400", outline="#222")
            for i in range(n_leds)]
    tk.Label(root, text=SIM_KEYS, justify="left", font=("Courier", 10)).pack(padx=8, pady=6)

    keymap = {"l": "LAP", "space": "LAP", "r": "RIDER_OUT", "return": "RIDER_OUT",
              "i": "RIDER_IN",
              "s": "START", "a": "START_HOLD", "u": "UNDO", "b": "BEAM",
              "d": "RIDER_OUT_HOLD"}

    def on_key(event):
        key = event.keysym.lower()
        now = time.monotonic()
        if key == "q":
            root.destroy()
        elif key == "x":
            app.sim_beam_blocked = not app.sim_beam_blocked
        elif key in keymap:
            app.handle(keymap[key], now, now)

    root.bind("<KeyPress>", on_key)
    state = {}

    def tick():
        img = app.frame(time.monotonic())
        img = img.resize((img.width * scale, img.height * scale))
        state["photo"] = ImageTk.PhotoImage(img)
        label.configure(image=state["photo"])
        for dot, on in zip(dots, app.lap_leds(time.monotonic())):
            leds.itemconfigure(dot, fill="#f22" if on else "#400")
        root.after(100, tick)

    tick()
    root.mainloop()


# ========================================================================
# Demo: scripted race that saves screenshots (for docs / Hackster)
# ========================================================================
def run_demo(out_dir):
    import shutil
    import tempfile
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    tmp_results = tempfile.mkdtemp()
    config.RESULTS_DIR = tmp_results          # keep demo races out of results/
    app = PitConsoleApp()
    t = 1000.0

    def shot(name, now):
        app.frame(now).save(os.path.join(out_dir, name))

    shot("1_setup.png", t)
    app.handle("START", t)
    shot("2_opening_chug.png", t + 7.4)
    run_in = config.RUN_IN_LAP
    pit_line = config.PIT_FINISH_LINE
    for rider in range(1, 9):
        if rider > 1:
            t += 10.2 + rider * 0.3                # chug / hand-off
        else:
            t += 8.1
        app.handle("RIDER_OUT", t)
        if run_in:
            t += 24.0 + rider * 0.2                # pit start line -> track line
            app.handle("LAP", t)
        for lap in range(3):
            t += 78.0 + rider + lap * 1.1
            if rider == 1 and lap == 2:
                shot("3_riding.png", t - 15.6)
                app.handle("BEAM", t)              # beam catches the crossing...
                app.handle("LAP", t + 0.6)         # ...operator's backup press merges
            else:
                app.handle("LAP", t)
        if pit_line and rider < 8:
            if rider == 1:
                shot("4_to_pit.png", t + 6.2)
            t += 14.0 + rider * 0.1                # track line -> pit finish line
            app.handle("RIDER_IN", t)
            if rider == 1:
                shot("5_pit.png", t + 9.7)
    shot("6_finished.png", t + 1)
    shutil.copy(app.race_file, os.path.join(out_dir, "example_results.csv"))
    shutil.rmtree(tmp_results)
    print("Saved screenshots to %s" % out_dir)


def main():
    parser = argparse.ArgumentParser(description="Beer Bike Pit Console")
    parser.add_argument("--sim", action="store_true", help="laptop simulator window")
    parser.add_argument("--demo", metavar="DIR", help="save example screenshots to DIR")
    parser.add_argument("--screen", choices=sorted(SCREEN_SIZES),
                        help="override DISPLAY_TYPE from config.py")
    parser.add_argument("--no-display", action="store_true",
                        help="PocketBeagle without the TFT: print the screen as text")
    args = parser.parse_args()
    if args.screen:
        config.DISPLAY_TYPE = args.screen
    if args.demo:
        run_demo(args.demo)
    elif args.sim:
        run_sim()
    else:
        run_hardware(no_display=args.no_display)


if __name__ == "__main__":
    main()
