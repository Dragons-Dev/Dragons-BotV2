#!/bin/bash
set -euo pipefail

# Ensure persistent directories exist in /home/container
mkdir -p /home/container/data /home/container/logs /home/container/assets

# Sync application code from the image (/opt/bot) into /home/container on every start
# without overwriting persistent runtime state (data/, logs/, .env, assets/disabled.json).
for item in main.py config.py utils extensions migrations; do
    if [ -e "/opt/bot/$item" ]; then
        rm -rf "/home/container/$item"
        cp -a "/opt/bot/$item" "/home/container/$item"
    fi
done

# Copy static assets without clobbering runtime disabled.json if already present
for asset in /opt/bot/assets/*; do
    base="$(basename "$asset")"
    if [ "$base" = "disabled.json" ] && [ -f "/home/container/assets/disabled.json" ]; then
        continue
    fi
    cp -a "$asset" "/home/container/assets/$base"
done

cd /home/container

# Standalone Docker mode (default): execute Python directly without a shell wrapper.
# Pterodactyl compatibility mode: if STARTUP is explicitly set by a trusted panel admin,
# execute it via bash -c. Trust boundary: STARTUP must only come from trusted panel config.
if [ -n "${STARTUP:-}" ]; then
    exec bash -c "$STARTUP"
else
    exec python3 main.py
fi
