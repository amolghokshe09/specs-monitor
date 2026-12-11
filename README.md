# Specs Monitor

A transparent ForceX-style system monitor for Linux on Hyprland. It sits behind normal windows without reserving space. CPU cores, memory, swap, supported temperature sensors, mounted block devices and the network interface are detected at runtime. Missing readings show a dash. Cairo draws the bars and graphs; Pango uses the system Sans fallback. No skin artwork or font files are bundled. `preview.png` is documentation only, not required to run.

## Requirements

Use your distribution’s Python 3 with PyGObject, Pycairo and GI Cairo integration, GTK 4.12+, PangoCairo, GTK4 Layer Shell and its introspection data. On Arch the relevant packages include `python`, `python-gobject`, `python-cairo`, `gtk4`, `gtk4-layer-shell`, and `iproute2`. Hyprland’s `hyprctl` provides active-output detection and drag positioning. An ordinary X11 session is not supported. `curl` is optional (WAN lookup only).

## Install and run

From this package directory, as your normal user:

```sh
sh install.sh
d="${XDG_CONFIG_HOME:-$HOME/.config}/specs-monitor"
/usr/bin/python3 "$d/monitor.py"
```

Installation only copies files. It refuses to replace an existing directory and does not register autostart, start a service, or edit compositor settings. Launch from a terminal in the graphical session; Ctrl+C there stops it. Use the distribution Python rather than a virtual environment missing the GTK bindings.

## Configure

Edit `settings.json` in the installation directory, then restart the command above. `scale` defaults to 1 (256 logical pixels wide, reduced to fit the output); `history_seconds` defaults to 60. Leave `interface` and `output` empty for automatic IPv4 route and monitor selection, or enter a local device name or output connector. Left-drag to move on the current output. Position is saved under `${XDG_STATE_HOME:-$HOME/.local/state}/specs-monitor/position.json`. Run the same Python command with `--reset-position` while stopped to forget it. Public IP is off by default: `show_wan: true` contacts `api.ipify.org` at launch and every five minutes.

## Uninstall

Stop the instance you launched. Back up edited settings if wanted, then run:

```sh
d="${XDG_CONFIG_HOME:-$HOME/.config}/specs-monitor"
sh "$d/uninstall.sh"
```

This removes the marked installation’s package files, including settings, but leaves unrelated files and saved position alone. For a full reset, also remove the position file named above.

## Test without opening a widget

From the package directory run `sh test-isolated.sh`. It installs into temporary XDG directories, checks overwrite refusal, exercises sampling, position persistence and offscreen Cairo rendering, then uninstalls. It uses read-only host metrics; no graphical session, service or preview image is needed.# Specs Monitor

A transparent ForceX-style system monitor for Linux on Hyprland. It sits behind normal windows without reserving space. CPU cores, memory, swap, supported temperature sensors, mounted block devices and the network interface are detected at runtime. Missing readings show a dash. Cairo draws the bars and graphs; Pango uses the system Sans fallback. No skin artwork or font files are bundled. `preview.png` is documentation only, not required to run.

## Requirements

Use your distribution’s Python 3 with PyGObject, Pycairo and GI Cairo integration, GTK 4.12+, PangoCairo, GTK4 Layer Shell and its introspection data. On Arch the relevant packages include `python`, `python-gobject`, `python-cairo`, `gtk4`, `gtk4-layer-shell`, and `iproute2`. Hyprland’s `hyprctl` provides active-output detection and drag positioning. An ordinary X11 session is not supported. `curl` is optional (WAN lookup only).

## Install and run

From this package directory, as your normal user:

```sh
sh install.sh
d="${XDG_CONFIG_HOME:-$HOME/.config}/specs-monitor"
/usr/bin/python3 "$d/monitor.py"
```

Installation only copies files. It refuses to replace an existing directory and does not register autostart, start a service, or edit compositor settings. Launch from a terminal in the graphical session; Ctrl+C there stops it. Use the distribution Python rather than a virtual environment missing the GTK bindings.

## Configure

Edit `settings.json` in the installation directory, then restart the command above. `scale` defaults to 1 (256 logical pixels wide, reduced to fit the output); `history_seconds` defaults to 60. Leave `interface` and `output` empty for automatic IPv4 route and monitor selection, or enter a local device name or output connector. Left-drag to move on the current output. Position is saved under `${XDG_STATE_HOME:-$HOME/.local/state}/specs-monitor/position.json`. Run the same Python command with `--reset-position` while stopped to forget it. Public IP is off by default: `show_wan: true` contacts `api.ipify.org` at launch and every five minutes.

## Uninstall

Stop the instance you launched. Back up edited settings if wanted, then run:

```sh
d="${XDG_CONFIG_HOME:-$HOME/.config}/specs-monitor"
sh "$d/uninstall.sh"
```

This removes the marked installation’s package files, including settings, but leaves unrelated files and saved position alone. For a full reset, also remove the position file named above.

## Test without opening a widget

From the package directory run `sh test-isolated.sh`. It installs into temporary XDG directories, checks overwrite refusal, exercises sampling, position persistence and offscreen Cairo rendering, then uninstalls. It uses read-only host metrics; no graphical session, service or preview image is needed.
