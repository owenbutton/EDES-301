#!/bin/bash
# --------------------------------------------------------------------------
# Beer Bike Pit Console - one-time software install on the PocketBeagle
# --------------------------------------------------------------------------
# Copyright 2026 Owen Button  (BSD 3-Clause, see pit_console.py)
#
# Run once, with internet access, as:   sudo ./install.sh
#
# Tested target: BeagleBoard.org "AM3358 Debian 10.3 2020-04-06 4GB SD IoT".
# Debian 10 ("buster") is end-of-life, so its package servers moved to
# archive.debian.org.  This script repoints apt there (keeping a backup),
# then installs the few packages the console needs.
# --------------------------------------------------------------------------
set -e

if [ "$(id -u)" -ne 0 ]; then
    echo "Please run with sudo:  sudo ./install.sh"
    exit 1
fi

cd "$(dirname "$0")"

echo "== 1/4  Checking internet =="
if ! ping -c 1 -W 3 8.8.8.8 > /dev/null 2>&1; then
    echo "WARNING: ping failed. If the installs below fail, set up internet"
    echo "sharing first (see README) and re-run this script."
fi

# The PocketBeagle has no battery-backed clock. A wrong date makes apt reject
# the package lists ("not valid yet"), so set the date from a web server first.
NETDATE=$(curl -sI http://google.com 2>/dev/null | grep -i '^date:' | cut -d' ' -f2-)
if [ -n "$NETDATE" ]; then
    date -s "$NETDATE" > /dev/null && echo "   clock set to $(date)"
fi

echo "== 2/4  Pointing apt at the Debian archive (buster is end-of-life) =="
if grep -q "buster" /etc/apt/sources.list && ! grep -q "archive.debian.org" /etc/apt/sources.list; then
    cp /etc/apt/sources.list /etc/apt/sources.list.backup
    cat > /etc/apt/sources.list <<'EOF'
deb http://archive.debian.org/debian buster main contrib non-free
deb http://archive.debian.org/debian-security buster/updates main contrib non-free
EOF
    echo "   sources.list replaced (backup: /etc/apt/sources.list.backup)"
fi
# Third-party lists for old releases may be gone too; don't let them stop apt.
apt-get -o Acquire::Check-Valid-Until=false update || true

echo "== 3/4  Installing packages =="
apt-get install -y python3-pil python3-spidev fonts-dejavu-core || \
apt-get install -y python3-pil fonts-dejavu-core || true

# spidev from pip if apt didn't have it (the driver also falls back to
# Adafruit_BBIO.SPI, so this is optional)
python3 -c "import spidev" 2>/dev/null || pip3 install spidev || true
# Adafruit_BBIO is preinstalled on the 2020-04-06 image; install if missing
python3 -c "import Adafruit_BBIO.GPIO" 2>/dev/null || pip3 install Adafruit_BBIO || true

echo "== 4/4  Checking =="
python3 -c "import PIL; print('Pillow', PIL.__version__)"
python3 -c "import spidev; print('spidev OK')" 2>/dev/null || echo "spidev missing (Adafruit_BBIO.SPI will be used)"
python3 -c "import Adafruit_BBIO.GPIO; print('Adafruit_BBIO OK')" 2>/dev/null || echo "Adafruit_BBIO missing (sysfs GPIO will be used)"
chmod +x run configure_pins.sh
echo "Install finished."
