#!/usr/bin/env bash
# Install the car project portal into /opt/betabox/portal.
#
# Run as the Betabox service user (install.sh calls it). Sources, in order:
#   BETABOX_PORTAL_BUNDLE=/path/to/site  copy an already exported portal (offline builds)
#   otherwise                            export it now from projects.betabox.com
# BETABOX_PORTAL_VIDEOS=skip|download|transcode controls the project videos (default download).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORTAL_DIR="${BETABOX_PORTAL_DIR:-/opt/betabox/portal}"
VIDEOS="${BETABOX_PORTAL_VIDEOS:-download}"
PYTHON="/opt/betabox/venv/bin/python"
[[ -x "$PYTHON" ]] || PYTHON="python3"

SERVICE_USER="$(id -un)"
SERVICE_GROUP="$(id -gn "$SERVICE_USER")"

sudo install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" -m 0755 "$PORTAL_DIR"

if [[ -n "${BETABOX_PORTAL_BUNDLE:-}" ]]; then
    echo "Copying project portal from $BETABOX_PORTAL_BUNDLE..."
    cp -a "$BETABOX_PORTAL_BUNDLE/." "$PORTAL_DIR/"
else
    echo "Exporting project portal from projects.betabox.com..."
    "$PYTHON" "$SCRIPT_DIR/export_portal.py" --out "$PORTAL_DIR" --videos "$VIDEOS"
fi

if [[ ! -f "$PORTAL_DIR/index.html" ]]; then
    echo "ERROR: Project portal has no index.html." >&2
    exit 1
fi

# Nginx (www-data) reads the files directly.
chmod -R a+rX "$PORTAL_DIR"

echo "Installing project portal shortcut..."

sudo install -o root -g root -m 0644 \
    "$SCRIPT_DIR/betabox-project.desktop" \
    /usr/share/applications/betabox-project.desktop

for desktop in "$HOME/Desktop" /etc/skel/Desktop; do
    sudo install -d -m 0755 "$desktop"
    sudo install -m 0755 "$SCRIPT_DIR/betabox-project.desktop" "$desktop/betabox-project.desktop"
done
sudo chown "$SERVICE_USER:$SERVICE_GROUP" "$HOME/Desktop" "$HOME/Desktop/betabox-project.desktop"

echo "Project portal installed: http://<robot>/project/"
