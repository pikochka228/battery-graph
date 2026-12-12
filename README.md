# Battery Graph

A small Linux app that graphs your laptop battery: charge level over time and how much
was used each hour.

## Install

```sh
curl -LO https://raw.githubusercontent.com/pikochka228/battery-graph/main/battery_graph.py
python3 battery_graph.py --install
```

If something is missing, the installer offers to install it (Arch, Debian/Ubuntu,
Fedora, openSUSE, Gentoo). Then open **Battery Graph** from your app launcher.

**Arch, as a package:**

```sh
git clone https://github.com/pikochka228/battery-graph
cd battery-graph/aur && makepkg -si
```

## Uninstall

```sh
battery-graph --uninstall
```

## License

[MIT](LICENSE)
