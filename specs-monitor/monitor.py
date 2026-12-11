#!/usr/bin/env python3
"""Transparent native Hyprland system monitor."""
import argparse
import ctypes
import ipaddress
import json
import math
import os
import re
import stat
import subprocess
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

# Load the layer-shell shim before GTK loads Wayland.
ctypes.CDLL('libgtk4-layer-shell.so.0', mode=ctypes.RTLD_GLOBAL)
import cairo
import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('Gtk4LayerShell', '1.0')
gi.require_version('PangoCairo', '1.0')
gi.require_foreign('cairo')
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell as Layer, Pango, PangoCairo

CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'specs-monitor'
STATE = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'specs-monitor' / 'position.json'


def text(path):
    try:
        return Path(path).read_text(errors='replace')
    except OSError:
        return ''


def command(*args, timeout=0.5):
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=timeout).strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def read_json(value, fallback):
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return fallback


def load_position(path, output):
    state = read_json(text(path), {})
    offsets = state.get('offsets', {}) if isinstance(state, dict) and state.get('output') == output else {}
    if isinstance(offsets, dict) and all(type(offsets.get(key)) is int for key in ('right', 'top')):
        return offsets['right'], offsets['top']
    return None


def save_position(path, right, top, output):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps({'output': output, 'offsets': {'right': right, 'top': top}}, indent=2) + '\n')
    temp.replace(path)


def clamp_position(right, top, width, height, widget_width, widget_height):
    return max(0, min(right, width - widget_width)), max(0, min(top, height - widget_height))


def pct(used, total):
    return used * 100 / total if total else 0


def human(value):
    if value is None:
        return '—'
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'):
        if abs(value) < 1024 or unit == 'PiB':
            return f'{value:.0f} {unit}' if unit in ('B', 'KiB') else f'{value:.1f} {unit}'
        value /= 1024


def uptime_label(seconds):
    days, rest = divmod(int(seconds), 86400)
    hours, rest = divmod(rest, 3600)
    return (f'{days}d ' if days else '') + f'{hours}h {rest // 60:02}m'


def mount_unescape(value):
    return re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), value)


class Sampler:
    def __init__(self, history=60, interface=''):
        info = text('/proc/cpuinfo')
        model = re.search(r'^model name\s*:\s*(.+)', info, re.M)
        self.model = model.group(1).replace('(R)', '').replace('(TM)', '') if model else os.uname().machine
        self.history = defaultdict(lambda: deque(maxlen=history))
        self.last_cpu, self.last_procs, self.last_disks = {}, {}, {}
        self.last_link, self.last_sample = None, None
        self.interface = interface
        self.ticks = os.sysconf('SC_CLK_TCK')

    def cpu(self):
        counters, usage = {}, {}
        for line in text('/proc/stat').splitlines():
            columns = line.split()
            if not columns or not re.fullmatch(r'cpu\d*', columns[0]):
                continue
            key = columns[0]
            times = list(map(int, columns[1:9]))
            total, idle = sum(times), sum(times[3:5])
            prev_total, prev_idle = self.last_cpu.get(key, (total, idle))
            delta = total - prev_total
            usage[key] = max(0, min(100, pct(delta - (idle - prev_idle), delta))) if delta > 0 else 0
            counters[key] = total, idle
        self.last_cpu = counters
        freqs = [float(n) for n in re.findall(r'^cpu MHz\s*:\s*([0-9.]+)', text('/proc/cpuinfo'), re.M)]
        out = usage.pop('cpu', 0)
        return out, usage, (sum(freqs) / len(freqs) if freqs else None)

    def processes(self, elapsed):
        procs, hottest = {}, (0, '—')
        count = 0
        with os.scandir('/proc') as entries:
            for entry in entries:
                if not entry.name.isdecimal():
                    continue
                count += 1
                line = text(Path(entry.path) / 'stat')
                left, sep, right = line.rpartition(') ')
                fields = right.split()
                if not sep or len(fields) < 20:
                    continue
                cpu = int(fields[11]) + int(fields[12])
                key = (entry.name, fields[19])
                previous = self.last_procs.get(key)
                procs[key] = cpu
                if previous is not None and cpu > previous:
                    rate = pct(cpu - previous, elapsed * self.ticks)
                    if rate > hottest[0]:
                        hottest = (rate, left.partition('(')[2].replace('\n', ' '))
        self.last_procs = procs
        return count, hottest

    def temperatures(self):
        cpu, gpu = [], []
        for hw in Path('/sys/class/hwmon').glob('hwmon*'):
            name = text(hw / 'name').strip()
            if name in ('coretemp', 'k10temp', 'zenpower', 'cpu_thermal', 'soc_thermal'):
                target = cpu
            elif name in ('amdgpu', 'nouveau', 'i915', 'xe', 'gpu_thermal', 'nvidia'):
                target = gpu
            else:
                continue
            for path in hw.glob('temp*_input'):
                value = text(path).strip()
                if value.lstrip('-').isdecimal() and 0 < int(value) < 150000:
                    target.append(int(value) / 1000)
        if not cpu:
            for zone in Path('/sys/class/thermal').glob('thermal_zone*'):
                if text(zone / 'type').strip() in ('x86_pkg_temp', 'cpu-thermal', 'cpu_thermal'):
                    value = text(zone / 'temp').strip()
                    if value.isdecimal() and 0 < int(value) < 150000:
                        cpu.append(int(value) / 1000)
        return max(cpu, default=None), max(gpu, default=None)

    def network(self, elapsed):
        routes = read_json(command('ip', '-j', 'route', 'get', '1.1.1.1'), []) if not self.interface else []
        route = routes[0] if routes else {}
        iface = self.interface or route.get('dev')
        local = route.get('prefsrc')
        if self.interface and not local:
            addresses = read_json(command('ip', '-j', 'addr', 'show', 'dev', iface, 'scope', 'global'), [])
            info = addresses[0].get('addr_info', []) if addresses else []
            local = next((a['local'] for a in sorted(info, key=lambda a: a['family'] != 'inet')), None)
        tcp = sum(line.split()[3:4] == ['01'] for name in ('tcp', 'tcp6')
                  for line in text('/proc/net/' + name).splitlines()[1:])
        tx = rx = None
        for line in text('/proc/net/dev').splitlines()[2:]:
            name, _, values = line.partition(':')
            if name.strip() == iface:
                columns = values.split()
                if len(columns) >= 16:
                    tx, rx = int(columns[8]), int(columns[0])
                break
        up = down = None
        if tx is not None and self.last_link and iface == self.last_link[0]:
            up = max(0, tx - self.last_link[1]) / elapsed
            down = max(0, rx - self.last_link[2]) / elapsed
        self.last_link = (iface, tx, rx) if tx is not None else None
        return local, tcp, up, down, tx, rx

    def disks(self, elapsed):
        counters = {}
        for row in text('/proc/diskstats').splitlines():
            cols = row.split()
            if len(cols) >= 14:
                counters[f'{cols[0]}:{cols[1]}'] = (int(cols[5]) + int(cols[9])) * 512
        drives, seen = [], set()
        for row in text('/proc/self/mountinfo').splitlines():
            before, _, after = row.partition(' - ')
            fields, fs = before.split(), after.split()
            if len(fields) < 5 or len(fs) < 2 or not fs[1].startswith('/dev/'):
                continue
            mount, source = mount_unescape(fields[4]), mount_unescape(fs[1])
            if mount.startswith(('/run/credentials/', '/var/lib/docker/', '/var/lib/containers/')):
                continue
            try:
                dev = os.stat(source)
                if not stat.S_ISBLK(dev.st_mode) or dev.st_rdev in seen:
                    continue
                vfs = os.statvfs(mount)
            except OSError:
                continue
            seen.add(dev.st_rdev)
            dev_id = f'{os.major(dev.st_rdev)}:{os.minor(dev.st_rdev)}'
            key = 'disk:' + dev_id
            disk_io = dev_id in counters
            if disk_io:
                prev = self.last_disks.get(dev_id, counters[dev_id])
                self.history[key].append(max(0, counters[dev_id] - prev) / elapsed)
            size = vfs.f_frsize
            drives.append((mount, (vfs.f_blocks - vfs.f_bfree) * size, vfs.f_bavail * size,
                           vfs.f_blocks * size, key if disk_io else None))
        self.last_disks = counters
        return sorted(drives, key=lambda item: (item[0] != '/', item[0]))

    def sample(self):
        now = time.monotonic()
        elapsed = max(0.01, now - self.last_sample) if self.last_sample else 1
        self.last_sample = now
        cpu, cores, freq = self.cpu()
        mem = {}
        for line in text('/proc/meminfo').splitlines():
            name, _, value = line.partition(':')
            values = value.split()
            if values and values[0].isdecimal():
                mem[name] = int(values[0]) * 1024
        total, available = mem.get('MemTotal', 0), mem.get('MemAvailable', 0)
        swap, swap_free = mem.get('SwapTotal', 0), mem.get('SwapFree', 0)
        network = self.network(elapsed)
        self.history['cpu'].append(cpu)
        self.history['ram'].append(pct(total - available, total))
        self.history['up'].append(network[2])
        self.history['down'].append(network[3])
        return {'cpu': cpu, 'cores': cores, 'clock': freq, 'model': self.model,
                'temp': self.temperatures(), 'processes': self.processes(elapsed),
                'uptime': float(text('/proc/uptime').split()[0]),
                'memory': (total - available, available, total), 'swap': (swap - swap_free, swap_free, swap),
                'network': network, 'drives': self.disks(elapsed), 'wan': None}


class Renderer:
    WIDTH = 256
    LEFT, RIGHT = 28, 251
    WHITE = (.95, .95, .93, 1)
    LABEL = (.88, .91, .94, .96)
    GREEN = (.47, .78, .30, .95)
    BLUE = (.36, .68, .95, 1)
    BLUE2 = (.55, .85, 1, 1)
    RED = (.95, .50, .48, 1)
    FAINT = (.79, .85, .91, .27)

    def __init__(self, history):
        self.history = history

    def string(self, value, x, y, width, *, right=False, color=None, small=False):
        if self.ctx is None:
            return
        layout = PangoCairo.create_layout(self.ctx)
        font = Pango.FontDescription.from_string('Sans')
        font.set_absolute_size((10.5 if small else 11.5) * Pango.SCALE)
        layout.set_font_description(font)
        layout.set_width(round(width * Pango.SCALE))
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_single_paragraph_mode(True)
        layout.set_text(str(value), -1)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_font_features_new('tnum=1'))
        layout.set_attributes(attrs)
        if right:
            layout.set_alignment(Pango.Alignment.RIGHT)
        self.ctx.move_to(x + .65, y + .85)
        self.ctx.set_source_rgba(0, 0, 0, .68)
        PangoCairo.show_layout(self.ctx, layout)
        self.ctx.move_to(x, y)
        self.ctx.set_source_rgba(*(color or self.WHITE))
        PangoCairo.show_layout(self.ctx, layout)

    def line(self, x1, y1, x2, y2, color, width=.75):
        if self.ctx is not None:
            self.ctx.set_source_rgba(*color)
            self.ctx.set_line_width(width)
            self.ctx.move_to(x1, y1)
            self.ctx.line_to(x2, y2)
            self.ctx.stroke()

    def row(self, left, right=None, *, split=111, color=None):
        self.string(left, self.LEFT, self.y, (self.RIGHT - self.LEFT if right is None else split - 3), color=color)
        if right is not None:
            self.string(right, self.LEFT + split, self.y, self.RIGHT - self.LEFT - split, right=True, color=color)
        self.y += 15

    def bar(self, percentage, label='', color=None, thin=False):
        color = color or self.GREEN
        prefix = 45 if not label else 97
        self.string(f'{label + "  " if label else ""}{percentage:3.0f}%', self.LEFT, self.y, prefix - 4, small=thin)
        x, y, height = self.LEFT + prefix, self.y + (4 if thin else 4.5), (5 if thin else 7)
        width = self.RIGHT - x
        if self.ctx is not None:
            self.ctx.set_source_rgba(*self.FAINT)
            self.ctx.set_line_width(.55)
            self.ctx.rectangle(x + .3, y + .3, width - .6, height - .6)
            self.ctx.stroke()
            filled = width * min(100, max(0, percentage)) / 100
            if filled:
                self.ctx.set_source_rgba(*color)
                self.ctx.rectangle(x, y, filled, height)
                self.ctx.fill()
        self.y += 13 if thin else 15

    def graph(self, keys, colors, height, maximum=None):
        self.y += 3
        x, y = self.LEFT, self.y
        width = self.RIGHT - x
        if self.ctx is not None:
            self.ctx.set_source_rgba(*self.FAINT)
            self.ctx.set_line_width(.65)
            self.ctx.rectangle(x + .35, y + .35, width - .7, height - .7)
            self.ctx.stroke()
            traces = [list(self.data_history.get(key, ())) for key in keys]
            peak = maximum or max(1, max((n for trace in traces for n in trace if n is not None), default=1))
            for trace, color in zip(traces, colors):
                self.ctx.set_source_rgba(*color)
                self.ctx.set_line_width(1.15)
                gap = True
                for index, value in enumerate(trace, self.history - len(trace)):
                    if value is None:
                        gap = True
                        continue
                    px = x + 1.5 + (width - 3) * index / (self.history - 1)
                    py = y + height - 2 - (height - 4) * min(1, max(0, value / peak))
                    if gap:
                        self.ctx.move_to(px, py)
                        self.ctx.line_to(px + .15, py)
                    else:
                        self.ctx.line_to(px, py)
                    gap = False
                self.ctx.stroke()
        self.y += height + 1

    def section(self, label, start, minimum):
        self.y = max(self.y + 5, start + minimum)
        if self.ctx is not None:
            self.ctx.save()
            self.ctx.translate(5, self.y - 2)
            self.ctx.rotate(-math.pi / 2)
            self.string(label, 0, 0, self.y - start - 2, color=self.LABEL)
            self.ctx.restore()
        self.line(5, self.y + .5, self.RIGHT, self.y + .5, self.FAINT)
        self.y += 5

    def memory(self, data):
        used, free, total = data
        self.row(f'Used: {human(used)}', f'Free: {human(free)}')
        self.bar(pct(used, total))
        self.row('', f'Total: {human(total)}', split=45)

    def draw(self, ctx, data, history, scale):
        self.ctx, self.data_history, self.y = ctx, history, 3
        if ctx is not None:
            ctx.save()
            ctx.scale(scale, scale)
        start = self.y
        self.row(data['model'])
        self.row('Clock speed', f"{data['clock']:.0f} MHz" if data['clock'] else '—')
        self.bar(data['cpu'], 'CPU')
        for core, usage in data['cores'].items():
            self.bar(usage, 'Core ' + core[3:], self.BLUE, thin=True)
        cpu, gpu = data['temp']
        self.row(f'CPU: {cpu:.0f} °C' if cpu is not None else 'CPU: —',
                 f'GPU: {gpu:.0f} °C' if gpu is not None else 'GPU: —', color=self.RED)
        count, (usage, proc) = data['processes']
        self.row('Processes', str(count))
        self.row('Top by CPU', f'{proc}  {usage:.0f}%' if usage else '—', split=73)
        self.row('System uptime', uptime_label(data['uptime']))
        self.graph(('cpu',), (self.BLUE,), 25, 100)
        self.section('ForceX System Monitor', start, 135)

        start = self.y
        self.memory(data['memory'])
        self.graph(('ram',), (self.BLUE,), 24, 100)
        self.section('RAM Monitor', start, 78)

        start = self.y
        self.memory(data['swap'])
        self.section('SWAP', start, 46)

        start = self.y
        local, connections, up, down, tx, rx = data['network']
        self.row(f"WAN: {data['wan'] or '—'}", f'Connections: {connections}', split=138)
        self.row(f'Local: {local or "—"}')
        self.row(f'↑ {human(up) + "/s" if up is not None else "—"}', f'Total ↑ {human(tx)}', split=99)
        self.row(f'↓ {human(down) + "/s" if down is not None else "—"}', f'Total ↓ {human(rx)}', split=99)
        self.graph(('up', 'down'), (self.BLUE2, self.BLUE), 25)
        self.section('Network Monitor', start, 100)

        start = self.y
        if not data['drives']:
            self.row('No mounted drives')
        for index, (mount, used, free, total, key) in enumerate(data['drives']):
            if index:
                self.line(self.LEFT, self.y + 1.5, self.RIGHT, self.y + 1.5, self.FAINT, .55)
                self.y += 5
            self.row(f'Drive {mount}')
            self.memory((used, free, total))
            if key:
                self.graph((key,), (self.BLUE,), 23)
        self.section('HDD Monitor', start, 81)
        if ctx is not None:
            ctx.restore()
        return math.ceil(self.y * scale)


def cursor():
    result = command('hyprctl', 'cursorpos')
    try:
        return tuple(map(int, result.split(', '))) if result.count(',') == 1 else None
    except ValueError:
        return None


class Widget(Gtk.Application):
    def __init__(self, settings):
        super().__init__(application_id='local.desktopwidgets.SpecsMonitor')
        self.settings = settings
        self.samples = min(600, max(10, int(settings.get('history_seconds', 60))))
        self.sampler = Sampler(self.samples, str(settings.get('interface', '')))
        self.renderer = Renderer(self.samples)
        self.window = None
        self.public_ip = None
        self.wan_pending = False
        self.drag_origin = None

    def do_activate(self):
        if self.window is not None:
            return
        if not Layer.is_supported():
            raise RuntimeError('Wayland layer-shell is required')
        self.display = Gdk.Display.get_default()
        outputs = self.display.get_monitors()
        monitors = [outputs.get_item(i) for i in range(outputs.get_n_items())]
        info = read_json(command('hyprctl', '-j', 'monitors'), [])
        saved = read_json(text(STATE), {})
        saved_output = saved.get('output') if isinstance(saved, dict) else None
        focused = next((m['name'] for m in info if m['focused']), '')
        preferred = self.settings.get('output') or saved_output or focused
        self.monitor = next((m for m in monitors if m.get_connector() == preferred),
                            next((m for m in monitors if m.get_connector() == focused), monitors[0]))
        self.output = self.monitor.get_connector()
        self.geometry = self.monitor.get_geometry()
        mon_info = next((m for m in info if m['name'] == self.output), {})
        self.minimum_top = mon_info.get('reserved', [0, 0, 0, 0])[1]
        initial = load_position(STATE, self.output) or (14, self.minimum_top + 9)
        self.right, self.top = initial
        self.data = self.sampler.sample()

        self.window = Gtk.ApplicationWindow(application=self, decorated=False, resizable=False)
        self.window.add_css_class('specs-monitor')
        css = Gtk.CssProvider()
        css.load_from_string('window.specs-monitor, window.specs-monitor > *, #forcex-canvas { background: transparent; border: 0; box-shadow: none; }')
        Gtk.StyleContext.add_provider_for_display(self.display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        Layer.init_for_window(self.window)
        Layer.set_namespace(self.window, 'specs-monitor')
        Layer.set_monitor(self.window, self.monitor)
        Layer.set_layer(self.window, Layer.Layer.BOTTOM)
        Layer.set_anchor(self.window, Layer.Edge.TOP, True)
        Layer.set_anchor(self.window, Layer.Edge.RIGHT, True)
        Layer.set_exclusive_zone(self.window, -1)
        Layer.set_keyboard_mode(self.window, Layer.KeyboardMode.NONE)
        self.area = Gtk.DrawingArea(name='forcex-canvas')
        self.area.set_draw_func(self.draw)
        self.area.set_cursor_from_name('grab')
        gesture = Gtk.GestureDrag(button=1)
        gesture.connect('drag-begin', self.drag_begin)
        gesture.connect('drag-update', self.drag_update)
        gesture.connect('drag-end', self.drag_end)
        self.area.add_controller(gesture)
        self.window.set_child(self.area)
        self.set_size()
        self.place(*initial)
        self.window.present()
        GLib.timeout_add(1000, self.tick)
        self.update_wan()
        GLib.timeout_add_seconds(300, self.update_wan)

    def set_size(self):
        base_height = self.renderer.draw(None, self.data, self.sampler.history, 1)
        preferred = max(.35, min(3., float(self.settings.get('scale', 1))))
        self.scale = min(preferred, max(1, self.geometry.height - self.minimum_top - 16) / base_height,
                         max(1, self.geometry.width - 20) / Renderer.WIDTH)
        size = (math.ceil(Renderer.WIDTH * self.scale), math.ceil(base_height * self.scale))
        if size != getattr(self, 'size', None):
            self.size = size
            self.area.set_content_width(size[0])
            self.area.set_content_height(size[1])
            self.window.set_default_size(*size)
            self.place(self.right, self.top)

    def place(self, right, top):
        self.right, self.top = clamp_position(right, max(top, self.minimum_top), self.geometry.width, self.geometry.height, *self.size)
        Layer.set_margin(self.window, Layer.Edge.TOP, self.top)
        Layer.set_margin(self.window, Layer.Edge.RIGHT, self.right)

    def draw(self, _area, ctx, _w, _h):
        self.renderer.draw(ctx, self.data, self.sampler.history, self.scale)

    def update_wan(self):
        if self.settings.get('show_wan', False) and not self.wan_pending:
            self.wan_pending = True
            def worker():
                try:
                    result = str(ipaddress.ip_address(command('curl', '-fsS', '--max-time', '5', 'https://api.ipify.org', timeout=6)))
                except ValueError:
                    result = None
                GLib.idle_add(self.wan_result, result)
            threading.Thread(target=worker, daemon=True).start()
        return GLib.SOURCE_CONTINUE

    def wan_result(self, result):
        self.public_ip, self.wan_pending = result, False
        return GLib.SOURCE_REMOVE

    def tick(self):
        self.data = self.sampler.sample()
        self.data['wan'] = self.public_ip
        self.set_size()
        self.area.queue_draw()
        return GLib.SOURCE_CONTINUE

    def drag_begin(self, gesture, x, y):
        start = cursor()
        if start is not None:
            self.drag_origin = (*start, self.right, self.top)
            self.drag_time = 0
            self.area.set_cursor_from_name('grabbing')

    def move_drag(self):
        if self.drag_origin is None:
            return
        position = cursor()
        if position is not None:
            x, y, right, top = self.drag_origin
            self.place(right - (position[0] - x), top + (position[1] - y))

    def drag_update(self, gesture, dx, dy):
        if self.drag_origin is not None and time.monotonic() - self.drag_time > .016:
            self.drag_time = time.monotonic()
            self.move_drag()

    def drag_end(self, gesture, dx, dy):
        if self.drag_origin is not None:
            self.move_drag()
            if (self.right, self.top) != self.drag_origin[2:]:
                save_position(STATE, self.right, self.top, self.output)
        self.drag_origin = None
        self.area.set_cursor_from_name('grab')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reset-position', action='store_true', help='forget the saved position; restart to apply')
    args = parser.parse_args()
    if args.reset_position:
        STATE.unlink(missing_ok=True)
        return 0
    settings = read_json(text(CONFIG / 'settings.json'), {})
    return Widget(settings).run([])


if __name__ == '__main__':
    raise SystemExit(main())
