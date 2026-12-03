#!/bin/bash
# --------------------------------------------------------------------------
# Beer Bike Pit Console - configure PocketBeagle pin modes
# --------------------------------------------------------------------------
# Copyright 2026 Owen Button  (BSD 3-Clause, see pit_console.py)
#
# Sets every header pin the console uses to the right mode with config-pin.
# Must run after every boot (the run script does this for you).
#
#   Inputs (active-low, internal pull-ups; button to GND):
#     P2_02 LAP          P2_04 RIDER OUT   P2_19 RIDER IN
#     P2_06 START/SETUP  P2_08 UNDO        P2_10 IR beam receiver (optional)
#   Outputs: P2_17 / P2_18 / P2_20 lap LEDs 1-3,  P2_01 buzzer (PWM)
#   I2C1: P2_09 SCL, P2_11 SDA  (BH1750 light sensor, 7-segment display)
#   Display (SPI0):
#     P1_06 CS   P1_08 SCLK   P1_10 MISO (unused)   P1_12 MOSI
#     P1_04 D/C  P1_34 RESET
# --------------------------------------------------------------------------

set_pin () {
    # Try each mode in turn until config-pin accepts one.
    local pin=$1; shift
    for mode in "$@"; do
        if config-pin "$pin" "$mode" > /dev/null 2>&1; then
            echo "  $pin -> $mode"
            return 0
        fi
    done
    echo "  WARNING: could not set $pin (tried: $*)"
    return 1
}

echo "Configuring Pit Console pins..."

# Buttons + IR beam: input with internal pull-up as a backup to the 10k resistors
# P1_29 / P1_31 / P1_33 = alternative button pins on the P1 side
for pin in P2_02 P2_04 P2_19 P2_06 P2_08 P2_10 P1_29 P1_31 P1_33; do
    set_pin $pin gpio_pu gpio_input gpio
done

# Lap LEDs (outputs)
for pin in P2_17 P2_18 P2_20; do
    set_pin $pin gpio
done

# Buzzer: PWM for a passive buzzer (falls back to plain GPIO)
if grep -q '^BUZZER_TYPE *= *"ACTIVE"' "$(dirname "$0")/config.py" 2>/dev/null; then
    set_pin P2_01 gpio
else
    set_pin P2_01 pwm gpio
fi

# I2C1 for the BH1750 light sensor + 7-segment display
set_pin P2_09 i2c
set_pin P2_11 i2c

# Display control lines
set_pin P1_04 gpio
set_pin P1_34 gpio

# SPI0
set_pin P1_06 spi_cs
set_pin P1_08 spi_sclk
set_pin P1_10 spi
set_pin P1_12 spi

ls /dev/spidev* 2>/dev/null || echo "  WARNING: no /dev/spidev* found"
ls /dev/i2c-* 2>/dev/null || echo "  WARNING: no /dev/i2c-* found"
echo "Done."
