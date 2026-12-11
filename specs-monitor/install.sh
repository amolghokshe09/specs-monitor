#!/bin/sh
set -eu
cd "$(dirname "$0")"
base=${XDG_CONFIG_HOME:-$HOME/.config}
mkdir -p "$base"
d=$base/specs-monitor
mkdir "$d" || { printf '%s\n' "Refusing to overwrite $d" >&2; exit 1; }
cp monitor.py settings.json uninstall.sh "$d/"
printf '%s\n' 'specs-monitor-v1' > "$d/.package-id"
printf 'Installed to %s; not started.\n' "$d"
