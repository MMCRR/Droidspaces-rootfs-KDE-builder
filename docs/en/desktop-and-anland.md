[Documentation index](README.md) · [Project home](../../README_english.md)

# Desktop Startup and Anland Wayland

## Desktop auto-start

When `desktop_autostart` is enabled, the RootFS installs `desktop-session.service`. It runs the session as UID 1000 and reads `/etc/droidspaces-desktop.conf` to select the desktop.

| Desktop and backend | Manual command |
| --- | --- |
| KDE + X11 (unavailable on Fedora 45 and Arch) | `DISPLAY=:5 startplasma-x11` |
| KDE + Anland Wayland | `startplasma-wayland` |
| KDE Mobile + Anland Wayland | `startplasmamobile` |
| GNOME + Anland Wayland | `gnome-session --session=gnome` |
| Anland Next | `/usr/bin/anland-session` |
| Niri | `/usr/bin/niri-anland` |
| Hyprland | `/usr/bin/hyprland-anland` |
| Mango | `/usr/bin/mango-anland` |
| Denial | `/usr/bin/denial-anland` |

After an unexpected exit, systemd retries after 2 seconds. More than 5 failures within 60 seconds pauses retries. A normal exit does not restart the session.

### X11

X11 uses `DISPLAY=:5`; install and start Termux:X11 on Android. If auto-start is disabled, run this in the container:

```bash
startplasma-x11
```

### Anland Wayland host setup

Anland Wayland supports Debian 13, Ubuntu 26, Fedora 43/44/45, and Arch. KDE on Fedora 45 and Arch uses Anland Wayland. KDE uses patched KWin/Xwayland; GNOME uses patched Mutter and installs a full desktop with common applications. Niri, Hyprland, Mango, and Denial include a lightweight session, terminal, XDG portal, audio, and fonts for users to extend. Their ARM64 packages are published by [`droidspaces-package`](https://github.com/Goldzxcbug/droidspaces-package) and installed from the matching Release during RootFS creation.

Droidspaces 7.6 and later ship the Anland broker, so there is no
`virtual-drm-daemon` to flash, no socket to bind mount and no privileged option
to turn on. Prepare the Android device:

1. Install `anland-v5.apk` (5.x; 6.x does not work with Droidspaces) from
   [Anland Releases](https://github.com/superturtlee/anland/releases) and grant
   it root.
2. In the Droidspaces container settings enable **GPU Access**, turn off
   **Configure Termux:X11**, then enable **Anland Display**.
3. Leave **Configure PulseAudio** off (Anland has its own audio path), and turn
   on **Allow Sandboxing** for KDE Plasma.
4. Privileged mode, `nocaps` and `noseccomp` are not needed, and neither is
   `--x11`.

Once the container is up, the **Anland** button on its card (or **Launch** in
its details) opens the desktop in the Anland app. The desktop appears after the
compositor inside the container starts.

`/run/display.sock` is created by Droidspaces itself: the host runs a broker on
`<workspace>/Net/anland-<hash>.sock` and bind mounts it into the container. The
compositor is the producer, the Anland app is the consumer, and the broker only
relays their handshake and buffer fds
(`Droidspaces-OSS/src/android/anland/display_daemon.c`).

Start the container and log in as the normal user. For KDE run
`startplasma-wayland`; KDE Mobile uses `startplasmamobile`; GNOME uses
`gnome-session --session=gnome`.

### Fcitx5 input method

Enable `enable_srf` when building the RootFS to install Fcitx5. Chinese builds include Pinyin by default. In a text field, press `Ctrl+Space` to switch input methods. GTK3/4 and recent Qt6 apps prefer the native Wayland input protocol. XWayland apps use XIM or the GTK and Qt input modules with the same Fcitx5 instance. Native GTK and Qt apps on Anland Next use the Fcitx5 toolkit modules.

Chrome in Wayland images defaults to Wayland input. To check XWayland, quit any open Chrome windows, run `google-chrome --ozone-platform=x11`, and test Pinyin in the address bar. You can also launch GTK apps with `GDK_BACKEND=x11` and Qt apps with `QT_QPA_PLATFORM=xcb` to test their XWayland input.

### Install or update Anland desktop packages

The build fetches matching packages automatically. To install them separately in a running ARM64 RootFS, run inside the container:

```bash
sudo install-anland-kde
```

The GNOME installer runs on Debian 13, Ubuntu 26, Fedora 43/44/45, and Arch Linux ARM:

```bash
sudo install-anland-gnome
```

See the [script guide](../../scripts/README_english.md#anland-kde-installer) for installer options, download sources, and verification.
