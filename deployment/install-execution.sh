#!/usr/bin/env bash

set -euo pipefail

SERVICE_USER="$(id -un)"
SERVICE_GROUP="$(id -gn)"

if [[ "$EUID" -eq 0 ]]; then
    echo "Run as the Betabox service user, not root."
    exit 1
fi

LAUNCHPAD_USER="$(
    systemctl show \
        -p User \
        --value \
        betabox-launchpad.service
)"

if [[ "$SERVICE_USER" != "$LAUNCHPAD_USER" ]]; then
    echo "Run as the Launchpad service user."
    exit 1
fi

PENDING_MEMORY_REBOOT=false

if [[ "$#" -eq 1 && "$1" == "--pending-memory-reboot" ]]; then
    PENDING_MEMORY_REBOOT=true
elif [[ "$#" -ne 0 ]]; then
    echo "Invalid execution installer arguments." >&2
    exit 1
fi

if ! grep -qw memory /sys/fs/cgroup/cgroup.controllers; then
    if [[ "$PENDING_MEMORY_REBOOT" != true ]]; then
        echo "ERROR: Memory controller is unavailable." >&2
        echo "Run the complete Betabox installer." >&2
        exit 1
    fi

    echo "Staging execution sockets without starting them."
elif [[ "$PENDING_MEMORY_REBOOT" == true ]]; then
    echo "ERROR: Memory controller state changed. Rerun installer." >&2
    exit 1
fi

ACCOUNTS=(
    guest
    student
    student1
    student2
    student3
)

TEMP_DIR="$(mktemp -d)"

trap 'rm -rf "$TEMP_DIR"' EXIT

for account in "${ACCOUNTS[@]}"; do

    echo "Configuring execution for $account..."

    if ! id "$account" >/dev/null 2>&1; then
        echo "Missing account: $account"
        exit 1
    fi

    UNIT="betabox-execution-${account}"

    cat > "$TEMP_DIR/${UNIT}.socket" <<EOF
[Unit]
Description=Betabox Python Socket (${account})

[Socket]
ExecStartPre=/usr/bin/grep -qw memory /sys/fs/cgroup/cgroup.controllers

ListenStream=/run/${UNIT}.sock

SocketUser=${SERVICE_USER}
SocketGroup=${SERVICE_GROUP}
SocketMode=0600

Accept=yes
MaxConnections=1
RemoveOnStop=yes

[Install]
WantedBy=sockets.target
EOF

    cat > "$TEMP_DIR/${UNIT}@.service" <<EOF
[Unit]
Description=Betabox Python Execution (${account})
CollectMode=inactive-or-failed

[Service]
Type=exec

ExecStartPre=/usr/bin/grep -qw memory /sys/fs/cgroup/cgroup.controllers

User=${account}
SupplementaryGroups=betabox

WorkingDirectory=/home/${account}

Environment=HOME=/home/${account}
Environment=USER=${account}
Environment=LOGNAME=${account}
Environment=PATH=/opt/betabox/venv/bin:/usr/bin

ExecStart=/usr/bin/python3 -I -B -u /opt/libs/betabox_robotics/services/execution.py

StandardInput=socket
StandardOutput=socket
StandardError=journal

# Privilege restrictions
NoNewPrivileges=yes
CapabilityBoundingSet=
RestrictSUIDSGID=yes
RestrictNamespaces=yes

# Filesystem protection
ProtectSystem=strict
ProtectHome=tmpfs
BindPaths=/home/${account}
ReadWritePaths=/home/${account}
InaccessiblePaths=-/var/lib/betabox/curriculum/teacher

# Isolated temporary storage and local services
TemporaryFileSystem=/tmp:rw,size=32M,mode=1777
TemporaryFileSystem=/var/tmp:rw,size=32M,mode=1777
TemporaryFileSystem=/run:ro

# Authorized hardware service sockets
BindReadOnlyPaths=-/run/betabox
BindReadOnlyPaths=-/run/betabox-vision
BindReadOnlyPaths=-/run/betabox-audio

# Hardware and kernel protection
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectProc=invisible

# Network protection
PrivateNetwork=yes
RestrictAddressFamilies=AF_UNIX

# Resource limits
MemoryMax=256M
MemorySwapMax=0
CPUQuota=100%
TasksMax=32
LimitFSIZE=16777216
LimitCORE=0

# Execution lifecycle
RuntimeMaxSec=100s
TimeoutStopSec=2s
KillMode=control-group
OOMPolicy=continue

UMask=0077
EOF

    sudo install \
        -o root \
        -g root \
        -m 0644 \
        "$TEMP_DIR/${UNIT}.socket" \
        "/etc/systemd/system/${UNIT}.socket"

    sudo install \
        -o root \
        -g root \
        -m 0644 \
        "$TEMP_DIR/${UNIT}@.service" \
        "/etc/systemd/system/${UNIT}@.service"

done

sudo systemctl daemon-reload

for account in "${ACCOUNTS[@]}"; do

    UNIT="betabox-execution-${account}"

    if [[ "$PENDING_MEMORY_REBOOT" == true ]]; then
        sudo systemctl stop "${UNIT}.socket"
        sudo systemctl enable "${UNIT}.socket"
    else
        sudo systemctl enable --now "${UNIT}.socket"
    fi

done

echo
echo "Betabox Python execution installed."
