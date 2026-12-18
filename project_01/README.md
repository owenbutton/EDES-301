<h1>Beer Bike Pit Console</h1>

Handheld pit console for the Brown Bike Team for Beer Bike race day and training,
built on a PocketBeagle. A 3.5" color screen displays the primary race interface,
including race rosters, lap splits, etc. A 7-segment display shows overall rider leg times,
3 LEDs display which lap of the rider's leg they're on, and a buzzer gives audio feedback
for button inputs. The console currently uses 3 buttons.

It runs the **Mens, Womens and Alumni** race formats, as well as 2 lap and 3 lap time trials.
DNF and undo functionality is also built in. Race and time trial results are saved to a
CSV file after each session. It runs on a 5V power bank.

I've also added a light gate to help automate rider lap timing. In theory, as a rider crosses
the line, the change in light level across the sensor will trigger the LAP button function
automatically, but this is relatively finicky compared to a more robust beam break sensor,
and as such is currently more of a demo.

* **Hackster.io page (build, parts, photos, video):** `https://www.hackster.io/ob18/beer-bike-pit-crew-timing-console-ff31ff`
* **Demo video:** `https://www.youtube.com/watch?v=z2GV8Y83Fu0`
* **Course:** EDES 301, Rice University, Fall 2026 – Owen Button

![Race screen](docs/screens/04_riding_final_lap.png)

---

## How it works

### Race format

| Race | Riders | Laps per rider | Roster (riders + 2 alternates) |
| --- | --- | --- | --- |
| Mens | 8 | 3 | 10 |
| Womens | 8 | 2 | 10 |
| Alumni | 6 | 2 | 8 |
| Mens Time Trial | any number | 3 | optional |
| Womens Time Trial | any number | 2 | optional |

* Laps are counted at the **track finish line**. Lap 1 runs from leaving the pit to the
  first crossing.
* A rider's **final lap ends when they enter the pit**. That press ends the lap and the
  leg, and starts the pit timer for the next rider.
* The **last rider's final lap ends the race**.
* **DNF:** if a rider crashes or can't finish, holding RIDER OUT for 2 s ends their leg as a
  DNF. The time on their unfinished lap is kept. The pit timer starts for the next rider,
  and the next alternate is added to the end of the race, making it one leg longer.

### Event-sourced timing

Every press or gate trigger is stored as an event: `START`, `RIDER_OUT`, `LAP`, `DNF`
(time trials add `ADD` and `END`), each with the moment it happened. Everything on the
screen is rebuilt by replaying that list. **Undo** just drops the last event and replays the
rest, so it is always exact, even after a DNF. The race clock is never reset, and no time
is ever invented for a missed crossing.

| Phase (screen) | What is being timed | Ended by |
| --- | --- | --- |
| Ready | nothing yet (race picked, clock waiting) | START |
| Opening chug (pit 0) | START → rider 1 leaves the pit | RIDER OUT |
| Lap 1 … N | pit exit → crossing, then crossing → crossing | LAP or light gate |
| Final lap | last crossing → rider enters the pit | LAP |
| Pit *n* | rider *n* in → rider *n+1* out | RIDER OUT |
| Finished | — | last rider's final lap |

### Light gate + LAP button

The light gate and the LAP button both record finish-line crossings and back each other up:

* The gate fires and LAP is pressed within `LAP_MERGE_S` (3 s): **one** lap, with the
  gate's time (source `BEAM+BUTTON`).
* LAP is pressed just *before* the bike reaches the gate: still one lap, moved to the gate's
  time (`BUTTON+BEAM`).
* The gate misses a crossing: the button counts on its own (`BUTTON`).
* A false trigger: undo removes it.

The gate is ignored for `BEAM_LOCKOUT_S` (10 s) after any lap or rider release, so one bike
is never counted twice. Every lap's `source` column in the CSV shows how it was detected.

The `LightGate` thread reads the BH1750 (I2C 0x23) about every 18 ms and tracks the normal
light level. A reading below 50 % of it counts as a bike; it re-arms above 75 %. The footer
dot shows the gate's state: ready, blocked, no light, no sensor, or off.

### Software structure

```
pit_console.py   main program: PitConsoleApp (what each button means on each screen),
                 hardware loop, laptop simulator, screenshot demo
race_model.py    RaceModel (relays) and TimeTrialModel: event list, replay, undo, CSV
display_ui.py    every screen and the scoreboard, drawn with Pillow
ili9341.py       SPI screen drivers: ILI9486 (Inland 3.5"), ILI9341, HX8357D;
                 sends only the parts of the screen that changed
inputs.py        GPIO (Adafruit_BBIO or sysfs) + InputMonitor: debounce, tap / long / hold
i2c_devices.py   BH1750 LightGate thread + HT16K33 7-segment driver (plain /dev/i2c)
feedback.py      lap LEDs + buzzer sounds (background thread)
config.py        race formats, colours, pins, timing constants
run              autostart loop (pin setup, restart on crash, stop after power-off)
configure_pins.sh  sets every pin's mode with config-pin
hw_test_*.py     one test script per part; hw_probe_display.py finds screen settings
tests/           86 unit tests (no hardware needed)
```

![Software block diagram](docs/software_block_diagram.png)

The `InputMonitor` thread samples the buttons every 4 ms, debounces them and queues each
event with the moment the press **started**. The main loop handles queued events, then
redraws the screen about 8 times a second. Drawing can never delay or blur a recorded time.

---

## Wiring

![Wiring diagram](docs/wiring_diagram.png)

| Part | Part pin | PocketBeagle pin |
| --- | --- | --- |
| Screen (Inland 3.5" Pi hat, 26-pin socket) | 2 (5 V) / 1 (3.3 V) / 6 (GND) | P1_24 / P1_14 / P1_22 |
| Screen | 23 SCLK / 19 MOSI / 24 LCD_CS | P1_08 / P1_12 / P1_06 |
| Screen | 18 LCD_RS (D/C) / 22 RST | P1_04 / P1_34 |
| Screen | 26 TP_CS (touch) | 3.3 V (keeps the touch chip off the bus) |
| Button 1: START | one leg (diagonal leg → GND) | P1_29 |
| Button 2: RIDER OUT | one leg (diagonal leg → GND) | P1_31 |
| Button 3: LAP | one leg (diagonal leg → GND) | P1_33 |
| 7-segment backpack (HT16K33, 0x70) | + / − / D / C | P2_23 (3.3 V) / P2_21 / P2_11 / P2_09 |
| BH1750 light sensor (0x23) | VCC / GND / SDA / SCL | P2_23 / P2_21 / P2_11 / P2_09 |
| Lap LEDs 1 / 2 / 3 | long leg (short leg → 470 Ω → GND) | P2_17 / P2_18 / P2_20 |
| Buzzer | + / − | P2_01 (PWM) / GND |

* The buttons need **no resistors**: `configure_pins.sh` and the input code turn on the
  PocketBeagle's internal pull-ups. Place 4-leg buttons **across the breadboard's centre
  gap**; on one side, the breadboard shorts their switch contacts.
* Power the 7-segment and light sensor from **3.3 V, not 5 V**, so their I2C pull-ups
  never put 5 V on the PocketBeagle's pins.
* The light sensor sits on its own small breadboard, on a 4-wire cable of 1 m or less.

### Screen notes

The Inland 3.5" screen (Keyestudio KS0214) is a Raspberry Pi add-on with an ILI9486 behind
a 16-bit shift register, so every command and parameter byte is sent as a 16-bit word
(`0x00, byte`). Pixel data is plain RGB565. Settings in `config.py`:

| Setting | Value | Notes |
| --- | --- | --- |
| `DISPLAY_TYPE` | `"ILI9486"` | also `"ILI9486_8BIT"`, `"ILI9481"`, `"ILI9341"` (Adafruit 2.8"), `"HX8357D"` (Adafruit 3.5") |
| `SPI_HZ` | `4000000` | 16 MHz left the screen white over jumper wires |
| `TFT_ROTATION` | `3` | landscape, right way up for this build |
| `TFT_BGR` | `True` | this panel swaps red and blue |

A different screen? `sudo python3 hw_probe_display.py` tries each driver setting and
paints the screen a different colour for each; `hw_probe_display.py ILI9486 4000000 bgr`
draws a test pattern for one setting.

---

## Software build instructions (PocketBeagle)

Tested image: **AM3358 Debian 10.3 2020-04-06 4GB SD IoT** (ships with `config-pin`,
`Adafruit_BBIO` and Python 3.7).

1. Flash the image to a microSD card with balenaEtcher, insert it, and plug the
   PocketBeagle into your computer over USB. Connect with `ssh debian@192.168.7.2`
   (Windows) or `ssh debian@192.168.6.2` (Mac/Linux); the password is `temppwd`.
   After re-flashing, clear the old key first: `ssh-keygen -R 192.168.7.2`.
2. Get the code onto the board, either `git clone` (if the board has internet) or `scp`
   from your laptop:
   ```
   git clone https://github.com/owenbutton/EDES-301.git ~/EDES301
   cd ~/EDES301/project_01/software
   ```
3. Install Pillow (required) and spidev (optional):
   ```
   sudo bash install.sh
   ```
   The board needs internet for this. If Windows internet sharing won't route the board's
   traffic (common on campus Wi-Fi), tunnel the downloads through SSH instead. On the
   laptop, connect with `ssh -R 1080 debian@192.168.7.2` and leave it open. Then on the board:
   ```
   echo 'Acquire::http::Proxy "socks5h://127.0.0.1:1080";' | sudo tee /etc/apt/apt.conf.d/99proxy
   sudo apt-get update --allow-releaseinfo-change
   sudo apt-get install -y python3-pil python3-spidev
   sudo rm /etc/apt/apt.conf.d/99proxy
   ```
4. Test each part:
   ```
   sudo bash configure_pins.sh
   sudo python3 hw_test_display.py     # colours, then "DISPLAY OK"
   sudo python3 hw_test_inputs.py      # every value 1 at rest, one line per press
   sudo python3 hw_test_i2c.py         # light sensor + 7-segment display
   sudo python3 hw_test_outputs.py     # lap LEDs + buzzer
   ```
5. Run it: `sudo python3 pit_console.py` (Ctrl+C to stop).
   No screen? `sudo python3 pit_console.py --no-display` runs everything else and prints
   the screen as one line of text per second.

### Run on boot

```
sudo crontab -e
```
Add this line (with a line break after it):
```
@reboot sleep 20 && bash /home/debian/EDES301/project_01/software/run &
```
After `sudo reboot`, the console starts by itself about 40 s after power-up. The log is in
`software/logs/pit_console.log`. While it is running, stop it before running a test script:
`sudo pkill -f run; sudo pkill -f pit_console.py`.

Power: any USB phone power bank works (about 0.5 A at 5 V). If the bank switches itself
off after a few minutes, use its low-current / always-on mode.

### Run on a laptop (no hardware)

```
pip install pillow
python3 pit_console.py --sim          # window + keyboard as buttons
python3 pit_console.py --demo shots   # saves screenshots of every screen
python3 -m unittest discover -s tests # 86 unit tests
```

---

## Operation instructions

Three buttons do everything. What each one does depends on the screen:

| Screen | Button 1: START | Button 2: RIDER OUT | Button 3: LAP |
| --- | --- | --- | --- |
| Setup | open the race (READY) | light gate on / off | next race type |
| Ready | start the clock + opening chug · hold = back to setup | – | – |
| Opening chug / Pit | hold 1.5 s + let go = undo | rider leaves the pit | – |
| Riding | hold 1.5 s + let go = undo · hold 5 s = end race early | **hold 2 s = DNF** | lap (final lap = rider enters the pit) |
| Finished | new race · long press = undo | – | – |

**Power off:** on the setup or results screen, hold **START + RIDER OUT together for 3 s**.
The screen says SHUTTING DOWN and the 7-segment shows OFF; switch the power off once the
PocketBeagle's blue lights stop. (Blocked mid-race.)

**Time trials** (Mens 3 laps, Womens 2 laps):

1. Pick the time trial on the setup screen and press START.
2. RIDER OUT adds the next rider to the scoreboard; RIDER OUT again starts their run.
3. LAP for each lap; the final lap ends the run, and the scoreboard ranks the rider.
4. Repeat for each rider. START (between riders) saves and ends the session.

Hold RIDER OUT 2 s for a DNF, and hold START 1.5 s to undo (including removing a rider
added by mistake), as in the relays.

**What you see and hear:**

* **Screen:** race type and race clock; rider, lap and name; the big live lap timer; leg time
  and last lap; and a scoreboard of every rider (laps, leg, pit before their launch). DNF
  laps show in red.
* **7-segment:** the rider's leg time while riding, the pit time in the pit (`23.45` under a minute, `1:23` after).
* **Lap LEDs:** 1 LED = lap 1, 2 = lap 2, 3 = lap 3; all on when the race is finished.
* **Buzzer:** chirp = press accepted, beep = lap, double beep = rider out, low buzz =
  press ignored, low two-tone = DNF.

**Rosters:** `software/roster.csv`, one line per rider: `mode,position,name`. Modes are
`MENS`, `WOMENS`, `ALUMNI`, `MENS_TT` and `WOMENS_TT`. Positions after the race's rider count
are the alternates. A missing name shows as "Rider 9" and so on.

**Results:** `software/results/race_###_<MODE>_<date>.csv`, rewritten after every event
(lap, leg and pit rows for relays; laps, totals and placings for time trials). Copy them off
with `scp "debian@192.168.7.2:~/EDES301/project_01/software/results/*" .` The PocketBeagle
has no real-time clock, so the date in the file name may be wrong. The times inside are
always right, because they are relative to the race start.

### Settings (`software/config.py`)

| Setting | Default | Meaning |
| --- | --- | --- |
| `RACE_MODES` | 5 modes | riders, laps and colour for each race type |
| `TEAM_NAME` | `"Brown College Bike Team"` | shown on the setup screen |
| `START_TWICE` | `True` | first START opens READY, the second starts the clock |
| `PIT_FINISH_LINE` | `False` | `True` = separate pit-line press ends each leg ("TO PIT" screen) |
| `ALTERNATES` | `2` | alternates a DNF can add |
| `DNF_HOLD_S` | `2.0` | hold RIDER OUT this long mid-leg for a DNF |
| `UNDO_HOLD_S` / `HOLD_S` | `1.5` / `5.0` | START long-press: undo / end race |
| `SHUTDOWN_HOLD_S` | `3.0` | START + RIDER OUT hold for power-off |
| `LAP_MERGE_S` | `3.0` | gate + LAP button within this many seconds = one lap |
| `BEAM_LOCKOUT_S` | `10.0` | gate ignored this long after a lap or rider release |
| `BUZZER_TYPE` | `"PASSIVE"` | `"ACTIVE"` for a buzzer that beeps on its own |

---

## Credits

* ILI9486 start-up sequence adapted from the Linux fbtft `waveshare35a` overlay; ILI9341
  start-up follows Adafruit's open-source ILI9341 libraries.
* Libraries: Adafruit_BBIO, Pillow.
* Fonts: Titillium Web (SIL Open Font License, `software/fonts/LICENSE-TitilliumWeb-OFL.txt`)
  and DejaVu Sans (`software/fonts/LICENSE-DejaVu.txt`).
