"""
--------------------------------------------------------------------------
Beer Bike Pit Console - race timing model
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


Pure-Python timing logic.  No hardware imports, so it runs (and is unit
tested) on any computer.

Beer Bike course model
----------------------
    pit start line  --RIDER_OUT-->  [run-in]  --LAP x N at the TRACK finish
    line-->  [pit entry]  --RIDER_IN at the PIT finish line-->  pit / chug
    --RIDER_OUT-->  next rider ...

The race is stored ONLY as a list of timestamped events:

    START      race clock starts; the opening chug ("pit 0") begins
    RIDER_OUT  rider crosses the pit start line: closes the pit, starts the leg
    LAP        rider crosses the TRACK finish line (button or IR beam)
    RIDER_IN   rider crosses the PIT finish line: closes the leg, starts the
               next pit

Everything shown on screen (phase, rider, lap, splits, pit times) is rebuilt
by replaying that list.  That makes UNDO trivial and exact: drop the last
event and replay.  The race clock is never reset by an undo, and the code
never invents a split for a missed crossing.

Options (set from config.py):
    run_in        the first track-line crossing after leaving the pit is a
                  "run-in", not a counted lap
    pit_line      legs end at a separate pit finish line (RIDER_IN).  If
                  False, the last lap itself ends the leg and opens the pit.
    finish_at_pit the LAST rider's leg (and the race) ends at the pit line
                  instead of on the track line

Phases:
    SETUP      no race yet
    PIT        a chug / transition is running (pit 0 = opening chug)
    RIDING     a rider is on the track (run-in or counted laps)
    RETURNING  final lap done, rider heading to the pit finish line
    FINISHED   race over
--------------------------------------------------------------------------
"""
import csv
import os
import time

SETUP, PIT, RIDING, RETURNING, FINISHED = "SETUP", "PIT", "RIDING", "RETURNING", "FINISHED"
START, LAP, RIDER_OUT, RIDER_IN = "START", "LAP", "RIDER_OUT", "RIDER_IN"
DNF = "DNF"     # rider crashed / did not finish: leg ends, an alternate is added


def load_roster(path):
    """Read roster.csv  ->  {mode_key: {position: name}}.

    File format (header required):   mode,position,name
    Missing file or missing names are fine; defaults are "Rider N".
    """
    roster = {}
    if not os.path.exists(path):
        return roster
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            try:
                mode = row["mode"].strip().upper()
                pos = int(row["position"])
                name = row["name"].strip()
            except (KeyError, ValueError, AttributeError):
                continue
            if name:
                roster.setdefault(mode, {})[pos] = name
    return roster


class RiderLeg(object):
    """One rider's leg: pit start line -> laps -> pit finish line."""

    def __init__(self, position, name, out_t):
        self.position = position      # 1-based
        self.name = name
        self.out_t = out_t
        self.run_in_time = None       # pit start line -> first track crossing
        self.run_in_end_t = None
        self.lap_times = []           # seconds per counted lap
        self.lap_end_t = []           # absolute timestamps
        self.last_lap_t = None        # final track crossing
        self.end_t = None             # leg end (pit line, or final lap)
        self.dnf = False              # True = did not finish (alternate added)
        self.dnf_lap_time = None      # time on the unfinished lap up to the DNF

    def leg_time(self, now):
        end = self.end_t if self.end_t is not None else now
        return end - self.out_t

    def pit_entry_time(self):
        """Final track crossing -> pit finish line (None if not applicable)."""
        if self.last_lap_t is None or self.end_t is None or self.end_t == self.last_lap_t:
            return None
        return self.end_t - self.last_lap_t


class Pit(object):
    """One chug / transition interval.  index 0 = opening chug."""

    def __init__(self, index, start_t):
        self.index = index
        self.start_t = start_t
        self.end_t = None

    def duration(self, now):
        end = self.end_t if self.end_t is not None else now
        return end - self.start_t


class RaceModel(object):
    """Timing state machine for one race."""

    def __init__(self, mode, roster=None, run_in=False, pit_line=False,
                 finish_at_pit=False, alternates=2):
        """mode: dict with key, label, riders, laps  (see config.RACE_MODES)

        alternates: extra riders on the roster (Beer Bike allows riders + 2).
        Each DNF adds the next alternate to the end of the race.
        """
        self.mode = mode
        self.alternates = alternates
        self.run_in = run_in
        self.pit_line = pit_line
        self.finish_at_pit = finish_at_pit
        self.roster = (roster or {}).get(mode["key"], {})
        self.events = []              # list of (kind, t, source)
        self._replay()

    # ------------------------------------------------------------ helpers
    def rider_name(self, position):
        return self.roster.get(position, "Rider {0}".format(position))

    def total_legs(self):
        """Riders in this race so far: the normal riders + alternates added by DNFs."""
        return self.mode["riders"] + min(self.dnfs, self.alternates)

    def is_alternate(self, position):
        return position > self.mode["riders"]

    def is_last_rider(self, leg):
        return leg.position >= self.total_legs()

    def _close_leg(self, leg, t):
        leg.end_t = t
        if self.is_last_rider(leg):
            self.finish_t = t
            self.phase = FINISHED
        else:
            self.pits.append(Pit(leg.position, t))
            self.phase = PIT

    def _replay(self):
        """Rebuild all derived state from self.events."""
        self.phase = SETUP
        self.race_start = None
        self.finish_t = None
        self.legs = []
        self.pits = []
        self.lap_start = None
        self.dnfs = 0
        n_laps = self.mode["laps"]

        for kind, t, _src in self.events:
            if kind == START:
                self.race_start = t
                self.pits.append(Pit(0, t))
                self.phase = PIT

            elif kind == RIDER_OUT:
                pit = self.pits[-1]
                pit.end_t = t
                pos = pit.index + 1
                self.legs.append(RiderLeg(pos, self.rider_name(pos), t))
                self.lap_start = t
                self.phase = RIDING

            elif kind == LAP:
                leg = self.legs[-1]
                if self.run_in and leg.run_in_time is None:
                    leg.run_in_time = t - self.lap_start
                    leg.run_in_end_t = t
                    self.lap_start = t
                    continue
                leg.lap_times.append(t - self.lap_start)
                leg.lap_end_t.append(t)
                self.lap_start = t
                if len(leg.lap_times) >= n_laps:
                    leg.last_lap_t = t
                    use_pit_line = self.pit_line and (
                        self.finish_at_pit or not self.is_last_rider(leg))
                    if use_pit_line:
                        self.phase = RETURNING
                    else:
                        self._close_leg(leg, t)

            elif kind == RIDER_IN:
                self._close_leg(self.legs[-1], t)

            elif kind == DNF:
                leg = self.legs[-1]
                leg.dnf = True
                if self.phase == RIDING and len(leg.lap_times) < n_laps:
                    leg.dnf_lap_time = t - self.lap_start
                self.dnfs += 1          # adds an alternate (if any are left)
                self._close_leg(leg, t)

    def can(self, kind):
        """Is this event legal right now?"""
        if kind == START:
            return self.phase == SETUP
        if kind == RIDER_OUT:
            return self.phase == PIT
        if kind == LAP:
            return self.phase == RIDING
        if kind == RIDER_IN:
            return self.phase == RETURNING
        if kind == DNF:
            return self.phase in (RIDING, RETURNING)
        return False

    # ------------------------------------------------------------ actions
    def record(self, kind, t=None, source="BUTTON"):
        """Add an event if it is legal.  Returns True if accepted."""
        if t is None:
            t = time.monotonic()
        if not self.can(kind):
            return False
        # Never allow time to run backwards (e.g. a late queued event).
        if self.events and t < self.events[-1][1]:
            t = self.events[-1][1]
        self.events.append((kind, t, source))
        self._replay()
        return True

    def amend_last(self, t=None, source=None):
        """Change the time and/or source of the most recent event.

        Used when the IR beam and the LAP button both catch the same
        crossing: the two are merged into one event (beam time preferred).
        """
        if not self.events:
            return False
        kind, old_t, old_src = self.events[-1]
        if t is not None and len(self.events) > 1:
            t = max(t, self.events[-2][1])
        self.events[-1] = (kind, old_t if t is None else t, source or old_src)
        self._replay()
        return True

    def undo(self):
        """Remove the last event (but never the START).

        Returns the kind of event undone, or None.
        Aborting a race is a separate, deliberate action (hold START).
        """
        if len(self.events) <= 1:
            return None
        kind, _t, _src = self.events.pop()
        self._replay()
        return kind

    # ------------------------------------------------------------ queries
    def last_event(self):
        return self.events[-1] if self.events else None

    def last_event_time(self):
        return self.events[-1][1] if self.events else None

    def race_clock(self, now):
        if self.race_start is None:
            return 0.0
        end = self.finish_t if self.finish_t is not None else now
        return end - self.race_start

    def current_leg(self):
        if self.legs and self.phase in (RIDING, RETURNING):
            return self.legs[-1]
        return None

    def in_run_in(self):
        """True while the current rider has not yet reached the track line."""
        leg = self.current_leg()
        return bool(self.run_in and self.phase == RIDING and leg is not None
                    and leg.run_in_time is None)

    def current_pit(self):
        return self.pits[-1] if (self.pits and self.phase == PIT) else None

    def current_interval(self, now):
        """Time in the current run-in/lap, pit entry, or pit."""
        if self.phase == RIDING:
            return now - self.lap_start
        if self.phase == RETURNING:
            return now - self.legs[-1].last_lap_t
        if self.phase == PIT:
            return self.pits[-1].duration(now)
        return 0.0

    def last_completed_lap(self):
        """(rider position, lap number, seconds) of the most recent lap."""
        for leg in reversed(self.legs):
            if leg.lap_times:
                return leg.position, len(leg.lap_times), leg.lap_times[-1]
        return None

    def completed_pits(self):
        return [p for p in self.pits if p.end_t is not None]

    # ------------------------------------------------------------ output
    def _row(self, segment, leg_or_pos, lap, duration, clock_t, source=""):
        pos = leg_or_pos if isinstance(leg_or_pos, int) else leg_or_pos.position
        return {
            "segment": segment,
            "rider_pos": pos,
            "rider_name": self.rider_name(pos),
            "lap": lap,
            "duration_s": "" if duration is None else "%.3f" % duration,
            "race_clock_s": "" if clock_t is None else "%.3f" % (clock_t - self.race_start),
            "source": source,
        }

    def results_rows(self, now=None):
        """Rows for the results CSV, in race order."""
        if now is None:
            now = time.monotonic()
        rows = []
        legs_by_pos = dict((leg.position, leg) for leg in self.legs)
        for pit in self.pits:
            done = pit.end_t is not None
            rows.append(self._row("PIT" if pit.index > 0 else "OPENING_CHUG",
                                  pit.index + 1, "",
                                  pit.duration(now) if done else None,
                                  pit.end_t if done else None))
            leg = legs_by_pos.get(pit.index + 1)
            if leg is None:
                continue
            if leg.run_in_time is not None:
                rows.append(self._row("RUN_IN", leg, "", leg.run_in_time, leg.run_in_end_t,
                                      self._source_at(LAP, leg.run_in_end_t)))
            for i, lap_t in enumerate(leg.lap_times):
                rows.append(self._row("LAP", leg, i + 1, lap_t, leg.lap_end_t[i],
                                      self._source_at(LAP, leg.lap_end_t[i])))
            if leg.pit_entry_time() is not None:
                rows.append(self._row("PIT_ENTRY", leg, "", leg.pit_entry_time(), leg.end_t,
                                      self._source_at(RIDER_IN, leg.end_t)))
            if leg.dnf_lap_time is not None:
                rows.append(self._row("LAP", leg, len(leg.lap_times) + 1, leg.dnf_lap_time,
                                      leg.end_t, "DNF"))
            if leg.end_t is not None:
                rows.append(self._row("LEG", leg, "", leg.leg_time(now), leg.end_t,
                                      "DNF" if leg.dnf else ""))
        if self.phase == FINISHED:
            rows.append({"segment": "TOTAL", "rider_pos": "", "rider_name": "", "lap": "",
                         "duration_s": "%.3f" % self.race_clock(now),
                         "race_clock_s": "%.3f" % self.race_clock(now), "source": ""})
        return rows

    def _source_at(self, kind, t):
        for k, et, src in self.events:
            if k == kind and et == t:
                return src
        return ""

    def save_csv(self, path, now=None, status=None):
        """Write the results CSV (atomic: write temp file, then rename)."""
        fields = ["segment", "rider_pos", "rider_name", "lap",
                  "duration_s", "race_clock_s", "source"]
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            os.makedirs(directory)
        tmp = path + ".tmp"
        with open(tmp, "w", newline="") as f:
            f.write("# Beer Bike Pit Console results - %s race, %d riders x %d laps"
                    % (self.mode["label"], self.mode["riders"], self.mode["laps"]))
            if self.dnfs:
                f.write(", %d DNF (%d alternate%s used)" % (
                    self.dnfs, min(self.dnfs, self.alternates),
                    "" if min(self.dnfs, self.alternates) == 1 else "s"))
            f.write("\n")
            f.write("# status: %s\n" % (status or self.phase))
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for row in self.results_rows(now):
                writer.writerow(row)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return path


DECIMALS = 2     # digits after the seconds: 2 = hundredths (1:02.35)


def fmt_time(seconds, tenths=True):
    """Format seconds as M:SS.hh (or H:MM:SS.hh past an hour).

    tenths=False drops the fraction.  The number of decimals is DECIMALS.
    """
    if seconds is None:
        return "--:--"
    if seconds < 0:
        seconds = 0.0
    scale = 10 ** DECIMALS
    total = int(seconds * scale + 1e-6)       # epsilon guards float error
    frac = total % scale
    whole = total // scale
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    if h:
        base = "%d:%02d:%02d" % (h, m, s)
    else:
        base = "%d:%02d" % (m, s)
    if not tenths or DECIMALS == 0:
        return base
    return base + ".%0*d" % (DECIMALS, frac)


# ==========================================================================
# Time trial: riders go one at a time, each against the clock.
#   RIDER OUT (idle)   -> adds the next rider to the scoreboard (STAGED)
#   RIDER OUT (staged) -> that rider starts (clock runs)
#   LAP x laps         -> the final LAP ends that rider's run (back to idle)
#   hold RIDER OUT     -> DNF mid-run
#   START (idle)       -> saves and ends the session
# ==========================================================================
TT_IDLE, TT_STAGED = "TT_IDLE", "TT_STAGED"
SESSION, ADD, END = "SESSION", "ADD", "END"


class TTRun(RiderLeg):
    """One rider's time-trial run.  out_t is None until they start."""

    def leg_time(self, now):
        if self.out_t is None:
            return None
        return RiderLeg.leg_time(self, now)


class TimeTrialModel(object):
    """Same interface as RaceModel where the screens and app need it."""

    time_trial = True
    pit_line = False
    finish_at_pit = False
    alternates = 0

    def __init__(self, mode, roster=None, t=None):
        self.mode = mode
        self.roster = (roster or {}).get(mode["key"], {})
        self.events = []
        self.record(SESSION, t)

    # ------------------------------------------------------------ helpers
    def rider_name(self, position):
        return self.roster.get(position, "Rider {0}".format(position))

    def is_alternate(self, position):
        return False

    def is_last_rider(self, leg):
        return False

    def total_legs(self):
        return len(self.legs)

    def _replay(self):
        self.phase = SETUP
        self.legs = []
        self.pits = []
        self.dnfs = 0
        self.lap_start = None
        self.session_start = None
        self.finish_t = None
        n_laps = self.mode["laps"]
        for kind, t, _src in self.events:
            if kind == SESSION:
                self.session_start = t
                self.phase = TT_IDLE
            elif kind == ADD:
                pos = len(self.legs) + 1
                self.legs.append(TTRun(pos, self.rider_name(pos), None))
                self.phase = TT_STAGED
            elif kind == RIDER_OUT:
                run = self.legs[-1]
                run.out_t = t
                self.lap_start = t
                self.phase = RIDING
            elif kind == LAP:
                run = self.legs[-1]
                run.lap_times.append(t - self.lap_start)
                run.lap_end_t.append(t)
                self.lap_start = t
                if len(run.lap_times) >= n_laps:
                    run.last_lap_t = t
                    run.end_t = t
                    self.phase = TT_IDLE
            elif kind == DNF:
                run = self.legs[-1]
                run.dnf = True
                if len(run.lap_times) < n_laps:
                    run.dnf_lap_time = t - self.lap_start
                run.end_t = t
                self.dnfs += 1
                self.phase = TT_IDLE
            elif kind == END:
                if self.legs and self.legs[-1].out_t is None:
                    self.legs.pop()             # staged but never started
                self.finish_t = t
                self.phase = FINISHED

    def can(self, kind):
        if kind == SESSION:
            return not self.events
        if kind == RIDER_OUT:
            return self.phase in (TT_IDLE, TT_STAGED)
        if kind in (LAP, DNF):
            return self.phase == RIDING
        if kind == END:
            return self.phase in (TT_IDLE, TT_STAGED)
        return False

    # ------------------------------------------------------------ actions
    def record(self, kind, t=None, source="BUTTON"):
        """RIDER_OUT means 'add a rider' when idle and 'start' when staged."""
        if t is None:
            t = time.monotonic()
        if not self.can(kind):
            return False
        if kind == RIDER_OUT and self.phase == TT_IDLE:
            kind = ADD
        if self.events and t < self.events[-1][1]:
            t = self.events[-1][1]
        self.events.append((kind, t, source))
        self._replay()
        return True

    def amend_last(self, t=None, source=None):
        if not self.events:
            return False
        kind, old_t, old_src = self.events[-1]
        if t is not None and len(self.events) > 1:
            t = max(t, self.events[-2][1])
        self.events[-1] = (kind, old_t if t is None else t, source or old_src)
        self._replay()
        return True

    def undo(self):
        """Remove the last event (never the session start)."""
        if len(self.events) <= 1:
            return None
        kind, _t, _src = self.events.pop()
        self._replay()
        return {ADD: "ADD RIDER", END: "END SESSION"}.get(kind, kind)

    # ------------------------------------------------------------ queries
    def last_event(self):
        return self.events[-1] if self.events else None

    def last_event_time(self):
        return self.events[-1][1] if self.events else None

    def race_clock(self, now):
        """Current rider's total time (what the header shows)."""
        run = self.current_leg()
        return run.leg_time(now) if run is not None else 0.0

    def current_leg(self):
        if self.legs and self.phase == RIDING:
            return self.legs[-1]
        return None

    def staged_leg(self):
        if self.legs and self.phase == TT_STAGED:
            return self.legs[-1]
        return None

    def in_run_in(self):
        return False

    def current_pit(self):
        return None

    def current_interval(self, now):
        if self.phase == RIDING:
            return now - self.lap_start
        return 0.0

    def finished_runs(self):
        return [r for r in self.legs if r.end_t is not None and not r.dnf]

    def ranks(self):
        """{position: rank} for riders who finished, fastest first."""
        order = sorted(self.finished_runs(), key=lambda r: r.leg_time(0))
        return dict((r.position, i + 1) for i, r in enumerate(order))

    def best(self):
        runs = sorted(self.finished_runs(), key=lambda r: r.leg_time(0))
        return runs[0] if runs else None

    # ------------------------------------------------------------ output
    def results_rows(self, now=None):
        if now is None:
            now = time.monotonic()
        ranks = self.ranks()
        rows = []

        def row(segment, run, lap, duration, rank=""):
            return {"segment": segment, "rider_pos": run.position,
                    "rider_name": run.name, "lap": lap,
                    "duration_s": "" if duration is None else "%.3f" % duration,
                    "rank": rank, "source": ""}
        for run in self.legs:
            if run.out_t is None:
                continue
            for i, lap_t in enumerate(run.lap_times):
                rows.append(row("LAP", run, i + 1, lap_t))
            if run.dnf_lap_time is not None:
                r = row("LAP", run, len(run.lap_times) + 1, run.dnf_lap_time)
                r["source"] = "DNF"
                rows.append(r)
            if run.end_t is not None:
                r = row("TOTAL", run, "", run.leg_time(now), ranks.get(run.position, ""))
                r["source"] = "DNF" if run.dnf else ""
                rows.append(r)
        return rows

    def save_csv(self, path, now=None, status=None):
        fields = ["segment", "rider_pos", "rider_name", "lap", "duration_s", "rank", "source"]
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            os.makedirs(directory)
        tmp = path + ".tmp"
        with open(tmp, "w", newline="") as f:
            f.write("# Beer Bike Pit Console results - %s, %d laps per rider, %d riders\n"
                    % (self.mode["label"], self.mode["laps"],
                       len([r for r in self.legs if r.out_t is not None])))
            f.write("# status: %s\n" % (status or self.phase))
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for r in self.results_rows(now):
                writer.writerow(r)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return path
