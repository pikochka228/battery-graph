#!/usr/bin/env python3
"""Battery Graph: charge level and hourly usage from UPower history.

Set up on any Linux laptop:   python3 battery_graph.py --install
Update:                       battery-graph --update   (or the app menu)
Remove:                       battery-graph --uninstall
"""
import bisect
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

VERSION = "1.2.1"
APP_ID = "io.github.pikochka228.BatteryGraph"
SOURCE_URL = "https://raw.githubusercontent.com/pikochka228/battery-graph/main/battery_graph.py"

# ---------------------------------------------------------------- installer
# Kept above the GTK imports so it works before the libraries are installed.

PACKAGES = {
    "pacman": ["pacman", "-S", "--needed", "python-gobject", "python-cairo", "gtk4", "libadwaita", "upower"],
    "apt": ["apt", "install", "-y", "python3-gi", "python3-gi-cairo", "gir1.2-gtk-4.0", "gir1.2-adw-1", "upower"],
    "dnf": ["dnf", "install", "-y", "python3-gobject", "python3-cairo", "gtk4", "libadwaita", "upower"],
    "zypper": ["zypper", "install", "-y", "python3-gobject-Gdk", "python3-cairo", "typelib-1_0-Adw-1", "upower"],
    # Gentoo: the needed USE flags (introspection on gtk/libadwaita, cairo on pygobject) are on by default
    "emerge": ["emerge", "--noreplace", "--verbose", "dev-python/pygobject", "dev-python/pycairo",
               "gui-libs/gtk", "gui-libs/libadwaita", "sys-power/upower"],
}
PACKAGE_NOTES = {
    "emerge": ("Portage builds packages from source. If GTK 4 is not installed yet, this can take a while.",
               "On Gentoo, check that USE=introspection is enabled for gui-libs/gtk and gui-libs/libadwaita,\n"
               "and USE=cairo for dev-python/pygobject (both are on by default), then run this again."),
}

DESKTOP_ENTRY = """[Desktop Entry]
Type=Application
Name=Battery Graph
Comment=Battery charge level and hourly usage
Exec={exe}
Icon={app_id}
Terminal=false
Categories=System;Monitor;GTK;
Keywords=battery;power;usage;upower;
StartupNotify=true
"""

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect x="8" y="16" width="112" height="96" rx="18" fill="#1f2a36"/>
  <path d="M24 44 H104 M24 68 H104 M24 92 H104" stroke="#ffffff" stroke-opacity=".12" stroke-width="2"/>
  <path d="M24 88 L40 84 L52 36 L66 34 L80 52 L92 70 L104 92" fill="none" stroke="#eb6834" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>
  <path d="M24 88 L40 84 L52 36" fill="none" stroke="#3987e5" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""

HOME = os.path.expanduser("~")
DATA_DIR = os.environ.get("XDG_DATA_HOME") or os.path.join(HOME, ".local", "share")
INSTALLED = {
    "exe": os.path.join(HOME, ".local", "bin", "battery-graph"),
    "desktop": os.path.join(DATA_DIR, "applications", APP_ID + ".desktop"),
    "icon": os.path.join(DATA_DIR, "icons", "hicolor", "scalable", "apps", APP_ID + ".svg"),
}


def libraries_ok():
    check = ("import gi; gi.require_version('Gtk','4.0'); gi.require_version('Adw','1'); "
             "gi.require_version('PangoCairo','1.0'); from gi.repository import Gtk, Adw, PangoCairo; import cairo")
    python = shutil.which("python3") or sys.executable
    return (subprocess.run([python, "-c", check], capture_output=True).returncode == 0
            and shutil.which("upower") is not None)


def as_root(command):
    """Prefix a command with sudo or doas; None if neither exists and we aren't root."""
    if os.geteuid() == 0:
        return command
    root = next((tool for tool in ("sudo", "doas") if shutil.which(tool)), None)
    return [root] + command if root else None


def offer_upower_at_boot():
    """UPower only records history while it runs. Some systems start it on demand only, which leaves
    gaps from boot until an app asks for battery info. Offer to start it at boot (systemd only)."""
    if not shutil.which("systemctl"):
        return
    state = subprocess.run(["systemctl", "is-enabled", "upower"], capture_output=True, text=True).stdout.strip()
    if state != "disabled":
        return
    command = as_root(["systemctl", "enable", "--now", "upower"])
    print("\nUPower doesn't start at boot on this system, so battery history is only recorded after\n"
          "some app asks for it. That leaves gaps in the graphs. This command fixes it:\n  "
          + " ".join(command or ["systemctl", "enable", "--now", "upower"]))
    if command and input("Run it now? [Y/n] ").strip().lower() in ("", "y", "yes"):
        subprocess.run(command)


def install():
    if not libraries_ok():
        manager = next((m for m in PACKAGES if shutil.which(m)), None)
        if manager is None:
            print("Battery Graph needs GTK 4, libadwaita, PyGObject (with cairo) and UPower.\n"
                  "Install them with your package manager, then run this again.")
            return 1
        command = as_root(PACKAGES[manager])
        if command is None:
            print("Battery Graph needs a few system libraries. As root, run:\n  " + " ".join(PACKAGES[manager])
                  + "\nthen run this again as your normal user.")
            return 1
        before, after = PACKAGE_NOTES.get(manager, ("", ""))
        print("Battery Graph needs a few system libraries. This command installs them:\n  " + " ".join(command))
        if before:
            print(before)
        if input("Run it now? [Y/n] ").strip().lower() not in ("", "y", "yes"):
            return 1
        if subprocess.run(command).returncode != 0 or not libraries_ok():
            print("The libraries did not install. Fix the error above and run this again.")
            if after:
                print(after)
            return 1

    for path in INSTALLED.values():
        os.makedirs(os.path.dirname(path), exist_ok=True)
    me, exe = os.path.realpath(__file__), INSTALLED["exe"]
    from_git = os.path.isdir(os.path.join(os.path.dirname(me), ".git"))
    if os.path.lexists(exe) and (os.path.islink(exe) or from_git) and os.path.realpath(exe) != me:
        os.remove(exe)  # never write through an old link into someone's checkout
    if from_git:
        # installed from a git checkout: link to it, so edits and `git pull` take effect directly
        if not os.path.lexists(exe):
            os.symlink(me, exe)
    elif os.path.realpath(exe) != me:
        shutil.copyfile(me, exe)
    os.chmod(me if from_git else exe, 0o755)
    with open(INSTALLED["icon"], "w") as f:
        f.write(ICON_SVG)
    with open(INSTALLED["desktop"], "w") as f:
        f.write(DESKTOP_ENTRY.format(exe=INSTALLED["exe"], app_id=APP_ID))
    for cmd in (["update-desktop-database", os.path.dirname(INSTALLED["desktop"])],
                ["gtk-update-icon-cache", "-q", os.path.join(DATA_DIR, "icons", "hicolor")]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, capture_output=True)

    offer_upower_at_boot()
    print('Installed. Open "Battery Graph" from your app launcher.')
    if os.path.dirname(INSTALLED["exe"]) not in os.environ.get("PATH", "").split(":"):
        print(f"(To start it from a terminal, run {INSTALLED['exe']}.)")
    return 0


def uninstall():
    for path in INSTALLED.values():
        if os.path.exists(path):
            os.remove(path)
    print("Battery Graph removed.")
    return 0


def package_files(destdir):
    """For distro packages: write the launcher entry and icon under destdir/usr/share."""
    share = os.path.join(destdir, "usr", "share")
    files = {
        os.path.join(share, "applications", APP_ID + ".desktop"): DESKTOP_ENTRY.format(exe="battery-graph", app_id=APP_ID),
        os.path.join(share, "icons", "hicolor", "scalable", "apps", APP_ID + ".svg"): ICON_SVG,
    }
    for path, content in files.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
    return 0


def version_tuple(v):
    return tuple(int(x) for x in v.split("."))


def update():
    """Fetch the newest version. Returns (updated, message)."""
    me = os.path.realpath(__file__)
    if me.startswith("/usr/"):
        return False, ("This copy was installed as a system package. Update it the same way you installed it "
                       "(on Arch: git pull, then makepkg -si in the aur folder).")
    repo = os.path.dirname(me)
    if os.path.isdir(os.path.join(repo, ".git")):
        # running straight from a git checkout: pull instead of overwriting it
        head = ["git", "-C", repo, "rev-parse", "HEAD"]
        before = subprocess.run(head, capture_output=True, text=True).stdout
        pulled = subprocess.run(["git", "-C", repo, "pull", "--ff-only"], capture_output=True, text=True)
        if pulled.returncode != 0:
            return False, "git pull failed: " + (pulled.stderr.strip() or pulled.stdout.strip())
        if subprocess.run(head, capture_output=True, text=True).stdout == before:
            return False, f"You have the latest version ({VERSION})."
        return True, "Updated from GitHub."
    try:
        with urllib.request.urlopen(SOURCE_URL, timeout=15) as response:
            data = response.read()
    except OSError as e:
        return False, f"Could not reach GitHub: {getattr(e, 'reason', e)}"
    found = re.search(rb'^VERSION = "([0-9.]+)"', data, re.M)
    if not found:
        return False, "The downloaded file doesn't look like Battery Graph, so nothing was changed."
    latest = found.group(1).decode()
    if version_tuple(latest) <= version_tuple(VERSION):
        return False, f"You have the latest version ({VERSION})."
    tmp = me + ".new"
    with open(tmp, "wb") as f:
        f.write(data)
    os.chmod(tmp, 0o755)
    os.replace(tmp, me)
    return True, f"Updated {VERSION} → {latest}."


if __name__ == "__main__" and sys.argv[1:2] == ["--update"]:
    updated, message = update()
    print(message + (" Reopen Battery Graph to use it." if updated else ""))
    sys.exit(0)
if __name__ == "__main__" and sys.argv[1:2] == ["--install"]:
    sys.exit(install())
if __name__ == "__main__" and sys.argv[1:2] == ["--uninstall"]:
    sys.exit(uninstall())
if __name__ == "__main__" and sys.argv[1:2] == ["--package-files"] and len(sys.argv) == 3:
    sys.exit(package_files(sys.argv[2]))

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("PangoCairo", "1.0")
    from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango, PangoCairo
except (ImportError, ValueError):
    sys.exit("Battery Graph is missing GTK 4 or libadwaita. Run: python3 battery_graph.py --install")

UPOWER = "org.freedesktop.UPower"
DEVICE_IFACE = "org.freedesktop.UPower.Device"

CHARGING, DISCHARGING, FULL, PENDING_CHARGE = 1, 2, 4, 5
ON_AC = (CHARGING, FULL, PENDING_CHARGE)
STATE_NAMES = {1: "Charging", 2: "On battery", 3: "Empty", 4: "Full, on AC",
               5: "Plugged in, not charging", 6: "On battery"}

RANGES = [("6 hours", 6 * 3600, 3600), ("24 hours", 86400, 3600), ("7 days", 7 * 86400, 86400)]
GAP = 900            # samples further apart than this are treated as "not recorded"
REFRESH_SECONDS = 30

PALETTE = {  # (light, dark)
    "charge": ("#2a78d6", "#3987e5"),
    "drain": ("#eb6834", "#d95926"),
}

CSS = """
.stat { padding: 12px 14px; }
.stat-value { font-size: 1.35em; font-weight: 600; font-feature-settings: "tnum"; }
.now-value { font-size: 2.2em; font-weight: 700; font-feature-settings: "tnum"; }
.chart-card { padding: 14px 14px 8px 14px; }
"""


# ---------------------------------------------------------------- helpers

def hex_rgba(hexstr, alpha=1.0):
    h = hexstr.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, alpha)


def is_dark():
    return Adw.StyleManager.get_default().get_dark()


def accent(name, alpha=1.0):
    return hex_rgba(PALETTE[name][1 if is_dark() else 0], alpha)


def align_local(t, step):
    """Start of the local-time hour/day that contains t."""
    return t - (t + time.localtime(t).tm_gmtoff) % step


def fmt_duration(seconds):
    seconds = int(seconds)
    h, m = divmod(seconds // 60, 60)
    if h and m:
        return f"{h} h {m:02d} min"
    return f"{h} h" if h else f"{m} min"


def fmt_clock(t, with_day=False):
    return time.strftime("%a %H:%M" if with_day else "%H:%M", time.localtime(t))


# ---------------------------------------------------------------- data

class Battery:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.path = self._find()

    def _call(self, path, iface, method, args, reply):
        return self.bus.call_sync(UPOWER, path, iface, method, args, GLib.VariantType(reply),
                                  Gio.DBusCallFlags.NONE, -1, None).unpack()

    def _find(self):
        (paths,) = self._call("/org/freedesktop/UPower", UPOWER, "EnumerateDevices", None, "(ao)")
        for path in paths:
            props = self.props(path)
            if props.get("Type") == 2 and props.get("PowerSupply"):
                return path
        return None

    def props(self, path=None):
        (props,) = self._call(path or self.path, "org.freedesktop.DBus.Properties", "GetAll",
                              GLib.Variant("(s)", (DEVICE_IFACE,)), "(a{sv})")
        return props

    def history(self, kind, span):
        (rows,) = self._call(self.path, DEVICE_IFACE, "GetHistory",
                             GLib.Variant("(suu)", (kind, span, 6000)), "(a(udu))")
        # state 0 rows are placeholders UPower writes when it starts; skip them
        return sorted((int(t), v, s) for t, v, s in rows if s != 0)


class Model:
    def __init__(self, points, rates, t0, t1, bucket):
        self.t0, self.t1, self.bucket = t0, t1, bucket
        self.points = [p for p in points if p[0] >= t0]
        self.times = [p[0] for p in self.points]
        self.rates = [r for r in rates if r[0] >= t0]
        self.rate_times = [r[0] for r in self.rates]
        self.segments, self.dashed, self.ac_bands, self.gaps = [], [], [], []
        self.battery_seconds = 0
        self._build()

    def _band(self, bands, a, b):
        if bands and a <= bands[-1][1] + 1:
            bands[-1][1] = max(bands[-1][1], b)
        else:
            bands.append([a, b])

    def _build(self):
        pts = self.points
        starts = [align_local(self.t0, self.bucket) + i * self.bucket
                  for i in range(int((self.t1 - align_local(self.t0, self.bucket)) // self.bucket) + 1)]
        self.buckets = {s: {"drain": 0.0, "charge": 0.0, "w_out": [], "w_in": []} for s in starts}
        if not pts:
            return
        if pts[0][0] - self.t0 > GAP:
            self._band(self.gaps, self.t0, pts[0][0])
        seg = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            dt = b[0] - a[0]
            if dt > GAP and a[2] != FULL:
                # UPower only logs changes, so a long silence after "full" still means on AC;
                # any other silence means the service was off or the machine slept.
                self._band(self.gaps, a[0], b[0])
                self.dashed.append((a, b))
                self.segments.append(seg)
                seg = [b]
                continue
            seg.append(b)
            if a[2] in ON_AC:
                self._band(self.ac_bands, a[0], b[0])
            key = align_local(a[0], self.bucket)
            bucket = self.buckets.get(key)
            if bucket is None:
                continue
            if a[2] == DISCHARGING and b[2] == DISCHARGING:
                bucket["drain"] += a[1] - b[1]
                self.battery_seconds += dt
            elif a[2] in ON_AC and b[2] in ON_AC:
                bucket["charge"] += b[1] - a[1]
        self.segments.append(seg)
        if pts[-1][2] in ON_AC:
            self._band(self.ac_bands, pts[-1][0], self.t1)
        for t, watts, state in self.rates:
            bucket = self.buckets.get(align_local(t, self.bucket))
            if bucket is not None and watts > 0:
                if state == DISCHARGING:
                    bucket["w_out"].append(watts)
                elif state == CHARGING:
                    bucket["w_in"].append(watts)
        self.rows = []
        for start in starts:
            b = self.buckets[start]
            self.rows.append({
                "start": start,
                "used": max(0.0, b["drain"]),
                "gained": max(0.0, b["charge"]),
                "w_out": sum(b["w_out"]) / len(b["w_out"]) if b["w_out"] else None,
                "w_in": sum(b["w_in"]) / len(b["w_in"]) if b["w_in"] else None,
            })

    @property
    def used_total(self):
        return sum(r["used"] for r in self.rows) if self.points else 0.0

    @property
    def avg_watts_out(self):
        w = [r[1] for r in self.rates if r[2] == DISCHARGING and r[1] > 0]
        return sum(w) / len(w) if w else None

    def nearest(self, t):
        if not self.points:
            return None
        i = bisect.bisect_left(self.times, t)
        cands = [self.points[j] for j in (i - 1, i) if 0 <= j < len(self.points)]
        return min(cands, key=lambda p: abs(p[0] - t))

    def rate_at(self, t):
        i = bisect.bisect_left(self.rate_times, t)
        cands = [self.rates[j] for j in (i - 1, i) if 0 <= j < len(self.rates)]
        cands = [r for r in cands if abs(r[0] - t) <= 90]
        return min(cands, key=lambda r: abs(r[0] - t))[1] if cands else None

    def in_gap(self, t):
        return any(a <= t < b for a, b in self.gaps)


# ---------------------------------------------------------------- drawing

class Chart(Gtk.DrawingArea):
    MARGIN = (46, 14, 10, 26)  # left, right, top, bottom

    def __init__(self, height):
        super().__init__()
        self.model = None
        self.hover = None
        self.set_content_height(height)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: self._set_hover((x, y)))
        motion.connect("leave", lambda _c: self._set_hover(None))
        self.add_controller(motion)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.queue_draw())

    def _set_hover(self, pos):
        self.hover = pos
        self.queue_draw()

    def set_model(self, model):
        self.model = model
        self.queue_draw()

    def fg(self, alpha=1.0):
        try:
            c = self.get_color()
        except AttributeError:  # GTK < 4.10
            c = self.get_style_context().get_color()
        return (c.red, c.green, c.blue, alpha)

    def layout(self, text, size=8.5, bold=False):
        lay = self.create_pango_layout(text)
        desc = self.get_pango_context().get_font_description().copy()
        desc.set_size(int(size * Pango.SCALE))
        if bold:
            desc.set_weight(Pango.Weight.BOLD)
        lay.set_font_description(desc)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_font_features_new("tnum=1"))
        lay.set_attributes(attrs)
        return lay

    def text(self, cr, s, x, y, color, align="left", size=8.5):
        lay = self.layout(s, size)
        w, h = lay.get_pixel_size()
        if align == "center":
            x -= w / 2
        elif align == "right":
            x -= w
        cr.set_source_rgba(*color)
        cr.move_to(x, y - h / 2)
        PangoCairo.show_layout(cr, lay)

    def tooltip(self, cr, x, y, width, height, headline, lines):
        lays = [self.layout(headline, 11, bold=True)] + [self.layout(s, 8.5) for s in lines]
        sizes = [lay.get_pixel_size() for lay in lays]
        bw = max(w for w, _ in sizes) + 20
        bh = sum(h for _, h in sizes) + 14 + 2 * (len(lays) - 1)
        bx = x + 14 if x + 14 + bw < width else x - 14 - bw
        by = min(max(4, y - bh / 2), height - bh - 4)
        self.rounded(cr, bx, by, bw, bh, 7)
        cr.set_source_rgba(*(hex_rgba("#26292d") if is_dark() else hex_rgba("#ffffff")))
        cr.fill_preserve()
        cr.set_source_rgba(*self.fg(0.18))
        cr.set_line_width(1)
        cr.stroke()
        ty = by + 7
        for i, (lay, (_, h)) in enumerate(zip(lays, sizes)):
            cr.set_source_rgba(*self.fg(1.0 if i == 0 else 0.72))
            cr.move_to(bx + 10, ty)
            PangoCairo.show_layout(cr, lay)
            ty += h + 2

    @staticmethod
    def rounded(cr, x, y, w, h, r):
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def time_ticks(self, width):
        """(time, label-or-None) pairs for the x axis."""
        m = self.model
        span = m.t1 - m.t0
        if span > 2 * 86400:
            step, every = 6 * 3600, 4
            fmt = "%a %d"
        else:
            step = 3600
            every = 1 if span <= 6 * 3600 and width > 420 else 2 if width > 760 else 3 if width > 480 else 6
            fmt = "%H:%M"
        t = align_local(m.t0, step) + step
        out = []
        while t <= m.t1:
            n = ((t + time.localtime(t).tm_gmtoff) // step) % (86400 // step)
            label = time.strftime(fmt, time.localtime(t)) if n % every == 0 else None
            out.append((t, label))
            t += step
        return out

    def empty(self, cr, width, height, msg):
        self.text(cr, msg, width / 2, height / 2, self.fg(0.55), "center", 10)

    def _draw(self, _area, cr, width, height):
        raise NotImplementedError


class LevelChart(Chart):
    def _draw(self, _area, cr, width, height):
        m = self.model
        if not m or not m.points:
            self.empty(cr, width, height, "No battery history recorded in this period yet")
            return
        L, R, T, B = self.MARGIN
        iw, ih = width - L - R, height - T - B
        span = m.t1 - m.t0

        def X(t):
            return L + (t - m.t0) / span * iw

        def Y(p):
            return T + (1 - p / 100) * ih

        for a, b in m.ac_bands:
            cr.set_source_rgba(*accent("charge", 0.18 if is_dark() else 0.11))
            cr.rectangle(X(a), T, max(1, X(b) - X(a)), ih)
            cr.fill()
        for a, b in m.gaps:
            cr.set_source_rgba(*self.fg(0.07))
            cr.rectangle(X(a), T, max(1, X(b) - X(a)), ih)
            cr.fill()

        cr.set_line_width(1)
        for p in (0, 25, 50, 75, 100):
            cr.set_source_rgba(*self.fg(0.09))
            cr.move_to(L, Y(p) + 0.5)
            cr.line_to(width - R, Y(p) + 0.5)
            cr.stroke()
            self.text(cr, f"{p}%", L - 6, Y(p), self.fg(0.6), "right")
        for t, label in self.time_ticks(width):
            cr.set_source_rgba(*self.fg(0.35))
            cr.move_to(X(t) + 0.5, T + ih)
            cr.line_to(X(t) + 0.5, T + ih + (5 if label else 3))
            cr.stroke()
            if label:
                self.text(cr, label, X(t), height - 9, self.fg(0.6), "center")

        cr.set_line_join(1)  # round
        cr.set_line_cap(1)
        for seg in m.segments:
            if len(seg) < 2:
                continue
            cr.move_to(X(seg[0][0]), Y(0))
            for t, p, _ in seg:
                cr.line_to(X(t), Y(p))
            cr.line_to(X(seg[-1][0]), Y(0))
            cr.close_path()
            cr.set_source_rgba(*self.fg(0.06))
            cr.fill()
            cr.move_to(X(seg[0][0]), Y(seg[0][1]))
            for t, p, _ in seg[1:]:
                cr.line_to(X(t), Y(p))
            cr.set_source_rgba(*self.fg(0.9))
            cr.set_line_width(2)
            cr.stroke()
        cr.set_dash([4, 4])
        cr.set_line_width(1.5)
        for a, b in m.dashed:
            cr.move_to(X(a[0]), Y(a[1]))
            cr.line_to(X(b[0]), Y(b[1]))
            cr.set_source_rgba(*self.fg(0.45))
            cr.stroke()
        cr.set_dash([])

        last = m.points[-1]
        self.dot(cr, X(last[0]), Y(last[1]),
                 accent("charge") if last[2] in ON_AC else accent("drain"))

        if self.hover and L <= self.hover[0] <= width - R:
            hx, hy = self.hover
            t = m.t0 + (hx - L) / iw * span
            p = m.nearest(t)
            many_days = span > 2 * 86400
            if m.in_gap(t) and abs(p[0] - t) > GAP:
                self.crosshair(cr, hx, T, ih)
                self.tooltip(cr, hx, hy, width, height, fmt_clock(t, many_days),
                             ["Not recorded (asleep, off, or UPower not running)"])
            else:
                self.crosshair(cr, X(p[0]), T, ih)
                self.dot(cr, X(p[0]), Y(p[1]), self.fg(0.95))
                detail = f"{fmt_clock(p[0], many_days)} · {STATE_NAMES.get(p[2], 'Unknown')}"
                watts = m.rate_at(p[0])
                lines = [detail] + ([f"{watts:.1f} W"] if watts else [])
                self.tooltip(cr, X(p[0]), hy, width, height, f"{p[1]:.1f}%", lines)

    def crosshair(self, cr, x, top, h):
        cr.set_source_rgba(*self.fg(0.4))
        cr.set_line_width(1)
        cr.move_to(round(x) + 0.5, top)
        cr.line_to(round(x) + 0.5, top + h)
        cr.stroke()

    def dot(self, cr, x, y, color):
        cr.arc(x, y, 6, 0, 2 * math.pi)
        cr.set_source_rgba(*(hex_rgba("#1e2023") if is_dark() else hex_rgba("#ffffff")))
        cr.fill()
        cr.arc(x, y, 4.2, 0, 2 * math.pi)
        cr.set_source_rgba(*color)
        cr.fill()


class UsageChart(Chart):
    def _draw(self, _area, cr, width, height):
        m = self.model
        if not m or not m.points:
            self.empty(cr, width, height, "Nothing to show yet")
            return
        L, R, T, B = self.MARGIN
        iw, ih = width - L - R, height - T - B
        rows = m.rows
        top = max(10, math.ceil(max(r["gained"] for r in rows) / 10) * 10)
        bottom = max(10, math.ceil(max(r["used"] for r in rows) / 10) * 10)
        total = top + bottom
        step = 10 if total <= 60 else 20 if total <= 140 else 50

        def Y(v):
            return T + (top - v) / total * ih

        n = len(rows)
        bw = iw / n
        pad = max(2.0, bw * 0.18)
        hover_i = None
        if self.hover and L <= self.hover[0] < width - R:
            hover_i = min(n - 1, int((self.hover[0] - L) / bw))
            cr.set_source_rgba(*self.fg(0.07))
            cr.rectangle(L + hover_i * bw, T, bw, ih)
            cr.fill()

        cr.set_line_width(1)
        v = -(bottom // step) * step
        while v <= top:
            cr.set_source_rgba(*self.fg(0.35 if v == 0 else 0.09))
            cr.move_to(L, round(Y(v)) + 0.5)
            cr.line_to(width - R, round(Y(v)) + 0.5)
            cr.stroke()
            self.text(cr, f"+{v}" if v > 0 else str(v), L - 6, Y(v), self.fg(0.6), "right")
            v += step

        daily = m.bucket >= 86400
        every = next((k for k in (1, 2, 3, 4, 6, 12) if k * bw >= 46), 12)
        for i, r in enumerate(rows):
            x0, w = L + i * bw + pad / 2, bw - pad
            if daily or time.localtime(r["start"]).tm_hour % every == 0:
                label = time.strftime("%a %d" if daily else "%H:00", time.localtime(r["start"]))
                self.text(cr, label, x0 + w / 2, height - 9, self.fg(0.6), "center")
            self.bar(cr, x0, w, r["gained"], Y, accent("charge"))
            self.bar(cr, x0, w, -r["used"], Y, accent("drain"))
            if w >= 20:
                if r["gained"] >= 4:
                    self.text(cr, f"{r['gained']:.0f}", x0 + w / 2, Y(r["gained"]) - 8, self.fg(0.7), "center")
                if r["used"] >= 4:
                    self.text(cr, f"{r['used']:.0f}", x0 + w / 2, Y(-r["used"]) + 8, self.fg(0.7), "center")

        if hover_i is not None:
            r = rows[hover_i]
            end = r["start"] + m.bucket
            when = (time.strftime("%A %d %b", time.localtime(r["start"])) if daily
                    else f"{fmt_clock(r['start'])}–{fmt_clock(end)}")
            lines = [when]
            if r["used"] >= 0.05:
                lines.append(f"Used {r['used']:.1f}%" + (f" · avg {r['w_out']:.1f} W" if r["w_out"] else ""))
            if r["gained"] >= 0.05:
                lines.append(f"Gained {r['gained']:.1f}%" + (f" · avg {r['w_in']:.1f} W in" if r["w_in"] else ""))
            if len(lines) == 1:
                lines.append("No change recorded")
            net = r["gained"] - r["used"]
            self.tooltip(cr, self.hover[0], self.hover[1], width, height,
                         f"{net:+.1f} pts".replace("-", "−"), lines)

    def bar(self, cr, x, w, v, Y, color):
        if abs(v) < 0.05:
            return
        y0, y1 = Y(0), Y(v)
        h = abs(y1 - y0)
        r = min(3.0, h, w / 2)
        if v > 0:
            cr.move_to(x, y0)
            cr.line_to(x, y1 + r)
            cr.arc(x + r, y1 + r, r, math.pi, 3 * math.pi / 2)
            cr.arc(x + w - r, y1 + r, r, 3 * math.pi / 2, 2 * math.pi)
            cr.line_to(x + w, y0)
        else:
            cr.move_to(x, y0)
            cr.line_to(x, y1 - r)
            cr.arc_negative(x + r, y1 - r, r, math.pi, math.pi / 2)
            cr.arc_negative(x + w - r, y1 - r, r, math.pi / 2, 0)
            cr.line_to(x + w, y0)
        cr.close_path()
        cr.set_source_rgba(*color)
        cr.fill()


class Swatch(Gtk.DrawingArea):
    def __init__(self, paint):
        super().__init__()
        self.paint = paint
        self.set_content_width(14)
        self.set_content_height(10)
        self.set_valign(Gtk.Align.CENTER)
        self.set_draw_func(self._draw)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.queue_draw())

    def _draw(self, _a, cr, w, h):
        self.paint(self, cr, w, h)


def legend(items):
    box = Gtk.Box(spacing=16, margin_bottom=4)
    for paint, label in items:
        item = Gtk.Box(spacing=6)
        item.append(Swatch(paint))
        lab = Gtk.Label(label=label)
        lab.add_css_class("caption")
        lab.add_css_class("dim-label")
        item.append(lab)
        box.append(item)
    return box


def fill_swatch(color_fn):
    def paint(widget, cr, w, h):
        cr.set_source_rgba(*color_fn(widget))
        Chart.rounded(cr, 0, 0, w, h, 2)
        cr.fill()
    return paint


def line_swatch(widget, cr, w, h):
    c = widget.get_color() if hasattr(widget, "get_color") else widget.get_style_context().get_color()
    cr.set_source_rgba(c.red, c.green, c.blue, 0.9)
    cr.rectangle(0, h / 2 - 1, w, 2)
    cr.fill()


def fg_of(widget, alpha):
    c = widget.get_color() if hasattr(widget, "get_color") else widget.get_style_context().get_color()
    return (c.red, c.green, c.blue, alpha)


# ---------------------------------------------------------------- per-app CPU use

# A process whose parent is one of these is treated as an app of its own.
SESSION_ROOTS = {"systemd", "init", "niri", "sway", "Hyprland", "river", "labwc", "wayfire", "gnome-shell",
                 "kwin_wayland", "kwin_x11", "plasmashell", "ksmserver", "startplasma-wayland",
                 "gnome-session-binary", "xfce4-session", "ly", "ly-dm", "login", "sshd", "gdm-wayland-session",
                 "sddm-helper", "lightdm", "kded6", "dbus-daemon", "dbus-broker"}
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh", "tcsh", "nu", "xonsh"}
CPU_WINDOW = 300     # seconds of history the per-app list covers
CPU_SAMPLE = 5       # seconds between samples


class ProcessSampler:
    """Samples /proc and reports CPU time per app over a rolling window."""

    def __init__(self):
        self.tick = os.sysconf("SC_CLK_TCK")
        self.samples = []  # [(time, {pid: (ppid, comm, ticks, start)})]

    @staticmethod
    def _read():
        procs = {}
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            try:
                with open(f"/proc/{name}/stat") as f:
                    raw = f.read()
            except OSError:
                continue
            comm = raw[raw.index("(") + 1:raw.rindex(")")]
            fields = raw[raw.rindex(")") + 2:].split()
            procs[int(name)] = (int(fields[1]), comm, int(fields[11]) + int(fields[12]), int(fields[19]))
        return procs

    def sample(self):
        now = time.monotonic()
        self.samples.append((now, self._read()))
        while len(self.samples) > 2 and now - self.samples[1][0] >= CPU_WINDOW:
            self.samples.pop(0)

    def _app_of(self, pid, procs, cache):
        if pid in cache:
            return cache[pid]
        p = pid
        if procs[p][0] == 2 or p == 2:
            cache[pid] = 0  # kernel threads
            return 0
        while True:
            parent = procs[p][0]
            if parent <= 1 or parent not in procs:
                break
            pcomm = procs[parent][1]
            if pcomm in SESSION_ROOTS or pcomm in SHELLS:
                break
            p = parent
        cache[pid] = p
        return p

    @staticmethod
    def _name(pid, comm):
        if pid == 0:
            return "Linux kernel"
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            argv = []
        name = os.path.basename(argv[0]) if argv else comm
        if name.startswith("python") and len(argv) > 1 and not argv[1].startswith("-"):
            name = os.path.basename(argv[1])
        for suffix in ("-bin", ".bin", ".py", ".sh"):
            if name.endswith(suffix):
                name = name[:-len(suffix)]
        if name == "battery_graph":
            name = "battery-graph"
        return (name[:1].upper() + name[1:]) if name.islower() else name

    def usage(self):
        """[(app name, % of one CPU core, process count)] over the covered window, busiest first."""
        if len(self.samples) < 2:
            return [], 0
        (t0, old), (t1, new) = self.samples[0], self.samples[-1]
        span = t1 - t0
        cache, apps = {}, {}
        for pid, (_ppid, _comm, ticks, start) in new.items():
            before = old.get(pid)
            used = ticks - before[2] if before and before[3] == start else ticks
            if used <= 0:
                continue
            app = self._app_of(pid, new, cache)
            entry = apps.setdefault(app, [0, set()])
            entry[0] += used
            entry[1].add(pid)
        rows = [(self._name(app, new[app][1] if app in new else ""), ticks / self.tick / span * 100, len(pids))
                for app, (ticks, pids) in apps.items()]
        merged = {}
        for name, pct, count in rows:
            m = merged.setdefault(name, [0.0, 0])
            m[0] += pct
            m[1] += count
        out = sorted(((n, p, c) for n, (p, c) in merged.items()), key=lambda r: -r[1])
        return out, span


class UsageBar(Gtk.DrawingArea):
    def __init__(self):
        super().__init__(hexpand=True, valign=Gtk.Align.CENTER)
        self.fraction = 0.0
        self.set_content_height(8)
        self.set_draw_func(self._draw)
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.queue_draw())

    def set_fraction(self, f):
        self.fraction = max(0.0, min(1.0, f))
        self.queue_draw()

    def _draw(self, _a, cr, w, h):
        cr.set_source_rgba(*fg_of(self, 0.08))
        Chart.rounded(cr, 0, 0, w, h, h / 2)
        cr.fill()
        if self.fraction > 0:
            cr.set_source_rgba(*accent("drain"))
            Chart.rounded(cr, 0, 0, max(h, w * self.fraction), h, h / 2)
            cr.fill()


class AppUsage(Gtk.Box):
    ROWS = 8

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["card", "chart-card"])
        self.append(Gtk.Label(label="What's using the most", xalign=0, css_classes=["heading"]))
        self.caption = Gtk.Label(xalign=0, wrap=True, css_classes=["caption", "dim-label"])
        self.append(self.caption)
        grid = Gtk.Grid(column_spacing=12, row_spacing=8, margin_top=8, margin_bottom=6)
        self.rows = []
        for i in range(self.ROWS):
            name = Gtk.Label(xalign=0, width_chars=18, max_width_chars=24, ellipsize=Pango.EllipsizeMode.END)
            bar = UsageBar()
            value = Gtk.Label(xalign=1, width_chars=10, css_classes=["numeric"])
            for col, w in enumerate((name, bar, value)):
                grid.attach(w, col, i, 1, 1)
            self.rows.append((name, bar, value))
        self.append(grid)
        self.sampler = ProcessSampler()
        self.sampler.sample()
        GLib.timeout_add_seconds(2, self._first)  # quick first reading, then every CPU_SAMPLE seconds

    def _first(self):
        self._tick()
        GLib.timeout_add_seconds(CPU_SAMPLE, self._tick)
        return GLib.SOURCE_REMOVE

    def _tick(self):
        self.sampler.sample()
        apps, span = self.sampler.usage()
        minutes = span / 60
        window = f"{minutes:.0f} min" if minutes >= 1.5 else f"{span:.0f} s"
        self.caption.set_label(
            f"CPU use by app over the last {window} (100% = one core). Busy apps drain the battery fastest. "
            "The screen, Wi-Fi and graphics also use power but aren't counted here.")
        top = apps[:self.ROWS - 1]
        rest = apps[self.ROWS - 1:]
        if rest:
            top.append(("Everything else", sum(r[1] for r in rest), sum(r[2] for r in rest)))
        biggest = max((r[1] for r in top), default=1) or 1
        for i, (name, bar, value) in enumerate(self.rows):
            visible = i < len(top)
            for w in (name, bar, value):
                w.set_visible(visible)
            if visible:
                app, pct, count = top[i]
                name.set_label(app)
                name.set_tooltip_text(f"{app} · {count} process{'es' if count != 1 else ''}")
                bar.set_fraction(pct / biggest)
                value.set_label(f"{pct:.1f}%")
        return GLib.SOURCE_CONTINUE


# ---------------------------------------------------------------- window

class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Battery Graph", default_width=1000, default_height=820)
        self.range_index = 1
        try:
            self.battery = Battery()
        except GLib.Error as e:
            self.battery = None
            self.error = e.message

        header = Adw.HeaderBar()
        switcher = Gtk.Box(css_classes=["linked"])
        first = None
        for i, (label, _span, _bucket) in enumerate(RANGES):
            btn = Gtk.ToggleButton(label=label, active=(i == self.range_index))
            if first:
                btn.set_group(first)
            else:
                first = btn
            btn.connect("toggled", self._on_range, i)
            switcher.append(btn)
        header.set_title_widget(switcher)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh")
        refresh.connect("clicked", lambda *_: self.refresh())
        header.pack_end(refresh)
        menu = Gio.Menu()
        menu.append("Check for updates", "win.update")
        header.pack_start(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu"))
        action = Gio.SimpleAction.new("update", None)
        action.connect("activate", lambda *_: self.check_for_updates(action))
        self.add_action(action)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.append(header)
        self.toasts = Adw.ToastOverlay(child=root)
        self.set_content(self.toasts)

        if not self.battery or not self.battery.path:
            root.append(Adw.StatusPage(
                icon_name="battery-missing-symbolic", vexpand=True, title="No battery found",
                description=getattr(self, "error", "UPower reports no laptop battery on this computer.")))
            return

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                       margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        clamp = Adw.Clamp(maximum_size=1100, child=body)
        root.append(Gtk.ScrolledWindow(vexpand=True, child=clamp, hscrollbar_policy=Gtk.PolicyType.NEVER))

        now = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.now_value = Gtk.Label(xalign=0, css_classes=["now-value"])
        self.now_detail = Gtk.Label(xalign=0, css_classes=["dim-label"], wrap=True)
        now.append(self.now_value)
        now.append(self.now_detail)
        body.append(now)

        self.stats = {}
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                           min_children_per_line=2, max_children_per_line=4,
                           column_spacing=12, row_spacing=12)
        for key, caption in (("used", "Used on battery"), ("rate", "Drain rate"),
                             ("runtime", "Full charge lasts"), ("health", "Battery health")):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, css_classes=["card", "stat"])
            cap = Gtk.Label(label=caption, xalign=0, css_classes=["caption", "dim-label"])
            val = Gtk.Label(xalign=0, css_classes=["stat-value"])
            det = Gtk.Label(xalign=0, css_classes=["caption", "dim-label"], wrap=True)
            for w in (cap, val, det):
                card.append(w)
            self.stats[key] = (val, det)
            flow.append(card)
        body.append(flow)

        self.level = LevelChart(280)
        body.append(self.chart_card(
            "Charge level", "Percent of current full capacity. Point at the line for exact readings.",
            legend([(line_swatch, "Battery %"),
                    (fill_swatch(lambda w: accent("charge", 0.25)), "Charging / on AC"),
                    (fill_swatch(lambda w: fg_of(w, 0.12)), "Not recorded")]),
            self.level))

        self.usage = UsageChart(240)
        self.usage_title = Gtk.Label(xalign=0, css_classes=["heading"])
        body.append(self.chart_card(
            self.usage_title, "Percentage points used on battery (below the line) and gained while charging (above).",
            legend([(fill_swatch(lambda w: accent("drain")), "Used on battery"),
                    (fill_swatch(lambda w: accent("charge")), "Gained charging")]),
            self.usage))

        body.append(AppUsage())

        self.updated = Gtk.Label(xalign=0, css_classes=["caption", "dim-label"])
        body.append(self.updated)

        self.refresh()
        GLib.timeout_add_seconds(REFRESH_SECONDS, self._tick)

    def chart_card(self, title, caption, legend_box, chart):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["card", "chart-card"])
        card.append(title if isinstance(title, Gtk.Widget) else Gtk.Label(label=title, xalign=0, css_classes=["heading"]))
        card.append(Gtk.Label(label=caption, xalign=0, wrap=True, css_classes=["caption", "dim-label"]))
        card.append(legend_box)
        card.append(chart)
        return card

    def _on_range(self, button, index):
        if button.get_active():
            self.range_index = index
            self.refresh()

    def _tick(self):
        self.refresh()
        return GLib.SOURCE_CONTINUE

    def refresh(self):
        _label, span, bucket = RANGES[self.range_index]
        now = int(time.time())
        try:
            props = self.battery.props()
            points = self.battery.history("charge", span)
            rates = self.battery.history("rate", span)
        except GLib.Error as e:
            self.updated.set_label(f"Could not read UPower: {e.message}")
            return
        model = Model(points, rates, now - span, now, bucket)
        self.level.set_model(model)
        self.usage.set_model(model)
        self.usage_title.set_label("Used and gained per day" if bucket >= 86400 else "Used and gained per hour")
        self.show_now(props)
        self.show_stats(props, model)
        self.updated.set_label(f"Battery Graph {VERSION} · UPower · {props.get('Model') or 'battery'} · "
                               f"updated {fmt_clock(now)}, refreshes every {REFRESH_SECONDS} s")

    def check_for_updates(self, action):
        action.set_enabled(False)
        self.toasts.add_toast(Adw.Toast(title="Checking for updates…", timeout=2))

        def work():
            try:
                result = update()
            except Exception as e:  # keep the window alive whatever happens
                result = (False, f"Update failed: {e}")
            GLib.idle_add(done, *result)

        def done(updated, message):
            action.set_enabled(True)
            toast = Adw.Toast(title=message, timeout=0 if updated else 4)
            if updated:
                toast.set_button_label("Restart")
                toast.connect("button-clicked", lambda *_: self.restart())
            self.toasts.add_toast(toast)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, daemon=True).start()

    def restart(self):
        exe = os.path.realpath(__file__)
        os.execv(sys.executable, [sys.executable, exe])

    def show_now(self, props):
        pct = props.get("Percentage", 0.0)
        state = props.get("State", 0)
        watts = props.get("EnergyRate", 0.0)
        self.now_value.set_label(f"{pct:.0f}% · {STATE_NAMES.get(state, 'Unknown')}")
        if state == CHARGING:
            ttf = props.get("TimeToFull", 0)
            detail = f"Charging at {watts:.1f} W" + (f" · full in {fmt_duration(ttf)}" if ttf > 0 else "")
        elif state == DISCHARGING:
            tte = props.get("TimeToEmpty", 0)
            detail = f"Using {watts:.1f} W" + (f" · about {fmt_duration(tte)} left" if tte > 0 else "")
        else:
            detail = "Plugged in"
        self.now_detail.set_label(detail)

    def show_stats(self, props, model):
        hours = model.battery_seconds / 3600
        used = model.used_total
        self.set_stat("used", f"{used:.0f}%",
                      f"over {fmt_duration(model.battery_seconds)} unplugged" if hours else "Not unplugged in this period")
        if hours >= 0.25 and used > 0:
            rate = used / hours
            watts = model.avg_watts_out
            self.set_stat("rate", f"≈{rate:.1f} %/h", f"about {watts:.1f} W average draw" if watts else "")
            self.set_stat("runtime", f"≈{fmt_duration(100 / rate * 3600)}", "at this period's drain rate")
        else:
            self.set_stat("rate", "–", "needs at least 15 min on battery")
            self.set_stat("runtime", "–", "needs at least 15 min on battery")
        cap = props.get("Capacity", 0.0)
        full, design = props.get("EnergyFull", 0.0), props.get("EnergyFullDesign", 0.0)
        cycles = props.get("ChargeCycles", -1)
        detail = f"{full:.1f} of {design:.1f} Wh" + (f" · {cycles} cycles" if cycles and cycles > 0 else "")
        self.set_stat("health", f"{cap:.1f}%" if cap else "–", detail)

    def set_stat(self, key, value, detail):
        val, det = self.stats[key]
        val.set_label(value)
        det.set_label(detail)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        if hasattr(css, "load_from_string"):  # GTK 4.12+
            css.load_from_string(CSS)
        else:  # older GTK 4 takes bytes only
            css.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        win = self.get_active_window() or Window(self)
        win.present()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
