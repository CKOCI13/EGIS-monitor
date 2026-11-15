#!/bin/sh
# Builds venus-data-egis-monitor.tar.gz: copy it to a USB stick or SD card, put that in the Cerbo and restart
# the Cerbo, and it installs itself (see "Installing from a USB stick" in README.md).
# Run this on Linux, macOS or WSL.
set -e
cd "$(dirname "$0")"
NAME=venus-data-egis-monitor.tar.gz
tar --exclude=__pycache__ --exclude='state*.json' --exclude='ui*.json' --exclude='totals*.json' --exclude='*.tmp' \
    -czf "$NAME" dbus-egis-monitor -C usb rc
echo "Made $NAME. Copy it to the top folder of a USB stick or SD card."
