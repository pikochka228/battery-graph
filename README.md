# Battery Graph

A small GTK4 app that graphs your laptop battery from UPower's history:
charge level over time and how much was used or gained each hour (or day, in the 7-day view).

- Current charge, power in watts, and time to full or empty
- Drain rate, how long a full charge lasts, and battery health
- 6-hour, 24-hour and 7-day views, updating every 30 seconds
- Point at the charts for exact readings

## Install

### Any Linux laptop

Download [`battery_graph.py`](https://raw.githubusercontent.com/pikochka228/battery-graph/main/battery_graph.py) and run:

    python3 battery_graph.py --install

If GTK 4, libadwaita or UPower are missing, it shows the install command for your
distro (Arch, Debian/Ubuntu, Fedora, openSUSE, Gentoo) and asks before running it.
It uses `sudo`, or `doas` if that's what the system has.
Then it adds "Battery Graph" to your app launcher, for your user only.

Remove it with `battery-graph --uninstall`.

### Arch Linux (as a system package)

    git clone https://github.com/pikochka228/battery-graph
    cd battery-graph/aur
    makepkg -si

### Gentoo

The `--install` command above works on Gentoo. Portage builds GTK 4 from source if it
isn't installed yet, which takes a while. The default USE flags are enough
(`introspection` on gui-libs/gtk and gui-libs/libadwaita, `cairo` on dev-python/pygobject).
UPower starts on demand through D-Bus on both OpenRC and systemd.

## Notes

UPower only keeps history while it is running, so periods where the laptop was off,
asleep, or UPower had not started show as "not recorded".

To look at another machine's battery, run it over SSH with waypipe:

    waypipe ssh other-laptop battery-graph

## License

MIT
