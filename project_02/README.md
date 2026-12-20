<h1>Beer Bike Pit Console Cape (PCB)</h1>

A PocketBeagle carrier board for the [Beer Bike Pit Console](../project_01), the race timer from
Project 1. It replaces the breadboard with one board.

The Inland 3.5" screen plugs into a 26-pin header on top, and the PocketBeagle plugs in face-down
underneath. Below the screen, the three buttons sit in the bottom-left corner and the three lap
LEDs in the bottom-right. The buzzer sits under the screen. Two JST-XH connectors on the right edge
take the 7-segment display and the light sensor. The pin map is the same as Project 1, so the
software runs unchanged.

* Board size: 100 x 92 mm (3.94" x 3.62"), 2 layers, 1.6 mm, Rev A
* EDA tool: KiCad 10

![Mechanical stack-up](docs/mechanical_block_diagram.png)

The mechanical and system block diagrams are in [`docs/EDES301_project_02_Owen_Button.pptx`](docs/EDES301_project_02_Owen_Button.pptx).

## Layout

| Top layer | Bottom layer (viewed from behind) |
| --- | --- |
| ![Top layer](docs/pcb_top.png) | ![Bottom layer](docs/pcb_bottom.png) |

## Files

| Path | Contents |
| --- | --- |
| `hardware/` | KiCad project (`.kicad_pro`), schematic (`.kicad_sch`), layout (`.kicad_pcb`), symbol library (`Pit_Console_Cape.kicad_sym`), footprint library (`Pit_Console_Cape.pretty`) |
| `hardware/MFG/` | Gerbers, drill files (`-PTH.drl`, `-NPTH.drl`), component placement (`-all.pos`), and `Pit_Console_Gerbers.zip` as uploaded to MacroFab |
| `docs/` | Project 2 slides with the system and mechanical block diagrams, side-view stack diagram, top and bottom layer pictures, MacroFab quote screenshots |
| `Pit_Console_Cape_schematic.pdf` | Printable schematic |
| `Pit_Console_Cape_BOM.csv` | Bill of materials: Designator, Manufacturer, MPN, Quantity, Description |

## Library components created

Every symbol and footprint on the schematic and board is in the project library
`Pit_Console_Cape` (`hardware/Pit_Console_Cape.kicad_sym` and `hardware/Pit_Console_Cape.pretty`).
Two were created from development boards:

* `PocketBeagle` symbol and `PocketBeagle_Cape_Socket` footprint: all 72 P1/P2 pins with
  their GPIO names. The pad pattern comes from the PocketBeagle's own KiCad layout. The
  footprint is drawn face-up and placed on the bottom of the board, so the PocketBeagle hangs
  face-down with its USB port at the left edge.
* `Inland_3.5in_TFT` symbol and `Inland_3.5in_TFT_Hat` footprint: the screen's 26-pin
  Raspberry-Pi-style header, its M2.5 mounting holes, and the screen outline on the drawing
  layer.

The rest (resistor, LED, buzzer, 12 mm tactile switch, JST-XH side-entry connector, M3 mounting
hole and the power symbols) were imported into the project library from the KiCad standard
libraries.

## Circuit

| Block | Parts | PocketBeagle pins |
| --- | --- | --- |
| Screen (SPI0) | J1 | SCLK P1_08, MOSI P1_12, MISO P1_10, CS P1_06, D/C P1_04, RST P1_34; touch CS tied to 3.3 V |
| Buttons | SW1-SW3, R1-R3 (10k pull-ups) | START P1_29, RIDER OUT P1_31, LAP P1_33 |
| Lap LEDs | D1-D3, R4-R6 (470 R) | P2_17, P2_18, P2_20 |
| Buzzer | BZ1 (passive, PWM driven) | PWM1A P2_01 |
| I2C1 | J2 (HT16K33 7-segment, 0x70), J3 (BH1750 light sensor, 0x23) | SCL P2_09, SDA P2_11 |
| Power | from the PocketBeagle | 5 V from P1_24/P2_13, 3.3 V from P1_14/P2_23, GND P1_16/P1_22/P2_15/P2_21 |

The circuit matches the Project 1 breadboard. The one addition is R1-R3, 10k pull-ups that back
up the PocketBeagle's internal button pull-ups.

## Design rules

* Signal: 10 mil (0.254 mm) trace / 10 mil space (netclass `Default`)
* Power and ground (+5V, +3V3, GND): 15 mil (0.381 mm) trace / 15 mil space (netclass `Power`)
* Vias: 12 mil (0.3 mm) drill / 24 mil (0.6 mm) pad
* Copper to board edge: 0.5 mm
* Ground pour on both layers, tied together with stitching vias

## Pin map

Same as Project 1. See `../project_01/README.md` (Wiring).

## MacroFab quotes

Quoted on 12/19/2026. The six 0805 resistors use MacroFab house parts. Every through-hole part
(U1 sockets, J1-J3, SW1-SW3, D1-D3, BZ1) is marked DNP, to be hand-soldered.

| Quantity | Total | Per board | Lead time |
| --- | --- | --- | --- |
| 1 | $721.71 | $721.71 | 31 business days |
| 10 | $1,223.14 | $122.31 | 24 business days |
| 100 | $5,079.82 | $50.80 | 39 business days |
| 1000 | $28,375.64 | $28.38 | 55 business days |

Screenshots: [1](docs/macrofab_qty1.png), [10](docs/macrofab_qty10.png),
[100](docs/macrofab_qty100.png), [1000](docs/macrofab_qty1000.png).
