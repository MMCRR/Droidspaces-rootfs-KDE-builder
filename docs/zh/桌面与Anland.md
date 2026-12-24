[文档目录](README.md) · [项目主页](../../README.md)

# 桌面启动与 Anland Wayland

## 桌面自动启动

启用 `desktop_autostart` 后，RootFS 会安装 `desktop-session.service`。它以 UID 1000 的普通用户运行，并读取 `/etc/droidspaces-desktop.conf` 选择会话。

| 桌面与后端 | 手动启动命令 |
| --- | --- |
| KDE + X11（Fedora 45 与 Arch 不支持） | `DISPLAY=:5 startplasma-x11` |
| KDE + Anland Wayland | `startplasma-wayland` |
| KDE Mobile + Anland Wayland | `startplasmamobile` |
| GNOME + Anland Wayland | `gnome-session --session=gnome` |
| Anland Next | `/usr/bin/anland-session` |
| Niri | `/usr/bin/niri-anland` |
| Hyprland | `/usr/bin/hyprland-anland` |
| Mango | `/usr/bin/mango-anland` |
| Denial | `/usr/bin/denial-anland` |

服务在桌面异常退出后等待 2 秒重启；60 秒内连续失败超过 5 次会暂停重试。正常退出不会触发重启。

### X11

X11 桌面使用 `DISPLAY=:5`，需要在 Android 端安装并启动 Termux:X11。若关闭自动启动，可在容器内运行：

```bash
startplasma-x11
```

### Wayland 和 Anland 宿主端配置

Anland Wayland 支持 Debian 13、Ubuntu 26、Fedora 43/44/45 和 Arch。Fedora 45 与 Arch 的 KDE 仅使用 Anland Wayland；KDE 使用 patched KWin/Xwayland，GNOME 使用 patched Mutter。GNOME 在这些发行版上安装完整桌面和基础应用。Niri、Hyprland、Mango、Denial 提供轻量会话、终端、XDG portal、音频和字体，用户可自行添加桌面应用。它们的 ARM64 包由 [`droidspaces-package`](https://github.com/Goldzxcbug/droidspaces-package) 发布，RootFS 构建时从对应 Release 安装。

Droidspaces 7.6 及以后的版本自带 Anland broker，不需要再刷 `virtual-drm-daemon`、手动绑定 socket 或打开特权选项。在 Android 设备上完成以下准备：

1. 从 [Anland Releases](https://github.com/superturtlee/anland/releases) 安装 5.x 的 `anland-v5.apk`（6.x 与 Droidspaces 不兼容）并授予 root。
2. 在 Droidspaces 容器设置里打开 **GPU Access**，关闭 **Configure Termux:X11**，再打开 **Anland Display**。
3. 建议关闭 **Configure PulseAudio**（Anland 有自己的音频通路），并为 KDE Plasma 打开 **Allow Sandboxing**。
4. 不需要特权模式、`nocaps`、`noseccomp`，也不需要 `--x11`。

启动容器后，容器卡片上的 **Anland** 按钮或容器详情里的 **Launch** 会在 Anland app 里打开桌面。桌面在容器内的合成器起来之后出现。

`/run/display.sock` 由 Droidspaces 自动创建：宿主在 `<workspace>/Net/anland-<hash>.sock` 上跑一个 broker，把它 bind mount 进容器的 `/run/display.sock`。容器内的合成器是 producer，Anland app 是 consumer，broker 只转交双方握手和 buffer fd（源码见 `Droidspaces-OSS/src/android/anland/display_daemon.c`）。

启动容器并以普通用户登录。KDE 可手动运行 `startplasma-wayland`；KDE Mobile 使用 `startplasmamobile`；GNOME 使用 `gnome-session --session=gnome`。

### Fcitx5 输入法

构建时开启 `enable_srf` 即可安装 Fcitx5。中文环境会预设拼音，进入桌面后在输入框按 `Ctrl+Space` 切换。Wayland 会话中的 GTK3/4 和较新的 Qt6 应用优先使用 Wayland 输入协议，XWayland 应用通过 XIM 或 GTK、Qt 输入法模块接入同一个 Fcitx5 实例。Anland Next 的原生 GTK、Qt 应用使用 Fcitx5 模块。

Wayland 镜像中的 Chrome 默认走 Wayland 输入法。要验证 XWayland 路径，退出已打开的 Chrome，再运行 `google-chrome --ozone-platform=x11`，在地址栏测试拼音。也可以使用 `GDK_BACKEND=x11` 或 `QT_QPA_PLATFORM=xcb` 分别启动 GTK 或 Qt 应用进行验证。

### 安装或更新 Anland 桌面组件

构建时会自动获取匹配包。若要在已运行的 ARM64 RootFS 中单独安装，可在容器内执行：

```bash
sudo install-anland-kde
```

GNOME 安装器可在 Debian 13、Ubuntu 26、Fedora 43/44/45 与 Arch Linux ARM 上使用：

```bash
sudo install-anland-gnome
```

安装器选项、下载源和校验方式见[脚本说明](../../scripts/README.md#anland-kde-安装器)。
