#!/bin/sh
set -eu
cd "$(dirname "$0")"
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
export HOME="$t/home with spaces" XDG_CONFIG_HOME="$t/config with spaces" XDG_STATE_HOME="$t/state" XDG_CACHE_HOME="$t/cache" XDG_DATA_HOME="$t/data" XDG_RUNTIME_DIR="$t/runtime" PYTHONDONTWRITEBYTECODE=1 DBUS_SESSION_BUS_ADDRESS="unix:path=$t/no-bus" PATH=/usr/bin:/bin
unset WAYLAND_DISPLAY DISPLAY HYPRLAND_INSTANCE_SIGNATURE
mkdir -p "$HOME"; mkdir -m700 "$XDG_RUNTIME_DIR"
sh install.sh
d="$XDG_CONFIG_HOME/specs-monitor"
[ -f "$d/monitor.py" ]; ! sh install.sh || exit 1
python3 "$d/monitor.py" --reset-position
cp test_monitor.py "$t/"
(cd "$t" && PYTHONPATH="$d" python3 -m unittest -v test_monitor)
sh uninstall.sh
[ ! -e "$d" ]; printf '%s\n' 'Isolated install, collision check, runtime tests and uninstall passed.'
