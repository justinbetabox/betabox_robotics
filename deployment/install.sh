#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SDK_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

SERVICE_USER="$(id -un)"
SERVICE_GROUP="$(id -gn "$SERVICE_USER")"

LIB_DIR="/opt/libs"
BETABOX_DIR="/opt/betabox"
VENV_DIR="$BETABOX_DIR/venv"

JUPYTERHUB_DIR="/opt/jupyterhub"
JUPYTERHUB_VENV_DIR="$JUPYTERHUB_DIR/venv"
JUPYTERLAB_SETTINGS_DIR="$JUPYTERHUB_VENV_DIR/share/jupyter/lab/settings"

PIP_VERSION="26.2.1"
SETUPTOOLS_VERSION="84.0.0"
WHEEL_VERSION="0.48.0"

export PIP_DISABLE_PIP_VERSION_CHECK=1
export PIP_NO_INPUT=1

render_service_template() {
    local source="$1"
    local target="$2"

    sed \
        -e "s|@SERVICE_USER@|$SERVICE_USER|g" \
        -e "s|@SERVICE_GROUP@|$SERVICE_GROUP|g" \
        "$source" \
        > "$target"
}


echo "======================================"
echo " Betabox Robotics SDK Installer"
echo "======================================"

if [[ "$EUID" -eq 0 ]]; then
    echo "Please run this script as the Betabox service user, not with sudo."
    exit 1
fi

echo
echo "Service user:  $SERVICE_USER"
echo "Service group: $SERVICE_GROUP"
echo

MEMORY_REBOOT_PENDING=false
EXECUTION_ARGS=()
INSTALL_CHECK_ARGS=()

if bash "$SCRIPT_DIR/configure-memory-cgroups.sh"; then
    echo "Memory controller ready."
else
    preflight_status=$?

    if [[ "$preflight_status" -ne 75 ]]; then
        exit "$preflight_status"
    fi

    MEMORY_REBOOT_PENDING=true
    EXECUTION_ARGS+=(--pending-memory-reboot)
    INSTALL_CHECK_ARGS+=(--pending-memory-reboot)

    echo "Memory controller activation deferred until final reboot."
fi


echo "[1/11] Installing system packages..."

sudo apt-get update

sudo DEBIAN_FRONTEND=noninteractive \
    apt-get install -y \
    git \
    acl \
    python3-pip \
    python3-venv \
    python3-dev \
    build-essential \
    i2c-tools \
    portaudio19-dev \
    python3-pyaudio \
    python3-picamera2 \
    python3-lgpio \
    python3-gpiozero \
    python3-smbus2 \
    espeak-ng \
    libttspico-utils \
    ffmpeg \
    nodejs \
    npm \
    jq \
    network-manager \
    nginx \
    avahi-daemon \
    rfkill \
    fake-hwclock \
    systemd-timesyncd

echo "Configuring system clock services..."

sudo systemctl enable --now fake-hwclock.service
sudo systemctl enable --now systemd-timesyncd.service

if [[ ! -x /usr/sbin/fake-hwclock ]]; then
    echo "ERROR: fake-hwclock executable not found." >&2
    exit 1
fi

echo "System clock services configured."


echo "[2/11] Creating directories..."

sudo install \
    -d \
    -o "$SERVICE_USER" \
    -g "$SERVICE_GROUP" \
    -m 0755 \
    "$LIB_DIR" \
    "$BETABOX_DIR"


echo "[3/11] Creating Python virtual environment..."

if [[ ! -d "$VENV_DIR" ]]; then
    python3 -m venv \
        --system-site-packages \
        "$VENV_DIR"
fi

source "$VENV_DIR/bin/activate"


echo "[4/11] Installing Python dependencies..."

python -m pip install \
    "pip==$PIP_VERSION" \
    "setuptools==$SETUPTOOLS_VERSION" \
    "wheel==$WHEEL_VERSION"

# Important:
#
# OpenCV is pinned to the known-good version from the working Betabox image.
# --no-deps prevents pip from replacing Debian's system NumPy, which is
# required by Picamera2/simplejpeg.

python -m pip install \
    --no-deps \
    opencv-python-headless==4.12.0.88

python -m pip install \
    -r "$SDK_DIR/deployment/requirements.txt"


echo "[5/11] Installing Betabox Robotics SDK..."

python -m pip install \
    -e "$SDK_DIR" \
    --no-deps


echo "[6/11] Installing JupyterHub..."

sudo install \
    -d \
    -o "$SERVICE_USER" \
    -g "$SERVICE_GROUP" \
    -m 0755 \
    "$JUPYTERHUB_DIR"

if [[ ! -d "$JUPYTERHUB_VENV_DIR" ]]; then
    python3 -m venv \
        "$JUPYTERHUB_VENV_DIR"
fi

"$JUPYTERHUB_VENV_DIR/bin/python" \
    -m pip install \
    "pip==$PIP_VERSION" \
    "setuptools==$SETUPTOOLS_VERSION" \
    "wheel==$WHEEL_VERSION"

echo "Checking configurable-http-proxy..."

CHP_VERSION="$(
    configurable-http-proxy --version \
        2>/dev/null \
        || true
)"

if [[ "$CHP_VERSION" == "5.1.0" ]]; then
    echo "configurable-http-proxy 5.1.0 is already installed."
else
    echo "Installing configurable-http-proxy 5.1.0..."

    sudo npm install \
        -g \
        configurable-http-proxy@5.1.0
fi

"$JUPYTERHUB_VENV_DIR/bin/python" \
    -m pip install \
    -r "$SDK_DIR/deployment/jupyterhub/requirements.txt"

echo "Installing JupyterLab settings..."

mkdir -p \
    "$JUPYTERLAB_SETTINGS_DIR"

install \
    -m 0644 \
    "$SDK_DIR/deployment/jupyterhub/overrides.json" \
    "$JUPYTERLAB_SETTINGS_DIR/overrides.json"

echo "Installing JupyterHub configuration..."

render_service_template \
    "$SDK_DIR/deployment/jupyterhub/jupyterhub_config.py" \
    "$JUPYTERHUB_DIR/jupyterhub_config.py"

if [[ -d "$SDK_DIR/deployment/jupyterhub/theme" ]]; then
    echo "Installing JupyterHub theme..."

    rm -rf \
        "$JUPYTERHUB_DIR/theme"

    cp -r \
        "$SDK_DIR/deployment/jupyterhub/theme" \
        "$JUPYTERHUB_DIR/theme"
fi

echo "Installing JupyterHub static assets..."

sudo mkdir -p \
    "$JUPYTERHUB_VENV_DIR/share/jupyterhub/static/custom"

sudo cp \
    "$SDK_DIR/deployment/jupyterhub/theme/static/custom/"* \
    "$JUPYTERHUB_VENV_DIR/share/jupyterhub/static/custom/"

echo "Installing Robot Car Jupyter kernel..."

python -m ipykernel install \
    --prefix="$JUPYTERHUB_VENV_DIR" \
    --name robot-car \
    --display-name "Robot Car"

echo "Removing default Python 3 Jupyter kernel..."

"$JUPYTERHUB_VENV_DIR/bin/jupyter" \
    kernelspec remove \
    -f \
    python3 \
    || true

echo "Configuring Jupyter kernel discovery..."

JUPYTER_CONFIG_DIR="$JUPYTERHUB_VENV_DIR/etc/jupyter"

install \
    -d \
    -m 0755 \
    "$JUPYTER_CONFIG_DIR"

install \
    -m 0644 \
    "$SDK_DIR/deployment/jupyterhub/jupyter_config.py" \
    "$JUPYTER_CONFIG_DIR/jupyter_config.py"


echo "[7/11] Provisioning platform..."

# Prepare private Betabox state before account provisioning.
sudo install -d \
    -o root \
    -g root \
    -m 0700 \
    /var/lib/betabox

cd "$SDK_DIR"

sudo "$VENV_DIR/bin/python" \
    -m deployment.provision \
    --service-user "$SERVICE_USER"


echo "[8/11] Checking boot configuration..."

BOOT_DIR="/boot/firmware"
CONFIG_FILE="$BOOT_DIR/config.txt"

if ! mountpoint -q "$BOOT_DIR"; then
    echo "ERROR: Boot partition is not mounted: $BOOT_DIR" >&2
    exit 1
fi

if [[ ! -f "$CONFIG_FILE" ]]; then
    echo "ERROR: Boot configuration not found: $CONFIG_FILE" >&2
    exit 1
fi

boot_config_has_line() {
    local required="$1"

    awk -v required="$required" '
        BEGIN {
            unconditional = 1
        }

        {
            sub(/#.*/, "")
            gsub(/^[[:space:]]+|[[:space:]]+$/, "")

            if ($0 ~ /^\[[^]]+\]$/) {
                unconditional = (tolower($0) == "[all]")
                next
            }

            if (unconditional && $0 == required) {
                found = 1
                exit
            }
        }

        END {
            exit !found
        }
    ' "$CONFIG_FILE"
}

boot_config_is_unconditional_at_end() {
    awk '
        {
            sub(/#.*/, "")
            gsub(/^[[:space:]]+|[[:space:]]+$/, "")

            if ($0 ~ /^\[[^]]+\]$/) {
                section = tolower($0)
            }
        }

        END {
            exit !(section == "" || section == "[all]")
        }
    ' "$CONFIG_FILE"
}

REQUIRED_BOOT_CONFIG=(
    "dtparam=i2c_arm=on"
    "dtparam=spi=on"
    "dtoverlay=hifiberry-dac"
    "dtoverlay=i2s-mmap"
)

section_ready=false

for setting in "${REQUIRED_BOOT_CONFIG[@]}"; do
    if boot_config_has_line "$setting"; then
        echo "Already configured: $setting"
        continue
    fi

    if [[ "$section_ready" == false ]]; then
        if ! boot_config_is_unconditional_at_end; then
            echo "Adding [all] configuration section..."

            printf '\n[all]\n' \
                | sudo tee -a "$CONFIG_FILE" > /dev/null
        fi

        section_ready=true
    fi

    echo "Adding boot configuration: $setting"

    printf '\n%s\n' "$setting" \
        | sudo tee -a "$CONFIG_FILE" > /dev/null
done

echo "Verifying boot configuration..."

for setting in "${REQUIRED_BOOT_CONFIG[@]}"; do
    if ! boot_config_has_line "$setting"; then
        echo "ERROR: Missing boot configuration: $setting" >&2
        exit 1
    fi
done

echo "Boot configuration verified."


echo "Ensuring Wi-Fi radio is enabled..."

if command -v rfkill >/dev/null 2>&1; then
    sudo rfkill unblock wifi
fi

sudo nmcli radio wifi on

if [[ "$(nmcli -t -f WIFI general 2>/dev/null)" != "enabled" ]]; then
    echo "ERROR: Unable to enable the Wi-Fi radio." >&2
    exit 1
fi


echo "Configuring Wi-Fi fallback AP profile..."


if ! nmcli connection show PiAP >/dev/null 2>&1; then
    sudo nmcli connection add \
        type wifi \
        ifname wlan0 \
        con-name PiAP \
        autoconnect no \
        ssid Betabox
fi

echo "Ensuring Betabox AP is open and uses 10.42.0.1/24..."

sudo nmcli connection modify PiAP \
    connection.interface-name wlan0 \
    connection.autoconnect no \
    802-11-wireless.mode ap \
    802-11-wireless.band bg \
    ipv4.method shared \
    ipv4.addresses 10.42.0.1/24 \
    ipv6.method ignore

# Remove Wi-Fi authentication settings, if present.
if nmcli -g 802-11-wireless-security.key-mgmt \
    connection show PiAP >/dev/null 2>&1; then
    sudo nmcli connection modify PiAP \
        remove 802-11-wireless-security
fi


echo "Configuring Betabox offline DNS..."

DNS_SOURCE="$SDK_DIR/deployment/networkmanager/dnsmasq-shared.d/betabox.conf"
DNS_TARGET_DIR="/etc/NetworkManager/dnsmasq-shared.d"
DNS_TARGET="$DNS_TARGET_DIR/betabox.conf"

if [[ ! -f "$DNS_SOURCE" ]]; then
    echo "ERROR: Missing Betabox DNS configuration." >&2
    exit 1
fi

sudo install \
    -d \
    -o root \
    -g root \
    -m 0755 \
    "$DNS_TARGET_DIR"

sudo install \
    -o root \
    -g root \
    -m 0644 \
    "$DNS_SOURCE" \
    "$DNS_TARGET"

echo "Betabox offline DNS configuration installed."

echo "Installing protected Betabox clock helper..."

CLOCK_HELPER_SOURCE="$SDK_DIR/deployment/clock/betabox_clock_set.py"
CLOCK_HELPER_TARGET="/usr/local/libexec/betabox-clock-set"

if [[ ! -f "$CLOCK_HELPER_SOURCE" ]]; then
    echo "ERROR: Missing clock helper: $CLOCK_HELPER_SOURCE" >&2
    exit 1
fi

sudo install \
    -d \
    -o root \
    -g root \
    -m 0755 \
    /usr/local/libexec

sudo install \
    -o root \
    -g root \
    -m 0755 \
    "$CLOCK_HELPER_SOURCE" \
    "$CLOCK_HELPER_TARGET"

echo "Protected Betabox clock helper installed."

echo "[9/11] Installing Betabox privilege policies..."

SUDOERS_DIR="$SDK_DIR/deployment/sudoers"

if [[ ! -d "$SUDOERS_DIR" ]]; then
    echo "ERROR: Missing sudoers policy directory:"
    echo "  $SUDOERS_DIR"
    exit 1
fi

shopt -s nullglob
SUDOERS_POLICIES=("$SUDOERS_DIR"/*)
shopt -u nullglob

if [[ "${#SUDOERS_POLICIES[@]}" -eq 0 ]]; then
    echo "ERROR: No sudoers policies found in:"
    echo "  $SUDOERS_DIR"
    exit 1
fi

for policy in "${SUDOERS_POLICIES[@]}"; do
    if [[ ! -f "$policy" ]]; then
        continue
    fi

    name="$(basename "$policy")"
    target="/etc/sudoers.d/$name"

    temporary_policy="$(mktemp)"

    render_service_template \
        "$policy" \
        "$temporary_policy"

    echo "Validating sudoers policy: $name"

    if ! sudo visudo \
        --check \
        --file="$temporary_policy"
    then
        echo "ERROR: Invalid sudoers policy:"
        echo "  $policy"

        rm -f \
            "$temporary_policy"

        exit 1
    fi

    echo "Installing sudoers policy: $name"

    sudo install \
        -o root \
        -g root \
        -m 0440 \
        "$temporary_policy" \
        "$target"

    rm -f \
        "$temporary_policy"

    if ! sudo visudo \
        --check \
        --file="$target"
    then
        echo "ERROR: Installed sudoers policy is invalid:"
        echo "  $target"

        sudo rm -f \
            "$target"

        exit 1
    fi
done

echo "Removing obsolete Audio privilege policy..."

sudo rm -f /etc/sudoers.d/betabox-audio

sudo visudo --check

echo "Configuring Betabox Nginx reverse proxy..."

sudo bash "$SDK_DIR/deployment/nginx/install.sh"

echo "[10/11] Installing systemd services..."

SYSTEMD_SOURCE="$SDK_DIR/deployment/systemd"
SYSTEMD_TARGET="/etc/systemd/system"

AVAHI_OVERRIDE_SOURCE="$SYSTEMD_SOURCE/avahi-daemon.service.d/override.conf"
AVAHI_OVERRIDE_DIR="$SYSTEMD_TARGET/avahi-daemon.service.d"
AVAHI_OVERRIDE_TARGET="$AVAHI_OVERRIDE_DIR/override.conf"


INSTALLED_SERVICES=(
    betabox-boot-announce.service
    betabox-monitor.service
    jupyterhub.service
    set-hostname-from-serial.service
    wifi-fallback.service
    betabox-video.service
    betabox-audio.service
    betabox-guest-reset.service
    betabox-launchpad.service
    betabox-robot.service
)

ENABLED_SERVICES=(
    betabox-boot-announce.service
    betabox-monitor.service
    jupyterhub.service
    set-hostname-from-serial.service
    wifi-fallback.service
    betabox-video.service
    betabox-audio.service
    betabox-guest-reset.service
    betabox-launchpad.service
    betabox-robot.service
)

sudo mkdir -p \
    "$SYSTEMD_TARGET"

for service in "${INSTALLED_SERVICES[@]}"; do
    source_service="$SYSTEMD_SOURCE/$service"
    target_service="$SYSTEMD_TARGET/$service"

    if [[ ! -f "$source_service" ]]; then
        echo "ERROR: Missing systemd service:"
        echo "  $source_service"
        exit 1
    fi

    echo "Installing $service..."

    temporary_service="$(mktemp)"

    render_service_template \
        "$source_service" \
        "$temporary_service"

    sudo install \
        -o root \
        -g root \
        -m 0644 \
        "$temporary_service" \
        "$target_service"

    rm -f \
        "$temporary_service"
done

echo "Checking for obsolete Vision service override..."

LEGACY_VISION_OVERRIDE="/etc/systemd/system/betabox-video.service.d/unix-socket.conf"

if [[ -f "$LEGACY_VISION_OVERRIDE" ]]; then
    if sudo cmp -s "$LEGACY_VISION_OVERRIDE" - <<'EOF'
[Service]
SupplementaryGroups=betabox
RuntimeDirectory=betabox-vision
RuntimeDirectoryMode=0711
UMask=0077
ExecStart=
ExecStart=/opt/betabox/venv/bin/betabox video --host 127.0.0.1 --port 8080
EOF
    then
        sudo rm -f "$LEGACY_VISION_OVERRIDE"

        echo "Removed obsolete Vision service override."
    else
        echo "ERROR: Custom Vision service override detected:"
        echo "  $LEGACY_VISION_OVERRIDE"
        echo "Review this override before continuing."
        exit 1
    fi
fi

echo "Installing Avahi startup-order override..."

if [[ ! -f "$AVAHI_OVERRIDE_SOURCE" ]]; then
    echo "ERROR: Missing Avahi systemd override:"
    echo "  $AVAHI_OVERRIDE_SOURCE"
    exit 1
fi

sudo install \
    -d \
    -o root \
    -g root \
    -m 0755 \
    "$AVAHI_OVERRIDE_DIR"

sudo install \
    -o root \
    -g root \
    -m 0644 \
    "$AVAHI_OVERRIDE_SOURCE" \
    "$AVAHI_OVERRIDE_TARGET"


echo "Reloading systemd..."

sudo systemctl daemon-reload

for service in "${ENABLED_SERVICES[@]}"; do
    echo "Enabling $service..."

    sudo systemctl enable \
        "$service"
done

echo "Installing Python execution sandbox..."

bash "$SDK_DIR/deployment/install-execution.sh" \
    "${EXECUTION_ARGS[@]}"

echo "[11/11] Running install check..."

sudo "$VENV_DIR/bin/betabox" \
    install-check \
    --service-user "$SERVICE_USER" \
    "${INSTALL_CHECK_ARGS[@]}"


echo
echo "======================================"
if [[ "$MEMORY_REBOOT_PENDING" == true ]]; then
    echo " Installation staged - reboot required"
else
    echo " Install complete"
fi
echo "======================================"
echo
echo "Service user:  $SERVICE_USER"
echo "Service group: $SERVICE_GROUP"
echo
echo "A reboot is required before hardware validation:"
echo "  sudo reboot"
echo
echo "After reboot:"
echo "  source $VENV_DIR/bin/activate"
echo "  sudo $VENV_DIR/bin/betabox install-check --service-user $SERVICE_USER"
echo "  betabox verify"
echo "  betabox status"
echo "  betabox doctor"
echo "  betabox services"
echo "  betabox urls"
echo
echo "Launchpad and JupyterHub:"
echo "  Run 'betabox urls' after reboot to display the available addresses."
echo
echo "Robot API:"
echo "  Start JupyterHub from Launchpad or open a Python session and use:"
echo "    from betabox_robotics import Robot"
echo "    robot = Robot.default()"
