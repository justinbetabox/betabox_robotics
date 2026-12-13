#!/usr/bin/env bash

set -euo pipefail

CONTROLLERS="/sys/fs/cgroup/cgroup.controllers"
BOOT_DIR="/boot/firmware"
CMDLINE="$BOOT_DIR/cmdline.txt"

echo "Checking required memory controller..."

if [[ ! -r "$CONTROLLERS" ]]; then
    echo "ERROR: Cgroup v2 is unavailable." >&2
    exit 1
fi

if grep -qw memory "$CONTROLLERS"; then
    echo "Memory controller is available."
    exit 0
fi

echo "Memory controller is currently unavailable."

if ! mountpoint -q "$BOOT_DIR"; then
    echo "ERROR: Boot partition is not mounted." >&2
    exit 1
fi

if [[ ! -f "$CMDLINE" || -L "$CMDLINE" ]]; then
    echo "ERROR: Invalid boot command line file." >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

sudo /usr/bin/python3 -I -B \
    "$SCRIPT_DIR/configure_memory_cgroups.py" \
    "$CMDLINE" \
    /proc/cmdline

echo
echo "======================================"
echo " Reboot required before installation"
echo "======================================"
echo
echo "Run:"
echo "  sudo reboot"
echo
echo "After reconnecting, run:"
echo "  cd /opt/libs/betabox_robotics"
echo "  ./deployment/install.sh"
echo

exit 75
