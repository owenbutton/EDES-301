"""
--------------------------------------------------------------------------
Beer Bike Pit Console - configuration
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

Every setting you might want to change lives in this one file:
race formats, pin assignments, display options, sensor timing.

Pin names use the PocketBeagle header label (e.g. "P2_02").  The matching
sysfs GPIO number is kept next to each pin so the code can fall back to
/sys/class/gpio if Adafruit_BBIO is not installed.
--------------------------------------------------------------------------
"""
import os

# ------------------------------------------------------------------------
# Race formats
#   riders = number of riders (and chug/pit transitions) in the race
#   laps   = laps each rider rides before the next pit
#   color  = the race's colour on screen (header bar), as (R, G, B)
# ------------------------------------------------------------------------
RACE_MODES = [
    {"key": "MENS",   "label": "Mens",   "riders": 8, "laps": 3,
     "color": (201, 162, 39)},       # gold
    {"key": "WOMENS", "label": "Womens", "riders": 8, "laps": 2,
     "color": (128, 0, 32)},         # burgundy
    {"key": "ALUMNI", "label": "Alumni", "riders": 6, "laps": 2,
     "color": (110, 66, 34)},        # walnut brown
    # Time trials: riders one at a time against the clock, any number of
    # riders (roster optional: keys MENS_TT / WOMENS_TT in roster.csv).
    {"key": "MENS_TT", "label": "Mens Time Trial", "riders": 0, "laps": 3,
     "color": (201, 162, 39), "time_trial": True},
    {"key": "WOMENS_TT", "label": "Womens Time Trial", "riders": 0, "laps": 2,
     "color": (128, 0, 32), "time_trial": True},
]
TEAM_NAME = "Brown College Bike Team"    # shown on the setup screen

# Alternates: Beer Bike rosters may list riders + 2.  If a rider crashes or
# can't finish, HOLD RIDER OUT for DNF_HOLD_S mid-leg: their leg ends (DNF),
# the pit timer starts for the next rider, and the next alternate (roster
# positions 9, 10 for an 8-rider race) is added to the end of the race.
ALTERNATES = 2
DNF_HOLD_S = 2.0

# Safe power-off without a laptop: on the setup (or results) screen, hold
# START + RIDER OUT together for SHUTDOWN_HOLD_S.  The board shuts down
# cleanly; switch the power off once the PocketBeagle's blue lights stop.
SHUTDOWN_COMBO = True
SHUTDOWN_HOLD_S = 3.0

# START twice: the first press opens the race screen (READY), the second
# starts the clock.  Hold START on the READY screen to go back to setup.
START_TWICE = True

# ------------------------------------------------------------------------
# Course layout (Beer Bike: three different lines)
#
#   pit start line   -> RIDER OUT button      (leg starts, pit ends)
#   track finish line-> LAP button + IR beam  (laps are counted here)
#   pit finish line  -> RIDER IN button       (leg ends, next pit starts)
#
# RUN_IN_LAP: False (Beer Bike rule) = pit exit -> first track-line crossing
#   IS lap 1.  True = that first crossing is only a "run-in" (recorded, but
#   not counted as a lap).
# PIT_FINISH_LINE: False (current rule) = each rider's FINAL LAP ends the
#   moment they enter the pits: that LAP press ends the lap and the leg and
#   starts the pit timer.  No separate "TO PIT" segment.
#   True = laps end at the track line and a separate press at the pit
#   finish line ends the leg (adds a "TO PIT" screen).
# RACE_ENDS_AT_PIT_LINE: False (Beer Bike rule) = the race ends when the LAST
#   rider crosses the track finish line on their final lap.  True = it ends
#   at the pit line.
# ------------------------------------------------------------------------
RUN_IN_LAP            = False
PIT_FINISH_LINE       = False
RACE_ENDS_AT_PIT_LINE = False

# ------------------------------------------------------------------------
# Inputs (all active-LOW: a press / beam break pulls the pin to GND,
# a 10 kOhm resistor pulls it up to 3.3 V otherwise)
#   (header pin, sysfs gpio number)
# ------------------------------------------------------------------------
# Buttons can also go on the P1 side: START ("P1_29", 117),
# RIDER OUT ("P1_31", 114), LAP ("P1_33", 111).  configure_pins.sh sets up both.
PIN_START      = ("P1_29", 117)    # Button 1: START (tap) / UNDO (hold 1.5 s, let go)
                                  #           / END RACE (hold 5 s)
PIN_RIDER_OUT  = ("P1_31", 114)    # Button 2: RIDER OUT  (pit start line)
PIN_LAP        = ("P1_33", 111)    # Button 3: LAP (track line), and RIDER IN
                                  #           (pit line) after the final lap
# Optional extra buttons (leave unwired in the 3-button layout; the
# internal pull-ups keep unwired pins idle):
PIN_RIDER_IN   = ("P2_19", 27)    # dedicated RIDER IN button
PIN_UNDO       = ("P2_08", 60)    # dedicated UNDO button

# 3-button layout: after a rider's final lap, the next LAP press is the
# rider reaching the pit finish line (RIDER IN).  Presses within
# RIDER_IN_GUARD_S of the final lap are ignored as accidental double presses.
LAP_ALSO_RIDER_IN = True
RIDER_IN_GUARD_S  = 3.0
PIN_BEAM       = ("P2_10", 52)    # IR break-beam / obstacle module (SENSOR_TYPE "GPIO")

POLL_INTERVAL_S   = 0.004   # how often the input thread samples the pins
DEBOUNCE_S        = 0.025   # a button must stay pressed this long to count
BEAM_DEBOUNCE_S   = 0.008   # a beam break must last this long to count
UNDO_HOLD_S       = 1.5     # hold START this long, then let go = UNDO
HOLD_S            = 5.0     # keep holding START this long = end the race early

# ------------------------------------------------------------------------
# Finish-line sensor
#   "LIGHT_GATE": BH1750 light sensor on I2C + a laser pointer / bright LED
#                 shining across the finish line (course-list part)
#   "GPIO":       an IR break-beam or IR obstacle module on P2_10 (active-low)
#   "NONE":       buttons only
# ------------------------------------------------------------------------
SENSOR_TYPE = "LIGHT_GATE"

# I2C bus for the BH1750 and the 7-segment display:
#   I2C1 = P2_09 (SCL) + P2_11 (SDA)  ->  /dev/i2c-1.  Bus 2 (P1_28/P1_26) also tried.
I2C_BUSES = [1, 2]

# Light gate tuning.  "Blocked" = reading below GATE_DROP_RATIO x the lit level.
# GATE_MIN_LUX: the light source must give at least this much, otherwise the
# footer shows NO LIGHT and the gate is ignored (misaligned / switched off).
GATE_DROP_RATIO = 0.5
GATE_MIN_LUX    = 40.0
GATE_SAMPLE_S   = 0.018    # BH1750 low-resolution mode updates every ~16 ms

# 7-segment pit timer on the back of the case (HT16K33 backpack, I2C 0x70)
SEVEN_SEG_ENABLED    = True
SEVEN_SEG_BRIGHTNESS = 10  # 0..15
SEVEN_SEG_FLIP       = False  # True = display mounted upside down
SEVEN_SEG_SHOWS      = "LEG"  # while riding: "LEG" (rider's leg so far) or "LAP"
                              # (current lap); the pit time shows in the pit

# ------------------------------------------------------------------------
# Finish-line sensor timing (applies to both the light gate and GPIO beam)
#   BEAM_LOCKOUT_S: after any lap or rider release, ignore the beam for this
#   long.  Stops one bike (or a rider leaving the pit through the beam) from
#   counting twice.  Real laps are minutes long, so 10 s is very safe.
#   For a tabletop demo you can lower it to ~2 s.
# ------------------------------------------------------------------------
#   LAP_MERGE_S: the beam and the LAP button back each other up.  If both
#   fire for the same crossing within this many seconds, they are merged into
#   ONE lap (the beam's timestamp is kept because it is more precise).  So the
#   operator can press LAP on every crossing as a backup without ever
#   double-counting, and a lap the beam misses is still caught by the button.
BEAM_ENABLED_DEFAULT = True
BEAM_LOCKOUT_S       = 10.0
LAP_MERGE_S          = 3.0

# ------------------------------------------------------------------------
# Lap LEDs and buzzer (feedback.py)
#   LEDs: anode (long leg) -> PocketBeagle pin, cathode -> 330 ohm-1 k -> GND.
#         LED 1 lit = lap 1, LEDs 1+2 = lap 2, ...  Blinking = final lap done,
#         rider heading to the pit.  All on = race finished.
#   Buzzer: + leg -> P2_01, - leg -> GND.
#     "PASSIVE" = piezo / passive buzzer (needs a tone; PWM on P2_01)
#     "ACTIVE"  = active buzzer (beeps by itself with DC; has a sealed top)
#     "NONE"    = no buzzer
#   Not sure which you have?  Run  sudo python3 hw_test_outputs.py  and try
#   both: the right setting gives clean beeps.
# ------------------------------------------------------------------------
PIN_LAP_LEDS   = [("P2_17", 65), ("P2_18", 47), ("P2_20", 64)]   # lap 1, 2, 3
LAP_LEDS_ENABLED = True
PIN_BUZZER     = ("P2_01", 50)    # PWM1A
BUZZER_TYPE    = "PASSIVE"
BUZZER_ENABLED = True             # False = silent (LEDs still work)
BUZZER_VOLUME  = 15               # 1..100 (passive buzzer only): 100 = loudest

# ------------------------------------------------------------------------
# Display type (all use the same wiring and pins)
#   "ILI9486" = Inland 3.5" Raspberry Pi TFT (Micro Center 221879,
#               Keyestudio KS0214 / Waveshare 35a)  480x320  <- Owen's screen
#   "ILI9486_8BIT" = try this if the Inland stays white with "ILI9486"
#   "ILI9341" = Adafruit 1770  2.8" 320x240
#   "HX8357D" = Adafruit 2050  3.5" 480x320
# ------------------------------------------------------------------------
DISPLAY_TYPE = "ILI9486"

# ------------------------------------------------------------------------
# Display on SPI0
#   SPI0: P1_08 = SCLK, P1_12 = MOSI, P1_10 = MISO, P1_06 = CS0
# ------------------------------------------------------------------------
PIN_TFT_DC   = ("P1_04", 89)      # data / command select
PIN_TFT_RST  = ("P1_34", 26)      # reset (plain GPIO, no analog divider)
SPI_CANDIDATES = [(0, 0), (1, 0)] # (bus, device) tried in order -> /dev/spidevB.D
SPI_HZ       = 4000000            # Inland 3.5": 4 MHz verified; 8 MHz may work, 16 MHz was too fast on jumpers
                                  # (Adafruit breakouts are fine at 24 MHz)
TFT_ROTATION = 3                  # 1 or 3 = landscape (3 = flipped 180 deg)
TFT_BGR      = True               # set False if red and blue look swapped
RENDER_HZ    = 8                  # screen updates per second

# ------------------------------------------------------------------------
# Files
# ------------------------------------------------------------------------
BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(BASE_DIR, "results")
ROSTER_FILE = os.path.join(BASE_DIR, "roster.csv")
# Titillium Web (SIL Open Font License, fonts/LICENSE-TitilliumWeb-OFL.txt):
# a racing-style face with equal-width digits, so timers don't jiggle.
# DejaVu Sans is kept as a fallback (swap these two lines back to use it).
FONT_BOLD   = os.path.join(BASE_DIR, "fonts", "TitilliumWeb-Bold.ttf")
FONT_REG    = os.path.join(BASE_DIR, "fonts", "TitilliumWeb-Regular.ttf")
FONT_BOLD_FALLBACK = os.path.join(BASE_DIR, "fonts", "DejaVuSans-Bold.ttf")
FONT_REG_FALLBACK  = os.path.join(BASE_DIR, "fonts", "DejaVuSans.ttf")
