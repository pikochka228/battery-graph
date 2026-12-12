# Battery Graph

A small Linux app that shows how your laptop battery was used: the charge level over
time and how much was used or gained each hour.

- Current charge, power in watts, and time to full or empty
- Drain rate, how long a full charge lasts, and battery health
- 6-hour, 24-hour and 7-day views, updated every 30 seconds
- Point at the charts for exact readings

It reads the battery history your system already records through UPower, so it needs no
background service and collects nothing.

## Contents

- [Requirements](#requirements)
- [Install on any Linux laptop](#install-on-any-linux-laptop)
- [Install on Arch Linux as a system package](#install-on-arch-linux-as-a-system-package)
- [Notes for Gentoo](#notes-for-gentoo)
- [Update](#update)
- [Uninstall](#uninstall)
- [Troubleshooting](#troubleshooting)

## Requirements

- A laptop running Linux, with a battery
- Python 3.8 or newer
- GTK 4, libadwaita, PyGObject and UPower

You don't need to install the libraries yourself. The installer checks for them and
offers to install anything missing. It knows the package names for
**Arch / Manjaro, Debian / Ubuntu / Mint, Fedora, openSUSE and Gentoo**.

## Install on any Linux laptop

**1. Download the app.** Open a terminal and run:

```sh
curl -LO https://raw.githubusercontent.com/pikochka228/battery-graph/main/battery_graph.py
```

Or click [`battery_graph.py`](battery_graph.py) above, then the **Download raw file** button.

**2. Run the installer** from the folder you downloaded it to:

```sh
python3 battery_graph.py --install
```

If libraries are missing, it shows the command it will run and asks first:

```
Battery Graph needs a few system libraries. This command installs them:
  sudo pacman -S --needed python-gobject python-cairo gtk4 libadwaita upower
Run it now? [Y/n]
```

Press Enter and type your password. It uses `sudo`, or `doas` if your system has that instead.

**3. Open it.** Find **Battery Graph** in your app launcher. You can also run
`~/.local/bin/battery-graph` from a terminal.

The app installs for your user only, in `~/.local`. You can delete the downloaded
`battery_graph.py` afterwards.

## Install on Arch Linux as a system package

This installs the app for all users through pacman, so `pacman -R` removes it cleanly.

```sh
git clone https://github.com/pikochka228/battery-graph
cd battery-graph/aur
makepkg -si
```

`makepkg` needs the `base-devel` group (`sudo pacman -S --needed base-devel git`).

An AUR package is planned, so `yay -S battery-graph` will work later.

## Notes for Gentoo

Follow [Install on any Linux laptop](#install-on-any-linux-laptop). The installer uses
`emerge` to get:

```
dev-python/pygobject dev-python/pycairo gui-libs/gtk gui-libs/libadwaita sys-power/upower
```

- Portage builds GTK 4 from source if you don't have it yet, which can take a while.
- The default USE flags are enough: `introspection` on `gui-libs/gtk` and
  `gui-libs/libadwaita`, and `cairo` on `dev-python/pygobject`. If you turned them off,
  turn them back on and run the installer again.
- UPower starts on demand through D-Bus, so it works with both OpenRC and systemd as
  long as D-Bus is running.

## Update

Download the new `battery_graph.py` and run `python3 battery_graph.py --install` again.
It replaces the old version.

For the Arch package: `cd battery-graph && git pull && cd aur && makepkg -si`.

## Uninstall

```sh
battery-graph --uninstall
```

If `~/.local/bin` isn't in your `PATH`, run `~/.local/bin/battery-graph --uninstall`.
For the Arch package: `sudo pacman -R battery-graph`.

The installer doesn't remove the system libraries, because other apps may use them.

## Troubleshooting

**"No battery found"**: UPower doesn't see a laptop battery. On a desktop PC this is
expected. On a laptop, check that UPower runs: `upower -e` should list a
`battery_BAT0` (or similar) entry.

**The charts are empty or mostly grey**: UPower only records history while it runs.
Grey areas are times when the laptop was off, asleep, or UPower hadn't started yet.
After a fresh install, give it a few minutes on battery.

**It doesn't appear in the launcher**: some launchers only notice new apps after you
log out and back in. Until then, start it with `~/.local/bin/battery-graph`.

**"The libraries did not install"**: the package manager printed an error just above
that message. Fix that, for example by running `sudo apt update` first on Debian/Ubuntu,
then run the installer again.

**Viewing another machine's battery**: run the app over SSH with
[waypipe](https://gitlab.freedesktop.org/mstoeckl/waypipe):
`waypipe ssh other-laptop battery-graph`.

## License

[MIT](LICENSE)
