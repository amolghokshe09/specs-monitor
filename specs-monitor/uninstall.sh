#!/bin/sh
set -eu
d=${XDG_CONFIG_HOME:-$HOME/.config}/specs-monitor
[ ! -L "$d" ] && [ "$(cat "$d/.package-id" 2>/dev/null)" = specs-monitor-v1 ] || { printf '%s\n' 'Not a marked installation.' >&2; exit 1; }
rm -f "$d/monitor.py" "$d/settings.json" "$d/uninstall.sh" "$d/.package-id"
rmdir "$d" || printf 'Left additional files in %s\n' "$d"
