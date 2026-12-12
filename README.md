# Battery Graph

A small Linux app that graphs your laptop battery: charge level over time and how much
was used each hour.

## Install

### Arch Linux

```sh
git clone https://github.com/pikochka228/battery-graph
cd battery-graph/aur && makepkg -si
```

Update:

```sh
cd battery-graph && git pull
cd aur && makepkg -si
```

Remove with `sudo pacman -R battery-graph`.

### Gentoo

```sh
curl -LO https://raw.githubusercontent.com/pikochka228/battery-graph/main/battery_graph.py
python3 battery_graph.py --install
```

The installer runs `emerge` (with `sudo` or `doas`) for GTK 4, libadwaita and UPower.
If GTK 4 isn't installed yet, building it takes a while. Default USE flags are enough.

To update, open the app menu → **Check for updates**, or run `battery-graph --update`.

Remove with `battery-graph --uninstall`.

### Other distros

Debian, Ubuntu, Mint, Fedora, openSUSE and others:

```sh
curl -LO https://raw.githubusercontent.com/pikochka228/battery-graph/main/battery_graph.py
python3 battery_graph.py --install
```

If something is missing, the installer shows the install command and asks first.

To update, open the app menu → **Check for updates**, or run `battery-graph --update`.

Remove with `battery-graph --uninstall`.

---

After installing, open **Battery Graph** from your app launcher.

## License

[MIT](LICENSE)
