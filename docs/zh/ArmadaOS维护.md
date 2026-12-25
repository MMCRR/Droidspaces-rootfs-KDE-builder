[文档目录](README.md) · [项目主页](../../README.md)

# ArmadaOS 容器维护

ArmadaOS 的日常维护在云端构建产物导入后的 Droidspaces 容器内进行，构建入口为 `~/Droidspaces-rootfs-KDE-builder/ArmadaOS.Dockerfile`。修改运行环境后，应把需要保留的依赖和配置同步到这份仓库，避免下次重建丢失。

## 工作方式

- 使用现有的容器终端会话；执行前核对用户名、主机名与仓库状态。
- 修改前检查 `git status` 和相关脚本。迁移仓库后先修复所有权，再正常使用 Git。
- 查看用户目录时使用 `getent passwd USER`。Armada 的 `/var/home` 和 `/home` 可能指向同一目录，不能仅根据路径字符串判断数据是否搬迁。
- 普通环境检查只读取状态和日志；会话切换、图形测试及服务重启应单独执行。
- 修改构建脚本后记录验证范围。现有镜像的测试结果不能代替修改后完整镜像的构建结果。

## 2026-10-27 环境基线

以下为该日导入镜像的实测状态，后续维护时应重新检查：

| 项目 | 状态 |
| --- | --- |
| 系统与架构 | Armada `20261026.3446cca`，Fedora 44 系，`aarch64` |
| 维护账号 | `Gold`，UID/GID `1001:1001`，passwd 家目录 `/var/home/Gold` |
| 上游游戏账号 | `armada`，UID/GID `1000:1000` |
| 仓库 | `main`，基线提交 `7468e90`；origin 为 `sjszero/Droidspaces-rootfs-KDE-builder` |
| 仓库归属 | 迁移后的工作副本已改为 Gold 所有，Git 可正常访问 |
| 系统状态 | 系统和 Gold 用户实例均无 failed unit |
| 运行中服务 | SDDM、`plugin_loader.service`、SSH、Gold 的 `armada-container-session-manager.service` |
| gamescope | `terra-gamescope-3.16.31^1-1.fc44.armada.anland.aarch64`，`--help` 包含 `anland` 后端 |
| Anland 源码 | 镜像内 `/usr/local/src/anland` 提交 `22e063c` |
| 游戏会话后端配置 | `BACKEND=anland`，`ANLAND_SOCKET=/run/display.sock` |
| 当前 SDDM 登录目标 | `armada-plasma.desktop`；检查时 gamescope 用户服务未运行，未验证图形显示 |

`/etc/droidspaces-desktop.conf` 在该镜像中不存在。ArmadaOS 使用自己的 SDDM、gamescope 与会话管理路径；通用 TUI 对此镜像的组件识别仍需单独核对，不能直接套用其他 Fedora 模板的桌面启动服务。

## 开发与测试依赖

本次在运行容器中补装了 `ripgrep`、`ShellCheck` 和 `zip`。对应的构建配置为：

- `ENABLE_kfgj_ARG=true`：在原有编译器、CMake、Python 开发工具之外，安装 `ripgrep` 和 `ShellCheck`。
- `ENABLE_zip_ARG=true`：安装压缩工具，其中已经包含 `zip`。

运行回归测试需要 Python 3、Bash、`zip`、`split` 和 7-Zip。权限切换测试需要 root；普通用户没有免密 sudo 时会跳过相关用例。可在仓库根目录运行：

```bash
sudo env PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
shellcheck scripts/armada/as-user.sh
bash -n scripts/armada/as-user.sh
```

实测结果：23 项测试中 22 项通过；唯一跳过项为需要显式设置 `RUN_LARGE_ZIP_TESTS=1` 的 4,936,509,568 字节 ZIP64 回归用例。

另外，使用 `capsh --drop=cap_sys_resource` 在子进程中复现了 PAM 会话失败。相同条件下，仓库的 `as-user` 包装器成功以 Gold 身份执行命令、传递环境变量，并得到 soft/hard `nofile=524288/524288`。该检查不改变容器主会话的 capability。

## Steam 大屏幕自启动修复（同日）

开机日志确认 `container-boot-mode` 已选择 `gamescope-session-steam.desktop`，SDDM 也确实启动了 gamescope。失败发生在图形初始化：镜像只设置了 KGSL 环境变量，没有实际调用共享 Mesa 安装器；Fedora 自带 Vulkan 驱动仅枚举出 llvmpipe，gamescope 随后在 `vkAllocateMemory` 失败处断言退出。短会话重试触发了上游恢复逻辑，最终切换到 Plasma。

修复采用其他容器共用的 `mesa-for-android-container` 驱动：

- `install-mesa`（源自 `Gold-bug-tui` 发布包；仓库内的 `scripts/tui/` 旧副本已删除）将 `ID=armada` 按 `VERSION_ID` 映射到相应 Fedora 目标，不修改系统的 `/etc/os-release`。
- `ArmadaOS.Dockerfile` 在最后的软件包事务之后、删除安装器之前，按 `ENABLE_mesa_ARG` 调用共享安装器；驱动随后使用相同的 DNF 锁定机制。
- 运行容器从同一分发 Release 的 CNB 镜像安装了 `mesa-for-android-container_26.3.0-devel-20260824_fedora_44_arm64.tar.gz` 与媒体解码驱动，下载校验沿用共享安装器。
- Gold 的 Steam 路径指向 armada 的预装数据，原目录仍归 UID 1000 所有。构建脚本现在将共享的 `.local/share/Steam` 和 `.steam` 实体目录归给所选图形用户，使 Steam 能写入和更新；此共享客户端由该用户维护。运行容器已应用相同修复，并将旧归属快照保存到 `~/.cache/armada-driver-maintenance/steam-ownership.jsonl`。

运行验证中，`vulkaninfo --summary` 识别到 Turnip Adreno 750，gamescope 日志确认选择了该 GPU。Steam 已完成首次客户端更新。更新期间还发现两个独立问题：

- 启动画面进度文件由上游硬编码的 `armada` 用户维护，Gold 无法写入。`scripts/armada/configure/configure-armada-splash.py` 现在将状态写入脚本和 `/etc/tmpfiles.d/armada-run.conf` 的 splash 目录归属设为所选用户，同时保留 root 所有的 `/run/armada` 和其他规则。运行容器已应用相同修复。
- 更新后的 ARM Steam 在原生 KGSL GL 路径中出现 DRI3/GBM dma-buf 导出失败，`steamwebhelper` 的 `SIGTRAP` 和 Steam 主进程退出码 1 已由进程跟踪确认。单独关闭 CEF GPU 加速以及禁用共享纹理均未解决。对照镜像内 Anland 参考启动脚本，游戏会话改用同一 Mesa 驱动包中的 Zink/Turnip，并只为 Steam 客户端命令预加载 `libXrandr.so.2`，解决 `XRRGetOutputInfo` 符号查找问题；无需关闭 GPU 加速。`scripts/armada/anland/armada-steam-anland.sh` 只对 Anland 后端生效，并保留显式指定的 Vulkan ICD 和现有预加载库。

正式脚本已安装到运行容器，清除临时跟踪覆盖及无效测试参数后重新启动了游戏会话。Steam 使用 `-gamepadui -steamos3 -steampal -steamdeck`，大屏幕登录页已完成加载，读取到二维码登录与账号密码表单；gamescope 焦点为 Steam AppID `769`，实际 X11 窗口截图包含渲染内容。诊断证据和截图保存在 `~/.cache/armada-driver-maintenance/`。该验证未重启容器，冷启动和重建镜像仍需单独验证。

本轮完整回归共 37 项：36 项通过，1 项大于 4 GiB 的 ZIP64 测试按默认条件跳过。新增覆盖包括 ArmadaOS/Fedora 43、44 驱动目标一致性、媒体解码目录、未知版本拒绝、Debian 独立目标、splash 配置幂等性及失败保护、Anland Steam 环境与其他后端隔离。ShellCheck、Shell 语法和 `git diff --check` 通过。

## Steam 画面定格修复（同日续）

上一轮的 Zink 修复让 Steam 大屏幕登录页成功渲染，但闲置约 8 分钟后画面再次定格：CEF 的 DevTools 目标仍可读取，DOM 文本完整，而 X11 焦点窗口与 CEF 截图同时退化为纯黑（`getextrema` 全 0）。

`cef_log.txt` 给出链路：CEF 的 GPU 进程反复 `exit_code=5`（SIGTRAP）后不再重生，`pgrep -f 'steamwebhelper.*--type=gpu'` 为 0，两个渲染进程各自占用约 90% CPU 空转（`eu-stack` 显示 `__lll_lock_wake` / Mesa `util_queue_thread_func`），页面日志随之静默。

根因与 Zink 无关：`/proc/<renderer>/maps` 显示 `steamwebhelper` 加载的是 Steam 自带的 `steamrtarm64/libEGL.so`、`libGLESv2.so`（ANGLE），CEF 不会使用系统 Mesa，因此 `MESA_LOADER_DRIVER_OVERRIDE=zink` 从未作用到 UI 的 GPU 进程，ANGLE 仍在原生 KGSL 上触发崩溃。镜像内 `producers/gamescope/ArmadaOS_v5/startup.sh` 中已标注为已验证的 KGSL/ANGLE 变通方案此前没有生效。

修复在 `scripts/armada/anland/armada-steam-anland.sh` 中追加 ANGLE 覆盖，并与 XRandR 预加载一样只作用于 Steam 客户端命令，不改动 gamescope：

```bash
angle_features=${ANGLE_FEATURE_OVERRIDES_ENABLED:-}
case :${angle_features}: in
*:disableTimestampQueries:*) ;;
*) angle_features="${angle_features:+${angle_features}:}disableTimestampQueries" ;;
esac
CLIENTCMD="env LD_PRELOAD=libXrandr.so.2${LD_PRELOAD:+:${LD_PRELOAD}} ANGLE_FEATURE_OVERRIDES_ENABLED=${angle_features} ${CLIENTCMD}"
```

保留用户已设置的其他 ANGLE 特性，并保证重复 source 时不产生重复项。运行容器按同一路径 `/usr/libexec/armada/steam-anland-env` 部署后重启会话验证：全部 `steamwebhelper` 进程均带 `ANGLE_FEATURE_OVERRIDES_ENABLED=disableTimestampQueries`，GPU 进程崩溃计数在重启前为 12、约 3 分钟内无新增，大屏幕截图由纯黑恢复为 18,257 种颜色、随后持续刷新到 26,413 种颜色并显示 `MENU`/`SELECT`/`BACK` 底栏。

本轮回归共 40 项：37 项通过，3 项按条件跳过。新增覆盖为 ANGLE 覆盖存在性、既有特性保留和幂等性。仍未执行冷启动验证与完整镜像重建。

## Steam 大屏幕居中偏移修复（同日续）

截图确认右侧多选弹窗的偏移来自 gamescope 输出几何错误，而不是 Steam 面板布局：Android 当前横屏逻辑画布为 `2480x1116`，但 Anland gamescope 未收到 `SCREEN_WIDTH`/`SCREEN_HEIGHT`，Xwayland 因此使用默认 `1280x720` 的 16:9 画布。Steam 的居中计算基于这个错误画布，显示到实际面板后就表现为向右偏移。

`scripts/armada/anland/armada-steam-anland.sh` 现在在 Anland 后端默认导出 `SCREEN_WIDTH=2480`、`SCREEN_HEIGHT=1116`，同时允许外部环境变量覆盖，非 Anland 后端保持不变。运行容器已同步部署；重启 `gamescope-session-plus@steam.service` 后实测命令行包含 `-W 2480 -H 1116`，Xwayland 报告 `current 2480 x 1116`，输出为 `gamescope connected 2480x1116+0+0`，Steam 与 `steamwebhelper` 进程均保持运行。这确认 Steam 现在使用完整面板几何。

本轮新增 2 项自动化测试；针对性测试 10 项通过，完整回归 71 项通过、1 项按条件跳过，Shell 语法和 `git diff --check` 通过。Android 截图工具未能从当前帧提取文字，因此弹窗的最终视觉位置仍需用户在设备上重新打开同一多选弹窗确认。

## 登录横幅中的 bluetooth.service 失败（同日续）

每次打开交互式 shell 都会打印：

```
[systemd]
Failed Units: 1
  bluetooth.service
```

横幅由上游 Armada 的 `/etc/profile.d/console-login-helper-messages-profile.sh` 提供，它对 `systemctl list-units --state=failed` 的每一项直接列名，因此只有清掉失败 unit 才会消失。

根因是容器没有蓝牙硬件：

- bluetooth.service 的 ConditionPathIsDirectory=/sys/class/bluetooth 通过（目录存在但为空），unit 因此照常启动。
- 容器内 /sys/class/bluetooth 无任何适配器，/dev/rfkill 也不存在。
- bluetoothd 于是报 src/adapter.c:adapter_init() Failed to access management interface，Adapter handling initialization failed，以 status=1/FAILURE 退出。

蓝牙在这种环境下不可能工作，属于第 3 节「假设真实硬件的服务」同一类，因此把 bluetooth.service 加入 ArmadaOS.Dockerfile 的 mask 列表，沿用既有的 ln -sf /dev/null 机制，而不是新增单独处理。

运行容器已就地创建同一 mask 链接，systemctl is-enabled bluetooth.service 返回 masked，重启后不会再启动。当次会话中的历史失败记录需要 polkit 认证的 reset-failed 才能清除，因此下次开机后横幅才彻底消失；这属于运行时残留，不影响镜像行为。

本轮回归共 43 项：40 项通过，3 项按条件跳过。新增覆盖为 mask 列表包含 bluetooth.service、沿用同一 mask 机制，以及 sddm/seatd/armada-control 等会话与电源 unit 不被误 mask。

## 桌面模式缺 Anland KWin（同日续）

切换到桌面模式后，SDDM 反复以 `Session crashed (exit code 1)` 重试并回退到游戏模式。直接运行 KWin 得到真实原因：

```
$ kwin_wayland --xwayland --socket test
kwin_core: Failed to open drm node : 没有那个文件或目录
kwin_vulkan: Device Turnip Adreno (TM) 750 misses required Vulkan extensions
kwin_vulkan: VK_EXT_physical_device_drm
kwin_wayland_drm: No suitable DRM devices have been found
```

KWin 本体装了（`kwin-6.7.5-1.fc44.armada`），但它是普通 Fedora 构建，只有 DRM 后端。容器只暴露了渲染节点 `/dev/dri/renderD128`，没有 KMS 主节点 `card0`，DRM 后端因此找不到可用输出设备。缺失的是 Anland 后端：`kwin_wayland --help` 中原本没有 `--anland`。

有两个构建缺口使桌面模式无法自行修好：

1. `ArmadaOS.Dockerfile` 从未 `COPY scripts/tui/install-anland-kde.sh`，而 `install-anland-desktop` 的 `kde` 分支正需要它，因此 `ENABLE_ANLAND_OVERLAY=true` 也无法装出 Anland KWin。
2. `install-anland-kde.sh` 的 `detect_target()` 只匹配 `fedora:44*`，ArmadaOS 的 `ID=armada` 会被直接判为不支持。

修复沿用共享安装器的既有模式：

- `detect_target()` 按 `install-mesa.sh` 的做法把 `ID=armada` 归一化为 `fedora`，仍用 `VERSION_ID` 选择版本化归档；同时把 os-release 路径改为可用 `ANLAND_KDE_OS_RELEASE` 覆盖，便于测试。
- Dockerfile 补上 `install-anland-kde.sh` 的 COPY 与 `chmod +x`。
- 第 10 节补充说明：`terra-gamescope` 不覆盖 KWin，桌面模式必须 `ENABLE_ANLAND_OVERLAY=true` 且 `DESKTOP=kde`。

运行容器已用官方归档 `anland-kde-fedora44-kwin-6.7.5-aarch64.tar.gz`（Goldzxcbug/droidspaces-package 的 `anland-kde-packages`）完成安装，`kwin`/`kwin-libs`/`kwin-common`/`xorg-x11-server-Xwayland` 均为 `6.7.5-1.anland.fc44`，`--anland` 选项已出现，`kwin_backend_anland` 能加载。安装器同时把四个包写入 DNF exclude，避免后续更新覆盖。

实测时 `/run/display.sock` 是失效的残留 socket（连接报「没有那个设备或地址」），显示 daemon 与 consumer 都未运行，因此 Anland 后端报 `consumer disconnected, entering fallback`。这属于运行环境的显示链路状态，不改变 KWin 自身能力结论；桌面模式的完整显示验证仍待显示 daemon/consumer 在线时进行。

本轮回归共 46 项：43 项通过，3 项按条件跳过。新增覆盖为 Armada→Fedora 44 KWin 归档映射、原生 Fedora 映射不变，以及不支持的 Armada 版本被拒绝。

## 桌面模式最终打通：会话脚本缺 producer 环境与会话总线

装好 Anland KWin 后桌面仍然打不开，最终定位在 armada 自己的会话脚本上。`/usr/libexec/armada/armada-plasma-session` 在 `standalone` 分支的结尾是：

```bash
export DESKTOP_SESSION=plasma
exec "${ARMADA_STARTPLASMA:-/usr/bin/startplasma-wayland}"
```

这是真机上的写法：桌面由正在运行的 Game Mode 交接而来，显示栈已经就绪。容器里走 Anland 时缺两样东西，缺任一样 KWin 都会在毫秒级退出（`status=0`，日志里只有 `startplasma-wayland: Shutting down...`）：

1. **producer 环境**。`kwin_wayland` 是顶层合成器，通过内建 `anland` 后端直连显示 daemon，靠 `ANLAND`/`ANLAND_SOCKET`/`ANLAND_DRM_DEVICE`/`ANLAND_SKIP_IMPLICIT_SYNC_WAIT` 加 KGSL Mesa 选择来决定后端和 GPU。没有这些变量它会退回 DRM 后端，在容器里找不到 KMS 设备后退出。
2. **会话总线**。SDDM 启动 Wayland 会话时不会建 session bus，`startplasma-wayland` 在 dbus-daemon 缺席时直接关停。

一个关键陷阱：这些变量**不能**从 `sddm.service` 的 drop-in 注入。`sddm-helper` 会用 PAM 加自己的白名单重建会话环境，实测 `systemctl show sddm -p Environment` 明明列着 `ANLAND=1`，会话进程里却是空值（`set -x` trace 显示走了 `[[ 0 == 1 ]]` 的未命中分支）。所以修复必须落在会话脚本自身。

修复方式（`scripts/armada/anland/patch-armada-plasma-session.py` + Dockerfile 第 7i 节）：

- 脚本自己检测 `/run/display.sock`，命中就导出全套 Anland 环境，并改用 `exec dbus-run-session startplasma-wayland`；没命中则保持上游原样的裸 `exec`，非 Anland 容器行为不变。
- 补丁是精确匹配的：上游改了这段就构建失败，而不是静默跳过产出一个没有 Anland 后端的桌面。重复执行会识别为已打过补丁，保持幂等。

同轮还修了两个直接影响桌面可用性的问题：

- **进桌面要密码**：自动登录没有密码，`pam_kwallet5` 拿不到 wallet key（日志 `pam_kwallet5: open_session called without kwallet5_key`），KWallet 于是在每次登录弹出「首次使用」设置向导。容器内没有需要保护的密钥库，因此在 `/etc/xdg/kwalletrc` 与构建用户的 `~/.config/kwalletrc` 里写入 `Enabled=false` / `First Time=false`。
- **桌面没有「切换到大屏幕模式」图标**：`/usr/share/applications/armada-return-to-gamemode.desktop` 存在，但只有 armada 自己的 `~/Desktop` 有一份，而 `~`（构建用户）的桌面是空的；Plasma 桌面 applet 渲染的是 `~/Desktop` 目录内容，所以看不到入口。现在构建时把 `armada-return-to-gamemode` 与 `armada-anland-game-mode` 两个启动器装进 `~/.config` 同级的主目录桌面。

实测（运行容器）：`systemctl start sddm` 后 `dbus-run-session` → `startplasma-wayland` → `kwin_wayland` → `kded6` → `plasmashell` 全部起来，`wayland-0` 建立，`NRestarts=0`；经 `container-request desktop` 重启会话后依然能完整拉起。本轮新增回归 10 项（补丁正常路径、幂等、上游变更失败、缺参用法错误、非 Anland 回落、shell 语法，以及 Dockerfile 的会话补丁、钱包禁用、桌面启动器三处断言），全套 56 项测试通过、1 项按条件跳过。

仍待确认：显示端 `com.anland.consumer` 当前处于断开状态，`kwin_backend_anland` 报 `consumer disconnected, entering fallback`，因此画面输出尚未验证；这属于 Android 侧显示链路，不是容器内脚本问题。

## 桌面图标、关机授权与模式切换耗时

### 桌面图标

armada 只在自己的账号桌面上放了游戏模式入口，构建用户的 `~/Desktop` 是空的，而 Plasma 桌面 applet 渲染的正是该目录，于是面板里能看到、桌面上却点不到。现在构建时把 `切换到大屏幕模式`（`armada-return-to-gamemode`）和 `关闭容器`（`armada-container-poweroff`）两个启动器装进桌面。

`armada-anland-game-mode.desktop` 不再放到桌面并主动删除：它的 `Exec` 是 `/usr/bin/armada-anland-game-mode`，直接 `exec /usr/libexec/gamescope-anland/startup.sh`，在有会话时启动一个嵌套 gamescope，实际什么都不会发生。真正做完整会话交接的是走 `container-request` 的 `切换到大屏幕模式`。

### KDE 和 Steam 的关机不关容器

两边的电源按钮都经系统总线调 `org.freedesktop.login1.power-off`，默认策略是 `auth_admin_keep`。容器会话里没有 polkit 认证代理，所以请求要么被拒、要么一直等密码。实测以普通用户调用 `CanPowerOff` 返回 `challenge`。

新增 `scripts/etc/polkit/49-armada-container-power.rules` 放行 `power-off`/`reboot`/`suspend`/`hibernate` 及其 `-multiple-sessions`、`-ignore-inhibit` 变体。规则**不能**用 `subject.active` 作为条件：容器里 `pam_systemd` 注册会话就失败（`io.systemd.Login.CreateSession` 返回 `InvalidParameter`，因为没有 VT），`loginctl list-sessions` 看不到桌面用户的会话，任何 subject 都会被判为 inactive。改用 `wheel` 组成员作为条件，范围不超过容器本身。生效后 `CanPowerOff`/`CanReboot` 均返回 `yes`。

`hibernate` 保留在允许列表里但没有实际意义：容器内 `CanSuspend` 返回 `EROFS`（只读文件系统），系统本身也不支持挂起。

### 顺带修掉的条件判断错误

`armada-container-poweroff.service`、`armada-container-reboot.service`、`armada-container-session@.service` 原本用 `ConditionVirtualization=container`。systemd 把 Droidspaces 容器识别为 `container-other`（`/run/systemd/container` 里的 `droidspaces` 不是它认识的已知容器管理器），于是 `systemctl show <unit> -p ConditionResult` 一直显示 `no`，单元看起来像是被跳过。改用 `ConditionPathExists=/run/systemd/container`，与脚本里既有的判断保持一致。

需要注意 `ConditionResult` 会保留上一次执行的结果，oneshot 单元跑完后也不会刷新，所以判断是否被跳过要看 `journalctl` 里有没有实际执行记录，不能只看这个字段。

### 模式切换慢

根因是 SDDM 停止超时。`98-armada-container-ux.conf` 里 `TimeoutStopSec=15`，而 SDDM 收到 SIGTERM 后并不退出：它把信号转给会话，然后等会话消失，容器里没有 VT 可以完成注销，于是每次都要等满整个超时。实测 `container-action` 日志里 `Selected` 到下一步 `RUN ... stop` 之间正好卡 15.1 秒（`21:29:21.007` → `21:29:36.123`）。

会话拆除本来就由 `container-action` 自己做（它随后会 stop `graphical-session.target` 和 plasma/gamescope 的单元），SDDM 不需要再等。改为 `TimeoutStopSec=3` + `KillMode=control-group` + `SendSIGKILL=yes`：

| 路径 | 改动前 | 改动后 |
|---|---|---|
| `systemctl stop sddm` | 15.1 s | 3.4 s |
| 切到桌面 | ~15 s | **0.6–0.7 s** |
| 切到大屏幕 | ~24 s | ~10 s |

切到大屏幕剩余的约 10 秒是 gamescope 自身的启动开销（headless backend + 两个 Xwayland 实例），不属于会话切换逻辑。

本轮回归 65 项通过、1 项按条件跳过。新增覆盖桌面图标安置与游戏模式图标移除、SDDM 停止超时、unit 条件写法、polkit 规则内容（动作覆盖、变体覆盖、不使用 `subject.active`、只处理会话动作）。

## Protontricks 与残留启动器

### 游戏模式启动器没删干净

只从 `~/Desktop` 删掉是不够的：`/usr/share/applications/armada-anland-game-mode.desktop` 仍然存在，它属于 `terra-gamescope-anland-session` 包。直接 `rm` 会被下一次包更新还原，而且会留下「rpm 数据库记录的文件不存在」的不一致状态。

改用 freedesktop 的隐藏机制：在 `/usr/local/share/applications/` 放一个**同名**文件并写 `Hidden=true`。按文件名做覆盖，`/usr/local/share` 在默认 `XDG_DATA_DIRS` 中排在 `/usr/share` 之前，因此菜单读到的是隐藏版本，原文件原样保留。实测 `Hidden=true` 生效，`Hidden=false` 的原件不再被采用。

### Protontricks 找不到 Proton：这是 Steam 侧的兼容性设置

装了游戏之后 `protontricks -l` 能列出（`Stardew Valley (413150)`），但真正执行命令失败：

```
protontricks (ERROR): Active compatibility tool was found, but it's not a Proton
installation supported by Protontricks.
Proton installation could not be found!
```

`--verbose` 揭示了原因：

```
User has configured app Proton version (CompatToolMapping): steamlinuxruntime_steamrt4-arm64
User has configured default Proton version (CompatToolMapping): proton-cachyos-11.0-arm64
Found active compatibility tool: Steam Linux Runtime 4.0 - Arm64
```

Armada 是 ARM64，Steam 给这个游戏的按应用配置写的是 **arm64 Steam Linux Runtime**（Proton 运行在它里面），而 Protontricks 的 `find_proton_app()` 只接受 `is_proton` 为真的工具（判定条件是安装目录里存在名为 `proton` 的文件）。Runtime 目录没有这个文件，于是判为「不是受支持的 Proton 安装」。

这是 **Steam 自己的兼容性设置写错了**，不属于容器缺陷。修法是在 Steam 里给该游戏强制指定 Proton（游戏属性 → 兼容性 → 强制使用特定 Steam Play 兼容工具），`config.vdf` 里对应条目的 `name` 就会从 `steamlinuxruntime_steamrt4-arm64` 变成 Proton 的名字，Protontricks 随即能正常解析。

镜像**不**为此加 `PROTON_VERSION` 包装。那样做有两个问题：一是把 Proton 版本固定死，用户换不了别的 Proton；二是掩盖了真正的原因（Steam 侧的映射），使问题在别的游戏上重复出现。`protontricks` / `protontricks-launch` 保持 RPM 原样，`/usr/local/bin` 下没有同名文件。
本轮回归 69 项通过、1 项按条件跳过。新增覆盖启动器隐藏覆盖层（同名前缀、落点目录、不删包内文件），以及「镜像不携带 Protontricks 包装」这一约束。

## 2026-10-29 重新导入镜像后：桌面模式再次黑屏

本轮镜像是重新导入的（Armada `20261027.ebe101d`），容器于 16:17 重启。切换桌面模式后黑屏，`/var/lib/anland-kde/` 不存在，说明 **Anland KWin 从未在本次镜像里安装过**。

与上文「桌面模式缺 Anland KWin」一节的关系需要说明：那一节记录的修复（`detect_target()` 归一化、Dockerfile 补 COPY）确实在仓库里生效了 —— `install-anland-kde.sh` 现在能识别 `ID=armada` → `fedora:44` 并选到 `anland-kde-fedora44-kwin-6.7.5-aarch64.tar.gz`。但**Dockerfile 只 COPY 脚本、从未执行它**，且 COPY 上方的注释明确写着桌面安装器「meaningless here because the desktop already comes from the armada image」。对其它安装器成立，对这一个不成立：armada 基础镜像自带的 KWin 没有 Anland 后端。因此新镜像里依旧是发行版 KWin。

真实症状比上文记录的更隐蔽：SDDM 没有报 `Session crashed`，而是**静默崩溃循环**。

```
kwin_wayland[19918]: No backend specified, automatically choosing drm
kwin_wayland[19918]: Failed to open drm device /dev/dri/card0
kwin_wayland[19918]: No suitable DRM devices have been found

16:39:07 armada-plasma-session: starting surface=standalone shell=desktop pid=18493
16:39:12 armada-plasma-session: starting surface=standalone shell=desktop pid=18673
16:39:17 armada-plasma-session: starting surface=standalone shell=desktop pid=18870
```

每 5 秒一轮，用户看到的就是「切过去什么都没有」。环境变量 `ANLAND=1`/`ANLAND_SOCKET` 都已正确传给 KWin（`/proc/<pid>/environ` 实测），但那版 KWin 没有可用的 Anland 后端。`org.kde.kwin.waylandbackends` 插件目录在全盘都不存在 —— 后端是编进二进制里的，找插件文件会得出错误结论。

安装时还撞到一个此前未记录的 dnf 冲突：`xorg-x11-server-Xwayland-devel` 按精确版本要求发行版 Xwayland，而归档要把它降级为 `24.1.14-1.anland.fc44`，事务直接失败。该包没有任何包依赖（`rpm -q --whatrequires` 为空），只带头文件，移除后 Xwayland 本体保留。

本轮修复：

- 运行容器：`systemctl stop sddm` → `dnf remove xorg-x11-server-Xwayland-devel --setopt=clean_requirements_on_remove=False` → `install-anland-kde -1` → 校验 → `systemctl start sddm`。
- 仓库：`ArmadaOS.Dockerfile` 在 `DISPLAY_BACKEND=anland-wayland` 分支里实际执行安装（含上述 devel 冲突处理），并修正了那段过时注释。
- 仓库：新增 `scripts/armada/anland/verify-anland-kwin.py`，构建期断言所有 KWin 包为 `anland` 构建且二进制导出 `AnlandBackend`，不满足就让构建失败。

实测（运行容器）：`kwin`/`kwin-common`/`kwin-libs` 均为 `6.7.5-1.anland.fc44`，`xorg-x11-server-Xwayland` 为 `24.1.14-1.anland.fc44`，`strings /usr/bin/kwin_wayland | grep AnlandBackend` 命中。`systemctl start sddm` 后 KWin PID 稳定在 27892（连续 9 秒不变），`plasmashell`、`kioworker` 均在运行，画面恢复。日志出现 `consumer disconnected, entering fallback`，说明 Anland 后端已接管。

期间还观察到一段 `Rendering a layer failed!` / `Failed to find a working output layer configuration!` 的密集重试，随后自行消失、画面正常。**该现象的确切成因未定位**，只能确认它发生在「后端已选对、consumer 未连上」阶段，不是后端选择问题。

仍未验证：

- 镜像未重建。上述 Dockerfile 改动只经过 `bash -n`、`shellcheck`、`git diff --check` 和抽取块语法校验，没有跑过真实构建。
- 未提交 git。`ArmadaOS.Dockerfile` 为 modified，`scripts/armada/anland/verify-anland-kwin.py` 等脚本为新增。
- 冷启动桌面模式未验证。
- `Rendering a layer failed!` 未复现定位。

同时确认了另外两件与本文档既有记录不符的事实，后续复核请注意：

1. `/run/display.sock` 不是「失效的残留 socket」，而是 Android 侧的 bind mount（`/dev/block/dm-51[/local/Droidspaces/Net/anland-a4b95...sock]`），宿主侧应用为 `com.anland.consumer`，本轮它在运行。容器内 `ss -xl` 看不到监听者属正常现象。
2. 会话切换链路双向可用：D-Bus `SwitchToGameMode` → `mode=gamemode` → gamescope 起来；`SwitchToDesktopMode` → `mode=desktop` → kwin 起来。切换逻辑本身没有问题，黑屏在于桌面会话自身起不来。

## 后续核对项

- 完整镜像重建后验证可选工具是否保留；本次已在运行容器安装共享 GPU 驱动并验证 gamescope/Steam 进程，尚未完整重建镜像。
- 核对通用 TUI 对 ArmadaOS 的发行版、桌面和组件识别，确认其更新入口适配 Armada 自带会话栈。
- 单独安排 Steam、Plasma 和 Anland consumer 的图形验证，并记录实际会话与日志。

## ArmadaOS 构建：从 KDE 任务栏移除 Bazaar（2026-10-30）

Armada 基础镜像会从两个配置入口把 Bazaar 固定到 Plasma 任务栏：首次初始化脚本 `armada-pins.js` 的 `icontasks.launchers` 默认列表，以及 `kicker-extra-favoritesrc` 的 `Prepend` 收藏列表。只删桌面文件或 Flatpak 包不够，因为 pin 配置仍会保留失效图标。

仓库新增 `scripts/armada/configure/patch-armada-remove-bazaar-pin.py`，在 Dockerfile 构建期只移除精确 ID `io.github.kolunmi.Bazaar.desktop`，其余启动器顺序与配置不变。脚本会先同时校验两个文件的锚点，再写入；重复执行通过 marker 幂等；上游结构变化或目标项数量不符时构建失败，避免半改或静默漏改。Dockerfile 随后对两处文件做 `grep` 断言，并在成功后移除临时脚本。

验证：独立副本首次运行和第二次运行均通过；目标 ID 在两个配置副本中都不存在；人为移除预期锚点的反例返回非零，且另一文件未被部分改写。Python 编译、Dockerfile 该 RUN 块 `bash -n`、`git diff --check` 通过。

运行容器已同步处理：从 Gold 的 `plasma-org.kde.plasma.desktop-appletsrc`、`kactivitymanagerd-statsrc`，以及系统默认的 `armada-pins.js`、`kicker-extra-favoritesrc` 中删除精确的 `io.github.kolunmi.Bazaar.desktop`。Firefox、Steam、Konsole、Dolphin 启动器保留；修改后 `plasmashell` PID 仍为 `278379`，没有重启图形会话。

未验证：未重建镜像（用户要求不要本地编译容器）；当前运行中的 Plasma 是否立即刷新已加载的任务栏内存状态尚未通过重启验证，但配置文件和默认 pin 均已无 Bazaar。下一份镜像构建后仍需在新用户会话确认任务栏无 Bazaar 图标。未提交或推送 Git。

## ArmadaOS 容器：强制移除并阻止 xdg-desktop-portal（2026-10-30）

用户报告其特殊 Droidspaces/ArmadaOS 环境可能在安装 `xdg-desktop-portal` 后被 Android 杀死 `plasmashell`。这是外部反馈，本容器此前未复现；按风险规避处理，不宣称已证实因果。

当前容器原先安装了 `xdg-desktop-portal`、`xdg-desktop-portal-gtk`、`xdg-desktop-portal-kde`。其中 `rpm -q --whatrequires` 显示 portal 被 GTK/KDE portal、Firefox、`plasma-workspace` 依赖。为严格遵守“只删除 portal 包”的要求，容器内使用 `rpm -e --nodeps` 逐个移除所有名称前缀为 `xdg-desktop-portal` 的 RPM，不运行 DNF erase，也不移除 Firefox、Plasma 或其他依赖方。移除后 RPM 查询确认该前缀无残留；systemd/图形会话没有重启。

容器内 `/etc/dnf/dnf.conf` 的 `excludepkgs` 与 `exclude` 均加入 `xdg-desktop-portal*`。仓库 `ArmadaOS.Dockerfile` 在早期构建阶段写入相同排除规则并清除基础镜像可能已有的匹配 RPM；末尾软件包事务之后再执行一次 `rpm -e --nodeps`，并断言无残留及两条 DNF 排除规则存在。这样既阻止后续 DNF 事务安装，又覆盖绕过 DNF 的基础镜像初始状态。

验证边界：当前容器已实测三个 portal RPM 被移除、DNF 两条排除规则存在；未安装/卸载其他软件包，未重启 plasmashell 或游戏会话。仓库只做静态检查，未重建镜像（用户明确禁止本地容器编译），未提交或推送 Git。尚未验证应用 portal API 的程序行为；移除 portal 可能使依赖文件/选择器 portal 的应用回退到非 portal 路径，这是此规避措施的已知功能代价。

## ArmadaOS 镜像构建：Gamescope 固定版本不一致（2026-10-30）

> 本节记录的 `3.17.0-ogc1` / `4246b87` / 32 补丁口径**已过时**：2026-11-20 上游切到
> armadaos-freedom 后，它的补丁集改为 40 个、对应基座 `3.16.31-ogc1`（`afd6eac`），见文末
> “gamescope 移植到 armadaos-freedom 的基座”一节。同类问题（pin 与补丁数契约不一致）已两次
> 发生，所以现在把 pin、补丁数、重基补丁都收在 anland 仓库里，配方只做校验。

新编译的 ArmadaOS 容器首次执行 `ArmadaOS.Dockerfile` 时，在 Gamescope 编译入口之前退出：

```text
git clone --branch 3.16.31-ogc1 ...
HEAD = afd6eac6e1b5045119831b63854bad68ec4fd92c
build.sh: Unexpected Gamescope revision
```

这是输入版本配置错误，不是 C++ 编译失败。Dockerfile pin 的 `3.16.31-ogc1` 与 `/usr/local/src/anland/producers/gamescope/ArmadaOS_v5/build.sh` 硬校验要求不一致。Anland 的 `gamescope.patch` 头和构建脚本都要求 `3.17.0-ogc1`，commit 为 `4246b87f49d6116d5f863131dcc401fc52840644`。

检查时还发现同一 Dockerfile 另一处版本契约也不一致：它固定 Armada commit `ec7eda6b0318d22a6021a5ca0016616f21323cfb`，只包含 27 个 Gamescope 补丁；Anland `build.sh` 要求 32 个。当前 Armada checkout `f0a50c0a178d71c0ea3d1a67e385dce0ef6c2158` 的补丁数实测为 32，与 Anland 脚本及 `gamescope.patch` 的当前基线一致。

仓库修复已落在 `ArmadaOS.Dockerfile`：统一为 Gamescope `3.17.0-ogc1` / `4246b87f...`、Armada `f0a50c0a...`；Dockerfile 的补丁数断言改为 32；镜像内 `anland-rebuild-gamescope` 默认 Gamescope tag 和 Armada commit 同步更新。没有放宽 Anland 构建脚本的版本/补丁断言，也没有修改旧容器运行中的图形服务。

静态验证：仓库初始工作区干净；配置修复后 `git diff --check` 通过。曾误启动一次本地 rootful Podman 构建验证，30 分钟后仍停在拉取 `ghcr.io/armada-os/armada:testing` 基础镜像（当时的上游；2026-11-20 起已改为 `armadaos-freedom`），未进入 Dockerfile 步骤；随后按用户要求立即中止，不再本地编译容器。rootless Podman 的 `newuidmap` 受限，默认 rootful 存储位于 F2FS 且不支持 overlay；没有形成可用的本地镜像。后续只在用户指定的新编译环境中验证。

未验证：Dockerfile 实际构建、Gamescope RPM 产出、导出 RootFS、导入后的桌面/游戏会话；未提交或推送 Git。
## ArmadaOS 镜像构建失败：portal 排除断言（2026-10-31）
新镜像构建到 `[customizer 90/92]` 时失败，退出码 1。失败指令就是 Dockerfile 末尾的 portal 断言块：
```text
#120 1.105 + test -z ''
#120 1.106 + grep -q '^excludepkgs='      -> 通过
#120 1.107 + grep -q '^exclude='          -> 失败，exit code 1
```

### 取证
`test -z` 通过说明 RPM 侧无 portal 残留；`^excludepkgs=` 通过说明 dnf.conf 里有一行以 `excludepkgs=` 开头；紧随其后的 `^exclude=` 失败。两条断言同时成立只有一种解释：`excludepkgs` 与 `exclude` 被写进了**同一行**，该行只能以其中一个键开头。

把 HEAD 版本的两段 portal 相关 `RUN` 块按 Docker 的续行规则拼回 shell 脚本，在真实 `libdnf5` RPM payload 提取的初始 `/etc/dnf/dnf.conf`（63 字节，仅注释 + `[main]`）上执行，得到：
```text
[main]
excludepkgs=xdg-desktop-portal*\nexclude=xdg-desktop-portal*\n,kwin*,xorg-x11-server-Xwayland*
```
即字面 `\n` 未转义，两行被拼接；随后 `install-anland-kde` 的 hold 逻辑又把 `,kwin*,xorg-x11-server-Xwayland*` 追加到这条坏行上。对该结果执行 CI 的两条断言：`excludepkgs_rc=0`、`exclude_rc=1`，与构建日志完全一致。

### 根因
`ArmadaOS.Dockerfile` 中两处用了 4 个反斜杠的 `\\n`，而 Docker 不处理行内反斜杠，shell 收到的是 `\n`：

1. `printf '%s=xdg-desktop-portal*\\n'` 输出字面 `\n`，`excludepkgs=` 和 `exclude=` 挤在同一行；
2. `rpm -qa --qf '%{NAME}\\n'` 让 rpm 收到 `\\n`，输出字面 `\n`，所有包名连成一行，`grep '^xdg-desktop-portal'` 的 `^` 锚定失效 —— 实测 `rpm -qa --qf '%{NAME}\\n' | grep -c '^libdnf5'` 返回 0，正确写法返回 4。这意味着 portal 的 `rpm -e` 循环**从未真正匹配到任何包**，即使断言偶然通过也不代表包被移除。

### 修复（仅 `ArmadaOS.Dockerfile`）
- 第 65 行 `printf` 的 `\\n` → `\n`（shell 层正确转义，输出真实换行）。
- 第 68、71、2093、2096 行 `rpm -qa --qf '%{NAME}\\n'` → `rpm -qa`（一行一个包名，彻底绕开 `--qf` 转义问题）。
- 未改断言、未放宽条件、未动 `install-mesa.sh` / `install-anland-kde.sh` / `systemd257.sh` 的 hold 逻辑。

### 验证
以 `libdnf5` RPM payload 提取的真实初始配置为起点，按构建顺序串行执行四个阶段：早期 Dockerfile 块 → `install-anland-kde.sh:write_dnf_config_with_managed_block` → `install-mesa.sh:write_dnf_config_with_managed_block` → `systemd257.sh:write_dnf_config_with_systemd_hold`。

修复后结果：
```text
[main]
excludepkgs=xdg-desktop-portal*,kwin*,xorg-x11-server-Xwayland*
exclude=xdg-desktop-portal*,mesa*,systemd*
```
四阶段 rc 均为 0；`excludepkgs_rc=0`、`exclude_rc=0`；配置中字面 `\n` 计数为 0。

补充校验：两段 RUN 块拼回后 `sh -n` 均通过；同一块连续执行两次结果不变（幂等）；已存在 `excludepkgs`、已存在 `exclude`、两者都已含 portal 三种初始状态下断言均通过；全仓库 8 个 Dockerfile 与 `*.sh`/`*.py` 扫描无残留双重转义；`git diff --check` 通过。
### 仍未验证
未重建镜像（本容器 rootless Podman 因 `newuidmap` 无 setuid/filecaps 无法启动，rootful 存储亦不可用），因此 `#120` 之后剩余 2 层与最终导出 RootFS 未实测。上述验证是等价的 shell 级复现，不是容器内真跑。未提交或推送 Git。

## 2026-11-07 game-tweaks 环境默认值
新增脚本 `scripts/armada/configure/configure-armada-game-tweaks-env.py`，接入 `ArmadaOS.Dockerfile` 的 `8c` 段。
Armada 读取两份配置：`/usr/share/armada/game-tweaks.json` 是工厂默认值（**没有 `env` 块**），`/etc/armada/game-tweaks.json` 是覆盖层，`armada_game_tweaks.py` 用 `data["global"].update(overrides)` 做浅合并。脚本只往覆盖层写入 `global.env.MESA_LOADER_DRIVER_OVERRIDE=kgsl`，不动工厂文件。
行为约束：
- 已有覆盖文件保留全部既有键，包括手工添加的 `env` 条目；
- 该键已存在但值不同（例如用户选了 `zink`）时**保留用户值并打印提示**，不覆盖；
- JSON 损坏时以非零退出，绝不静默重写；
- `ARMADA_GAME_TWEAKS_OVERRIDES` 可指向暂存副本，供镜像构建与测试使用。
实测 5 个场景全部通过：新建、幂等重跑、保留其它键、保留用户自定义值、损坏文件拒绝覆盖。
### MangoHud 改用上游源码（2026-11-12）
镜像现在从上游 MangoHud 源码构建，不再使用 armada 打过九个补丁的分支。原先的 `8c` 降级段（把 `0.8.4-1.fc44.armada` 降为 `0.8.3~rc1-2.fc44`）早已删除，`8d` 段也从「克隆 armada 树 + 套 armada 补丁集」改为「克隆上游 pinned commit + 套本仓库容器补丁」。

切换理由：armada 分支只在裸机上成立，容器里 GPU 占用/温度恒为 0；而 Fedora 仓库只有 `0.8.3~rc1`，比 armada 的 0.8.4 更旧，不能作为替代。上游 master 自带 `MSM_KGSL`/`MSM_DPU` 后端，正好对应容器暴露的 sysfs 布局。

失败的旧方案记录，避免重复踩坑：
- **`mangoapp` 与 `glfw` 存在硬冲突**：上游 `meson.build` 在 `mangoapp=true` 时追加 `imgui_options += ['glfw=enabled']`，而 `glfw-devel` 依赖 `pkgconfig(dri)`（来自 `mesa-libGL-devel`），本镜像 `dnf.conf` 有 `exclude=...mesa*`。**不要用 `--setopt=exclude=` 绕过该排除**：实测会把 Mesa 从 26.2.5 升级到 26.2.6 并删除多个 mesa 子包，破坏 KGSL/Turnip 栈。回滚需同样绕过 exclude 执行 `dnf history undo`。构建脚本在 mesa 尚未被锁定前运行，直接装 `glfw-devel`，失败时回退为「只提取头文件 + `glfw3.pc` + `libglfw.so` 符号链接」。
- **降级发行版包**：不可行，Fedora 只有 `0.8.3~rc1`，比 armada 的 0.8.4 旧。
### 仍未验证
未重建镜像；本次验证是在当前容器内直接执行脚本，等价于 Dockerfile 中对应 RUN 块的命令序列，但不是完整镜像构建。
### 2026-11-08 该脚本已删除
`configure-armada-game-tweaks-env.py` 与 Dockerfile 的 `8c` 段整体移除。
当初的理由是"容器内 render node 通过 Android 显示栈暴露，Mesa 会去找不存在的 DRM 设备"。这个判断不成立，而该覆盖层写入的是 `global.env`，对**所有**游戏生效，包括原生 ARM64 Proton：
- 原生路径上强制 `kgsl` 正常（`glxinfo` 出 FD750），不强制时走 zink 也正常，两者都可用，所以覆盖值本身不是必需的；
- 强制 `kgsl` 反而有害：容器里的 `/usr/lib/dri` 指向 guestos 的 x86 Mesa，Mesa 会去加载跑不起来的 x86 DRI 驱动，日志报 `failed to load driver: kgsl`，回退 zink 又撞上 Vulkan 串连失败，最终 GL 完全起不来。
`/etc/environment` 里那份 `MESA_LOADER_DRIVER_OVERRIDE=kgsl`（Dockerfile 第 8a 段）保留不动：它只用于原生 aarch64 会话，实测正常。

## 2026-11-07 MangoHud 容器指标补丁
容器里的 MangoHud 指标全为 0，实测日志给出三处失效：
```text
[warning] kgsl: /sys/class/kgsl/kgsl-3d0/cur_freq is not found
[debug]   hwmon: failed to find hwmon directory
[error]   Error opening directory '/sys/class/hwmon/'
[debug]   load = 0, proc_vram = 0, power = 0, core = 0, temp = 0
```
根因是 armada 补丁集只读 devfreq `cur_freq`（Hz），而容器内核暴露的是老式 `kgsl-3d0` 布局，频率在 `clock_mhz`（MHz），`cur_freq` 不存在；同时 `/sys/class/hwmon` 整个未挂载。
### 补丁：`scripts/armada/mangohud/mangohud-container-metrics.patch`

补丁基于上游 `MANGOHUD_COMMIT=791f920` 重写，共 3 个文件、304 行。上游 master 自带 `MSM_KGSL` 后端（`mangohud-next/server/metrics/gpu/msm/kgsl.*`），已经把 kgsl-3d0 当作 hwmon 目录来读，所以旧版针对 `init_kgsl()`/`get_kgsl_clock()` 的改动不再需要。

| 位置 | 改动 |
| --- | --- |
| `mangohud-next/server/metrics/hwmon.cpp` `find_sensors()` | 去掉「文件名必须含 `_`」的前置过滤，改为仅在需要读 `*_label` 时才检查。kgsl-3d0 的 `temp` 没有下划线也没有 label，旧逻辑直接丢弃它，导致温度恒为 0 |
| `src/cpu.h` | 新增 `CPU_POWER_ENERGY_MODEL`、`CPUPowerData_energy_model(_domain)` |
| `src/cpu.cpp` `read_time_in_state()` / `get_cpu_power_energy_model()` | 读 EAS 功耗表 × 频率驻留增量，做加权平均 |
| `src/cpu.cpp` `init_cpu_power_data_energy_model()` | 解析 `/sys/kernel/debug/energy_model/<域>/cpus` 与 `ps:<freq>/{frequency,power}` |
| `src/cpu.cpp` `InitCpuPowerData()` | 在 hwmon/APU/deckard/powercap 全部失败后回退到 energy model |

实测（安装新 RPM 后，`MANGOHUD_LOG_LEVEL=debug` 跑 `vkcube`）：`hwmon: temp reading found at /sys/class/kgsl/kgsl-3d0/temp`、`load 0→3`、`CoreClock 231`、`temp 0→33`，`energy_model` 识别出 4 个域（cpu0/2/5/7，18/32/29/37 个 OPP）。

仍然为 0 的是 `power`/`proc_vram`/`fan`/`voltage`：msm 驱动只通过 hwmon 暴露这些，容器无 hwmon 即无数据源；统一内存架构也没有独立 VRAM。这些不做假值填充。
### CPU 功耗：走内核 EAS energy model
`cpu_power` 原先恒为 0，因为 MangoHud 只会从 `hwmon`（k10temp/zenpower/zenergy/apm_xgene）、`powercap`（RAPL）或 AMD APU 取功耗，这台设备三者都没有。实测确认：

| 检查项 | 结果 |
| --- | --- |
| `/sys/class/hwmon` | 整机不存在（`CONFIG_HWMON` 未启用） |
| `/sys/class/powercap` | 目录存在但**零条目**（`CONFIG_POWERCAP=y` 但无驱动注册） |
| `walt` / `qcom_llcc` 等能量计数器 | 均不存在 |

但内核发布了厂商标定的 EAS 功耗表，补丁据此新增数据源：

| 数据源 | 路径 | 内容 |
| --- | --- | --- |
| 静态功耗表 | `/sys/kernel/debug/energy_model/<域>/ps:<freq>/power` | 每个 OPP 的功耗 |
| 频率驻留计数 | `/sys/devices/system/cpu/cpuN/cpufreq/stats/time_in_state` | 各 OPP 累计驻留时间 |

`get_cpu_power_energy_model()` 对驻留增量做功耗加权平均，再按域求和——与 Android Power HAL 同一套模型。注册为 `CPU_POWER_ENERGY_MODEL`，排在 hwmon / APU / powercap 全部失败之后，裸机行为不变。

**单位坑（务必注意）**：debugfs 的 `power` 属性由内核 `em_debug_power_show()` 输出为 `ps->power * 1000`，即 **µW**；而内核内部 `em_perf_state.power` 字段是 mW。第一版按 mW 换算算出 243 W（整机仅 0.6 W），已改为 `/1000000`。变量名同步用 `uw` 以免再误读。

实测（本机 4 簇）：

| 域 | CPU | OPP 数 | 当前功耗 |
| --- | --- | --- | --- |
| cpu0 | 0-1 | 18 | 0.017 W |
| cpu2 | 2-4 | 32 | 0.052 W |
| cpu5 | 5-6 | 29 | 0.048 W |
| cpu7 | 7 | 37 | 0.129 W |
| 合计 | | | **0.246 W** |

同期整机电池 `power_now` 为 0.606 W，CPU 占 41%，量级合理。

GPU 功耗**无法获取**：`energy_model` 只含 cpu0/2/5/7，GPU OPP 的 `u_watt`/`u_volt_target`/`u_amp` 全为 0（厂商未填充），kgsl debugfs 无任何功耗节点。要真实读数只能改内核让 kgsl 注册 hwmon/powercap，超出容器范围。

### 开机自动放行：`scripts/armada/mangohud/mangohud-energy-model.service`
`energy_model` 在 debugfs 下，挂载点权限是 `drwx------ root:root`，普通用户读不到。装成 systemd oneshot：

- `ExecStart`：debugfs 未挂载则先挂，再把挂载点 `chmod 0755`（只放开目录，内部文件仍由内核控制）
- `ExecStartPost`：`test -r /sys/kernel/debug/energy_model`，失败则单元可见地报错，避免 `cpu_power` 静默消失
- `WantedBy=multi-user.target`，镜像构建时 `systemctl enable`

冷启动场景已实测：手动 `chmod 700` 模拟重启后权限状态 → 用户读不到 → `systemctl restart` → 恢复可读 → MangoHud 重新识别出 4 个域。
### 构建脚本：`scripts/armada/mangohud/build-mangohud-container.sh`
从上游 `MANGOHUD_COMMIT` 取源码，套本仓库容器补丁后产出 RPM。脚本不再依赖上游源码树（`~/armada`，现为 `~/armadaos-freedom`）：`MANGOHUD_COMMIT` 在 Dockerfile 与本脚本中各有一份默认值，两者必须一致。
```bash
scripts/armada/mangohud/build-mangohud-container.sh              # 只构建
scripts/armada/mangohud/build-mangohud-container.sh --install    # 构建并安装
scripts/armada/mangohud/build-mangohud-container.sh --dry-run    # 只打印解析结果
```
接入 `ArmadaOS.Dockerfile` 的 `8d` 段：`git clone` 上游 → checkout pinned commit → 构建 → 安装 → 清理。
脚本处理了三个宿主限制：
1. **glfw-devel 装不上**（`pkgconfig(dri)` ← `mesa-libGL-devel`，被 `exclude=...mesa*` 挡住）。改为 `dnf download` 后只提取头文件、`glfw3.pc` 和 `libglfw.so` 符号链接，不碰 mesa。
2. **BuildRequires 无法满足** `pkgconfig(dri)`/`pkgconfig(glfw3)`。用 `--nodeps` 只跳过这道门禁，实际编译仍链接已提取的 glfw。
3. **`mangoplot` 的 `#!/usr/bin/env python` shebang 被 rpm 判为 ambiguous**（`%install` 阶段直接失败）。在 spec 里改写成 `#!/usr/bin/python3` 并联同其它文件一起打包。
构建前会先用 `--fuzz=0` 验证补丁可干净应用，漂移即硬失败，不会静默偏移。
meson subproject 全部预下载并做 SHA256 校验，通过 `MESON_PACKAGE_CACHE_DIR` 交给 meson，避免 `%build` 阶段才去联网。
### 仍未验证
脚本已在容器内端到端实跑（含 `--install`，产出 1.9M RPM 并生效）；未重建完整镜像。

## 2026-11-18 x86-64 游戏：box64 与 Steam 兼容层

### 现象与根因

Steam 库里唯一的 Linux 游戏 `Slay the Spire 2`（AppID 2868840）启动后进程在 1 秒内 added→removed。`file` 确认游戏本体与全部 `.so` 都是 **x86-64**，数据目录叫 `data_sts2_linuxbsd_x86_64`，depot 里没有 aarch64 构建；但 `config.vdf` 的 `CompatToolMapping` 把它映射到 `steamlinuxruntime_steamrt4-arm64`（runtime AppID 4185400），而那套运行时里只有 aarch64 库。

`compat_log.txt` 显示这是映射优先级的结果，不是用户随手选的：

```text
Requesting mapping AppID 2868840 from appinfo to tool "SteamLinuxRuntime_sniper"   (priority 90)
Mapping AppID 2868840 to tool "steamlinuxruntime_steamrt4-arm64" with priority 250  (用户映射)
```

arm64 客户端把游戏声明的 "Steam Linux Runtime 4" 解析成 arm64 变体。arm64 运行时本身**不是无用**——它是给原生 aarch64 游戏的容器，不负责翻译 x86-64；对当前库（只有 x86-64 内容）确实没有用途。FEX 路线按用户决定不再维护，`fex-emu-*` 与 `ArchLinux.sqsh` 原样保留不动。

复现：在 arm64 运行时里执行游戏 → `Syntax error`（shell 解析）；直接执行 → `无法执行二进制文件`（ENOEXEC）。

### 方案：`scripts/armada/box64/`，Dockerfile `8e` 段

| 组件 | 作用 |
| --- | --- |
| `build-box64.sh` | 从上游 pinned commit 编译 box64（含 32 位 BOX32 前端），strip 后放 `/usr/local/libexec/box64/`，并作为普通文件装到 `/usr/bin/box64`（不走 alternatives，避免优先级竞争） |
| `install-x86-64-libs.sh` | 用 `dnf download --forcearch=x86_64` 取 Fedora 的 x86_64 RPM，提取 `.so*` 到 `/usr/lib/box64-x86_64-linux-gnu`（box64 在 `src/core.c` 里固定搜索的目录） |
| `box64-binfmt` + `.service` | 挂载 `binfmt_misc`，然后按 `/usr/lib/binfmt.d/box64.conf` 注册 x86 与 x86-64 两条（`box64-x86_64` / `box64-i386`），开机生效 |
| `compatibilitytool.vdf` / `toolmanifest.vdf` / `box64-run` | Steam 自定义兼容层，游戏属性里可选 `box64 (Armada)` |

透明运行的证据：不显式调用 box64，直接 `./SlayTheSpire2`，内核 binfmt 接管，GPU 14–15%、窗口 1280×720、locale 与存档加载完成。

`systemd-binfmt` 在本容器里永远不会启动：它是 `static` 且带 `ConditionPathIsMountPoint=/proc/sys/fs/binfmt_misc`，而没有任何东西在开机时挂载那个目录（实测 `systemctl status` 为 condition unmet），因此 `binfmt.d` 的条目全部静默失效。自建 oneshot 单元先挂载，再按同一个 `/usr/lib/binfmt.d/box64.conf` 注册两条。FEX 声明同样的 ELF magic，`binfmt_misc` 选**最后注册**的 handler（实测），所以 `fex-binfmt on|off` 按 `interpreter` 字段注销 box64 与 FEX 的全部条目（不依赖条目名），再注册要保留的一侧。

### 三个必须踩过的坑

1. **发行版 box64 0.3.6 跑不了 .NET 游戏**。Godot Mono 高频使用 `MOVQ xmm, FS:[abs32]`（`64 F3 0F 7E 04 25`）做 TLS 访问，0.3.6 的 dynarec 未实现该形式，SIGILL 在 `0x13703d5`。`BOX64_DYNAREC=0` 走解释器不崩但慢到不可用。上游 0.4.4（`2f130fab`）实现后同一二进制直接过。
2. **CoreCLR 的 GC 预留 box64 满足不了**。默认配置在 `GC heap initialization failed with error 0x8007000E`（E_OUTOFMEMORY）处中止，`Failed to create CoreCLR`。加 `DOTNET_GCHeapHardLimit=0x20000000`（512MB）+ `DOTNET_gcServer=0` 后可启动。反直觉的是**调大上限更糟**：改成 1GB 时窗口都没创建就 5 秒退出，512MB 是必要值而不是保守值。
3. **禁用并发 GC 不够，真正的竞态在内存序**。Steamworks 初始化成功后游戏会走云存档/Finalizer 路径，然后在 `System.GC.RunFinalizers()` 抛 `System.ArgumentException: Disposable not registered`（Godot 的 disposables tracker 竞态）并中止。它**非确定性**，所以单次通过不算证据：

| 配置 | 运行次数 | 结果 |
| --- | --- | --- |
| 512MB + `gcServer=0`（基线） | 1 | 12 s 崩 |
| 同上，另一轮 | 1 | 24 s 崩 |
| `+gcConcurrent=0` | 3 | 30 s 通过 / 3 s 崩 / 24 s 活（不稳定） |
| `GCHeapHardLimit=0x40000000` + `gcConcurrent=0` | 1 | 5 s 崩，无窗口 |
| `+BOX64_DYNAREC_STRONGMEM=1` | 6 | 全部 28–30 s 跑满，0 崩溃 |
| `+BOX64_DYNAREC_STRONGMEM=2` | 4 | 全部 28–30 s 跑满，0 崩溃 |

box64 的 dynarec 默认弱内存模型，.NET GC 的无锁算法需要真实内存序；`STRONGMEM=1` 足够且比 `2` 便宜得多，因此 `box64-run` 里默认设 1（可被外部覆盖）。`gcConcurrent=0` 一并保留。

### x86-64 库只需要 41 MB，不需要 rootfs

box64 把 libc/libm/libpthread/libdl/ld-linux、libvulkan/libGL/libX11、libssl/libcrypto、libasound/libpulse/libudev/libdbus/libfontconfig/libz 等**全部 native wrap** 到宿主的 aarch64 库，所以这些库一个都不能打包（打包会遮蔽宿主 wrapper）。`BOX64_LOG=1` 统计一次完整运行里实际被 emulated 的库只有 8 个：`libstdc++`、`libgcc_s`、`libcurl` 及其 `libnghttp2`/`libnghttp3`/`libngtcp2`/`libssh2` 链，加上 CoreCLR 需要的 ICU。

| 库集 | 大小 | 来源 | 实测 |
| --- | --- | --- | --- |
| 早期方案：解包 FEX 的 `ArchLinux.sqsh` | 4.4 GB | Arch Linux rootfs | 可运行，但体积荒谬 |
| 只放 libstdc++/libgcc_s | 3 MB | Arch rootfs | 在 ICU 处失败 |
| 补 ICU + curl 链（ICU 78） | 43 MB | Arch rootfs | 通过 |
| 现方案（ICU 77，Fedora 44） | 41 MB | `dnf download --forcearch=x86_64` | 2/2 运行 30 s 通过，无 ICU/libstdc++ 报错 |

ICU 大版本随 Fedora 走（fc44 是 77），CoreCLR 的 dlopen 版本列表能接受，所以不需要跟 Arch 的 78 对齐。

### Steam 兼容层

`/usr/share/steam/compatibilitytools.d/box64-armada/`，模板取自同目录已有的 `lepton-armada`：

```text
compatibilitytool.vdf   box64_armada / "box64 (Armada)" / from_oslist linux, to_oslist linux
toolmanifest.vdf        "commandline" "/box64-run %verb% --"，无 require_tool_appid
box64-run               过滤 arm64 库路径 + 设置 .NET/STRONGMEM 变量 + 判定 ELF 架构
```

关键点：

- **不设 `require_tool_appid`**。同目录的 `proton-cachyos-11.0-arm64` 设了 `4185400`，因此 Steam 先把命令塞进 aarch64 的 pressure-vessel 容器，容器里没有宿主 `/usr/bin/box64`。box64 要用的正是宿主的 aarch64 glibc/Mesa/Vulkan，必须留在宿主执行。
- **必须自己导出环境变量**。`/etc/environment` 由 pam_env 加载，但实测 Steam 客户端进程环境里 `BOX64_LD_LIBRARY_PATH`/`DOTNET_*` 一个都没有（只有 `LD_LIBRARY_PATH=<steamrtarm64>`、`LD_PRELOAD=libXrandr.so.2`、`SYSTEM_PATH`）。兼容层脚本因此无法依赖全局配置。
- **必须过滤 Steam 注入的 arm64 路径**。x86-64 进程继承 `LD_LIBRARY_PATH=/…/steamrtarm64:/…/lib/aarch64-linux-gnu` 与 arm64 的 `LD_PRELOAD` 会让加载器解出错误架构，脚本按 `*steamrtarm64*|*linuxarm64*|*aarch64*|*gameoverlayrenderer*` 丢弃。
- 目标可执行文件若是 ELF 且 `e_machine=62` 才交给 `box64`；若是 shell 启动脚本（`launch_vulkan.sh` 之类）就原样 `exec`，脚本内部的 x86-64 子进程由 binfmt 接管并继承同一套环境。
- Steam 对 2868840 的启动链是 `/bin/sh -c /usr/libexec/armada/armada-game-launch <steam-launch-wrapper> … reaper SteamLaunch AppId=2868840 -- <runtime>/_v2-entry-point --verb=waitforexitandrun -- <game>/SlayTheSpire2`，选定本工具后 `_v2-entry-point` 那一段被替换为 `/usr/share/steam/compatibilitytools.d/box64-armada/box64-run`，`armada-game-launch`（FEX 的 per-game 配置器）仍在最外层，不冲突。

### 仍未验证 / 待办

- 兼容层要在 Steam **启动时**扫描才会注册（`compat_log.txt` 里自定义工具以 `Posting tool registration callback 0 <name>` 出现，AppID 0）。因此 `box64 (Armada)` 进入游戏属性的下拉列表需要重启 Steam；映射改成 `box64_armada` 也必须写 `config.vdf`，而 Steam 运行中不读该文件。
- Dockerfile `8e` 段未在完整镜像构建中跑过；本次是在现有容器内逐条执行等价命令验证的。

## 2026-11-19 `/etc/box64.box64rc` 针对本机调优

发行版自带的那份 `box64.box64rc`（19 KB，2025-06 生成）是 0.3.6 时代的**按程序名堆叠的节**，没有全局 `[*]` 节，对我们这个"大量 .NET 游戏 + 异构 8 核 + Android 内核"的组合等于没配置。改为本仓库维护的配置，原文件保留为 `/etc/box64.box64rc.distro`。

### 必须先记住的三条机制

| 机制 | 事实 | 影响 |
| --- | --- | --- |
| 优先级 | `~/.box64rc` > `/etc/box64.box64rc` > **环境变量** | rcfile 会覆盖启动器 export 的值，所以 `.NET` 的稳定参数必须同时写在 rcfile 里 |
| 全局节 | `[*]` 是唯一的"对所有程序生效"节，`[*setup*]`/`[*install*]` 是名字通配节 | 具体节只覆盖自己定义的键 |
| 预设 | 0.4.x 内置 `BOX64_PROFILE=safest/safe/default/fast/fastest`，用 `SET_IF_EMPTY` 语义 | 显式写的键不会被预设覆盖，但 `fast` 会带 `STRONGMEM=1 DIRTY=1 BIGBLOCK=3 SAFEFLAGS=0 FORWARD=1024` |

### 本机环境实测的事实

| 项 | 值 | 对调优的意义 |
| --- | --- | --- |
| CPU | 8 核，`cpu_capacity` = 369 369 897 897 897 842 842 1024 | **确有小核且排在前**，`BOX64_SKIPCPU` 理论可用 |
| `vm.max_map_count` | 2147483642 | 不是瓶颈，不需要为映射数让步 |
| `vm.overcommit_memory` | 1 | CoreCLR 的大块预留能过 |
| `vm.swappiness` | **180** | 高换出倾向，长会话下 DynaBlock 膨胀会被压到 swap |
| 页大小 | 4096 | 无常规坑 |
| DynaCache | `~/.cache/box64` 已有 237 MiB | 缓存确实在工作，值得设上限 |

### 测法与两个负载

发行版 box64 是 arm64 二进制，要给别人量化"更快"，只能用 x86-64 负载。`dnf install gcc-x86_64-linux-gnu` 提供交叉编译器（Fedora **没有**交叉 glibc 开发包，所以负载写成 `-ffreestanding -nostdlib -static` + 裸 `syscall`，连带省掉了「库调用是否 native wrapped」这个混淆因素）：

| 负载 | 内容 | 针对的参数 |
| --- | --- | --- |
| `bench/bench_fs.c` | ALU 依赖链、数组读写、SSE 双精度、call/return 密集混合，跑 ~0.5 s | `FORWARD` `SAFEFLAGS` `BIGBLOCK` `CALLRET` `SEP` |
| `bench/bench_fs_mt.c` | 4 个 fork 进程用 `MAP_SHARED` 页抢同一 cache line 做 `LOCK` 原子操作 | `STRONGMEM` `WEAKBARRIER` `PAUSE` `ALIGNED_ATOMICS` |

两点经验：`sha256sum` 这类"看起来是计算"的 coreutils 负载**无效**——x86 版本会走到被 wrap 的宿主加速路径，128 MB 只要 134 ms（≈1 GB/s）；交叉编译又缺 glibc 头文件时不要试图拼 sysroot，直接写 freestanding 更省事。

### 单变量结果（中位数，5 次；**未锁频，事后证明不可靠**）

| 设置 | 单线程 ms | 原子 ms |
| --- | --- | --- |
| base（仅 `STRONGMEM=1`） | 503.9 | 792.9 |
| `STRONGMEM=0` | 500.3 | **602.5** |
| `STRONGMEM=2` | 493.0 | 813.0 |
| **`FORWARD=1024`** | **457.1** | 806.1 |
| **`SAFEFLAGS=0`** | **443.6** | 818.9 |
| `BIGBLOCK=3` | 480.2 | 764.1 |
| `SEP=1` | 646.0 | 801.7 |
| `SEP=2` | 646.3 | 797.3 |
| `CALLRET=1` | 504.9 | 814.2 |
| `PAUSE=1` / `PAUSE=3` | 506.4 / 505.6 | 766.8 / 762.5 |
| `ALIGNED_ATOMICS=1` | 514.9 | 819.3 |
| `WEAKBARRIER=2` | 509.2 | 796.9 |
| `DIRTY=1` | 506.5 | 813.3 |

组合（`FORWARD=1024 + SAFEFLAGS=0 + BIGBLOCK=3`）：单线程 **448.5**（−11%），原子 819.0（不变）；去掉 `BIGBLOCK=3` 是 453.4，说明 `BIGBLOCK` 的贡献在噪声内。

**反直觉但明确的三点**：

1. **`SEP` 是陷阱**：文档说它是 `CALLRET` 的进一步优化，实测单线程 **+28%**，两档一样；锁频复测里依然 +27.8%，是唯一跨两种条件都成立的结论。
2. **`STRONGMEM=0` 快 18–24%（原子场景）**，但它是游戏崩溃的根因，绝不能为了这个数字动它；`STRONGMEM=2` 只慢 2.5%，同样不需要。
3. **`BIGBLOCK=3` 在锁频下没有任何收益**，而它不再检查代码页是否被写过就直接复用块，.NET JIT 一直在写代码页——拦下它的从来是安全性，不是性能。留在默认的 2。

### 游戏级 A/B（未锁频窗口，绝对值不可比；锁频结论见下一节）

用兼容层跑 `Slay the Spire 2`，测到首个窗口的时间（日志里的 `Window changed!` 是游戏自己打的），每种配置 3 次：

| 配置 | 到窗口时间 | RSS |
| --- | --- | --- |
| 仅环境变量（今日状态） | 5.2 / 5.2 / 5.8 s；复测 4.7 / 5.2 s | 1.54–1.59 GB |
| 调优 rcfile（初版，含 `PURGE=1`） | 8.4 / 9.0 / 9.0 s | 1.24 GB |
| 调优 rcfile（**去掉 `PURGE`**） | **4.5 / 4.5 / 4.5 s**（三次几乎无抖动） | 1.27–1.29 GB |
| 同上，在**被限频到 1.0–1.08 GHz** 的窗口内复测 | base 13.8 / 14.3 s vs 调优 **12.8 / 12.9 s**（仍快 8.6%） | — |

最后一行是审查时意外得到的额外证据：设备中途被限到约 1/3 频率（`scaling_max_freq` 1.02–1.08 GHz，硬件上限 2.26–3.4 GHz，温度仅 29–30℃ 所以不是热降频；`/run/armada/perf-state.json` 里也没有相关设置，来源在 Android 侧），所有绝对耗时翻了 2.6 倍，但**相对收益不变**。教训：这类对比必须在同一会话内交替进行，跨时间的绝对数字不可比。

- 初版慢 3 秒的元凶是 `BOX64_DYNAREC_PURGE=1`：启动期生成的块在还没被二次命中时就被回收，于是反复重编译。**已关闭**，并在配置注释里写明这条数据。
- 最终版本比现状**快约 9–10%**，同时 RSS 少 250–300 MB（三次一致，不是单次抖动）。RSS 下降来自 `FORWARD`/`SAFEFLAGS` 改变代码形状，未再细分归因。
- `BOX64_DYNAREC_PURGE` 对**长会话**的内存价值仍未验证（需要数分钟级别的 RSS 曲线），所以只关不删注释。

### 锁频复测：把 CPU 钉在硬件满档

上面那些绝对值不可比，因为测量期间设备先被限到约 1/3 频率、之后又被拉满。把 `scaling_max_freq` 钉到硬件上限后重测（policy0/2/5/7 = 2265600 / 3148800 / 2956800 / 3398400，三次采样稳定；温度 35–43℃，不是热降频），每个格子 5 次和 7 次中位数各一组：

| 设置 | 单线程 ms | 原子 ms | 相对 base |
| --- | --- | --- | --- |
| base（仅 `STRONGMEM=1`） | 413.7 / 412.1 | 657.2 / 677.9 | — |
| **`SAFEFLAGS=0`** | **372.0 / 367.9** | 677.9 / 670.3 | **单线程 −10%，原子 −1%** |
| `FORWARD=1024` | 411.2 / 412.7 | 688.4 / 695.6 | 单线程持平，**原子 +2.6…4.8%** |
| `PAUSE=1` | 411.3 / 411.8 | 703.6 / 701.2 | 单线程持平，**原子 +3.4…7.1%** |
| `BIGBLOCK=3` | 413.8 | 665.3 | 单线程持平，原子 +1% |
| `ALIGNED_ATOMICS=1` | 411.8 | 694.5 | 原子 **+5.7%** |
| `SEP=2` | 528.8 | 682.9 | 单线程 **+27.8%** |
| `STRONGMEM=0` | 410.3 | **537.1** | 原子 −18%（游戏会崩，不可用） |
| `shipped`（`FWD+SF0+PAUSE`） | 371.6 / 369.8 | 681.7 / 681.8 | 与单独的 `SF0` 相同 → 另两项是负担 |

**结论修正**（配置与注释已按此更新）：

1. **`SAFEFLAGS=0` 是唯一真实的收益项**：单线程 −10%，原子场景还不吃亏。
2. **`FORWARD=1024` 没有收益**（那条 −9% 是限频窗口里的伪差异），原子场景反而慢 2–5% → **已从配置移除**。
3. **`PAUSE=1` 在原子场景反而慢 3–7%** → **已移除**。
4. `BIGBLOCK=3`、`ALIGNED_ATOMICS=1` 在锁频下同样没有收益，继续按安全性否决。
5. 最终只剩两个键：`STRONGMEM=1`（稳定性）+ `SAFEFLAGS=0`（性能）。

### 游戏级 A/B，锁频窗口内

预热一次（让各配置的 DynaCache 都命中）后交替跑 3 轮：

| 配置 | 到首个窗口 | RSS |
| --- | --- | --- |
| base（仅环境变量） | 4040 / 4048 / 4035 ms | 1.43–1.45 GB |
| tuned（`/etc/box64.box64rc`） | **3529 / 3528 / 3536 ms** | **1.13–1.17 GB** |

**−12.6% 到窗口、−306 MB RSS、6/6 次无崩溃**，抖动只有 ±10 ms。这是全套改动最干净的一组证据。

### 最终配置（`scripts/armada/box64/box64.box64rc` → `/etc/box64.box64rc`）

| 键 | 值 | 依据 |
| --- | --- | --- |
| `DYNAREC_STRONGMEM` | 1 | .NET GC 必须；相对 0 在原子场景慢 31%（barrier 的真实代价），2 只再慢 2.5% |
| `DYNAREC_SAFEFLAGS` | 0 | 锁频复测里唯一真实的收益：单线程 −10%、原子 −1%；安装器用 `[*install*]` 覆盖回 2 |
| `DYNACACHE` / `LIMIT` / `COMPRESS` | 1 / 1024 / 1 | 冷启动最贵的一环；上游默认 2 GiB 对手持设备偏大 |
| `DYNAREC_PURGE` | 不设（默认 0） | 实测让启动慢 60% |
| `BOX64_NOBANNER` | 1 | 去掉 banner，`BOX64_LOG` 保持默认以便排障 |

显式否决的项（以锁频数据为准）：`SEP`（+28%）、`FORWARD=1024`（无收益，原子 2–5% 更差）、`PAUSE=1`（无收益，原子 3–7% 更差）、`ALIGNED_ATOMICS=1`（原子 −6% 且非对齐 `LOCK` 变 SIGBUS）、`NOHOTPAGE=1`（未在锁频下复测；它不再捕获自修改代码，对 JIT 不安全）、`BIGBLOCK=3`（锁频下无收益且有 JIT 风险）、`SKIPCPU=2`（收益在噪声内，却少用两个核）。

### 仍未验证

未重建镜像；Dockerfile `8e` 段新增的 rcfile COPY 未在完整构建中执行过。基准与 A/B 都是在当前容器内直接跑的。
## 2026-11-19 星露谷崩溃根因与 box64 的 RPM 化

### 现象

星露谷（413150，box64 链路装好后第一个 x86-64 Linux 游戏）从 Steam 界面启动必定失败：进程树在 11 s / 31 s / 47 s / 72 s / 74 s / 138 s 的随机时刻消失，无窗口，`~/.config/StardewValley` 下没有任何日志，Steam 的 console_log 只有 `Game process added` → `removed`。

两个“看不见”的原因：游戏本身不写日志（除非装 SMAPI），Steam 又会把游戏 stderr 丢掉。

### 根因

用 `strace -e trace=none -e signal=all` 挂在游戏进程上抓到 SIGSEGV，再用 `BOX64_SHOWSEGV=1 BOX64_SHOWBT=1 BOX64_ROLLING_LOG=32`（临时写进 `box64-run`、事后已撤）拿到现场：

```
x64pc=0x30000e73 "box64/vulkan_layer_getinstanceprocaddr + 0x13"
EmulatedBT: libSDL2-2.0.so.0(X11_GL_GetVisual+105)
SIGSEGV for accessing (nil)
```

崩溃前是一整墙 `Calling vulkan_layer_getinstanceprocaddr(...) => return 0x0`。容器的 GL 是 Mesa zink（`MESA_LOADER_DRIVER_OVERRIDE=zink`，Steam 只对游戏设置，且游戏拿到的是 `DISPLAY=:1`），zink 建 GL 上下文时批量查 instance proc 全得 NULL，SDL2 随后把其中一个当函数指针调用 → 调 NULL → 崩。

二分（每次都以真 Steam 启动 + 观察 90~220 s 为准）：单独禁 gamescope WSI（`VK_LAYER_FROG_gamescope_wsi_aarch64`）、MangoHud、`VK_LAYER_MESA_device_select`、Steam 注入的 `VK_INSTANCE_LAYERS`（VALVE_rpo / fdm_injection） —— 全都在同一地址崩；只有 `VK_LOADER_LAYERS_DISABLE=~all~` 不崩。结论：box64 0.4.4 对 native(aarch64) Vulkan **层链**的 `vkGetInstanceProcAddr` 桥接只要有任何层就崩，与具体哪个层无关。

修法（提交 `c45a178`）：`box64-run` 里 `export VK_LOADER_LAYERS_DISABLE="${VK_LOADER_LAYERS_DISABLE:-~all~}"`。代价是 x86-64 游戏里 MangoHud 覆盖层与 gamescope WSI 失效，原生游戏不受影响。

### 顺带量到的启动成本

手动/复现链（`DISPLAY=:0`、无 Vulkan 层）能把游戏跑到窗口：t≈71–75 s 出现 2480×1116 的 `Stardew Valley` 窗口，33–36 线程，RSS 1.17–1.23 GB，GPU busy 28–65%（确实在渲染）。同一个 box64 下 SS2（Godot Mono）到窗口只要 ~3.5 s —— 星露谷的时间全花在 CoreCLR 冷启动 + JIT 上。所以 Steam 的“启动中”要等一分多钟，别中途停止。

### RPM 化：`scripts/armada/box64/rpm/`

已装容器的人不该为升级 box64 去重建镜像，所以把整套东西打成一个 aarch64 包：

```
scripts/armada/box64/rpm/build-rpm.sh      # 组 SOURCES + rpmbuild，产物落到仓库 artifacts/
scripts/armada/box64/rpm/box64-armada.spec
scripts/armada/box64/rpm/README.md         # 装到 /usr/share/doc/box64-armada/ 给最终用户
```

包内容：`/usr/bin/box64`（按 pin 的 commit 现编，strip 后）、`/etc/box64.box64rc`、`/usr/lib/box64-x86_64-linux-gnu/` 的 18 个库、`/usr/libexec/armada/box64-binfmt` 与 `/usr/lib/systemd/system/box64-binfmt.service`、`/usr/share/steam/compatibilitytools.d/box64-armada/` 三件套、doc 与 license。

用户侧只需：`sudo dnf install --nogpgcheck ./box64-armada-0.4.4-1.fc44.aarch64.rpm`，装完重启一次 Steam，在游戏属性里选 **box64 (Armada)**。

两个打包坑：

1. **路径归属**。Fedora 的 `box64` 包拥有 `/usr/bin/box64`（alternatives 符号链接），`box64-data` 拥有 `/etc/box64.box64rc` —— 我们要装的恰好是这两个路径。所以包用 `Obsoletes: box64 / box64-data < 0.4.4` + `Provides:` 同名同版本，让 dnf 直接把 0.3.6 换掉，而不是用 alternatives 去抢。`box64-binfmts`（binfmt.d 条目）保持不动，我们的 unit 负责 mount + 确定性重注册。
2. **x86-64 库不能进依赖生成**。rpm 6.0.2 里 `__provides_exclude_from` 对 ELF 生成器无效；正确的开关是 `__elf_exclude_path`（且要保留 `^/lib/modules/.*` 那条默认值）。不排除的话，这个 aarch64 包会宣告 `Provides: libstdc++.so.6()(64bit)`（可能被拿去满足别的包的依赖，塞进去的却是 x86-64 文件）并凭空 `Requires: libssl.so.3`（那是包内 x86-64 libcurl 的依赖）。已用一个一次性小包验证开关有效（控制组有 `libcurl.so.4()(64bit)`，加排除后为空）。

构建注意：本机 `nproc` 够，但 **CPU 频率会被系统收回**（实测从满档掉到 1.02 GHz），box64 的 LTO 链接在低频下单步就要十几分钟；一次干净构建满频约 6 分钟、1 GHz 下 20 分钟以上。构建脚本支持 `BOX64_SOURCE_TREE=…` 用本地源码树跳过 codeload 下载（本机到 GitHub 只有 ~18 KB/s）。

## 2026-11-20 容器构建上游从 armada 改为 armadaos-freedom

`armada-os/armada` 已改名为 `ArmadaOS-Freedom/armadaos-freedom`，容器构建随之切换。
之后 `~/armadaos-freedom` 就是上游参照，`~/armada` 只作为历史仓库保留。

改动（`ArmadaOS.Dockerfile`）：

| 位置 | 旧 | 新 |
| --- | --- | --- |
| 基础镜像 | `ghcr.io/armada-os/armada:testing` | `ghcr.io/armadaos-freedom/armadaos-freedom:testing` |
| gamescope 补丁源 | `github.com/armada-os/armada.git` @ `d5c23cd` | `github.com/ArmadaOS-Freedom/armadaos-freedom.git` @ `be6fc783` |
| 补丁数量断言（gamescope 步骤） | `= 31` | `= 40` |
| `anland-rebuild-gamescope` | 硬编码旧 URL 与 `d5c23cd` | 统一走 `ARMADA_REPOSITORY` / `ARMADA_COMMIT` 变量 |

关键点：`anland` 的 `producers/gamescope/ArmadaOS_v5/build.sh` 里有一条写死的
`assert len(patches)==31`（对应 armada d5c23cd 的旧序列），而它同时决定生成 RPM spec 的
补丁清单。新上游序列是 40 个（`[0-9][0-9][0-9][0-9]-*.patch` 实测计数），直接换会在这一步
assert 失败。现在的做法是在 anland 克隆后用一段 python 把那个字面量改成“按钉住的
ARMADA_ROOT 实际文件数”，断言本身保留：它能抓住上游悄悄改变序列长度，anland 脚本形状
变化时会明确报错而不是静默通过。gamescope 构建步骤与镜像内
`/usr/local/bin/anland-rebuild-gamescope` 两处都做了同样处理。

验证：重定向片段在本机对真实 anland `build.sh` 跑过（31 → 40，`bash -n` 通过）；
`ArmadaOS.Dockerfile` 里已无 `armada-os/armada` 的功能性引用；新基础镜像 tag 已核实存在
（`ghcr.io/armadaos-freedom/armadaos-freedom:testing` 的 OCI index 可匿名拉取，HTTP 200；
旧 `armada-os/armada:testing` 同样可用，切换不会因镜像不存在而在 `FROM` 就失败）。

仍未验证：**没有重建镜像**。gamescope 仍钉在 `3.17.0-ogc1`（`4246b87f`，anland 侧同样断言
该 revision），armadaos-freedom 的 40 个补丁是否仍基于该 tag 未实测——首次重建若补丁打不上，
会停在 gamescope 步骤，届时需要同步升 `GAMESCOPE_TAG`/`GAMESCOPE_COMMIT` 或挑一组与
`3.17.0-ogc1` 兼容的补丁。`anland` 的 `ArmadaOS_v5` 目录名与预设路径未变，但若上游改了
`build.sh` 的断言写法，重定向片段会显式报错（期望恰好一条 `assert len(patches)==N`）。

## 2026-11-20 gamescope 移植到 armadaos-freedom 的 gamescope 基座（含 anland HDR）

上游的 gamescope 版本不是猜的，是从它的配方里读出来的：`Containerfile` 的 `GAMESCOPE_REF` 由
packages 流水线产出，而 `packages/gamescope/build.sh` 用 `packages/TERRA.env` 的
`TERRA_COMMIT=23ec8c9` 检出 terrapkg，再按 `terra-gamescope.spec` 的 `%global ver 3.16.31-ogc1`
拉源码、叠它自己的 40 个补丁。也就是说**上游交付的 gamescope = 3.16.31-ogc1 + 40 补丁**，
anland 的这条链要按这个基座做移植。

### 上一节留的未验证项，结论是两套补丁的基座不同
实测方法：本地克隆各 tag，`patch --batch -p1 --fuzz=0` 顺序整条序列应用，逐补丁记录成败。

| 补丁源 | 目标基座 | 干净应用 |
| --- | --- | --- |
| `~/armada` @`298ad1a`（31 个） | `3.17.0-ogc1`（`4246b87`） | 30/31 |
| `~/armada` @`298ad1a`（31 个） | `3.16.31-ogc1`（`afd6eac`） | 1/31 |
| `~/armadaos-freedom` @`be6fc783`（40 个） | `3.16.31-ogc1` | 39/40 |
| `~/armadaos-freedom` @`be6fc783`（40 个） | `3.17.0-ogc1` | 1/40 |

唯一失败项在四组里都是 `0020-libliftoff-fix-multiple-primary-plane-stacking.patch`，它只改
`subprojects/libliftoff`，探针树没初始化子模块，真实构建里正常应用。两套序列互不兼容，且
armadaos-freedom 的 40 个补丁对应的是 **`3.16.31-ogc1`**（也就是 terra spec 的 `%global ver`），
比旧 armada 的 `3.17.0-ogc1` 低一个小版本。上游参照既然定为 armadaos-freedom，基座随之切换：
`GAMESCOPE_TAG=3.16.31-ogc1`、`GAMESCOPE_COMMIT=afd6eac6e1b5045119831b63854bad68ec4fd92c`。

### anland 的 HDR 补丁必须重基
`~/anland` 三条 HDR 提交（`c92859e`/`9caac3b`/`55f6572`）改的 `gamescope.patch` 是在**没有** Armada
序列的树上生成的，于是在 `3.16.31-ogc1` + 40 补丁的树上 4 个 hunk 失去上下文：
- `src/steamcompmgr.cpp`：Armada 在 `backend.h` 之后插入了自己的 HDR 头文件，把 anland 的 `#include` 顶掉；
- `src/steamcompmgr.cpp`：Armada 的 SDR 白点缩放块正好落在 anland 的色管块位置；
- `src/steamcompmgr.cpp`：`paint_all` 一带的上下文被 Armada 改过（此基座上是 3 参签名）；
- `src/color_helpers.cpp`：`dest_from_source` 的上下文被 Armada 的色彩补丁重排。

重基结果直接落在 anland 自己的 `producers/gamescope/ArmadaOS_v5/gamescope.patch` 里（15 文件 /
47 hunk，与原补丁同构），仓库不再存第二份副本；镜像构建与 `anland-rebuild-gamescope` 都用
anland 自带的这份，按 `--fuzz=0` 整条应用。第一版重基踩到一个编译错误：注入的 `#include "anland_backend/hdr.hpp"`
在本仓库布局下解析不到（overlay 是解到 `src/Backends/anland/`，不是 `src/anland_backend/`），
已改为 `#include "Backends/anland/hdr.hpp"`（`-I../src` 即可解析）。

### 容器内实际重建（本次已跑通）
1. `/usr/local/src/anland` 的 `origin` 改到 `SuperTurtleDev/anland`（HDR 在那边；`sjszero/anland` 的
   `legacy` 停在 `dfa23cd`，两树历史被重写过、没有共同祖先），旧 origin 保留为 `origin-sjszero`，
   另有 `backup/legacy-dfa23cd` 分支与 `old-image-legacy` tag 兜底；`legacy` 先硬重置到
   `f7f01d6`（当时的 origin/legacy），随后由 `~/anland` 落出移植提交 `c1e076b`。最终按“提交要落在
   镜像内置树”的要求改了落位：同一份改动提交在容器树里（`5cbfa95`，tree 与 `c1e076b` 完全相同），
   `~/anland` 重置回干净的 `f7f01d6`，不留备份 ref。
2. `/usr/local/bin/anland-rebuild-gamescope` 换成仓库版本，并修掉一个真实 bug：脚本克隆到
   `$BUILD_ROOT/armada` 却从未定义 `ARMADA_ROOT`，`set -u` 下直接 "unbound variable"。现于头部定义。
3. 容器内 GitHub 直连超时，加系统级 `url.https://gh.monlor.com/https://github.com/.insteadOf`；
   ARMADA_ROOT 用本地 `~/armadaos-freedom`（该提交整树 466 MB，网络克隆不划算，`build.sh` 只读
   `packages/gamescope/patches/*.patch`）。
4. 镜像的 `exclude=mesa*` 挡住 `pkgconfig(gbm)` 唯一提供者，使 `wlroots0.18-devel` 不可满足；把
   `mesa-libgbm-devel` 钉到已装的 `26.2.6-1.fc44` 装上（不动 Mesa 主体）后依赖即解（56 装 / 1 升
   `libaom` / 1 替换）。
5. `git` 的 safe.directory 挡住 root（树被脚本 chown 给 uid 1000），把 `/usr/local/src/anland`
   加进系统配置。
6. `ArmadaOS.Dockerfile` 的 `ANLAND_REPOSITORY` 同步改到 `SuperTurtleDev/anland`：`sjszero/anland`
   的 `legacy` 停在 `dfa23cd`（没有 `anland_backend/hdr.hpp`），而重基补丁会 include 它，镜像若从
   旧地址构建会直接编译失败。

### 验证
- `%prep` 应用 42 个补丁（terra 2 + armada 40）；anland 补丁以 `--fuzz=0` 整条打进
  `src/steamcompmgr.cpp` 与 `src/color_helpers.cpp`，无 `.rej`。
- 748/748 目标编译、0 error；产物 `terra-gamescope-1:3.16.31^1-1.fc44.armada.anland` 装回。
- `gamescope --version` → `3.16.31-ogc1+`；`--help` 仍有 `anland => direct Anland output`；`ldd` 无 not found。
- HDR 证据：新二进制含 `Anland: imported %u consumer buffers, %s (SDR white %u nits)` 与
  `Anland: HDR SDR white %u nits, content gain %u%%`，旧基线二进制 0 条。二进制被 strip，`nm`
  看不到内部符号，故用字符串取证；旧二进制备份在 `~/.cache/gamescope-baseline/`。

### 移植体会在 anland 自己身上
基座对齐、补丁重基、以及 `ARMADA_ROOT` 的默认值，都当成 anland 的改动提交（`5cbfa95`，落在
镜像内置的 `/usr/local/src/anland`，`legacy` 领先 `origin/legacy` 一个提交，待推送）：
- Gamescope 版本断言改成 `afd6eac`（3.16.31-ogc1），补丁数断言改成 `40`；
- `ARMADA_ROOT` 默认值由 `$HOME/armada` 改为 `$HOME/armadaos-freedom`——上游改名后这才是正确路径，
  `~/armada` 只是历史克隆；
- `gamescope.patch` 换成重基版。
仓库侧因此不再有第二份补丁，也不再改写 anland 的脚本：`ArmadaOS.Dockerfile` 只在构建前做一次校验，
把 anland 声明的补丁数与 revision 跟实际钉住的 ARMADA_ROOT / GAMESCOPE_COMMIT 对比，不一致就带明确
信息停下（“push the ported anland before rebuilding”），而不是在外部静默改写。
容器里 `/usr/local/src/anland` 的 `origin` 直接指 `SuperTurtleDev/anland`（经 `gh.monlor.com`
代理），旧源保留为 `origin-sjszero`；移植提交目前只存在这棵树里，推到 `SuperTurtleDev/anland`
即可（推上去之后重建才会把它当成远端内容）。

`anland-rebuild-gamescope` 更新 anland 的方式也随之从硬重置改成 `git merge --ff-only`：远端前进
而本地带着移植提交时只报一行警告并保留本地树（硬重置会把这个提交连同 gamescope 基座 pin 一起
冲掉）。三种语义都实测过：已是最新时 `rc=0`、可快进时 HEAD 前进、分叉时 `rc≠0` 且本地提交与
工作区完好。

### 遗留
- 运行中的 Steam 会话仍是旧二进制，新版本在下次会话启动时生效；本次没有重启会话。
- 有意新增 `mesa-libgbm-devel`（钉 `26.2.6`）与系统级 git 代理、`safe.directory` 配置。
- HDR 的端到端功能（APP 控制 10bit 输出、桌面亮度、内容增益）需 APP 侧触发，不在本次验证范围内；
  本次证明的是代码进入二进制、构建与安装链路完好。

## 2026-11-21 新镜像收尾：单元、TUI 组件、FEX/Waydroid 清理

新编译的 ArmadaOS-Freedom 环境（`20261119.be6fc78`，`/etc/os-release` 里 `ID=armada`）有三个问题，
都在容器内实测后一并修回仓库：

### 1. 两个开机失败单元
| 单元 | 真实原因 | 处理 |
|---|---|---|
| `armada-usb-network.service` | `modprobe: FATAL: Module libcomposite not found in /lib/modules/6.1.25-sjszero` —— 容器里没有内核模块可加载 | mask |
| `armada-steam-bridge-guard.service` | `netlink: cache initialization failed: Invalid argument` + `failed to install the nftables guard (NF_TABLES_INET?)` —— 容器命名空间里建不了 `inet` 表 | mask |

两者都是“依赖真实内核能力”的服务，和 `armada-guestos.service` 同类，进镜像的 mask 列表；
容器内 mask 后要 `systemctl reset-failed` 才会从 `--failed` 里消失。

### 2. TUI 组件改为跟发布包走
镜像原来只从仓库 `COPY` 三个 TUI 文件（`droidspaces-tui.sh`、`install-anland-kde.sh`、`install-mesa.sh`），
比发布包旧一代，且容器里 `/usr/local/sbin` 只有 4 个脚本。现在改成其他模板的同一套机制：
`sync-tui.sh` 下载并校验 `Gold-bug-tui` 发布包（当前 revision `7c148a70`，TUI 1.8），构建把它作为
`droidspaces-tui` build context 传进去，`install-rootfs-tools.sh --tui-dir` 决定装什么。
容器内实测装了 21 个组件（TUI、GPU/视频脚本、6 个 anland 安装器 + `install-anland-desktop`、
mesa/hangover-wine/winefonts、USB 管理器、systemd257、fcitx5、configure-*、`lib/*.sh`）。

`install-rootfs-tools.sh` 只认 `debian|fedora|arch|...`，`ID=armada` 会直接 `die`，因此补上
`armada)` 分支（本仓库与发布流程共用）。

仓库里原本还留着 `scripts/tui/` 的三个旧副本（`droidspaces-tui.sh`、`install-anland-kde.sh`、`install-mesa.sh`），
迁移到发布包后已无任何引用，现已删除。发布包的 `install-mesa` 自己的系统检测仍只按 `ID` 精确匹配，
`ID=armada` 会被判为 `Unsupported system: ArmadaOS-Freedom ...`；该映射由上游提交 `d4e41c3`
（`fix(tui): treat armada* as fedora in system detection`）补上。**在 `Gold-bug-tui` 重建到包含该提交之前，
`ENABLE_mesa_ARG=true` 的构建会在第 12 步失败**。核对办法：发布 manifest 的 `revision=` 应等于或晚于 `d4e41c3`。

构建链只依赖发布包，所以不需要在 Dockerfile 里给 `install-mesa` 打补丁；重发滚动 tag `Gold-bug-tui`
后 `sync-tui.sh` 会自动拿到新脚本。

发布包里的 TUI 不认识 `armada*`，会让所有支持判断落到 “unsupported”。镜像里**不再**打补丁：
容器内 TUI 每次自我更新都会把补丁顶掉，所以这一处改由上游支持（等 TUI 自己把 `armada*`
按 `fedora:44` 处理）。这意味着在补丁落地前，容器里 TUI 的组件动作是灰的，但
`install-rootfs-tools.sh` 已接受 `armada`，镜像本身仍能正常装出全部组件。

### 3. FEX 与 Waydroid 移除，FEX 脚本改接 box64
- 删包：`fex-emu{,-filesystem,-thunks,-utils,-devel}`（`/usr/share/fex-emu` 1.3 GB rootfs）
  与 `waydroid{,-selinux}`；dnf 连带清掉的依赖（lxc、dnsmasq、wget2、gbinder）在容器内确认无人引用。
- 删残留：`/usr/lib64/fex-emu`、`/usr/include/FEXCore`、`/usr/share/guestos`、
  `/usr/share/armada/{fex-profiles.json,waydroid}`、`/var/lib/waydroid`、`armada-guestos-mount`、
  waydroid 的 input/mesa 脚本与桌面项、`waydroid-container.service.d`。
- box64 接手：`armada-control` 的兼容性页原来读写 FEX 预设（`/usr/share/armada/fex-profiles.json`），
  `armada-game-launch` 原来给每个游戏写 FEX 配置（`FEX_APP_CONFIG`）。现在预设换成
  `/usr/share/armada/box64-profiles.json`（default/fast/compatible → `BOX64_DYNAREC_*`），
  启动包装器改为生成 per-game rcfile 并设 `BOX64_RCFILE`——box64 的 rcfile 优先级高于环境变量，
  光导出 `BOX64_DYNAREC_*` 会被系统 rcfile 覆盖。旧键名（`fexProfile`/`fexConfig`）继续兼容。
  实测三种预设生成的 rcfile：`STRONGMEM` 依次 1 / 0 / 2，`SAFEFLAGS` 0 / 0 / 2，
  每游戏 appid 独立成文件（`570.<pid>.box64rc`），旧键名仍可驱动。
- 幂等：`scripts/armada/port-fex-to-box64.py` 检测已打过补丁就跳过；在容器里先把插件还原成
  原始 FEX 版本再跑一遍，产出与手工结果**逐字节相同**，且 `armada-game-launch` 语法编译通过。

### 4. 包策略对齐
`ArmadaOS.Dockerfile` 补上了其他模板都有的包策略：`/etc/rpm/macros.image-language-conf` 写
`%_install_langs all`（否则容器内 dnf 新装的 RPM 会把非 en_US 翻译裁掉，fcitx5 这类中文界面
首当其冲），以及 `max_parallel_downloads=10` / `fastestmirror=True` / `defaultyes=True`。
写法的幂等：先 `grep -qx` 判存在，避免重复追加。

已知但不处理：`pkg-config gbm` 由上游驱动自带的 `/usr/lib64/pkgconfig/gbm.pc` 提供（不属于任何
RPM），容器内重建 gamescope 时会看到 `mesa-libgbm-devel` 未安装却能找到 gbm —— 属驱动侧现状，不动。

## 2026-11-22 StS2 的 RitsuLib / BaseLib 在 box64 下恢复 Harmony

### 现象与事实纠正
StS2（Steam AppID `2868840`）在 box64 下启动时，RitsuLib 的 Harmony patch 曾大批失败。此前「.NET `Process.Modules` 可能走 `dl_iterate_phdr`」的推断有误；直接核对 .NET 9.0.7 源码后确认，Linux 实现调用 `ParseMapsModules`，通过 `File.ReadLines("/proc/self/maps")` 解析进程映射。枚举器要求映射行同时具有 pathname 和包含 `r`、`x` 的权限；box64 旧版对匿名 ELF 段没有可供模块发现的 pathname。

### 修复
- 新增 `scripts/armada/box64/patches/proc-self-maps.patch`：重写映射快照生成，给命中的匿名 ELF load segment 标注完整 `h->path`；在 box64 的 maps 文件打开包装路径返回该快照。
- `box64-armada.spec` 升至 Release 2 并应用补丁；`build-rpm.sh` 纳入 patch 文件。`build-box64.sh` 增加幂等补丁应用、检查补丁文件及 Dockerfile 内置 patch 路径回退；`ArmadaOS.Dockerfile` 复制补丁并传给构建脚本。
- 移除 `box64-run` 中无效的全大写 `MONOMOD_JITPATH` / `MONOMOD_JIT_PATH` 注入。此次验证不改 RitsuLib、BaseLib 或游戏文件。

### 实测证据
- 独立 .NET 9.0.7 x64 `Process.Modules` 对照：旧 box64 返回码 1，`NAMED_CODE=False JIT_MODULES=0`；新 RPM 解出的 box64 返回码 0，maps 有带完整路径的 `r-xp` 段，`NAMED_CODE=True JIT_MODULES=1`。
- 用新二进制在现有 Xvfb `:99` 离屏复现 150.9 秒；到观察限时游戏仍存活，退出信号是验证器随后清理时发出的 SIGTERM（`process_exit=-15`，非启动崩溃）。MonoMod 日志有 `Got jit path: .../libclrjit.so` 1 次，`was not loaded in this process` 0 次。
- RitsuLib 0.6.15 的 436 个核心 patch 全部应用（0 failed）；BaseLib 3.4.8 报 `Applied 286 patches successfully, 0 failed`；日志出现 `Loaded 3 mods (3 total)` 与主菜单加载完成；此轮游戏日志 `[Critical]` 数为 0。
- RPM `box64-armada-0.4.4-2.fc44.aarch64.rpm`：16,745,876 字节，SHA-256 `a8f0c381b97abe3fd1a79aa2e6b35a8dd68285efb4dbf35ab58f979e75b95ad9`，`rpm -K` 摘要确定；其中 box64 运行横幅确认 v0.4.4 dynarec。`bash -n`、`git diff --check` 均通过。

### 边界与未验证项
这次验证使用 RPM 解包的独立 box64，不代表已替换系统 `/usr/bin/box64`；容器当前仍由 update-alternatives 指向旧 `/usr/local/libexec/box64/box64-0.4.4`。系统 RPM 安装需要管理员授权，本轮未安装，也未重启 Steam / 图形会话；需在容器执行 `sudo dnf install --nogpgcheck /home/Gold/Droidspaces-rootfs-KDE-builder/artifacts/box64-armada-0.4.4-2.fc44.aarch64.rpm` 后做用户正常 Steam 启动确认。本次离屏测试设置了独立 `XDG_DATA_HOME`，但借用运行中的 Steam 客户端；日志出现 cloud-save 同步提示，未据此声称 Steam Cloud 端到端隔离已验证。构建镜像尚未重建，改动未 commit / push；仓库状态仍为本地未提交改动。

## 2026-11-24 32 位 box64、FEX 接入镜像、binfmt 单一真源

- **box64 开 BOX32**：`build-box64.sh` 加 `-DBOX32=ON` 与补丁 `box32-sched-cpualloc.patch`（补 `__sched_cpualloc/__sched_cpufree`，否则 32 位 guest 的 PLT resolver 直接 abort），spec 同步。
- **补丁目录是唯一真源**：镜像曾只 COPY 一个 `.patch`、循环却按文件名 glob，导致 `box32` 补丁在镜像里从不应用。现在 COPY 整个 `patches/`，脚本用 `PATCH_DIR`（脚本目录 → `/usr/local/share/armada/box64` 回退）。
- **binfmt 条目单一真源**：新增 `box64-binfmt.conf`（x86 + x86-64），由 `build-box64.sh` 装到 `/usr/lib/binfmt.d/`，`box64-binfmt` 单元、镜像、RPM 都读同一份；开机只注册 x86-64 的老问题随之消失。
- **FEX 接入镜像**（Dockerfile 第 8f 节）：`scripts/armada/fex` → `/usr/local/libexec/fex`，跑 `build-fex.sh --install --thunks` + `install-x86-64-libs.sh`，装 `/usr/local/bin/steam-fex`，清 `/var/tmp` 临时树。
- **不再提供 FEX 兼容层**：删掉 FEX 的 `compatibilitytool.vdf` / `toolmanifest.vdf` / `fex-run`。FEX 只负责 Steam 本体和 x86 图形测试；`armada-game-launch` 仅在 `ARMADA_X86_TOOL=fex` 时才走 FEX 层，并把选择打到 stderr。
- **审查修正**：`fex-binfmt` 与 `box64-binfmt` 改为按 interpreter 注销（原名列表漏了遗留的 `box64`）；`install-zink.sh` 的 mesa/llvm soname 改 glob（原本写死 26.0.3/22.1，镜像升级即挂）、结束清理 `/var/tmp`；`fex-deps.py` 缺 `readelf` 时报错而非输出 COMPLETE；`build-fex.sh` 补丁循环加空目录保护并清理旧的 `/usr/local/lib/binfmt.d/FEX-*.conf`。

## 2026-12-01 默认预装 Armada Compat 容器版

### 现象与取证

构建仓库基线为 `1b0f21f`，修改前工作区干净。运行容器为 ArmadaOS-Freedom 44、`aarch64`，维护用户 Gold（UID/GID `1001:1001`）。`/usr/share/decky-plugins` 只有 `DeckyClash`、`armada-control`、`armada-store` 和 `uu-accelerator`；Gold 的 `~/homebrew/plugins/armada-compat/package.json` 则是手工安装的 `0.0.0-dev`。已有安装不能证明镜像自带该插件。

`/usr/lib/decky-loader/armada-decky-sync` 使用 `src=/usr/share/decky-plugins`，调用 `armada-plugin-seed.py` 同步到构建用户的 `~/homebrew/plugins`。`configure-armada-decky.py` 已支持替换用户名，因此无需增加新的开机服务或硬编码 Gold 的安装目录。

### 仓库改动

- 新增 `scripts/armada/configure/install-armada-compat.py`，获取公开 Release `sjszero/armada-compat/v0.0.1` 的 `armada-compat-ds.zip`。固定 SHA256 为 `f9b082982be5e3abd46ae56e6e4aad711bc1ab2106f4a11401fa07bdc402c26c`；构建时检查归档摘要、包名、版本及完整文件清单，拒绝错误包、符号链接与目录穿越，校验失败返回非零。
- 在 `ArmadaOS.Dockerfile` 第 13 节预置 `/usr/share/decky-plugins/armada-compat`。目录统一为 `0755`、文件为 `0644`；相同内容重复执行不变，已有不同内容拒绝覆盖。步骤位于原生编译之后，更新插件时可复用编译缓存。首次启动复用现有 Decky 同步机制。
- `ARMADA_COMPAT_RELEASE_BASE_URL` 构建参数可指定 Release 镜像下载源，仍要求同一个固定 SHA256；安装器的 `--archive` 可使用已缓存的发布 ZIP。升级时须同时更新安装器中的版本与摘要。
- 中英文项目说明补充默认内置版本、容器版资产及首次启动安装路径。

### 容器侧实测

使用 `~/.cache/armada-compat-builder-validation/` 下的隔离目录运行安装器和容器中现有的 `armada-plugin-seed.py`，共 **12 项检查通过**：安装所得 **30 个文件**与发布包逐字节相同，容器版标识与权限正确；重复安装不改变 inode/mtime；原生版 ZIP、损坏 ZIP、已有不同内容和符号链接目标均以非零退出；包内 Python 模块可编译；Gold 和自定义用户 DeckyProbe 的首次同步、重复同步与本地修改保留通过；较新安装版本保留；现有 Decky 配置的自定义用户名通过；新增 Dockerfile RUN 块通过 Bash 语法和 ShellCheck error 级检查。检查报告保存在 `~/.cache/armada-compat-builder-validation/validation-report.json`。

实际联网安装也已执行：本机直连 GitHub 下载超时并以非零退出；改用 `https://gh.monlor.com/https://github.com/sjszero/armada-compat/releases/download` 后下载并安装成功（返回码 `0`），固定 SHA256 校验通过，安装目录位于上述缓存目录的 `network-root/usr/share/decky-plugins/armada-compat`。构建默认仍使用 GitHub 官方地址，网络受限时可显式覆盖下载基址。

### 未验证范围

本轮只验证隔离目录中的安装及真实同步 helper，没有替换运行中的 `0.0.0-dev`，也没有重启 Decky、Steam 或图形会话。完整 ArmadaOS RootFS 尚未重建，首次冷启动及 Decky 中的 UI 加载仍待新镜像实测；当前容器的 rootless Podman 因 `newuidmap: Operation not permitted` 无法启动。仓库改动尚未 commit / push。


## 2026-12-03 将 ~/anland 内容同步到 legacy 并重建 Gamescope

### 现象与处理

此前把 `/usr/local/src/anland` 切到了 `sjs`，与“保留 legacy 分支、按 `~/anland` 更新内容”的要求不符。已恢复 `legacy` 分支，HEAD 仍为 `dfa23cd2dc8a132148e8ab053c762dde2454884b`，把索引和工作树同步到 `~/anland` 的树 `67684c9b419f34db9c2cf7137b4ff935367d74f4`。当前变更为 254 个文件（+18,277/−6,553），留在暂存区，未提交。

### 构建障碍与绕行

镜像助手的 DNF 依赖安装被 `exclude=...mesa*` 阻挡：`wlroots0.18-devel` 依赖 `pkgconfig(gbm)`，而 GBM 开发包被排除。直接清除排除会选择升级 Mesa 图形运行时，因此没有执行该方案。经 `--assumeno` 核对，把 Mesa GBM、PipeWire 和 dav1d 开发包固定到与现有运行库匹配的版本后，事务新增 45 个包、升级现存包 0 个。安装前后 `/usr/bin/gamescope` 及 GBM/EGL/GL 运行库 SHA-256 均未变化；安装的 45 个新包中，构建后用 `rpm -e --test` 验证并移除了 `mesa-libgbm-devel` 与 `wlroots0.18-devel`，随后恢复原镜像私有 GBM 开发文件，`pkg-config --modversion gbm` 仍为 `27.0.0-devel`。其余构建依赖保留在容器内。

### 实测结果

用缓存内已校验的 Gamescope `afd6eac`、Terra 配方 `23ec8c9` 和 Armada 补丁集 `be6fc78`，以普通 Gold 用户运行 `producers/gamescope/ArmadaOS_v5/build.sh`。aarch64 构建使用 8 个并行任务，320 秒结束，748 个 Ninja 目标完成；Meson 测试 80/80 通过，RPM 摘要校验通过。已安装 `terra-gamescope`、`terra-gamescope-libs` 和 `terra-gamescope-anland-session`，版本均为 `1:3.16.31^1-1.fc44.armada.anland.aarch64`。`gamescope --help` 包含 `anland`，`/usr/bin/gamescope` 为 aarch64 ELF，`ldd` 未报告缺失库。

### 边界与未验证项

安装后原 gamescope PID 640 仍在运行，`/proc/640/exe` 显示旧映像已删除；没有自动重启游戏会话，故新二进制尚未经过真实图形会话回归。没有重建 ArmadaOS 镜像。Anland 254 文件改动尚未提交；为保持与 `~/anland` 完全一致，没有清理同步内容中的格式问题，`git diff --cached --check` 对两份 denial 补丁的 EOF 空行及 Gamescope 补丁的尾随空格/缩进给出警告。builder 仓库除本文外没有 Anland/Dockerfile 持久化改动，既有 box64 未提交变更未动。RPM 与完整构建日志保存在 Gold 的 `~/.cache/anland-gamescope-armada/`。

## 2026-12-04 上轮 Anland 提交与 Gamescope 状态补记
上一节记录的是当时的未提交状态。本日复核 `/usr/local/src/anland` 的 `legacy` 已创建本地提交 `61bfe90e214f58fc6ed5ae20d6652f1e8aea817a`（与 `~/anland` 的树一致），未 push。最新 `pgrep -a -x gamescope` 返回码为 `1`，当前没有 Gamescope 进程，不能继续沿用旧 PID 640 的状态，也不能据此声称新二进制已经过图形会话回归。

## 2026-12-04 跟进 Freedom thunk、Control v2 与 Steam 桌面修复
### 现象
对照 `~/armadaos-freedom` 的 `main@06d4485c` 和用户刚更新的 `decky/freedom-control@b1bfe7caa3b7b1320d5ad3c1d341555dea3f08dc`，发现 builder 的旧转换脚本会删除新版 Steam thunk 数据库辅助函数，却保留启动时调用；Control v2 改为内联加载 FEX profiles 后，旧 config 锚点也不再匹配。Armada Compat 的工具校验则一律要求 `proton` 文件，会误报使用 Lepton、FEX、box64 自有启动器的合法工具。

### 取证
- Freedom `22d322c6` 增加 `armada_fex_thunks.py`、thunk overlays 契约和启动器的 Steam thunk DB 初始化；`a75d1d1a` 增加 ARM Steam 的 XRandR preload 及 arm64 overlay tmpfiles 配置。
- 旧转换器处理最新启动器后，复现 `THUNK_DB_DEFINITION=False`、`THUNK_DB_CALL=True`；对新 Control 完整转换还复现 6 项 config 锚点计数为 0。
- Control v2 使用 `fex_profile_labels(load_fex_contract())`，并保留 `build_initial_config`、`build_profiles_config`、`build_device_config`、`build_experimental_config`、`build_about_config` 和 `build_config` 六个 API。
- 当前容器系统启动器尚不含本轮同步的 XRandR preload；没有把隔离目录中的验证结果当成已部署结果。源仓库的子模块 gitlink 差异属于用户的更新，本轮未改动源仓库或该子模块。

### 根因
启动器转换使用从 `load_fex_contract` 到 `cache_dir` 的跨函数范围正则；上游插入其中的新辅助函数被一起删除。Control v2 去掉独立的 `fex_contract` 局部变量并调整导入项，导致旧版字符串锚点失配。Compat 的 `proton` 文件名判断则把 Proton 的惯例误当作全部 Steam compatibility tools 的通用契约。

### 修复
- `scripts/armada/port-fex-to-box64.py`：使用 AST 精确替换指定顶层函数，保留新 thunk helpers；遇到缺失、重名或意外插入函数即失败。config 兼容旧版与 Control v2 两种结构，保留 factory-default / lazy-section API。先在 staging 完成全部转换及 Python / JSON 校验，再回拷目标；锚点失配不回写原文件。
- `~/armada-compat/py_modules/armada_compat/tools.py`：依据 `toolmanifest.vdf` 的 `commandline` 检查真正的相对启动器路径、文件和执行位；拒绝非法路径、目录穿越和未展开的启动器占位符。只检查、不执行；无 manifest 的旧 Proton 归档保留兼容路径。新增 `tests/test_tool_manifests.py` 的 9 项回归测试。
- 新增 `scripts/armada/configure/patch-armada-steam-desktop.py`，在唯一锚点插入 XRandR preload，保留继承的 `LD_PRELOAD`；已有完整上游修复不改写，缺失 / 重复锚点、残缺 / 重复修复块均拒绝。Dockerfile 在 Steam runtime 修复之后调用该脚本并检查 Bash 语法。
- 新增 `scripts/etc/user-tmpfiles.d/armada-steam-overlay-arm64.conf`，与 Freedom 上游逐字节一致，并复制到镜像的 `/usr/share/user-tmpfiles.d/`。
- 新增 builder 的 `tests/test_armada_upstream_sync.py`，可通过 `python3 -m unittest discover -s tests -v` 独立运行 10 项离线回归测试。保留本轮开始前已有的 box64、Dockerfile 与维护文档改动；原始非文档 diff 的 `git apply --reverse --check` 通过；追加条目前的维护文档全文以前缀比对确认保留。
- 容器侧只在 Gold 的 `~/.cache/armada-repo-optimization/` 隔离目录验证补丁和完整转换，真实 compatibility tools 只读检查；未修改运行中的系统启动器、Decky 插件或服务。为构建验证安装的 Node.js 22 / npm 留在容器内。

### 实测结果
- Armada Compat：206 项 Python 测试、56 项 Node 测试全部通过；TypeScript 检查、Rollup 构建、安装边界审计和开发包打包 / 包内容校验均返回 0。开发包为 `~/armada-compat/artifacts/armada-compat-dev.zip`（33 文件，446496 字节，SHA-256 `05788f4cfeaf9dd6b2dcd99bfdec9d96a764aaa624906796ffb4b6018add1a7b`），未部署。
- 使用新 freedom-control 的实际构建产物完整转换，首次及第二次返回码均为 0；7 个目标文件哈希与修改时间在第二次运行均不变。`thunk_settings`、`steam_fex_tool`、`install_steam_thunk_db` 的 AST 与上游一致，DB 初始化调用仍存在，六个 config API 均保留，转换后的 dist 通过 `node --check`。
- 故意破坏最新 config 的 profile 锚点，完整转换返回 1；7 个目标文件的内容及缺失状态均不变。builder 的 10 项回归测试通过，另覆盖缺锚点、重复锚点、残缺块、重复块及额外 marker 五种反例，均返回非零且不改原文件。
- 真实旧版 Steam 启动器的隔离副本成功打补丁；第二次运行内容及 mtime 不变；对已有修复的上游启动器不改写。补丁后脚本通过 `bash -n` 和 ShellCheck error 级检查；新 Dockerfile RUN 块通过 Bash 语法和显式指定 Bash 的 ShellCheck 检查。5 个新增 / 修改 Python 文件通过 `py_compile`，两仓库 `git diff --check` 通过。
- 当前容器 6 个工具目录只读校验均无 launcher findings：`box64-armada`、`lepton-armada`、`proton-cachyos-11.0-arm64`、`DroidDeck-Proton 11-14.1`、`armada-cachyos-cachyos-11.0-20261125-nightly-805780853`、`armada-geproton-GE-Proton11-15-807189135`。该结果仅证明启动器清单检查通过，不代表外部工具具有插件管理台账或完整性哈希证明。
- 日志、JSON 报告及 fixtures 位于 `~/.cache/armada-repo-optimization/`，重点为 `final-tests.json`、`builder-final-validation.json`、`full-port-final-report.json`、`live-tool-findings.json`。

### 仍未验证的部分
未重建 RootFS / Podman 镜像，未部署上述 Steam 修复或开发版插件，也未重启 Steam、Decky 或图形会话。XRandR 热插拔、桌面 Vulkan overlay、真实游戏 thunk DB 写入和新版 Control 的 Decky UI 仍需部署后验证；构建和语法检查不等于这些运行场景已通过。builder 继续使用原来固定版本和摘要的 Armada Compat ds 发布资产，本轮未替换该发布资产，也未同步独立 ds worktree；开发包不是容器版发布物。两目标仓库本轮修改均未 commit / push。

## 2026-12-04 编译部署、Steam 重启与杀戮尖塔 2 实测

### 现象与本轮范围
用户要求先编译、部署、重启 Steam，再使用《杀戮尖塔 2》（Slay the Spire 2，AppID `2868840`）尽可能覆盖运行测试。上一节的“未部署、未重启”描述只代表上一轮状态：本轮已实际构建两套插件、部署系统文件及插件，并重启 Steam 游戏模式会话。完整 RootFS 镜像仍未重建，不能把插件构建与系统镜像构建混为一谈。

### 取证与构建
- 容器身份：`Gold` / UID `1001`，hostname `ArmadaOS`，`ID=armada`、`VERSION_ID=44`，`/run/systemd/container=droidspaces`。Gold 的真实 home 为 `/var/home/Gold`。
- Freedom Control `0.4.3`：实际执行 Rollup 构建，命令返回 `0`，总耗时约 `11.56s`；`control-tests.log` 记录 Node 测试 `162/162` 通过，另有 i18n、TF integration、touch integration 检查通过。
- Armada Compat `0.0.1` 开发构建：实际执行 Rollup 构建，命令返回 `0`，总耗时约 `6.52s`；本轮 `compat-tests.log` 记录 Python `190/190`、Node `56/56` 通过，TypeScript 检查返回 `0`。以上是本轮日志中的测试数量，不与上一轮不同运行记录合并计数。
- `deployment-record.json` 记录部署时间 `13:13:20–13:13:22 +08:00`：9 个系统文件、4 个插件目录。收尾重新校验 9 个系统文件 SHA-256 全部匹配；Control 每目录核对 44 个文件、Compat 每目录核对 31 个文件，4 个目录均无差异（不计运行生成的 Python 缓存）。
- `post-test-system-errors.json`：实际读取 `13:22–13:49` system journal，返回 `0`，扫描 10,511 行，没有匹配到 `out of memory`、`oom-kill`、`killed process`、`segfault` 或 `Disposable not registered`。这只是该时间窗口的日志结果，不足以解释首轮退出原因。

### 部署与仓库两条线
- **容器已部署**：`launch-steam`、`armada-game-launch`、`armada-control`、`armada_fex_thunks.py`、`fex-thunk-overlays.json`、game-tweaks / box64-profiles / fex-profiles 三份默认契约，以及 arm64 overlay tmpfiles 配置；Control 和 Compat 同时更新 `/usr/share/decky-plugins/` 的预置目录与 Gold 的 `homebrew/plugins/` 活跃目录。部署前备份完整保留在证据目录的 `backup-before-deploy/`。
- **仓库已保留**：上一节的转换器、Steam 补丁、tmpfiles、工具 manifest 校验与回归测试改动；本轮追加维护记录，没有自行 commit / push，也没有覆盖原有 box64 等未提交改动。
- **仓库固化仍有缺口**：新增 thunk helper、overlays 契约、新版 `armada-game-launch` 源码和 Control v2 构建产物，尚未全部成为 builder 的独立固定输入。转换器支持新输入，不等于当前基础镜像已提供新输入。builder 的 Compat 安装仍固定原来的 ds 发布资产，不能复现当前容器所部署的开发构建；本轮也未同步独立 ds worktree。

### 游戏实际运行结果
以下为启动、资源加载与主菜单驻留测试，**不是战斗流程或帧率基准测试**。

| 轮次 | 预设与进程 | 时间及结论 |
|---|---|---|
| 第 1 轮 | `fast`，游戏 PID `69715` | Steam 在 `13:23:27–28` 创建进程，`13:24:36` 退出，存活约 68 秒；日志到达主菜单并完成资源加载，Steam 记录退出码 `-1`。退出原因未查明，不能记为通过。启动前还进行了约 69 秒 Vulkan shader 处理。 |
| 第 2 轮 | `fast`，游戏 PID `71130` | `13:26:26–13:37:25`，约 10 分 59 秒，持续运行至测试主动调用 `TerminateApp`；期间并发进行插件 RPC、QAM 操作和配置写往返。主菜单日志用时约 `54,536ms`，资源加载完成。 |
| 第 3 轮 | 游戏级临时 `default`，PID `76125` | 进程于 `13:38:32–33` 创建，`13:47:48` 经测试主动终止，约 9 分 15 秒；主菜单 `60,960ms`，Common 资源 823 项 / `14,516ms`，资源加载完成。结束前进程 CPU 约 `110%`、RSS `2,067,356 KiB`。 |

- 实际启动链：`armada-game-launch → steam-launch-wrapper / pw-audio-namespace → reaper → box64-run → /usr/bin/box64 → SlayTheSpire2`。这是 x86-64 Linux 版游戏经 box64 运行，不是已验证的 Windows / Proton 路径。
- 运行时 `/proc` 取证确认 `DISPLAY=:1`、`BOX64_RCFILE` 指向该次启动的游戏级 rc，`libvulkan_freedreno.so` / Turnip 已映射；Godot 日志识别 `Turnip Adreno 750`、Vulkan `1.4.363`，显示尺寸 `2480×1116`、刷新率 `119.89Hz`。刷新率不等于实测游戏 FPS。
- 第二轮 rc 确认 `fast` 的 `STRONGMEM=0`、`BIGBLOCK=3` 等设置；第三轮 rc 确认 `default` 的 `STRONGMEM=1`、`SAFEFLAGS=0`，没有 fast 专属 BIGBLOCK / FASTNAN / FASTROUND / X87DOUBLE 覆盖。不能仅凭环境中的 `STRONGMEM=1` 判断 fast 未生效；此启动链的 rc 优先级高于环境。
- `.NET` 四项既有保护在实际游戏进程中均存在：`DOTNET_GCHeapHardLimit=0x20000000`、`DOTNET_GCgen0size=0x4000000`、`DOTNET_gcServer=0`、`DOTNET_gcConcurrent=0`。第二轮观测 RSS 约 2.1GB、CPU 约 100–141%，温度 RPC 返回约 40°C；这些不是锁频条件下的 A/B 性能结论。
- 第三轮 stdout 捕获到 Sentry 扩展加载失败和 `csharp_interop_is_main_thread` 的 `EntryPointNotFoundException`；随后 Steamworks 初始化成功，游戏继续到达主菜单并稳定运行，故这些报错在本轮不是致命退出点。Steam overlay 的异架构 preload 告警也有保留，未据此判为游戏崩溃。

### 插件 RPC、UI 与配置写验证
- `rpc-modern-*.json` 10 项、`rpc-extra-*.json` 14 项，共 24 项检查符合预期，包含无效 AppID 负例（`ok:false`，不是把负例当成功诊断）。覆盖初始 / profiles / 完整 / 设备 / 实验 / about 配置、已安装游戏、兼容性状态、触摸、显示方向、温度、风扇、RGB、TF、bootstrap、游戏诊断、组件、任务、内存和恢复查询。
- 实际 Decky modern RPC 调用为 `DeckyBackend.call('loader/call_plugin_method', plugin, method, ...args)`；legacy 方法被禁用，传单个参数数组也不符合该路由契约。探索时的失败日志仍保留，不计入已通过检查。
- Control 游戏编辑页实测显示 `box64 (Armada)`、FEX 快速、box64 快速和高级设置，证明 v2 内联 profiles 数据到 UI 的链路可用。Compat 的工具、组件、日志、内存四页实际打开并取证；bootstrap 列出 6 个工具，工具 manifest 检查不再错误要求所有工具都含 `proton` 文件。
- Compat 内存页收尾显示系统可用约 `13.7 / 15.0 GiB`、Steam PSS 约 `723 MiB` / 9 个进程、PSI avg10 `0%`；只观察既有轻量界面与自动回收状态，没有为测试切换策略或执行实验性手动回收。
- `patch_tweaks` 已实际执行设值与 remove 往返；第三轮临时 `games.2868840.box64Profile=default` 也已清除。`/etc/armada/game-tweaks.json` 与测试前备份字节级一致。
- Steam 启动选项已恢复为 `/usr/libexec/armada/armada-game-launch %command%`，经 `RegisterForAppDetails` 回调和 Compat `diagnose_game` 再读确认；持久化 localconfig 中不再有临时 stdout 重定向。`third-game-state.json` 的 `restorePending=false`。

### 已确认但尚未修复的问题
`third-game-stdout.log` 中的 `session daemon unavailable: [Errno 13] Permission denied` 已独立复现：`/run/armada/session.sock` 为 `root:armada` / `0660`（gid `1000`），Gold 的 supplementary groups 不含 `1000`，以 Gold 直接连接返回 `PermissionError(13)`。部署前备份中的绑定语句同样是 `bind_socket(SESSION_SOCKET, 0o660, group="armada")`，因此有证据说明该硬编码不是本轮新引入的。

该拒绝发生在启动器通知性能 daemon 的环节；游戏仍然能够启动，但负 nice、scheduler 和 gamescope overrides 等由 daemon 应用的路径不能记为通过。本轮没有通过放宽 socket 到 world-writable、修改用户组或再次重启会话来掩盖问题；需要后续做自定义会话账号的容器与 builder 双线修复。证据为 `session-daemon-permission-evidence.json`。

### 收尾状态与仍未验证的部分
- 三轮测试进程均已退出，第三轮为主动终止；QAM 已关闭，Steam 留在运行状态。`gamescope-session-plus@steam.service`：`active/running`、MainPID `64234`、`NRestarts=0`；Decky PID `63705`、Control PID `63702` 均 active、`NRestarts=0`。
- 未重建完整 RootFS / Podman 镜像；当前 rootless Podman 的 `newuidmap: Operation not permitted` 限制仍在，不能宣称镜像构建通过。上述四项新输入的 builder 固化缺口和 Compat ds 发布资产差异仍待处理。
- 未取得可信的游戏画面像素或 FPS：CDP 截图只覆盖 Steam UI；X11 抓取所得游戏帧极暗，原因未证实；gamescopectl 截图未产出文件；按 gamescope-control v7 编译的监控客户端可运行，但性能请求未收到统计事件。进程、日志、窗口属性和 compositor 焦点证明不能替代实际画面与帧率验证。
- 未验证游戏内战斗 / 完整游玩、手柄实机操作、XRandR 物理热插拔、桌面 Vulkan overlay、FEX / Windows Proton 游戏路径和 thunk DB 真实写入。StS2 使用 box64 工具，Steam thunk DB 初始化在该路径为预期 no-op。
- 未调用会改变真实硬件或系统状态的风扇、RGB、调频、调度等写 RPC；未测试 UU 加速器、Armada Store、Decky Clash 三个非本轮插件。已确认的 session daemon 权限问题也仍未修复。
- 证据、构建日志、部署前备份及 UI 截图统一保存在 `~/.cache/armada-repo-optimization/deploy-test/`，入口为 `final-verification.json`、`deployment-record.json`、`third-game-state.json`、`all-game-rounds-gameprocess_log.txt` 与本文对应的 `deploy-test-report.md`。两仓库均未 commit / push。

## 2026-12-04 收尾修复：会话 socket、StS2 稳定预设与 builder 固定输入

用户授权“除了镜像构建其他问题都处理”。本节承接上一节的三个未关闭问题，记录修复后的当前状态；上一节的未修复结论只代表当时。完整 RootFS / Podman 镜像没有重建，两仓库均未 commit / push。

### 会话 socket 与性能应用链

- 新增 `scripts/armada/configure/patch-armada-session-socket.py`，绑定组取 `ARMADA_SESSION_USER` 对应账号的主组，`SO_PEERCRED` 只接受该账号的 UID，并继续拒绝 root。容器已部署并重启 `armada-control`：socket 现在是 `root:Gold`（gid `1001`）/ `0660`；Gold 直连成功，root 被拒绝，gamescope 会话没有重启。补丁与 Dockerfile 接线均已保留，坏锚点和半补丁负例必须失败且不改文件。
- 另查明 `armada-powerd.service` 在容器中被 mask，原 `perf_tick → armada_perf.apply_gamescope` 没有执行者。新增 `armada-container-perf.py` 与 systemd unit：仅在 Droidspaces 容器执行，每秒应用一次现有性能状态。容器已启用该服务，builder 已挂接 COPY、chmod 与 enable。
- 实测由 Gold 经 session socket 发起配置重应用：gamescope nice / affinity 从 `-20 / 0-7` 改为 `-5 / 6,7`，再恢复为 `-20 / 0-7`；配置文件在往返后字节级还原。启动游戏时 `perf-state.json` 的 override PID 也随启动更新，证明启动器通知链已接通。
- 宿主未提供 `/sys/kernel/sched_ext`，因此 cosmos / lavd 调度器无法在本容器生效；服务对此记录警告。nice 与 CPU 亲和性实测通过不等于 sched_ext 已通过。

### 首轮提前退出的复现与修复

- `fast` 复测在约 64 秒时再次退出，stdout 捕获到 `System.ArgumentException: Disposable not registered (Parameter 'weakReference')`，调用栈经过 `Godot.DisposablesTracker.UnregisterDisposable → Godot.Variant.Disposer.Finalize → System.GC.RunFinalizers`。退出发生在主菜单资源加载完成后、Common 资源预载期间，与此前约 68 秒退出的时序相符。
- 改用游戏级 `default` 后，对照轮稳定运行 336 秒并完成 Common 预载；最终持久化配置轮于 `14:33:33–14:44:38 +08:00` 运行 665 秒，Common 823 项预载耗时 `14,497ms`，没有上述异常，由测试主动终止。终止前 `14:43:28` 的稳定采样覆盖 595 秒。测试结束时已确认游戏及其跟踪进程退出。
- 新增 `configure-sts2-stability.py`，为没有显式游戏级预设的 AppID `2868840` 初始化 `box64Profile=default`，保留全局 `fast`、其他游戏及用户显式选择；同时处理 `/usr/share/armada/game-tweaks.json` 和 `/etc/armada/game-tweaks.json`。容器已应用，Freedom Control `get_config` 与 Compat `diagnose_game` 均读到该设置。
- 证据支持 `fast` 预设组合相关的 Godot/.NET 终结器崩溃；本轮没有逐项隔离 STRONGMEM、BIGBLOCK 等单个参数，不能把一个参数单独记作已证明的根因。该修复是游戏级稳定性规避，不代表所有 fast 游戏均有同样问题。
- Steam 启动选项已恢复为 `/usr/libexec/armada/armada-game-launch %command%`；Steam `RegisterForAppDetails` 与 Compat 读取持久化 localconfig 均确认不再包含测试 stdout 重定向，`game-fixed-state.json` 的 `restorePending=false`。持久化的游戏级 default 是本轮修复，按设计保留。

### builder 固定输入与可重放验证

- 新增 `scripts/armada/pinned-inputs/` 三套输入包：runtime 9 文件、Control 44 文件、Compat 31 文件；每套包含 `payload.zip` 和 `lock.json`，记录上游来源 / commit / 构建信息、压缩包摘要、逐文件 SHA-256 与安装权限。Compat 记录实测开发构建的源码差异摘要，未将其标作上游正式发布物。
- 新增 `install-pinned-armada.py`，先完整校验摘要、成员类型、路径白名单和目的地，再安装；插件整目录替换以清除陈旧文件，普通文件原子替换。坏包、坏摘要、路径穿越、意外目的地与 symlink 目的地均有拒绝且零写入负例。
- Dockerfile 在转换器前安装 runtime / Control 固定输入，Compat 段改装固定开发构建，替代旧 sjszero v0.0.1 下载；同时接入 socket 补丁、StS2 稳定配置与容器性能服务。另将 16 处既有 RUN 续行链内注释上移到 RUN 之前。
- 隔离目录重放固定输入、转换器及适配器后，88 个文件与容器对应文件逐字节一致；收尾还核对安装权限并对齐 shell hook 与 perf helper 的执行位。重复运行四个适配器均不再改写。该重放覆盖文件安装与适配逻辑，没有验证完整镜像构建或首启 systemd 顺序。

### 校验与证据

- builder 回归测试 `24/24` 通过；Dockerfile 58 个 RUN 块全部通过 `bash -n`，5 个改动块通过 ShellCheck error 级检查，新增 unit 通过 `systemd-analyze verify`；两仓库 `git diff --check` 通过。
- 证据位于 `~/.cache/armada-repo-optimization/deploy-test/followup/`：`socket-live-verification.json`、`game-fast-stdout.log`、`game-default-stop.json`、`game-fixed-stop.json`、`game-fixed-state.json`、`perf-roundtrip-verification.json`、`builder-repro-verification.json`、`source-validation.json`、`final-live-state.json` 及 RPC 复验 JSON。入口报告 `final-verification.json` 已更新，完整仓库状态另存 `followup/git-status.txt`。
- 未重建镜像（按用户排除范围，rootless Podman 的 newuidmap 限制仍在）；本轮覆盖启动、资源加载、主菜单驻留和配置链路，未取得可信 FPS / 游戏画面取证，也未把战斗流程、实机手柄、物理热插拔或其他兼容层路径记为通过。

## 2026-12-04 正式版收敛：Compat 双分支 v0.0.2 与 builder 固定来源

用户本轮明确授权为 builder 及 Compat 的两个分支创建提交。此前条目中的“未 commit / push”描述的是当时状态；本轮创建本地提交，未推送远端。

### 版本与来源

- Compat `main` 面向原生 ArmadaOS，正式版提交 `7bbbe36f117bd418f0f2fcd678dca725ea48443b`；`ds` 面向 Droidspaces，正式版提交 `f81a42bb9ee4a50a6360f34b4502df3513e2c870`。两分支统一版本 `0.0.2`、后端 `BUILD_STATE=release`、启动器 manifest 检查、确定性打包与发布校验，保留各自 Steam 路径和工具注册方式。
- 原生包 `armada-compat-v0.0.2.zip`，SHA-256 `09db6e7e6f8c7295e54be18370edd5b58d15a4c145c062f0e53fa0bfab28b7a2`；容器包 `armada-compat-ds-v0.0.2.zip`，SHA-256 `8853fa9609a4e24f429ec0b86e334f2adb5b3932477d173ea4591e0c1d173034`。两包均通过重打包确定性和 SHA256SUMS 校验。
- builder 的 Compat 固定输入由前节的 31 文件开发包切换为 `ds` 正式包的全部 32 文件，新增文件为 `CHANGELOG.md`。`compat/lock.json` 记录不可变提交、平台、版本、原始正式 ZIP 摘要及重放 ZIP 摘要；重放 ZIP SHA-256 为 `10eaad0ef04882f93696e040b24d57777721899aca746613f4e554346a69d98c`。转换只替换安装前缀，不改正式包成员内容。
- Dockerfile 第 13 段使用该固定输入，并在构建期断言 `release / 0.0.2 / droidspaces`；固定输入说明和原有数量回归断言同步更新。runtime / Control 的已实测来源保持不变。

### 本轮验证

- 两分支七项软件门禁通过：main 为 Python 213 项、Node 56 项；ds 为 Python 197 项、Node 56 项。包括类型检查、测试、安装审计、依赖审计、前端构建、正式打包和逐文件发布校验。
- builder 回归测试 `24/24` 通过。新的隔离根重放 runtime、Control、Compat 及 box64 / 桌面 / socket / Steam / StS2 适配器，生成 89 个文件；重复执行适配器后，内容、权限和 mtime 均不变。Compat 正式包 32 个成员的内容及安装权限全部匹配。
- Dockerfile 的 58 个 RUN 块全部通过 `bash -n`，正式包安装段通过 ShellCheck error 级检查。实际提取构建期断言并执行：正式包通过；分别替换为原生平台、旧版本 `0.0.1`、`development` 状态均返回 1，确认错误输入会阻止构建。
- 发布与验证证据位于 `~/.cache/armada-compat-v0.0.2/`：`release-commits.json`、`release-artifacts.json`、`builder-release-pin.json`、`builder-release-validation.json`、`builder-release-tests.log` 和 `builder-release-replay.log`。

### 仍未验证的部分

本轮未将正式 ZIP 重新部署到运行容器，未重启 Steam / Decky / 图形服务；此前游戏和 UI 证据属于前节的开发包。本轮正式包证据覆盖软件门禁与隔离安装。完整 RootFS / Podman 镜像构建仍按用户要求排除；冷启动顺序、原生部署、跨设备支持、完整战斗、实体输入、可信 FPS 与游戏画面取证均未新增结论。

## 2026-12-04 构建回归修复：OverlayFS 旧插件目录替换返回 EXDEV

### 现象与取证

- GitHub Actions `47293588361`（main 提交 `2575de3`）已明确结束为 failure。ArmadaOS/kde 构建在 Dockerfile 第 277 行、customizer 第 13/128 步退出，最终为 `Process completed with exit code 1`。
- runtime 的 9 个文件已安装成功；随后 Control 安装失败：`[Errno 18] Invalid cross-device link`，源目录为 `/usr/share/decky-plugins/armada-control`，目标为同级临时目录中的 `previous`。失败发生在安装脚本的旧目录备份 `target.rename(previous)`，尚未进入后续 box64 适配和原生编译。

### 根因与修复

- OverlayFS 的 lower / merged 目录在未启用目录重定向时，即使源与目标位于同一挂载，也可能拒绝 rename 并返回 EXDEV。此前在普通隔离目录中的重放没有覆盖这一镜像层语义，不能替代容器存储驱动验证。
- `install-pinned-armada.py` 保留正常的 rename 路径，仅遇 EXDEV 时先完整复制旧目录到临时备份（保留 symlink），再删除原目录并接入已验证的新目录。其他错误原样上抛；暂存目录接入失败或旧目录移除中断时，尝试清理残留并从备份恢复。坏包与目的地校验仍在任何安装写入之前完成。
- 新增 5 项回归测试，覆盖 Control / Compat 的 EXDEV 替换、暂存 rename 失败回滚、备份空间不足、旧目录部分移除失败回滚，以及非 EXDEV 错误不被吞掉。修复前 EXDEV 回归对两个插件均失败，修复后完整测试 `29/29` 通过。

### 实际构建与运行验证

- 在当前 ArmadaOS 容器内使用 sudo rootful Podman（独立缓存 storage），显式设置 `overlay.mountopt=nodev,redirect_dir=off`。rootless 的既有 newuidmap 限制仍在；本轮 rootful Podman 实际 build / run 可用，未改系统容器配置。
- 使用从本机 Python 运行时构造的最小 scratch 镜像，先把旧 Control / Compat 放入下层，再运行安装脚本。旧脚本实际构建返回 1，重现与 Actions 相同的 EXDEV；不是仅靠 mock 模拟。
- 修复脚本实际构建返回 0；连续两个 RUN 层均先确认下层目录 rename 返回 EXDEV，再完成 runtime 9、Control 44、Compat 32，共 85 个固定输入文件的安装和逐文件内容 / 权限核对。镜像 `localhost/armada-pinned-fixed:47293588361` 成功生成。
- 对该镜像执行 `podman run --rm`，退出码为 0，校验返回 `ok=true / files=85 / version=0.0.2 / target=droidspaces`；旧文件和旧 symlink 均未残留。测试使用 `--isolation=chroot` 的构建执行器，验证的是 OverlayFS 文件替换语义。
- 所有证据在 `~/.cache/armada-builder-ci-47293588361/`：`failed-log.log`、`regression-before.log`、`regression-after.log`、`podman-before.log`、`podman-fixed-build.log`、`podman-fixed-run.log`、`podman-verification.json`。构建上下文与原文件备份也保留在该目录。

### 仍未验证的部分

本轮验证了 Actions 的直接失败点及其修复，未重新运行完整 ArmadaOS RootFS workflow，不能把后续全部构建步骤记为通过。修复按用户指令创建本地提交，尚未推送；未改已发布的 Compat v0.0.2 资产，未重启 Steam、Decky 或图形会话。

## 2026-12-04 新容器环境审查：完整构建成功后的 home 迁移边界

### 现象与事实更新

用户已将环境迁入新构建容器，只完整迁移 `/home/Gold`。用户随后确认漏选桌面开机自启并要求恢复；已于 2026-12-04 22:03（Asia/Shanghai）恢复运行期自启配置，实际重启链路尚未测试。固定镜像下次重建/重装时须使用 `desktop_autostart=true`。GitHub Actions `47299911279` 在 `main@970284a` 上已 completed / success，准备、ArmadaOS/kde 构建、发布三项 job 全部通过；Release `v20261204-084247` 已发布。因此前节“尚未推送、未重新运行完整 RootFS workflow”只代表提交时状态，后续已由用户操作完成。本轮没有重新触发构建。

### 取证结果

- Gold / UID 1001，ArmadaOS-Freedom 44 / aarch64，`/run/systemd/container=droidspaces`，`/var/home -> /home`；systemd running，系统和用户 failed unit 均为 0。磁盘剩余约 133G。
- builder 在追加记录前干净，本地及远端 main 均为 `970284a`。Compat ds `f81a42b` / v0.0.2 的 32/32 个文件全部匹配正式包。Runtime 5/9、Control 41/44 原样匹配，全部文件存在且权限正确；7 个内容差异属于已知后续 box64 适配改写范围，本轮未从头重放这些改写步骤。
- armada-control、seatd、session-manager、Decky 正常，采样 PID 稳定；`/run/display.sock` 与 GPU 节点存在。没有 KWin / gamescope / Steam / Plasma / Xwayland 进程。当时 Release 选项关闭桌面开机自启，因此原审查未将无图形会话判作故障；之后用户确认是漏开此选项，并要求恢复。`mode=gamemode` 不证明会话已运行。

### 迁移问题与原因边界

- **Steam 数据边界**：`~/.steam` 和 `~/.local/share/Steam` 实际指向 `/home/armada` 下的对应目录。当前目标中有客户端文件，但没有 steamapps / userdata / config / libraryfolders.vdf。只复制 Gold home 不涵盖链接指向的数据；旧游戏库、前缀与用户配置是否迁入尚无证据，外置库需另核对。
- **权限变化**：FEX 在 detached HEAD `95d69be58` 上有 3653 个已跟踪脏路径，准确互斥分类是 3621 个纯权限差异、19 个真实文本改动、13 个脏子模块；另有 2 个未跟踪 `.orig`。此前 3632 的粗略 mode 计数含内容变更文件，不能当作纯权限差异数量。`.gitconfig` 以及 FEX / builder / DroidDeck 目录为 0777。未修改 core.filemode、内容、权限或子模块。
- **覆盖配置**：`/etc/armada/game-tweaks.json` 未迁入；当前工厂配置为 global default、StS2 2868840 default。旧覆盖层 global fast 没有随 home 迁移，StS2 default 仍已保留。`~/.config/armada/container-session.json` 不存在。
- **开发环境**：git / gh / Python / GCC / ninja / Podman 等存在；clang / cmake / buildah / Node.js / npm / ccache / rg / flatpak 缺失，符合构建选项“开发工具=false”。gamescope、box64、FEX、Steam 文件实际存在，不能仅按通用 RPM 包名判断缺失。
- **时间状态**：Asia/Shanghai，NTPSynchronized=no。容器共享宿主时钟，此字段不能单独证明时间错误，本轮未启用 NTP 或改时。

### 本轮操作与建议

后续按用户要求核对镜像的 `DESKTOP_AUTOSTART=true` 分支并备份原状态；完成 sudo 授权后已恢复运行期自启配置，详见后节的完成记录。详细报告和原审查证据在 `~/.cache/armada-environment-audit-20261204-2030/`。构建仓库仅修改本维护文档，原审查报告独立保留；未创建新提交或推送。

后续优先核对旧 `/home/armada` Steam 数据与外置库，再按 Git 跟踪模式处理迁移权限并保留真实 FEX 改动；开发前补齐依赖，按实际需求恢复覆盖配置。

### 仍未验证的部分

本轮没有启动图形会话、核对实际桌面/游戏画面、声音、输入或 FPS；没有执行新容器原生编译或新的 Podman build/run，完整 CI 成功来自用户已完成的运行。13 个 FEX 子模块内部差异未逐个分类；未逐字节核对全部迁移 home 或重新校验导入的整包 RootFS 归档，未测外部时钟偏差。以上不能记作通过。

## 2026-12-04 桌面开机自启恢复：授权前的阻塞记录
本节保留授权前的状态；后续已于 22:03 完成配置恢复，以后节实测结果为准。
### 现象
用户确认 Release `v20261204-084247` 构建时漏选桌面开机自启，要求恢复后续容器启动时的自动图形会话；本轮不立即启动、重启图形服务或容器。
### 取证
- Gold / UID 1001，ArmadaOS 44，systemd 容器 `droidspaces`；builder `main@970284a`，修改前仅本维护文档有未提交改动。
- `systemctl get-default` 仍为 `multi-user.target`；`/etc/systemd/system/default.target` 指向 `/usr/lib/systemd/system/multi-user.target`，`display-manager.service` 链接缺失。
- `zz-holo-autologin.conf` 已有 `User=Gold`、`Relogin=true`、`Session=gamescope-session-steam.desktop`。SDDM 为 `inactive/dead`、`MainPID=0`、`UnitFileState=disabled`。SDDM 的 `[Install]` 仅声明 `Alias=display-manager.service`。
- `sudo -n true` 需要密码；现有 NOPASSWD 白名单不含 set-default、enable 或链接修改。原生 `systemctl --no-ask-password set-default graphical.target` 返回 1，明确要求交互认证；随后回读确认两处链接均未改变。
### 根因
构建使用 `desktop_autostart=false`，落入 Dockerfile 7l 节的非图形默认目标分支。恢复仅需按 true 分支补齐默认目标与 display-manager 链接；原有自动登录配置正确。当前执行阻塞来自未获得 sudo 授权，不是 SDDM 崩溃证据。
### 修复进度
- 容器侧：已将原状态备份到 `~/.cache/armada-desktop-autostart-20261204/before.json`；尚未修改系统配置。获得 sudo 授权后，应执行 `systemctl set-default graphical.target` 与 `systemctl enable sddm.service`，均不带 `--now`，再验证链接与单元状态。
- 仓库侧：构建参数传递完整，Dockerfile 默认 `DESKTOP_AUTOSTART=true`，无需代码修复。仅修正文档中提前写成“已恢复”的措辞并记录真实进度；没有重建镜像、创建提交或推送。下次重建/重装仍需勾选桌面开机自启。
### 实测结果
截至本条记录，恢复**尚未生效**：默认目标仍为 `multi-user.target`，display-manager 链接仍缺失，SDDM 未运行。本轮认证失败与当前状态保存在同一备份目录的 `authorization-blocked.json`。没有启动或重启任何图形服务。
### 仍未验证的部分
等待现有终端的 sudo 授权后完成实际修改。容器重启后的自动启动、SDDM 自动登录到 gamescope 的全链路、桌面/游戏画面、声音、输入与 FPS 均未验证；不能将配置准备或认证尝试记作恢复成功。

## 2026-12-04 桌面开机自启配置恢复完成（22:03）
### 现象
构建 Release `v20261204-084247` 时漏选桌面开机自启，容器进入非图形默认目标。用户要求恢复后续开机自启；本轮仅修改启动配置。
### 取证
- 修改前：`systemctl get-default` 为 `multi-user.target`，`display-manager.service` 链接缺失，SDDM 为 `disabled / inactive / dead / MainPID=0`。
- 自动登录文件已正确配置 `User=Gold`、`Relogin=true`、`Session=gamescope-session-steam.desktop`，无需改写。SDDM 的 `[Install]` 仅含 `Alias=display-manager.service`。
- 前次无密码的 sudo / systemctl 尝试被认证策略拒绝；用户提供 sudo 凭据后，两项正式配置命令均返回 0。凭据未写入备份、证据文件或仓库文档。
### 根因
镜像按 `desktop_autostart=false` 生成默认目标和显示管理器链接。这是构建选项遗漏；Dockerfile 的 `DESKTOP_AUTOSTART=true` 分支和 CI 参数传递已具备所需机制，无需修改构建代码。
### 修复
- 容器侧：执行 `sudo systemctl set-default graphical.target` 和 `sudo systemctl enable sddm.service`，均未使用 `--now`。默认目标链接恢复为 `/usr/lib/systemd/system/graphical.target`；显示管理器链接恢复为 `/usr/lib/systemd/system/sddm.service`，与 Dockerfile true 分支一致。
- 原自动登录文件保持不变。修改前后快照及验证证据保存在 `~/.cache/armada-desktop-autostart-20261204/` 的 `before.json`、`apply-before.json`、`after.json`、`verification.json`；前次认证失败证据独立保留。
- 仓库侧：仅更新本维护文档，保留授权前记录并明确其历史状态；未修改 Dockerfile、脚本或 workflow，未重建镜像、提交或推送。下次重建/重装需勾选 `desktop_autostart=true`。
### 实测结果
- 2026-12-04 22:03:17 +08:00 回读确认 `get-default=graphical.target`、SDDM `UnitFileState=enabled`；最终复核 `systemctl is-enabled sddm.service` 返回 `enabled`，graphical.target 依赖包含显示管理器。
- 两处链接逐项核对通过；自动登录文件修改前后 SHA256 均为 `46cbc85aca38cf308b798151edd80d4b987cb872d31b6ebba7e2554bc201645c`。
- SDDM 运行状态仍为 `inactive / dead / MainPID=0`，与修改前一致；未启动或重启 SDDM、Steam、gamescope、Plasma 或容器。自启配置已经恢复，当前未出图符合本轮操作范围。
### 仍未验证的部分
没有重启容器，尚未实测下一次启动能否完成 SDDM 自动登录与 gamescope 会话全链路；桌面/游戏画面、声音、输入与 FPS 未新增验证结论。配置验证不能替代实际重启验证。

## 2026-12-05 Linux 游戏原生 Wayland：杀戮尖塔 2 实测与启动助手

### 现象与取证

用户要求用《杀戮尖塔 2》（Steam AppID `2868840`）测试 Linux 游戏使用 Wayland。当前链路为 Gold / UID `1001` → gamescope PID `642`（`--backend anland`）→ Steam PID `731`；游戏通过 box64 运行 Linux x86_64 版本。这里的“原生 Wayland”指游戏窗口协议，CPU 指令仍经过 box64 翻译。

- Steam 会话提供 `GAMESCOPE_WAYLAND_DISPLAY=gamescope-0` 与 `DISPLAY=:0`。初始 Wayland 测试停在 libdecor GTK 插件初始化附近；把 `LIBDECOR_PLUGIN_DIR` 指向空目录后，收到 `libdecor frame on configure rect [P: (0, 0), S: (1920, 1080)]`，并继续初始化图形设备与加载资源。该结论支持绕过 GTK 装饰插件，未定位插件或 box64 内的具体缺陷。
- Vulkan 无模组直启轮 PID `103373` 持续运行约 `140` 秒，使用 `Vulkan 1.4.363 - Forward+ - Using Device #0: Qualcomm - Turnip Adreno (TM) 750`；Common `823` 项资源预载完成，耗时 `9,041ms`。测试结束先 SIGTERM、再 SIGKILL，仅清理测试游戏。
- OpenGL 对照轮 PID `104730` 持续运行约 `60` 秒，日志为 `OpenGL API 4.6 (Core Profile) Mesa 27.0.0-devel - Compatibility - Using Device: Mesa - zink Vulkan 1.4(Turnip Adreno (TM) 750 (MESA_TURNIP))`，Common 资源预载完成。该路径是 OpenGL 经 zink 转为 Vulkan，并非硬件原生 OpenGL 驱动；测试以 SIGTERM 收尾。
- 直启两轮使用 `nomods`，出现的 sentry-godot `csharp_interop_is_main_thread` 缺失与卸载期 static string 警告未阻止资源预载；不能仅以进程存活替代画面或完整游玩验证。

### Steam 提前退出的定位

- 经真实 `steam -applaunch 2868840` 两轮启动，PID `107041` / `108569` 均在约 `50` 秒退出，日志已初始化 Vulkan，并进入 Common 预载。Steam 的 `WaitingGameWindow → Completed` 只表示启动流程结束，不代表游戏持续运行成功。
- 仅看引擎 `--log-file` 会漏掉异常。沿 `/proc/731/fd/1` 找到 `/home/Gold/.local/share/armada/logs/steam-launch-20261204-222405.log`，第二轮标准错误明确记录 `Unhandled exception`、`System.ArgumentException: Disposable not registered. (Parameter 'weakReference')`，调用栈为 `Godot.DisposablesTracker.UnregisterDisposable → Godot.Collections.Dictionary.Dispose / Finalize → System.GC.RunFinalizers`。
- 容器 `/etc/armada/game-tweaks.json` 的游戏级预设为 `fast`，与此前已记录的 Godot/.NET 终结器异常相符。直启短轮未触发异常不能证明 fast 稳定；OOM 调整值 `900`、Steam reaper 与锁屏不再作为这两轮退出的已证实原因。没有逐项隔离 fast 的单个参数。
- 复核 gamescope 完整焦点日志：第二轮全局焦点、输入焦点与键盘焦点均为原生窗口 `0x6` / `appID=2868840`。Server 0 中的 `Steam 大屏幕模式 appID=769` 仅代表 Xwayland 子服务器焦点，不能据此否定原生游戏已获全局焦点。

### 容器与仓库修复

- 新增 `scripts/armada/configure/armada-game-wayland`，容器安装到 `/usr/bin/armada-game-wayland`。助手校验 Wayland socket，设置 `WAYLAND_DISPLAY` / `XDG_SESSION_TYPE=wayland`，移除 `DISPLAY`；没有显式用户覆盖时使用空目录 `/usr/share/armada/libdecor-empty`，透传命令与参数。助手不选择渲染器或禁用模组，各游戏仍需自身支持 Wayland。
- `ArmadaOS.Dockerfile` 增加 COPY 与条件安装段，仅 `DISPLAY_BACKEND=anland-wayland` 时安装助手和空目录，并在构建期断言目录为空、Python 语法有效。其他后端跳过安装。
- 容器与仓库助手 SHA-256 均为 `07d81459cbcd4669b8cfa93ccce98513a7e482dc17f0860927265ef02c33c5a2`。正例确认环境改写与含空格参数透传；无 Wayland 显示、显示路径不是 socket 两个负例均返回 `1`。
- 抽出 Dockerfile RUN 块后，`bash -n`、ShellCheck `0.11.0` error 级检查通过；隔离安装连续两次均返回 `0`，脏插件目录反例返回 `1`，其他后端返回 `0` 且未安装。证据为 `wayland-build-checks.json`。这些检查不代表已重建镜像。
- 已备份容器游戏配置到 `~/.cache/sts2-wayland-20261204/game-tweaks-before-default.json`，仅将 `2868840.box64Profile` 改为 `default`，其他配置字段回读一致。builder 原有 `configure-sts2-stability.py` 已为无显式游戏级选择的新配置初始化 default，本轮不更改其保留显式选择的行为。
- 已通过 Steam CEF API 设置并回读以下启动选项；`nomods`、详细日志和测试日志路径只由单轮测试附加，没有持久化到启动选项：

```text
/usr/bin/armada-game-wayland /usr/libexec/armada/armada-game-launch %command% --display-driver wayland
```

### default 预设复测

- Steam 无模组轮于 `03:04:28–03:08:40 +08:00` 执行，PID `111428`；首次采样后持续存活 `240` 秒，清理前累计观察 `244.66` 秒。引擎记录约 `66,301ms` 进入主菜单，Common `823` 项预载完成，耗时 `9,581ms`；完整标准错误未出现 `Unhandled exception` 或 `Disposable not registered`。进程由测试脚本 SIGTERM 后 SIGKILL 清理，不能将清理信号记作自然崩溃。结果为 `steam-wayland-default-nomods-result.json`。
- 同轮环境确认 `DISPLAY` 不存在、`WAYLAND_DISPLAY=gamescope-0`、`LIBDECOR_PLUGIN_DIR=/usr/share/armada/libdecor-empty`、`XDG_SESSION_TYPE=wayland`。Steam 原有 `oom_score_adj=900` 未改变；default 的成功对照进一步支持游戏级 fast 预设相关的稳定性规避。
- 正常模组轮于 `03:09:32–03:12:44 +08:00` 执行，PID `113469`；首次采样后持续存活 `180` 秒，清理前累计观察 `184.62` 秒。日志确认 `Loaded Mods: 18`、18 个模组逐个初始化完成，约 `67,235ms` 进入主菜单，Common `823` 项预载耗时 `5,837ms`，未出现上述未处理异常。测试以 SIGTERM 主动结束，收尾确认无残留游戏进程。结果为 `steam-wayland-default-normal-result.json`，完整标准错误另存同前缀 `-stdout.log`。
- 两轮日志仍有 Vulkan loader 消息、sentry-godot 入口点缺失和退出期 static string 警告，分别为 `12` / `13` 条 ERROR 行；本轮通过判据是资源预载完成、规定观察期持续存活且没有终结器未处理异常，不是零 ERROR。正常模组轮由游戏自动写入 modded 配置 / 存档元数据，没有进入战斗。
- 收尾 gamescope user unit 为 `active/running`、MainPID `538`、`NRestarts=0`，实际 compositor PID 仍为 `642`，Steam PID `731` 未重启。启动选项已写回持久化 localconfig；助手与仓库副本仍逐字节一致，`git diff --check` 通过。最终机器可读核验为 `final-verification.json`。

### 仍未验证的部分

- 用户后续已实测：直接触屏无响应，相对模式虚拟鼠标能点击但指针不可见。后续取证和运行时对照见下一节；不能把早期锁屏阶段的 `Is Paused: true` 用来解释用户已解锁时的输入故障。
- `gamescopectl screenshot` 返回 `0` 不等于已产生可信游戏截图；default 无模组轮的三个请求均未落盘。Pillow 已完整解码此前两张 PNG：手机截图为 `1116×2480`、RGB 全 `0`；OpenGL 轮 gamescope 截图为 `1280×576`，RGB 均值约 `64.62 / 58.10 / 55.77`，含非黑像素。Android 文件工具对 PNG / 转换后 JPEG 均报告解码失败，不能据此认定原文件损坏；gamescope 截图的画面身份与时效仍未确认，未将其记作游戏出图证据。解码与像素数据为 `image-verification.json`。
- 声音、FPS 与完整战斗仍未验证。`armada-powerbuttond` 同期反复报告 `systemd-inhibit: Access denied`，属于单独的会话抑制权限问题，未证明它导致游戏退出，本轮未修改或重启该服务。
- 未重建完整 RootFS / Podman 镜像；未 commit / push，未重启 Steam、gamescope、SDDM、PipeWire、Android consumer 或容器。

## 2026-12-05 原生 Wayland 输入续查：触摸接口与缺失的光标支持

### 现象与证据

用户反馈 Steam 能触摸操作，原生 Wayland 游戏不能直接触摸；相对模式下虚拟鼠标能点击，但指针不可见。复核时 gamescope 仍为 PID `642`，Steam 为 PID `731`；user unit `active/running`、MainPID `538`、`NRestarts=0`。

- Steam 大屏幕窗口属于 Xwayland，游戏属于原生 XDG/Wayland 窗口；这符合前述全局焦点证据。不同客户端是否注册触摸接口、合成器是否实现其光标，是两个独立问题。
- 用户实际触摸测试的 `10:10:53–10:11:13 +08:00` 期间，journal 密集报告 `[types/seat/wlr_seat_touch.c:197] could not create touch point`。当前源码 `subprojects/wlroots/types/seat/wlr_seat_touch.c:143` 的 `touch_point_create()` 在 seat client 不存在或 `client->touches` 为空时返回 NULL，后续统一打印该错误；内存分配失败也会走相同报错，不能只凭错误文本判断分支。
- 既有 nodecor 协议日志以及本轮 `touch-pointer-ab-protocol.log` 都显示：gamescope 公告 `wl_seat.capabilities(7)`；游戏调用 `get_pointer` / `get_keyboard`，没有 `get_touch`。游戏同时多次发送 `wl_pointer.set_cursor(..., wl_surface, hotspot_x, hotspot_y)`。这支持触摸透传缺少客户端接收接口，而非触屏事件完全没有到达合成器。
- 当前 gamescope 源码 `src/steamcompmgr.cpp:5270–5290` 对 Xwayland 焦点选取其 `ctx->cursor`；原生 XDG 分支仍为 `TODO: Implement cursor support`，只打印一次 `NO CURSOR IMPL XDG`。实际 journal 已出现该信息。游戏发送光标图像后，合成器缺少对应支持，是指针不可见的直接证据；`--hide-cursor-delay 3000` 不能单独解释该问题。

### 运行时对照与明确的限制

- 发现 `touch_click_mode` 是运行时 ConVar，`gamescopectl touch_click_mode 1` 可直接把触摸转为鼠标左键。纠正上一轮“必须重启 gamescope 才能测试”的判断：修改启动参数确实要重启，但本项运行时对照不需要。
- 当前会话已执行 `touch_click_mode=1`，保留供后续真实触摸验收。使用 `WAYLAND_DEBUG=client` 核验收到 `gamescope_private.execute("touch_click_mode", "1")` 对应的 `command_executed()`，不仅看工具返回码。该确认仅证明设置被执行，不证明用户已经能够点击。
- 发现控制接口查询陷阱：`gamescopectl <convar>` 把空字符串作为第二参数发送，而服务端 `gamescope_private_execute()` 总是构造两个参数。因此无值调用会写入解析结果 `0`，不能用于读取当前值。本轮一度误用了该查询方式，随后已把 `cursor_composite=1`、`paint_cursor_plane=1` 恢复，并重新设置 `touch_click_mode=1`；三项均收到协议执行确认。
- 本轮直启无模组游戏 PID `280406`，约 `50.06` 秒到主菜单并保持到主动收尾。创建临时 uinput 触屏 `/dev/input/event10`，分别用模式 `4` / `1` 注入两个触点；两轮都没有记录到游戏收到的 pointer motion/button，也没有新触点错误。源码及 `backend_info` 确认 Anland 的 `Is Session Based: false`，不创建 libinput backend，因此该设备没有进入真实输入链。直启轮也未取得焦点验证。结果明确记作 **无效输入对照，不是通过**，`touch-pointer-ab.json` 已写入 `valid_input_test=false`。
- 测试游戏已清理，临时 uinput 设备已销毁。后续尝试将已运行的 Android Anland Activity 调到前台并唤醒屏幕；在 `10:31–10:32 +08:00` 重新取证时，Android UI 仅暴露系统遮罩，后端仍为 `Is Visible: true / Is Paused: true`，所以没有盲点屏幕或把此次暂停期当作真实触摸验证。没有输入 PIN 或解除系统认证。

### 容器状态、回退与仓库同步

本轮只改变当前 gamescope 会话的触摸模式，没有修改游戏文件、gamescope 二进制、Android consumer 或 Steam 启动选项。游戏的 `box64Profile=default` 保持不变。运行时触摸模式不是持久设置；会话重启或 Steam 后续设置属性可能覆盖它。

在当前 Gold 会话中，左键映射与恢复原透传模式的命令分别为：

```sh
XDG_RUNTIME_DIR=/run/user/1001 GAMESCOPE_WAYLAND_DISPLAY=gamescope-0 gamescopectl touch_click_mode 1
XDG_RUNTIME_DIR=/run/user/1001 GAMESCOPE_WAYLAND_DISPLAY=gamescope-0 gamescopectl touch_click_mode 4
```

仓库侧本轮更新本维护记录，保留现有 Wayland 启动助手与 Dockerfile 安装改动。收尾再次比较助手，容器与仓库逐字节一致；本次读取的 SHA-256 为 `278a9ac0177a41ebc73d481645d4b2db5f389edbdac6737921ff8db0c6445f93`，以本次快照为当前值。没有把尚未取得真实触摸通过证据的映射设为镜像全局默认，也没有把它记作光标修复。取证材料统一保存在 `~/.cache/sts2-wayland-20261204/`：`test-touch-pointer-ab.py`、`touch-pointer-ab*.log` / `.json`、`touch-control-*.log`、`touch-investigation.json`。

### 仍未验证的部分

- Android consumer 解除当前暂停后，需在真实 Steam 启动的原生游戏窗口上验证模式 `1` 的点击、拖动与坐标；当前只有命令执行确认，没有真实触摸通过结论。
- 原生 XDG 窗口的光标支持仍未修复；实现需要 gamescope 处理客户端光标 surface 并接入光标合成，不能以调整隐藏延时替代。
- 画面身份及时效的截图验收、声音、FPS 和完整战斗未覆盖。未重建镜像、未 commit / push，未重启图形会话或容器。
- 测试脚本、环境采样、maps、标准错误片段与逐轮结果均位于 `~/.cache/sts2-wayland-20261204/`。主要入口为 `final-verification.json`、两份 `steam-wayland-default-*-result.json`、`steam-wayland-retry-result.json`、`steam-session-stdout-tail.log`、`default-rounds-gamescope-journal.log`、`image-verification.json`、`wayland-build-checks.json` 与 `steam-launch-options-change.json`。

## 2026-12-05 撤回游戏原生 Wayland，恢复 Xwayland 启动配置

用户决定停止原生 Wayland 显示方案，恢复既有 Xwayland 路径。本轮按该决定回退，不对两种路径的性能差异作量化结论。前两节保留为历史取证，当前配置以本节为准。

### 容器与仓库回退

- 使用 Steam CEF API 恢复 AppID `2868840` 的启动选项，返回 `true`；随后实时回读与 `localconfig.vdf` 磁盘值一致：

  ```text
  /usr/libexec/armada/armada-game-launch %command%
  ```

- 已移除原生 Wayland 助手前缀和 `--display-driver wayland`，localconfig 中不再含 `armada-game-wayland`。删除前确认容器 `/usr/bin/armada-game-wayland`、仓库 `scripts/armada/configure/armada-game-wayland` 分别与备份逐字节一致，然后删除两侧助手；确认 `/usr/share/armada/libdecor-empty` 为空且不是符号链接后移除该目录。
- `touch_click_mode` 恢复为 `4`（透传）。收尾再次设置，协议确认 `execute("touch_click_mode", "4")` 与 `command_executed()`；没有使用会写入 `0` 的无值查询方式。
- 删除 Dockerfile 的 Wayland 助手安装块，补齐末尾换行后，与 `HEAD 970284a` 的 Dockerfile 逐字节一致，长度均为 `119881` 字节。仓库仅保留维护文档改动。
- 保留 `/etc/armada/game-tweaks.json` 中 `2868840.box64Profile=default`，回读确认 `cores=all`、`WINENTSYNC=1`、`nice=-5` 不变；保留既有稳定性初始化脚本和全部测试证据。

### 实测结果与备份

`2026-12-05 11:25:05 +08:00` 核验上述配置和清理结果均通过。gamescope PID `642`、Steam PID `731` 均未改变；user unit 仍为 `active/running`、MainPID `538`、`NRestarts=0`。回退开始时用户游戏 PID `289251` 正使用 Wayland，本轮没有向游戏发送终止信号；收尾进程采样已无 `SlayTheSpire2` 进程，未据此推断退出原因。下次启动将使用恢复的配置。

回退前备份与机器可读结果保存在 `~/.cache/sts2-wayland-20261204/rollback-to-xwayland/`：Steam localconfig、两侧助手、原 Dockerfile 的 `.before` 文件，以及 `rollback-result.json`、`final-steam-live-options.json`、`restore-touch-passthrough.log`、`final-touch-passthrough.log`。未删除历史测试材料。

### 仍未验证的部分

本轮未重新启动游戏进行 Xwayland 画面、触摸、光标、声音或战斗验收，也未测量两种显示路径的 FPS 差异。此前 `default` 预设的两轮稳定性证据继续保留，不将其记为本轮 Xwayland 运行验证。未重建镜像，未 commit / push，未重启 Steam、gamescope、SDDM、PipeWire、Android consumer 或容器。

## 2026-12-05 Freedom Control 自定义游戏分辨率

### 现象与定位

Freedom Control 的「游戏设置 → 游戏分辨率」只有 Default、Native 和四组固定尺寸，无法输入任意宽高。源码位置为 `freedom-control/decky/armada-control/src/tabs/Compatibility.tsx`，全局和单游戏分别通过 `gamescope_game_resolution_global` 与 `SteamClient.Apps.SetAppResolutionOverride` 写入 Steam。该设置控制游戏启动分辨率，不是 gamescope 的屏幕输出尺寸。

用户要求改为 fork 源码仓库，并限定 fork 只包含自定义分辨率。已通过 `gh repo fork ArmadaOS-Freedom/freedom-control --clone=false` 创建／确认 `sjszero/freedom-control`，工作分支为 `feat/custom-game-resolution`。提交 `3a341b27e1f2eaaad623b2dd639ab152b1562bad` 已通过 `gh api` 上传至该分支，远端提交与 tree SHA 均与本地一致；常规 Git HTTPS 推送连接超时。提交仅含自定义分辨率源码、相关测试、四语翻译与使用说明，共 `12` 个文件。此前尝试的构建产物补丁方案已撤回；`ArmadaOS.Dockerfile` 与 builder 的脚本、测试保持原样。

### 源码与容器部署

- 新增共享分辨率编辑组件：在预设旁增加「自定义」，输入宽 × 高后显式保存，全局默认和单游戏共用。两边尺寸必须为 `1–16384` 整数；无效输入不写入，保存失败保留草稿，并禁止重复并发保存。
- 保存使用现有 Steam 接口，增加四语标签与中英文使用说明，以及输入校验、失败重试、读回、禁用状态和并发保存测试。fork 不包含 box64/FEX、启动器、镜像构建或其他功能的修改。
- 运行容器只替换 `~/homebrew/plugins/armada-control/dist/index.js`。部署副本先复用 builder 已有 `port-fex-to-box64.py` 的前端适配函数，核对后端文件逐字节不变，再通过 Decky 的 `importPlugin` 热重载 Freedom Control。该适配没有写回 fork 源码。
- 原前端备份为 `~/.cache/freedom-control-custom-resolution/original-index.js`，SHA-256 `395e9b64740457275f8a1fca4d7680fb90e46880fd0e0ccb4e9ba94af065e21e`；部署副本 SHA-256 `dc8e25aee75f92ff7124b5f5dd1110a9aae631a80741567d0d0383e21fcc40ba`。

### 实测结果

TypeScript 检查通过；`npm test` 的 `167` 项测试全部通过，另有 i18n、TF 与触控集成检查通过；`npm run build` 成功，Rollup 用时约 `3.3` 秒。

在当前 Steam 的 CEF/CDP 中打开真实 Freedom Control 面板，分别对全局与 AppID `2868840` 保存 `960x432`，Steam 接口读回和退出重进页面后的宽高均一致。全局宽度 `0`、单游戏高度 `16385` 时保存控件禁用，尝试点击后设置仍保持原值；预设 Native 可正常切回。两个输入框均在面板视口范围内；FEX 与 box64 预设行同时存在。

验证结束后，全局与该游戏的分辨率均恢复为原有 `Native`。本轮 Steam PID `894`、gamescope PID `775`、Decky PluginLoader PID `387`，只热重载插件前端。证据保存在 `~/.cache/freedom-control-custom-resolution/`，包括 `runtime-results.json`、`original-settings.json`、`deployment.json` 与 `custom-resolution-ui.png`；构建与测试日志在 `~/.cache/freedom-control-{typecheck,tests,build}.log`。

### 仍未验证的部分

本轮确认的是面板交互与 Steam 设置保存、读回，没有重启游戏验证实际渲染尺寸或测量自定义分辨率的功耗收益；实体键盘、手柄和 Steam 屏幕键盘输入仍需使用者验收。没有重建 RootFS／Podman 镜像，也没有把 fork 产物写进 pinned-inputs 或修改系统插件种子；重建镜像不会自动包含此功能。上游 PR 尚未创建，builder 维护文档仅在本地更新。

## 2026-12-06 Freedom Control 修复版编译安装（27a9143）

前轮部署仍基于 `3a341b2`。审查确认两个草稿状态问题：单游戏分辨率读取尚未结束时可以编辑，晚到的读回会覆盖草稿；原值已经是 Default 时，重置未改变 value，草稿不会清除。源码提交 `27a91435b6535a8b2246425ffd3d4592f5e90104` 通过读取期间禁用编辑器、重置成功后更新组件 key 处理这两种情况，并带有 6 项 React 19.1.1 回归测试。

### 编译与容器安装

- 在当前 ArmadaOS 容器、Gold（UID 1001）的 `freedom-control` 工作树真实执行 `npm run build`，Rollup 用时 `3.4` 秒，退出码 `0`。源码产物 SHA-256：`039fa1975d9552f655b9368d4e0cc2154dbdce8d36186d6fb9bc9c5c437585dd`。
- 复用 builder 的 `scripts/armada/port-fex-to-box64.py` 生成部署副本，保留独立 box64/FEX 面板；`node --check` 通过，并核对 Python 后端文件哈希不变。
- 备份当前前端后，同目录原子替换 `~/homebrew/plugins/armada-control/dist/index.js`，保留原有属主与权限。安装后 SHA-256：`417aa65b378d2cf2428f694acc7bee8a6e881b87eb673a9cfc1f70ae23a3c0e4`；安装前为 `dc8e25aee75f92ff7124b5f5dd1110a9aae631a80741567d0d0383e21fcc40ba`。
- 使用现有 Steam CEF/CDP 调用 Decky 的 `importPlugin` 热重载 Freedom Control，返回版本 `0.4.3`、组件 `Content`。实际打开默认设置页，游戏分辨率控件、box64 预设和 FEX 预设均存在；全局值仍为 `Native`。未通过测试脚本保存新的游戏分辨率。
- Decky 为 `active/running`，MainPID `383`、NRestarts `0`；gamescope PID `733`、Steam PID `822`，图形会话未重启。完整安装时间段的 Decky 日志未匹配 ERROR/CRITICAL、Traceback 或加载失败记录。

本轮构建、安装、热重载日志、哈希清单和运行验证位于 `~/.cache/freedom-control-custom-resolution/install-20261206-163546/`，安装前版本为该目录的 `before-index.js`。

### 用户实测反馈

安装修复版后，用户反馈：「实测没问题，就算是比较猎奇的分辨率也可以启动游戏」。据此记录设备端游戏启动验证通过，覆盖用户尝试的自定义分辨率，包括非常规尺寸。本记录依据用户实测反馈；具体宽高和实际渲染缓冲区尺寸未采集。

### 仓库与仍未验证的部分
源码修复已经存在于 freedom-control 提交 `27a9143`；builder 本轮仅追加此维护记录，保留已有未提交内容，未提交或推送。未把测试版加入系统插件种子或镜像来源，也未重建 RootFS／Podman 镜像，重建镜像不会自动包含本功能。游戏启动已由用户实测确认；实际渲染尺寸、Steam 屏幕键盘和手柄输入仍待单独验证。本轮未重复执行前轮已通过的 173 项自动化测试。

## 2026-12-10 Slay the Spire 2 触屏拖牌读取旧鼠标坐标（调查）

### 现象

用户报告触屏拖卡时卡片卡在左上角，随后补充：卡片抬起后所在位置对应相对模式虚拟鼠标的位置；触屏模式不显示、也不使用该虚拟鼠标。后者为用户现场观察，本轮未另行操作战斗复现。

### 取证

- 现场 gamescope PID `644`、游戏 PID `3553`，启动时间分别为 `2026-12-10 21:43:37`、`21:45:44`，调查收尾不变。gamescope 参数含 `--backend anland --default-touch-mode 4`。
- 游戏参数虽含 `--display-driver wayland`，但当前 `~/.local/share/SlayTheSpire2/logs/godot.log` 明确记录 `Can't connect to a Wayland display` 和 `Display driver wayland failed, falling back to x11`，游戏环境日志亦为 `displayServer=X11`。`:1` 上的窗口 `0x600002` 的 `_NET_WM_PID=3553`，游戏 fd 7 的 socket peer 为 Xwayland `@/tmp/.X11-unix/X1`。撤回前摘要中「当前原生 Wayland 运行」的推断，以本次实际 X11 连接为准。
- `~/anland/producers/gamescope/anland_backend/AnlandBackend.cpp` 的 `TouchDown` / `TouchMotion` 透传分支分别调用 `wlr_seat_touch_notify_down` / `wlr_seat_touch_notify_motion`，未在这两个分支同步鼠标位置；映射为鼠标的分支才调用 `wlserver_mousewarp`。
- 对当前安装的 `sts2.dll` 只读解析 IL，确认 `NMouseCardPlay.<LerpToMouse>d__29.MoveNext()` 将 `Viewport.GetMousePosition()` 返回值传给 `NHandCardHolder.SetTargetPosition()`，然后等待下一帧。`StartCardDrag`、出牌区和取消区判定也读取鼠标位置。
- 本地「手机端出牌优化」的 `CancelPlayGestureMod.dll` 会读取触点位置来判断取消手势；此次检查到的逻辑未替换原版卡片跟随鼠标的坐标来源。
- 运行中与磁盘上的 gamescope SHA-256 均为 `7834ae531b37523f90724c72cb0da418c41361cd91ed1ed8ed6b22aeebfcae8b`，`rpm -V terra-gamescope` 返回 `0`。源码分支与程序集调用属于代码证据，不冒充真实拖牌事件抓取。

### 根因判断

代码证据与用户观察相符：触点坐标与游戏读取的鼠标坐标未统一。触屏能够选中卡片，卡片每帧位置却仍来自旧鼠标位置，出牌和取消区域判定也依赖该位置。左上角是旧位置的一种表现，不能据此断言所有运动事件都被重写为 `(0,0)`。光标是否显示是独立的显示状态，隐藏光标不会自动替换游戏的坐标来源。

### 修复方向与本轮改动

建议针对该游戏，在触屏期间同步首个有效触点的绝对坐标到游戏使用的鼠标位置，或由游戏拖牌、出牌和取消判定统一读取触点；光标隐藏可独立保留。实现需要覆盖按下、移动、抬起、取消、焦点丢失及多指，避免重复合成点击。

容器本轮仅保存取证脚本、Python 分析依赖和结果，未修改输入模式、游戏/模组、后端源码或系统配置。仓库仅追加维护记录，保留此前未提交文档内容；按用户限定当前环境的要求，未修改 Dockerfile、构建脚本或固定镜像输入。

### 实测结果

已核实实际显示链路为 Anland → gamescope → Xwayland → Godot X11，并从安装中的游戏程序集确认鼠标取值到卡片目标位置调用。调查期间游戏和 gamescope PID、启动时间不变。详细证据位于 `~/.cache/sts2-touch-investigation/run-20261210-215014/`，其中 `findings.md` 为完整记录，`game-input.il.txt` / `cancel-mod-input.il.txt` 为 IL，`python-tools-provenance.json` 保存分析依赖版本和 SHA-256。

### 仍未验证的部分

未采集同一次真实拖牌的触点与 Godot 内部鼠标坐标时间序列；Godot 触屏模拟鼠标设置及其他模组是否影响事件转换仍未确定。尚未实施修复或完成修复后的战斗拖牌、松手、多指、取消和焦点切换验收；没有用无效的 uinput 注入宣称通过。未重建镜像，未 commit / push。

## 2026-12-11 MangoHud presets 运行时接线修复

### 现象与取证

用户发现当前 MangoHud 显示效果没有按照 `scripts/armada/mangohud/presets.conf`。仓库文件与容器内 `/usr/share/mangohud/presets.conf` 字节一致，SHA-256 均为 `f09812c910ee866e446cb9091128594932cd1dcb8ee3a24dcf028b53d1153095`。旧版 `/usr/share/gamescope-session-plus/gamescope-session-plus`（修复前 SHA-256 `21e3df0adf1bb181217be59f9141ea0bed838951596363874d2161a4b344d39a`）只导出 `MANGOHUD_CONFIGFILE`，没有 `MANGOHUD_PRESETSFILE`，也没有把 `--mangoapp` 接入 gamescope；当时运行的 mangoapp 环境只有 `/tmp/mangohud.*` 配置文件。

### 根因与修复

镜像实例中的 session 脚本未包含仓库已经具备的 MangoHud 接线。Steam 写入的 `preset=N` 没有指向仓库 presets 文件，因此使用了内置 preset。

- 容器：备份旧脚本后，根据当前发行版脚本的真实锚点写入 `MANGOHUD_PRESETSFILE`、`MANGOAPP_OPTION`、`--mangoapp` 和避免重复 mangoapp 的条件。目标脚本 SHA-256 为 `e55a8ab13f02c0b5fb275ac6be96940f6a035a9c64ed096c09241b148dd42242`。
- 仓库：`scripts/armada/mangohud/gamescope-session-mangoapp.patch`、`presets.conf` 和 Dockerfile 已含对应持久化输入；本轮没有修改它们。当前发行版脚本缺少 patch 第二个 hunk 所需的上游上下文，不能直接把此次手工应用失败当作仓库构建已经通过的证据。
- 补丁第一次因遗漏 `-p1` 未应用；第二次发生部分 hunk 失败，已恢复原始备份并清除 `.rej`，最终通过精确锚点完整写入。原始备份、应用脚本与 JSON 记录位于 `~/.cache/mangohud-runtime-fix-20261210/`。

### 权限事故与恢复后的实测

本轮替换系统脚本时使用 `cp --preserve=mode,ownership,timestamps`，把 Python 临时文件的 `0644` 权限复制到了目标文件。这是助手引入的事故：用户重启后 journal 明确报告 `203/EXEC Permission denied`，游戏会话无法执行。已用 `chown root:root` 和 `chmod 0755` 修复，清除失败状态后启动原失败服务。以后替换可执行系统脚本应明确指定 `install -m 0755`，并检查属主、权限与执行能力。

恢复后多次采样均为 `active/running`、MainPID `64755`、`NRestarts=0`。目标脚本为 `root:root 0755`，`bash -n` 返回 `0`，无 `.rej`；gamescope PID `64929` 参数包含 `--mangoapp`，mangoapp PID `64983` 环境确认有 `MANGOHUD_PRESETSFILE=/usr/share/mangohud/presets.conf` 和 `MANGOHUD_CONFIGFILE=/tmp/mangohud.Dou7IrBv`，临时配置为 `preset=3`。这证明会话进程与 presets 环境接线已恢复；截图无 OCR 文本不能证明 HUD 外观正确。

### 仍未验证的部分

尚未逐级验收 Steam 性能叠加等级 `1–4` 的实际外观，也尚未取得用户对屏幕恢复后的视觉确认。收尾及本轮补查的 `gamescopectl backend_info` 均报告 `Is Visible: true`、`Is Paused: true`、`Total Presents Queued/Completed: 0/0`。已尝试将现有 Android Anland Activity 调至前台、唤醒并收起系统遮罩，但 UI 层次仍只暴露系统通知／快速设置容器，后端暂停未解除；详细证据见下节补测。`IsPaused()` 也可能因显示休眠请求或 consumer 缓冲区未就绪返回 `true`，不能单凭该值断言 Activity 已暂停。本轮只能确认会话进程与控制链路恢复，不能声称 Android 端正在出图。未重建完整 RootFS／Podman 镜像，不能把当前容器脚本修复称为镜像重建验证。未 commit、未 push。

## 2026-12-11 Slay the Spire 2 按焦点切换触屏模式：接入与实测

### 修复与配置

容器内 `/home/Gold/.local/bin/sts2-touch-launch` 为 `Gold:Gold 0755`，SHA-256 `d4cc907696269c4a9eb386666978a4193be01a04bb99c8b53f0d11e19fa3163b`。包装器每 `0.1` 秒读取 `:0` 根窗口的 `GAMESCOPE_FOCUSED_APP`：AppID `2868840` 持续聚焦至少 `0.08` 秒时设置模式 `1`，失焦设为 `4`。控制调用以 `execute(...)` 与 `command_executed()` 协议回执判定成功；还包含单实例锁、信号转发、异常恢复和 `--watch-pid` 附加模式。此前已验证退出码 `0/1/17` 的传递。

通过 Steam CEF `SteamClient.Apps.SetAppLaunchOptions` 接入包装器，实时 `appDetailsStore.GetAppDetails(2868840).strLaunchOptions` 与磁盘 `localconfig.vdf` 均读回：

```text
mangohud /home/Gold/.local/bin/sts2-touch-launch /usr/libexec/armada/armada-game-launch %command% --rendering-driver vulkan
```

`GetLaunchOptionsForApp()` 实际返回启动方式列表，不能用于回读用户启动参数；此前摘要对此接口的描述已纠正。分辨率仍为 `1600x720`，保留现有 mangohud、armada-game-launch、box64 与 Vulkan 参数。

### 真实 Steam 启动、焦点往返与退出实测

- 现有 Steam 接收 `-applaunch 2868840`，请求返回 `0`。实际启动包装器 PID `74856`，其子进程 PID `74861` 继续运行原 armada／Steam reaper 链，游戏 PID `74876`，环境 `SteamAppId=2868840`、`DISPLAY=:1`。本轮没有重启 Steam、gamescope 或 SDDM。
- `11:59:25` 包装器先设置模式 `4` 并取得协议回执；`11:59:32` 读到游戏焦点后设置模式 `1` 并取得回执。游戏加载 `21` 个模组，记录主菜单耗时 `277,316ms`，Common `823` 项预载完成耗时 `9,732ms`；完成后继续存活直到本轮主动请求关闭。
- `12:19:57` 通过 Steam 真实 MenuStore 打开主菜单，根属性变为 `GAMESCOPE_FOCUSED_APP=769`，包装器立即设置模式 `4` 且收到执行回执。`12:19:59` 关闭侧栏返回游戏，根属性回到 `2868840`，模式 `1` 再获执行回执。每个阶段均连续采样四次。此前 `steam://open/main` 和 XTest `Ctrl+1` 没有造成焦点变化，不将它们记为通过。
- `12:21:04` 向经过 PID 与 WM_CLASS 校验的游戏 X11 窗口发送 `WM_DELETE_WINDOW` 正常关闭请求；`12:21:07` 焦点已回到 Steam，包装器设置模式 `4` 并确认。`12:21:21` 游戏／子进程退出后，包装器再次确认模式 `4`，记录 `stopped`、`restored=true`、`signal=0`。后续采样游戏与包装器均无残留，Steam 焦点为 `769`，user unit 仍为 `active`、`NRestarts=0`。退出日志仍有 Godot RID／资源泄漏警告，不能据此声称零错误退出或已获取游戏退出码。

修改前 localconfig 备份、启动项读回和过程证据位于 `~/.cache/sts2-touch-investigation/run-20261210-215014/`；其中 `launch-wrapper-verification-20261211-1150/` 包含采样、`focus-roundtrip.json` 与 `exit-result.json`。实时包装器日志为 `~/.local/state/sts2-touch/events.jsonl`。

### 补测：快速访问面板、游戏强制终止与 Android 显示状态

- `12:30:32` 再次通过现有 Steam 启动测试游戏，包装器 PID `87037`、子进程 `87052`、游戏 `87059`；`12:30:39` 游戏获得焦点后模式 `1` 获得协议回执。本次只覆盖启动期的焦点与清理路径，没有等待或操作战斗存档。
- `12:31:37` 调用真实 `MenuStore.OpenQuickAccessMenu()`，读回 `sideMenu=2`，四次连续采样均为 `GAMESCOPE_FOCUSED_APP=769`；包装器于 `12:31:37.399` 设置模式 `4` 并确认。`12:31:38` 关闭侧栏并返回运行游戏，四次采样恢复 `2868840`；`12:31:38.843` 模式 `1` 再获确认。证据为 `quick-access-roundtrip.json`。
- `12:32:08.604` 校验测试游戏 PID、UID `1001`、进程名 `SlayTheSpire2` 和 `SteamAppId=2868840` 后，使用 pidfd 仅向该游戏进程发送 `SIGKILL`。`12:32:09.135` 焦点回到 Steam，模式 `4` 获得回执；`12:32:09.246` 包装器在 `finally` 再次恢复模式 `4` 并记录 `restored=true`、`signal=0`。从发信号到包装器完成恢复约 `0.65` 秒，随后五次采样游戏和包装器均不存在。此处 `signal=0` 是包装器自身未收到信号，不是游戏退出码。证据为 `forced-game-exit.json`；结果只覆盖游戏被强杀而包装器仍能执行清理的情形。
- Android 初始 UI 为 Operit 加系统通知遮罩；请求将已有 `com.anland.consumer/MainActivity` 调至前台后，顶层应用名称已变为 consumer，但完整 UI 层次仍只暴露 `com.android.systemui` 的 backdrop、notification_panel 和 quick_settings_container。随后 `KEYCODE_WAKEUP`、返回键与一次向上收起手势均没有改变该层次；没有输入系统认证信息。后端前后仍为 `Is Visible: true / Is Paused: true / Presents 0/0`，gamescope PID `64929`、会话 MainPID `64755` 与 `NRestarts=0` 保持不变。本轮未重启图形会话或 Android consumer。
- 对照 `anland/producers/gamescope/anland_backend/AnlandBackend.cpp:741`，`IsPaused()` 在显示休眠请求、session／target 不可用、`s_pending` 或 consumer 布局未就绪时均可能返回 `true`。未取得正在运行进程的具体分支证据，不能把暂停状态直接归因于 Activity 或锁屏。当前模型不能查看截图内容，无法据截图验收屏幕、HUD 或触摸行为。UI 取证和后端输出分别保存在 `android-ui-observations.json`、`android-foreground-check.json`。

### 仓库与仍未验证的部分

本轮遵守此前“只改当前环境”的范围；builder 仓库只更新本维护文档，Dockerfile、构建脚本和固定镜像输入未改变。包装器及 Steam localconfig 已在当前容器中持久保存，但没有写入镜像，重建到新用户目录后不会自动获得此启动项。未重建镜像，未 commit、未 push。

用户此前已确认固定模式 `1` 能拖牌；本轮自动切换后的真实战斗拖牌、松手／取消区域、多指和设备端触屏反馈仍待验收。已实测 Steam 主菜单与快速访问面板的焦点往返、正常关闭请求和单独强杀游戏进程后的模式恢复。其他覆盖层、图形会话中断、Steam 对整条启动链的强制终止，以及包装器自身被 `SIGKILL` 的情形尚未覆盖；包装器被 `SIGKILL` 时无法执行 Python `finally`，不能承诺自动恢复。Android 后端暂停仍未解除，实际出图与 HUD `1–4` 外观需在显示恢复后验收。

## 2026-12-11 gamescope-session 构建期权限加固

### 事故依据与仓库修复

此前替换会话脚本时，`cp --preserve=mode,ownership,timestamps` 将临时文件的 `0644` 权限带入系统目标，导致下一次启动报 `203/EXEC Permission denied`。运行容器中的恢复已经完成；本轮按用户要求将权限约束固化到 builder，避免镜像构建留下同类不可执行文件。

`ArmadaOS.Dockerfile` 应用 `gamescope-session-mangoapp.patch` 后，先执行 `chown 0:0`、`chmod 0755`，再断言 `stat -c '%u:%g:%a'` 精确等于 `0:0:755`，并用 `test -x` 检查执行权限。保留原有 `bash -n` 和两条 MangoHud 特征检查，任一步失败即由现有 RUN 的 `set -eux` 中止构建。Dockerfile 共新增 6 行，注释放在 RUN 之前，没有引入续行链内注释。

### 实测结果与容器状态

- 从修改前的 HEAD 与修改后的 Dockerfile 分别提取对应 RUN 块，两者的 `bash -n` 和 `shellcheck -S error -s sh` 均返回 `0`；`git diff --check` 通过。
- 在 `~/.cache/gamescope-session-permissions-20261211/` 创建真实会话脚本的隔离副本，直接提取 Dockerfile 中的权限归一化、断言和内容检查命令执行，只替换目标路径。`root:root 0644` 时，元数据断言、`test -x` 和断言后的完整检查链均返回 `1`。
- 隔离副本为 `Gold:Gold 0755` 时，元数据断言与完整检查链均返回 `1`；单独的 `test -x` 返回 `0`，证明执行权限检查不能替代属主校验。
- 将副本设为错误属主及 `0644` 后，完整归一化与检查链返回 `0`，最终元数据为 `0:0:755`；第二次执行仍返回 `0`。副本 SHA-256 始终为 `e55a8ab13f02c0b5fb275ac6be96940f6a035a9c64ed096c09241b148dd42242`，证明这些命令没有改写脚本内容。8 个正反例均符合预期，包含 5 个应失败且实际返回 `1` 的反例。
- 本轮没有写入运行中的系统脚本，也没有重启图形服务。前后核对脚本哈希与 `root:root 0755` 元数据完全一致；user unit 仍为 `active/running`、MainPID `64755`、`NRestarts=0`，gamescope PID `64929`、mangoapp PID `64983` 保持不变。证据包含 `before.json`、`result.json`、`after-runtime.json`、提取的 RUN 块、验证脚本及各用例日志。

### 仍未验证的部分

本轮实际执行的是新增权限归一化与检查命令，没有重新应用 MangoHud 补丁或执行完整 RootFS／Podman 镜像构建，因此不据此声称上游补丁上下文或完整镜像构建已通过。没有用测试副本启动真实游戏会话，Android 显示暂停与 HUD 外观、真实触屏验收的既有未完成项保持待验收状态。仓库仅修改 `ArmadaOS.Dockerfile` 与本维护文档，未 commit、未 push。

## 2026-12-11 桌面容器自检：权限漏检与安全替换

### 现象、取证与根因

用户要求把桌面“同步上游修复”入口也补上权限处理。实际入口是 `~/Desktop/armada-container-setup.desktop`，执行 `/usr/local/bin/armada-container-setup-gui`，主脚本及 GUI 源码位于 `scripts/armada/container-setup/`，安装副本最初与仓库逐字节一致。

旧 `same_as_template()` 只做内容 diff；隔离副本内容相同、权限为 `0644` 时仍返回 `0`，因此会跳过权限修复。现场 `/usr/libexec/armada/gamescope-startup-wait` 为 `root:root 0644`，内容与缓存仓库渲染结果一致；主 gamescope 会话脚本已经是 `root:root 0755`。这些是权限漏检证据，不据此声称当前图形会话发生了新的启动故障。

### 仓库与容器修复

- 主脚本对 `session-control`、`gamescope-startup` 同时检查内容与 `root:root 0755`，对 `box64-config`、`box64-binfmt-conf` 同时检查内容与 `root:root 0644`。模板完整渲染、可执行脚本通过 `bash -n` 后，才以明确的 `install -o 0 -g 0 -m ...` 安装到目标同目录临时文件；检查内容和元数据后再替换目标，提前失败保留原文件。
- 新增 `gamescope-session-permissions` 条目，检查 `/usr/share/gamescope-session-plus/gamescope-session-plus` 的属主、权限和可执行性；修复只使用 `chown/chmod`，保留当前脚本与 MangoHud 接线。缺失目标或符号链接返回失败，不自动创建／跟随。GUI 确认提示和组件 README 已更新。
- 当前容器备份原有两个入口脚本后，使用同目录暂存、明确设置 `root:root 0755`、语法和哈希校验再替换。桌面图标不变，现已调用更新后的入口。原脚本备份为 `~/.cache/container-setup-permissions-20261211/backup-armada-container-setup{,-gui}`。

### 实测结果

- 修改前后主脚本、GUI 的 `bash -n` 和 `shellcheck -S error` 均通过。新增 `tests/test_armada_container_setup.py`，以 root 在隔离目录执行 16 项测试，全部通过且无跳过，耗时约 `0.98` 秒。覆盖同内容坏权限／坏属主、脚本与配置不同权限、渲染／安装／内容校验／替换失败保留原文件、符号链接与缺失文件拒绝、仅修元数据及实际 runner 的 `todo → fixed → ok` 状态。
- `13:46:56` 在真实环境只检查 5 个相关项，返回 `4`，仅 `gamescope-startup` 为 `todo`。`13:49:05` 使用已安装入口执行 `--no-sync --only gamescope-startup,gamescope-session-permissions --json`，返回 `0`，结果为前者 `fixed`、后者 `ok`。`13:49:43` 对 5 项再次执行，全部 `ok`，没有重复修复。
- `gamescope-startup-wait` 已从 `0:0:644` 恢复为 `0:0:755`，SHA-256 保持 `893dfec699f2bf7d647e8a641f14d16a6d33318faff1c6c9959d32ce6badfb34`。主会话脚本仍为 `0:0:755`、SHA-256 `e55a8ab13f02c0b5fb275ac6be96940f6a035a9c64ed096c09241b148dd42242`；session-control、box64 配置和 binfmt 文件内容未改。user unit 前后均为 `active/running`、MainPID `64755`、`NRestarts=0`，gamescope PID `64929`、mangoapp PID `64983` 不变；没有重启图形服务。

原始状态、部署记录、测试日志、检查／修复 JSON 与收尾状态保存在 `~/.cache/container-setup-permissions-20261211/`，分别见 `before-runtime.json`、`deployment.json`、`regression-tests.log`、`runtime-check-before.json`、`runtime-fix.json`、`runtime-repeat.json`、`after-runtime.json`。

### 仍未验证的部分

本轮通过桌面入口实际调用的已安装 CLI 验证修复，没有打开 GUI 密码框或完整运行所有安装项，也未重新测试联网同步和镜像构建；联网同步实现没有修改。未重启会话验收下次完整启动。Android 显示暂停、HUD 外观及真实触屏的既有待验收项仍未解决。仓库改动未 commit、未 push，远端仓库及其他容器尚未获得本轮修复。

## 2026-12-11 用户 Turnip 下载目录未显示与选择不生效

用户已将 DD-Turnip 下载至 `~/.local/share/armada/turnip/droiddeck-turnip/`，但找不到使用入口。现场只有 `libvulkan_freedreno.so`（10043496 字节）与 `meta.json`，这是启动器支持的目录布局：选择用户驱动时由启动器生成绝对路径 ICD，不要求下载包自带 ICD。元数据名称为 `DD-Turnip v1.4.0`，Mesa `27.0.0-devel`、commit `f53fafe8992bc5b7fc2d46e25465bded27ae39ba`；库为 aarch64/glibc ELF，SHA-256 为 `799ad47a2a7465bb7aae77ed31fcb7a5118bea357e831fd7f3b2a859081c66eb`，与元数据相符。

根因有两处，均已复现：

- Freedom Control 的 `armada_control/tweaks.py` 将 `USER_HOME` 写死为 `/var/home/armada`。直接以 Gold 家目录调用驱动枚举得到 4 项，而通过正在运行的 Decky 插件 `get_config` 只得到 Stable、Devel、WinNative 3 项。Decky 服务已经设置 `DECKY_USER_HOME=/home/Gold`，但这个模块没有使用它。
- Anland 会话给 Steam 继承 `VK_DRIVER_FILES=/usr/share/vulkan/icd.d/freedreno_icd.aarch64.json`。旧 `apply_turnip()` 发现任一 Vulkan 驱动变量就直接返回；独立调用真实已安装函数，设置 `turnipDriver=user:droiddeck-turnip` 后仍保留系统 ICD，清除继承变量才生成用户 ICD。这会使面板选择在当前会话中失效。

仓库新增 `scripts/armada/configure/patch-armada-turnip-selection.py`，并在 Dockerfile 的 Decky 用户配置后执行。补丁让驱动枚举使用 `DECKY_USER_HOME`，未提供时保留上游家目录回退；游戏选择可覆盖继承的上述单一系统 ICD。游戏设置 `env` 中显式提供 `VK_DRIVER_FILES`／`VK_ICD_FILENAMES` 时保持其优先级，继承的非系统驱动路径（含空值）也保持原值。无选择、Stable、缺失或无效驱动仍保留默认路径。补丁先在内存验证两个文件的全部锚点与 Python 语法，再写入；完整标记保证幂等，缺失／重复锚点或残缺补丁直接返回非零。组件 README 已登记新补丁。

容器侧备份了 `/usr/share/decky-plugins/armada-control/py_modules/armada_control/tweaks.py`、`~/homebrew/plugins/armada-control/py_modules/armada_control/tweaks.py` 与 `/usr/libexec/armada/armada-game-launch`。用同目录暂存、语法校验、原属主／权限与哈希校验后原子替换。仅通过 Decky 的 `utilities/enable_plugin` 重新加载 Freedom Control，让 Python 模块读到新路径；Steam、Decky 主服务与 gamescope 会话未重启。重新加载后的真实 `get_config` 已返回第 4 项 `user:droiddeck-turnip / DD-Turnip v1.4.0`。

使用入口：Steam 快速访问菜单 → Decky → Freedom Control → 兼容性 → 选择具体游戏或默认设置 → 高级设置 → 驱动 → Turnip → `DD-Turnip v1.4.0`。该项通过现有设置保存流程应用于下次游戏启动；本轮未修改用户的全局／单游戏驱动选择。用户驱动库仅为 ARM64，x86 原生 Vulkan 仍使用启动器附带的 guest stock manifests，不会凭该下载包获得 x86 版 DD-Turnip。

实测与限制：

- 新增 `tests/test_armada_turnip_selection.py`，12 项测试全部通过（约 0.19 秒），覆盖家目录来源、覆盖优先级、默认回退、幂等、符号链接拒绝、锚点／语法反例不写入；CLI 缺失锚点反例返回 `1`。新增 Dockerfile RUN 块的 `bash -n`、`shellcheck -S error -s sh` 与 `git diff --check` 均通过。
- 不能把最初 `vulkaninfo --summary` 的 `ERROR_INITIALIZATION_FAILED` 当作驱动完全不可用。独立原生 Vulkan 探针启用普通实例时，系统驱动（Mesa `git-b9d81a5d5d`）与 DD-Turnip（Mesa `git-f53fafe899`）均识别 Adreno 750、创建设备／队列、提交 GPU buffer fill、等待 fence、读回 1024 个 word，全部匹配 `0x1234abcd`，返回 `0`。同一探针额外启用 `VK_KHR_display` 时，DD-Turnip 的枚举返回 `-3`，与 vulkaninfo 的 `I can't KHR_display` 一致；这是这个扩展路径的限制。
- 用修改后的已安装启动器函数，从继承系统 ICD 的环境生成用户 ICD，再启动上述 GPU 探针，实际返回 Mesa `git-f53fafe899` 且读回通过，验证了用户驱动选择与实际加载链路。
- 收尾 `plugin_loader.service` MainPID `385`、会话 MainPID `64755` 与修改前一致，均 `active`、`NRestarts=0`。

原文件备份、`before-files.json`、`deployment.json`、插件前后 RPC、12 项测试日志、原生探针源码／二进制及各次 GPU 日志保存在 `~/.cache/turnip-use-investigation-20261211/`。

仍未验证：未在设备屏幕实际点选下拉框或启动完整游戏验收 WSI／出图／稳定性和性能；GPU buffer 回读不代表图形呈现通过。此前 Android 后端暂停、HUD 外观和真实触屏仍待处理。本轮未重建镜像、未 commit、未 push；仓库中的构建接线尚未经过完整镜像构建验证。

## 2026-12-11 四仓库对比与构建输入同步

### 范围与现场

对比当前 `~/Droidspaces-rootfs-KDE-builder`（HEAD `970284a`）与以下三个参考工作副本：

| 参考仓库 | HEAD | 对比用途 |
| --- | --- | --- |
| `~/Droidspaces-rootfs-KDE-builder-main` | `7fe428b` | 通用构建入口、发行版模板和文档 |
| `~/armadaos-freedom` | `2605ebca` | 系统运行脚本、Decky Loader 和设备服务变化 |
| `~/freedom-control` | `c3fdb0f` | Control v2 插件后续变更 |

三个参考工作副本均与已抓取的 `origin/main` 一致，开始与收尾均无未提交改动。当前构建仓库已有 9 项未提交修改／新增，包含前几轮权限和 Turnip 修复；本轮保留这些修改，没有直接用参考仓库覆盖目录。运行环境复核为 Gold UID/GID `1001:1001`、hostname `ArmadaOS`、Fedora 44，`/run/systemd/container=droidspaces`。之前记录中的 `ID=armada` 不再符合本次现场，当前 `/etc/os-release` 为 `ID=fedora`。

事实纠正：Fedora 43 使用通用 `Fedora.Dockerfile` 和版本参数，并非缺少 Dockerfile。本轮采纳的是上游将 Fedora 43 移出默认 all-wayland 矩阵的支持范围调整，单独指定的 `Fedora-43` 构建目标仍然保留。

### 已采纳的通用构建变更

从 builder-main 的共同基线 `0bdbe2f` 至 `7fe428b` 导出两个提交（`5d2e665`、`7fe428b`）的差异，`git apply --check` 通过后应用，涉及 15 个文件。

- 工作流和 native／QEMU 两个命令行构建入口对 `Arch + kde` 强制选择 `anland-wayland`，避免从不受支持的 X11 组合进入后续校验。
- `desktop_wayland_targets_json()` 默认列表移除 Fedora 43，同步发布工作流描述和文档；没有删除 Fedora 43 独立目标。
- Ubuntu 26 的 APT 源组件初始化改为显式 `if/elif`，deb822 的 `Components:` 整行替换为 `main restricted universe multiverse`，保留传统 sources.list 回退，移除失效的音频注释代码。
- 中文／英文使用文档去掉已废弃的 `-t false` 参数。
- 对齐本分支实际内容：发行版目标数为 9，英文 Targets 补列 ArmadaOS；Armada Compat 文案从 v0.0.1 改为当前固定的 ds v0.0.2。

本分支的 ArmadaOS 目标支持、构建打包的目标参数及 TUI 下载回退等既有差异继续保留。上游补丁的非 README 文件通过反向 `git apply --check` 复核；两份 README 另外包含本分支的目标数／版本修正。

### Decky 基础镜像漂移风险与修复

`ArmadaOS.Dockerfile` 基础镜像仍使用滚动的 `ghcr.io/armadaos-freedom/armadaos-freedom:testing`。原固定输入只覆盖 9 个 runtime 文件，未包含 `/usr/lib/decky-loader/armada-decky-sync`。Freedom 新版同步脚本需要先从 OS 更新目标决定 stable／preview 通道，而 Droidspaces 镜像已移除 bootc／rpm-ostree／ostree。现场以真实 update-lib 调用 `armada_update_target "$(armada_booted_ref)"`，返回 `RC=1`、目标为空。新版脚本在通道不可得且无已装 Loader 时返回 75 重试；因此后续重建拉到新版基础镜像时，首次启动可能没有可用 Loader。该风险由源码路径和现场通道查询共同支持，本轮没有在完整新版基础镜像上重现首启失败。

另一个未来带入的文件是 vendor drop-in `50-armada-decky-channel.conf`：它增加 `armada-decky-sync --loader-start`，并将 `/var/home/armada/homebrew/services` 设为 `ReadOnlyPaths`，与本镜像的可选构建账号不一致。当前运行容器没有这个通道 drop-in，Loader 仍按单 bundle 路径正常工作。

仓库修复：

1. 从原 runtime 的同一不可变来源 Freedom `06d4485ca6470c15eedc0becd9bb14fb3a7e7062` 固定无通道版 `armada-decky-sync`（101 行、0755），runtime 由 9 个文件增为 10 个文件。原 9 个文件逐字节未变；Control 仍固定 44 个文件、Compat 仍为 32 个。
2. `install-pinned-armada.py` 仅为 `usr/lib/decky-loader/armada-decky-sync` 增加精确目的路径白名单，拒绝同目录其他脚本或 `.bak` 变体。构建期固定输入安装顺序不变，先覆盖基础镜像脚本，再由现有 Decky 适配器设置用户路径。
3. `configure-armada-decky.py` 幂等创建 `/etc/systemd/system/plugin_loader.service.d/50-armada-decky-channel.conf -> /dev/null`，利用 systemd 的 `/etc` 优先级屏蔽对应 vendor 通道配置，保留其他 drop-in。原 Loader ELF 架构检查、匹配基础镜像版本的 ARM64 资源下载和构建用户名适配继续生效。
4. runtime ZIP 按原规则重建：排序文件名、1980-01-01 时间戳、普通文件模式、DEFLATE、无目录条目。archive SHA-256 为 `7f782dd7fc68d50c588e0603904adbefee10ec6e5e20c5f0627a9a498bfc33e5`；重新打包得到相同字节。新增脚本本身 SHA-256 为 `b673d96ca615eed1104c9c40a1b5fcbc3e3a701c21e9129cf91ade1e83fe0674`。

容器侧以只读方式验证：固定脚本应用 Gold 用户／家目录两行适配后，与实际已安装脚本逐字节一致。未向当前系统覆盖 runtime、重跑同步或重启图形会话；该容器本来就没有新版通道脚本／drop-in，因而本轮处理的是未来镜像构建风险。当前 Loader bundle 与 Gold homebrew 版本均为 `v3.3.1-pre1`，无 preview 子 bundle。参考上游目前分别固定 stable `v3.3.1`、preview `v3.3.1-pre1`；本轮没有将 live Loader 切换通道或升级。

### 暂不采纳的变化

- Freedom Control 的热管理 API 与 Y700 `lenovo-tb323fu` 的 ExtremeThermalBoost 依赖 `org.armada.Power`／armada-powerd。现场 `armada-powerd.service` 为 `masked`，设备识别为 `ARMADA_DEVICE_ID=unknown`，不满足该设备功能的使用条件，保持现有屏蔽。
- 上游 `freqLimits`、GPU MHz 与 CPU policy 上限体系具有通用价值，不能全部归类为 Y700 专属；但它们同时涉及前后端配置契约与功耗守护进程，本轮不整体替换已经验证的 Control 固定包。后续如做 Droidspaces 频率显示，应单独验证本机 sysfs 读取和 Android 权限／控制边界。
- runtime `armada_perf.py` 对 big 档优先使用 `ARMADA_MIDDLE_CORES`，现场 device-env 未输出该变量，现有 big／little／prime 核列表也为空；在本机属于惰性变化，本轮不更换对应固定文件。
- OS 级 bootc／OSTree 更新与 Decky 双通道管理、Y700 专属 Steam 分辨率及设备热管理配置不直接迁入容器构建。

### 实测结果与证据

- `python3 -B -m unittest discover -s tests -v` 发现 59 项：普通用户通过 43 项，16 项因真实 root 属主要求跳过；用 sudo 单独补跑这 16 项全部通过，共覆盖 59 项，无失败。新增两项 Decky 集成回归覆盖基础镜像同名脚本覆盖、0755、自定义账号，以及掩码在缺失／普通文件／其他符号链接／已掩码四种初态下的幂等处理。测试根目录均隔离在 `~/.cache`，没有启动服务。
- 直接执行工作流实际 setup shell：`Arch/kde/x11` 输出 `anland-wayland` 且 PulseAudio 为 none；单独 Fedora-43 和 ArmadaOS 各输出 1 项；all-wayland 输出 5 个发行版 × 8 个桌面 = 40 项，未出现 Fedora-43。native／QEMU 的实际后端条件块也都输出 `anland-wayland`。这验证了选项解析，不代表镜像构建完成。
- 在隔离目录执行 Ubuntu 源分支：deb822 布局正确规范 Components 且不触碰备用 sources.list；传统布局回退成功；无源文件时分支结束成功。未执行 apt-get update 或下载 Ubuntu 软件包。
- 5 个改动 shell 文件的 `bash -n`／`shellcheck -S error`、14 个相关 Python 文件的编译检查及 `git diff --check` 通过；工作流 setup、Ubuntu 源 RUN、固定输入安装 RUN、Decky 配置 RUN、Turnip RUN 和固定同步脚本共 6 份内容的 ShellCheck 也全部通过。部分按路径调用 ShellCheck 出现超时，改为标准输入同一内容后全部返回 0；没有通过修改待测代码规避错误。
- 收尾 Decky `plugin_loader.service` 为 `active/running`、MainPID `382`、`NRestarts=0`、`ReadOnlyPaths` 为空；`armada-decky-sync.service` 为 `active`、`Result=success`；游戏会话为 `active`、MainPID `551`、`NRestarts=0`。这些 PID 仅表示当前状态，不能与前几轮不同启动时刻的 PID 混为同一观察区间。

完整差异、16 个原文件备份、后来追加的测试文件备份、上游两提交补丁、回归日志、状态 JSON、矩阵输出与隔离验证脚本保存在 `~/.cache/armada-repository-review-20261211/`。关键文件为 `upstream-builder-two-commits.patch`、`regression-tests.log`、`root-permission-tests.log`、`static-checks.json`、`behavioral-validation.json`、`shellcheck-run-blocks.json`、`runtime-final-state.json`、`final-review.json`、`git-status-final.txt`。

### 仍未验证的部分

本轮完成四仓库对比、兼容调整与脚本层验收，没有执行完整 Podman／Docker RootFS 构建、没有部署新镜像或验收新版基础镜像的首次启动。`:testing` 仍是滚动基础标签，固定这个同步文件不能保证其余所有系统输入不漂移；未来 Loader 资源版本／网络下载、systemd 首启顺序及全桌面运行仍需镜像级验证。三个参考仓库保持原样，当前构建仓库未 commit、未 push。此前 Android 后端暂停、真实游戏出图／触摸和 HUD 外观验收仍待处理，本轮没有将这些项目标为完成。


## 2026-12-11 提交前代码审查与验证

用户明确要求审查全部待提交改动并创建本地提交。审查基线为 `970284a`，开始时暂存区为空，工作区包含 28 个修改文件与 3 个新增文件。按权限修复、用户 Turnip 选择、构建入口与 Decky 固定输入、维护记录四个主题组织提交；提交结果以本地 `git log` 和下述证据目录中的 `commits.json` 为准。

### 审查结论

- 已逐段核对全部代码差异、新增补丁和测试，并阅读真实 runtime／Control 固定包中的启动器、驱动枚举和同步脚本。权限修复在渲染、安装、内容校验、替换失败时保留目标；主会话脚本只调整元数据。Turnip 在用户环境设置之后应用，显式 Vulkan 环境覆盖和缺失驱动回退得以保留。
- 核对 Dockerfile 执行顺序：runtime／Control 固定输入先安装，之后执行 box64 适配，再配置 Decky 与 Turnip。上游新版 Decky 双通道布局仍在顶层保留 stable Loader 和版本文件，固定的单 bundle 同步脚本可以读取该布局；仅屏蔽同名通道 drop-in。
- runtime ZIP 的全部路径、逐文件校验和与归档校验和由安装器及回归测试验证；前轮记录的原 9 个成员不变、10 文件 ZIP 可复现和来源比对证据已复核。未发现本轮范围内需要阻止提交的新问题，未追加功能修改。

### 本轮实际验证

- 普通用户重跑全套：发现 59 项，43 项通过、16 项因需要 root 跳过，退出码 0；sudo 单独补跑权限测试 16 项全部通过、无跳过，退出码 0，覆盖全部 59 项。
- 从仓库的真实 runtime／Control bundle 在隔离目录重新安装，实际运行完整 `port-fex-to-box64.py` 后应用 Turnip 补丁，两步均成功；二次应用补丁内容、权限和 mtime 不变。对真实生成启动器的 `apply_turnip()` 运行 3 项优先级验证：继承系统 ICD 可替换、继承自定义 ICD 保留、游戏设置中显式系统 ICD 保留。box64 与 FEX 两层均保留。
- `git diff --check` 通过；已核对前轮 16 项行为验证和 shell／Python 静态检查。完整文件清单、root／普通用户测试日志、真实 bundle 集成日志及审查结果保存在 `~/.cache/armada-precommit-review-20261211/`。

### 仍未验证的部分

本轮是代码审查与本地提交，没有重新执行完整 Podman／Docker RootFS 构建、没有部署新镜像或操作真实游戏画面。新版基础镜像首启、Android 显示暂停、HUD 外观和真实触屏验收仍按前节保持待验证。未推送远端，未修改运行中的系统脚本或重启图形会话。

## 2026-12-11 修复 CI 中 FEX 子模块镜像限流

### 现象与取证

用户推送前轮四个提交后触发 Actions run `48787939282`，构建版本为 `main@82d20ab`，job `149993122827` 的第 3 步“构建根文件系统（ArmadaOS/kde）”于 `13:14:09Z` 以退出码 1 结束；上传与发布跳过。通过 `gh api` 下载完整日志，确认失败在 `ArmadaOS.Dockerfile:1895` 的 `EOF_FEX` 层（BuildKit `#146 [customizer 114/130]`）。

完整步骤日志第 3552、3557、3561 行等记录 Vulkan-Headers、fmt、jemalloc 等子模块经 `gh.monlor.com` 下载返回 HTTP 429；第 3591 行明确为 `Failed to clone 'External/Vulkan-Headers' a second time, aborting`。随后清理构建依赖属于 EXIT trap，不是首个错误。上述行号按本轮保存日志的实际换行计数；原始日志在 `~/.cache/armada-ci-48787939282/build-step-complete.log`。

### 根因与修复

- 已有 `build-fex.sh` 默认使用 `https://gh.monlor.com/https://github.com`。主仓库克隆提供直连回退，子模块更新却只有一次带镜像 URL 改写的调用；Git 内置二次克隆仍走同一镜像，429 后直接终止。该脚本在 `970284a..82d20ab` 之间没有变化，日志支持的直接原因是镜像限流，尚未进入 FEX 编译。
- 仓库：Dockerfile 在实际执行 FEX 构建的命令前设置 `FEX_MIRROR=https://github.com`，使镜像构建直接访问 GitHub。独立脚本保留手动构建的镜像默认值；子模块镜像失败后去除该 URL 改写，直连最多尝试 3 次，间隔 5、10 秒；成功子模块复用，全部失败则返回非零，阻止后续打补丁和编译。固定 FEX 提交 `95d69be58b697a72dadd7fe6c11faeba4eb402a0`、13 项白名单与递归浅克隆选项不变。
- 容器：备份原 `/usr/local/libexec/fex/build-fex.sh` 后原子替换为仓库修复版，核实内容逐字节一致、root:root、0755；SHA256 为 `9e0f8cce60fc68310f0164de5ceaa83806ae747dc765fce030a491ae4439a354`。仅更新构建辅助脚本，没有重新编译或替换 FEX 二进制。

### 本轮实际验证

- 新增 7 项下载回归测试：镜像成功、镜像 429 后直连、直接模式、瞬态失败后退避恢复、镜像／直连均失败时有限重试，以及 Dockerfile 实际命令向子进程传递直连变量、子进程失败后阻止下游执行；全部通过。
- 普通用户全套发现 66 项，50 项通过、16 项因需要 root 跳过，耗时 2.951 秒；sudo 补跑原权限测试 16 项全部通过，耗时 0.969 秒。
- 在隔离目录创建真实 Git 仓库和本地 HTTP 429 服务；镜像阶段实际收到 13 次 429 后，生产函数成功取回 13 个子模块和 1 个嵌套子模块，所有固定 gitlink 均吻合，预先存在克隆的 inode／mtime 不变。此项验证真实 Git 的回退机制，直连目标由测试专用 Git 配置映射到本地 fixture，不代表公网 GitHub 下载成功。安装版函数在完整 fixture 上再次运行返回 0。
- 经 GitHub API 核对固定 FEX 提交的 `.gitmodules` 和 gitlink，13 项白名单匹配，不包含大型测试二进制仓库。脚本与提取出的 `EOF_FEX` RUN 块均通过 `bash -n`、`shellcheck -S error`；新增测试编译检查和 `git diff --check` 通过。

证据和修复前备份保存在 `~/.cache/armada-ci-fex-fix-20261211/`，包括 `initial-checks.json`、`all-regression.stderr`、`root-permission-tests.log`、`real-git-recovery.json`、`real-git-recovery.log`、`updated-download-tests.log`、`container-install.log` 和 `final-validation.json`。

### 仍未验证的部分

本机实际直连 GitHub 下载固定 Vulkan-Headers 提交 `ee2ec5fd83dafce291024683b50dc89219333076` 时，首次克隆触发 15 秒低速限制（低于 1024 B/s），整个尝试于 35 秒超时；已停止本轮遗留下载子进程。公网 GitHub 下载未获通过证据，不能将隔离 fixture 成功视作 GitHub runner 实测。本轮未执行完整 Podman／Docker RootFS 构建，未重新运行 Actions 或部署新镜像；修复未 commit、未 push，需推送后由新 CI 验证完整 FEX／RootFS 构建。既有 Android 显示暂停、真实游戏出图／触摸、HUD 外观和新镜像首启验收仍待验证。

## 2026-12-11 FEX 下载修复本地提交

用户在修复交付后明确要求创建提交。提交前核对 4 个修改文件和 1 个新增测试文件的内容哈希，均与 `~/.cache/armada-ci-fex-fix-20261211/final-validation.json` 一致；暂存区原为空。Dockerfile 只替换 1 行 FEX 构建调用，脚本、测试与 FEX README 保持上轮已验证内容，本轮仅追加本条维护记录。

将上述 5 个文件归入一个本地修复提交；提交号、完整文件清单和提交后的工作区状态记录在同一证据目录的 `commit-result.json`，以 `git log` 为准。沿用上轮 66 项测试全部覆盖通过的证据，没有因创建提交重复运行测试。本轮未 push、未重新运行 Actions、未执行完整镜像构建；公网下载与镜像级验证的限制保持前节所述。

## 2026-12-13 上游更新后的 pinned inputs 复核（Control 推进，runtime 维持）

### 背景与取证

用户更新了 `~/armadaos-freedom` 与 `~/freedom-control`，要求整理构建容器仓库。核对基线：builder `main@3dce9ee` 干净且**没有** `.gitmodules`／submodule，pin 只由 `scripts/armada/pinned-inputs/*/lock.json` 表达；`~/armadaos-freedom` `main@db2875a1`（tag `20261212.db2875a`）、`~/freedom-control` `main@082e8e7` 均干净并与 origin 同步。原 pin：runtime `06d4485c`、control `b1bfe7ca`、compat `sjszero/armada-compat@f81a42bb`（本轮未变动）。

差分：`06d4485c..db2875a1` 共 95 个提交，`system_files` 25 个文件变化，其中属于 runtime bundle 的 10 个文件只有 2 个变化（`usr/lib/armada/armada_perf.py` +2、`usr/lib/decky-loader/armada-decky-sync` +155/−21）；`b1bfe7ca..082e8e7` 共 14 个提交，`decky/armada-control` 48 个文件变化。

### 先复现打包器，再改 bundle

仓库没有打包脚本，三套 bundle 是手工产物。本轮在 `~/.cache/builder-pin-refresh/repack.py` 写出可复现打包器（文件名排序、`1980-01-01` 时间戳、`(S_IFREG|mode)<<16`、`create_system=3`、deflate 级别 9、无目录条目）。先用它从**旧**提交 `06d4485c` 重打 runtime：10 个文件内容与 mode 全部一致，archive SHA256 与仓库现有 `7f782dd7…` 逐字节相同，证明打包器与既有产物等价；级别 6 得到 24 719 字节／`d94e7fc8…`，与现有 24 657 字节不同，说明级别 9 是既有约定。

### Control 推进

- 在 `082e8e7` 的干净导出树执行 `npm ci`（6 秒，224 个包）与 `npm run build`（freedom-control `0.4.3`，rollup 12.4 秒，rc=0），产物 `dist/index.js` 478 241 字节、`dist/index.js.map` 865 815 字节。
- 重打 control：44 个目标文件无增删，12 个变化（`dist/index.js`、`dist/index.js.map`、`main.py`、`package.json`、`py_modules/armada_control/config.py`、`power.py`、`steam.py`、`system.py`、`sleep_debug_hook.sh`、`py_modules/freedom_touch/daemon.py`、`haptics.py`、`input_adapter.py`）。`payload.zip` 440 307 → 467 327 字节，archive SHA256 `f3c84e6f…`；lock 的 `provenance.commit` 更新为 `082e8e7a561794b23a495b6c073c1ffcb13fa926`，`packageLockSha256` 由 `b47dc4f7…` 更新为 `18a8bddf…`。
- 幂等：再次运行打包器输出 `IDENTICAL`、changed=0。

### runtime 维持 `06d4485c` 的依据

上游新 `armada-decky-sync` 开头即 `PYTHONPATH=/usr/lib/armada python3 -m updates.decky_channel`，失败 `return 1`；channel 为空时跳过 `seed_loader`，在没有可用 `PluginLoader` 时 `exit 75`。而新文件 `updates/decky_channel.py`（不在 bundle 内）调用 `armada_os.update_target(timeout=10)`。在本容器实测当前基础镜像的 `armada_os` **没有 `update_target` 属性**（AttributeError），该路径必然失败，Decky 会被永久推迟播种。这与 `pinned-inputs/README.md` 已记录的设计一致（单 bundle 播种、不依赖 bootc/rpm-ostree、屏蔽 vendor channel drop-in），故 runtime pin 保持不动，只把差异记录在案；待基础镜像真正提供 OS 更新通道后再评估推进。`armada_perf.py` 的两行修正（`big` 预设优先取 `ARMADA_MIDDLE_CORES`）受 bundle 提交粒度限制无法单独取用，留待下次整体推进。

### 本轮实际验证

- `python3 -m unittest discover -s tests`：66 项，50 通过、16 项因需要 root 跳过，rc=0（非 root 运行）。
- 隔离根回放：三套 bundle 安装到 `~/.cache/armada-pin-refresh-20261213/replay-root`（86 个文件），完整执行 `port-fex-to-box64.py` 得到 19 条 `ok`、rc=0；第二次运行 rc=0 且内容不变（幂等）。回放版仅把 4 个绝对路径常量改指向隔离根，补丁逻辑未改。
- 产物级检查：`node --check` 通过打过补丁的 `dist/index.js`；`py_compile` 通过 `tweaks.py`、`config.py`、`main.py`。
- `git diff --check` 通过；本轮只改 `scripts/armada/pinned-inputs/control/{lock.json,payload.zip}` 与两份文档。

### 仍未验证的部分

- 未重建 RootFS／Podman 镜像，未部署新镜像；新版 Control v2 未装入运行中的容器，未在真实 Decky 界面验收。
- `configure-armada-decky.py` 的隔离回放未完成：它需要基础镜像自带的 `/usr/share/decky-loader/PluginLoader` 与 `.loader.version`，bundle 不含该二进制。因 runtime pin 未变动，该步沿用前轮结论。
- 16 项 root-only 测试本轮未复跑（容器内 `sudo` 需要密码，非交互不可用）。
- 未 commit、未 push（用户未要求）。

证据保存在 `~/.cache/armada-pin-refresh-20261213/`：`tests-user.log`、`install-bundles.log`、`port-fex-run1.log`、`port-fex-run2.log`、`node-check.log`、`pycompile.log`、`port-fex-replay.py` 与 `replay-root/`；打包器与旧包复现材料在 `~/.cache/builder-pin-refresh/`。

### 上游 Control 测试套件（082e8e7）

- `npm test` 的 node 原生测试段：196 项、190 通过、6 失败、0 跳过。6 项失败全部来自 `test/helpers/loadModule.ts` 的 import 白名单没有登记新增的 `src/components/GameMaintenance.tsx`，报错为 `Unexpected import in tabs/Compatibility.tsx: ../components/GameMaintenance`；该组件在旧 pin `b1bfe7ca` 中不存在，属上游测试夹具滞后。rollup 构建（包含该组件）本身 rc=0，产物可用。
- `npm test` 用 `&&` 串联，单元段失败后中断；单独补跑三个集成套件均 rc=0：`tests/i18n.test.mjs`（locale 一致性、翻译、优先级、插值、运行时标签）、`tests/tf_integration.test.mjs`（RPC 调用／封装与 Content 页渲染）、`tests/touch_integration.test.mjs`（前缀 RPC、共享变更队列、全局生命周期、页挂载、编辑器保存超出生命周期）。
- 结论：本次 pin 的软件门为“构建通过 + 190/196 单元 + 3 套集成通过”。6 项失败按上游测试夹具问题记录，未修改上游测试以免产生 fork 漂移。日志在 `~/.cache/armada-pin-refresh-20261213/control-npm-test.log` 与同目录的 `i18n.test.mjs.log`、`tf_integration.test.mjs.log`、`touch_integration.test.mjs.log`。

## 2026-12-13 Compat 回退到 ds v0.0.1

### 背景与取证

用户指示 compat 保持 v0.0.1-ds（`armada-compat-ds.zip`），理由是 v0.0.2 因为 armada 前缀砍掉了上游支持的 Proton 下载。GitHub API 元数据：tag `v0.0.1`，资产 `armada-compat-ds.zip` 442 512 字节，sha256 `f9b082982be5e3abd46ae56e6e4aad711bc1ab2106f4a11401fa07bdc402c26c`，下载后本地实测一致。与本地 `~/armada-compat` 逐文件比对：30 个条目中 28 个源文件与 **ds 分支提交 `679fc0baddd00a4c41cc7490b1d6326ce6cfed9a`** 逐字节相同（`dist/index.js` 是构建产物不在 git 中）；tag `v0.0.1` 指向 main 的 `eac9522`，其树只匹配 17/28，故 pin 记录 ds 提交。ZIP 内 `build-manifest.json` 为 `build_state: development`、`schema_version: 1`，**没有** `version`／`target` 字段，版本号只在 `package.json`（`0.0.1`）里。

### 改动

- `scripts/armada/pinned-inputs/compat/{payload.zip,lock.json}`：payload 由发布 ZIP 重建（`armada-compat/` 前缀替换为 `usr/share/decky-plugins/armada-compat/`），30 个文件；模式统一归一化为 0644——发布 ZIP 里 `build-manifest.json` 是 0600，与 v0.0.2 payload 全 0644 的惯例不一致，归一化后 `/usr/share` 下不会出现 0600 文件。archive SHA256 `93aa9b0f…`、439 430 字节（旧 445 797）。lock 记录 `version 0.0.1`、`releaseArchive armada-compat-ds.zip`、`releaseArchiveSha256 f9b08298…`、`commit 679fc0b…`、`branch ds`，`state` 说明按发布 ZIP 重建且未复跑上游门。
- `ArmadaOS.Dockerfile` 第 13 段：注释改为 v0.0.1；断言由 `("release", "0.0.2", "droidspaces")` 改为 `(schema_version, build_state, package.json version) == (1, "development", "0.0.1")`——v0.0.1 的 manifest 没有 version／target，原断言必然失败。
- `tests/test_armada_pinned_inputs.py`：文件数断言 `compat: 32` → `30`。
- `README.md`、`README_english.md`：Compat 版本号与 Release 链接改 v0.0.1。
- `scripts/armada/pinned-inputs/README.md`：表格 32 → 30、v0.0.2 → v0.0.1，并写明 v0.0.2 不收的原因（收窄上游 Proton 下载列表）。

### 本轮实际验证

- 下载 ZIP 的 SHA256 与 GitHub API 的 `digest` 一致。
- 发布 ZIP 自洽：`build-manifest.json` 里 29 条文件哈希与 ZIP 实际内容 29/29 匹配。
- 隔离根安装三套 bundle（runtime 10／control 44／compat 30）；安装结果与 manifest 逐文件核对 29/29 一致；`dist/index.js` 非空；新版 Dockerfile 断言在安装树上前提下通过。
- `port-fex-to-box64.py` 在新隔离根上完整回放：29 条 `ok`、rc=0；二次运行 rc=0 且幂等。
- `python3 -m unittest discover -s tests`：66 项，50 通过、16 项需 root 跳过，rc=0。

### 仍未验证的部分

- 未重建镜像、未部署；v0.0.1 与 v0.0.2 在真实 Decky 里的 Proton 下载列表差异没有运行验证（本轮依据是上游代码差异，未在容器内实测下载行为）。
- 上游 `scripts/verify_package.py` 只校验他们自己的 dev 包（`artifacts/armada-compat-dev.zip`），不适用于发布资产，因此未采用，改用上述自洽性校验。
- 未 commit、未 push。

### 死代码清理

`scripts/armada/configure/install-armada-compat.py`（v0.0.1 时期的直连 Release 抓取脚本，5 591 字节，sha256 `09f2d90772970c5174c0a3f80d75bf6e614865a245c100fac13f2f7322e3afe3`）在改用 `pinned-inputs` 后已无任何调用点——全仓库检索只命中本文件的历史记录文字。按用户指示删除；`ArmadaOS.Dockerfile`、`install-pinned-armada.py` 与测试均不依赖它，删除后 66 项测试仍全部通过，`scripts/armada/configure/` 的 `compileall` 返回 0。

## 2026-12-14 容器环境导出/导入工具

### 背景与取证

Droidspaces 容器的 rootfs 是 Android data 分区上的单个目录（`/dev/block/dm-51[/local/Droidspaces/Containers/ArmadaOS/rootfs]`），容器内没有任何宿主存储挂载，`/home`、`/etc` 也不是独立挂载点。因此重建／滚容器会丢掉全部手工整理的环境。用户要求做导出／导入工具，并先看 `~/armadaos-freedom` 有没有可借鉴的实现。

### 上游借鉴结论

`armadaos-freedom` 没有用户态导出／导入工具（它靠 bootc 切换镜像，`/var` 与 `/home` 天然保留）。可借鉴的是三套机制：`usr/lib/armada/updates/decky_transaction.py` 的 schema-1 清单、严格类型校验、临时文件 `os.replace` 加目录 `fsync`、分阶段日志；逐文件 SHA-256 流式校验；以及 `/var/lib/armada`（状态）与 `/etc/armada`（机器配置）的目录约定。工具按这些约定实现。

### 交付物

- `scripts/armada/container-state/armada-container-state.py`：`export`／`verify`／`import`／`inspect`／`profiles` 子命令。bundle 由 `manifest.json`（schema 1，记录来源、roots、排除项、每个条目的 type/mode/uid/gid/mtime/sha256，以及 payload 摘要与字节数）、`payload.tar.zst`、`SHA256SUMS` 组成。profile 为 `decky`／`config`／`local`／`systemd`／`user`，`default` 是合集；缓存、日志、`__pycache__`、git 对象、Steam `compatdata` 与 `steamapps` 默认排除。
- `scripts/armada/container-state/host-transfer.sh`：宿主侧 `list`／`pull`／`push`，在 rootfs 与 `/sdcard/Download/armada-container-state` 之间搬运 bundle（容器内没有宿主存储挂载，只能宿主侧搬运）；复制后放宽为 `a+rX`，便于容器内普通用户先 `verify`。
- `scripts/armada/container-state/README.md`：用法、bundle 格式、滚容器后的恢复流程与限制。
- `tests/test_armada_container_state.py`：12 项测试。

### 本轮实际验证

- 12 项新测试通过（导出／导入往返含 mode 与符号链接、重复导入幂等、默认与额外排除规则、`--dry-run` 不落盘、`--overwrite keep`、payload 篡改被发现、manifest 路径穿越与 payload 成员穿越被拒、schema 校验、profile 递归展开、空导出被拒）；全套 `unittest discover` 78 项，62 通过、16 项需 root 跳过。
- 真机全量导出：`default` profile 共 1949 条目（1753 文件 + 196 符号链接），267.9 MiB → 111.4 MiB zstd，耗时 9.3 秒；`verify` 1.95 秒通过。
- 宿主搬运：`host-transfer.sh pull` 将 bundle 复制到 `/sdcard/Download/armada-container-state/`，宿主侧 `payload.tar.zst` 的 SHA256 与 manifest 记录一致（`f013ad0a…`）；`push` 反向复制回 rootfs 成功。
- 期间修掉两个真实缺陷：manifest 曾记录 tar 流而非压缩文件的摘要与大小（导致 `verify` 必然失败）；默认排除 `**/tmp/**` 过宽，会把任何位于 `/tmp` 下的合法根一起排掉（由测试暴露）。

### 仍未验证的部分

- 尚未在真正重建的新容器里执行完整恢复；本轮只做了隔离根回放与同一容器内的导出／推送往返，首次真机恢复时 systemd 单元重载与 Decky 重新播种仍需人工确认。
- 工具不校验首启顺序、不重建镜像、不启停服务；Steam 库、`compatdata` 与着色器缓存有意排除。
- 未 commit、未 push。

### 桌面集成（同日追加）

- `scripts/armada/container-state/armada-container-state-gui.sh`：zenity 优先、kdialog 回退、konsole 兜底的图形包装，菜单四项（导出／恢复／校验／查看）；`--selftest` 与 `--choice=` 供自动化使用，不弹窗。
- `scripts/armada/container-state/armada-container-state.desktop`：装到 `/usr/share/applications` 与构建用户桌面，做法与 `armada-container-setup` 一致。
- `ArmadaOS.Dockerfile`：在容器自检段后新增 COPY／chmod／语法检查（`bash -n`、`sh -n`、`ast.parse`），并把 `armada-container-state` 加进桌面图标循环，同时把宿主搬运脚本装为 `/usr/local/bin/armada-container-state-host`。
- 恢复要写 `/etc` 与 `/usr/local`，而容器会话没有 polkit 认证代理（Dockerfile 里已有同样结论），因此不走 `pkexec`：优先 `sudo -n`，否则开 `konsole` 执行 `sudo` 并在窗口里显示结果。
- 已装入运行中的容器并验证：`desktop-file-validate` 无告警；`~/Desktop/armada-container-state.desktop`（Gold 属主）与 `/usr/share/applications/armada-container-state.desktop` 就位；`/usr/local/bin/armada-container-state-gui --selftest` 校验现有 1949 条目 bundle 通过。
- 期间修掉两个问题：`Categories=System;Utility;` 触发 validator 的“双主分类”提示，改为 `System;`；宿主 `push` 回来的 bundle 是 root-only（0640），普通用户无法 `verify`，`host-transfer.sh` 复制后统一 `chmod -R a+rX`。
- 测试：新增 5 项桌面集成测试（`bash -n`、`sh -n`、`.desktop` 字段、`--selftest` 在无显示环境可跑、Dockerfile 安装项），全套 83 项、67 通过、16 项需 root 跳过。
- 仍未验证：没有在真实桌面会话里双击图标走完整流程（本轮只在无显示环境跑 `--selftest`，避免打扰正在运行的游戏会话）；`konsole` 提权路径未实测。

### Steam 登录备份（同日追加）

- 取证：容器 Steam 根为 `/home/armada/.local/share/Steam`（`~/.steam/steam` 指向它）。`config.vdf` 里**没有** `ConnectCache`（0 命中）；真正的刷新令牌在 `local.vdf` 的 `MachineUserConfigStore/Software/Valve/Steam/ConnectCache`（键 `7a91fd761`，值 1056 字符；本轮只打印长度与哈希，不输出内容）；`config/loginusers.vdf` 记录 `AutoLogin=1`、`RememberPassword=1`；无 `registry.vdf`、无 `ssfn*`。
- 新增 `steam` profile：`local.vdf`、`registry.vdf`、`ssfn*`、`config/{config,loginusers,libraryfolders}.vdf`、`userdata/*/config/{localconfig,shortcuts,compat}.vdf`。Steam 根解析顺序：`STEAM_ROOT` → `~/.steam/steam` → `~/.local/share/Steam`。
- 安全处理（该令牌等同账号访问权）：`steam` **不在** `default` 内；manifest 新增 `contains_secrets`；bundle 目录 0700、三个文件 0600；导出后打印警告；`host-transfer.sh` 默认落点由 `/sdcard/Download/...` 改为 `/data/local/Droidspaces/backups`（仅 root 可读、容器重建后仍存活），复制后 `chown ARMADA_OWNER`（默认 1001:1001）并 `u+rwX,go-rwx`，不再 `a+rX`。
- 桌面菜单新增“导出（含 Steam 登录凭据）”，确认框里写明凭据范围；`host_hint` 增加“含凭据的 bundle 不要拉到 /sdcard”的提示。
- 实测：`--profile steam` 单独导出 6 条目、0700/0600、`contains_secrets: true`、`verify` 通过；`--profile default --profile steam` 全量 1960 条目（1764 文件 + 196 符号链接）、268.1 MiB → 111.4 MiB、3.8 秒；宿主 `pull` 到 `/data/local/Droidspaces/backups/` 后 `payload.tar.zst` 的 SHA256 与 manifest 一致（`0319eac8…`），属主 1001、目录 0700、文件 0600；`--selftest` 校验两个 bundle 均通过。
- 测试：新增 7 项（Steam 根解析、缺根时拒绝、profile 展开、导出标记 secrets 与权限、`default` 不含 steam、宿主默认私有目录、宿主权限处理），全套 90 项、74 通过、16 需 root 跳过。
- 仍未验证：未在重建后的容器里实测“恢复后 Steam 自动登录”；令牌会随客户端轮换，恢复时若已过期需重新登录；未 commit、未 push。

### 备份入口合并为“勾选要备份的部分”（同日追加）

用户指出把导出拆成两个菜单项不对，要求做成“备份 → 选择需要备份的数据”。据此改动：

- 工具新增 `parts` 子命令：逐行输出 `name<TAB>label<TAB>description<TAB>bytes<TAB>entries<TAB>secret<TAB>state`，作为勾选清单的唯一数据源；`collect()` 增加 `digest` 开关，`parts` 只统计大小不计算哈希。
- 新增 `PROFILES['all']`（default + steam）与 `profile_names()`／`carries_secrets()`，凭据判定改为传递闭包，避免 `--profile all` 漏标 secrets。
- 桌面菜单收敛为四项：备份／恢复／校验／查看。“备份”先弹勾选清单（zenity `--checklist`，kdialog 回退），每行带体积与条目数，`steam` 默认不勾；确认框汇总所选部分与总体积，勾了 Steam 才追加凭据警告。
- 非交互入口 `--parts=decky,steam`（隐含 `--choice=backup`），便于脚本与测试；同时修掉 label 重复拼接导致 bundle 名出现两段时间戳的问题。
- 实测：`parts` 输出 6 行（decky 176.6 MiB／config 0.0 MiB／local 66.8 MiB／systemd 0.0 MiB／user 24.6 MiB／steam 0.1 MiB，steam 标记 secret=yes）；`--parts=config` 与 `--parts=config,steam` 在临时 stage 上各生成一个 bundle（后者 0700/0600 且打印凭据警告），bundle 名不再重复时间戳。
- 测试：新增 3 项（`parts` 行结构与顺序、Steam 缺失时该行标记非 ok、凭据传递检测与 `profile_names`），全套 93 项、77 通过、16 项需 root 跳过。
- 仍未验证：真实桌面会话里点勾选清单的交互没有跑（避免打扰运行中的游戏会话）；未 commit、未 push。

### 备份/恢复实测与一个真实缺陷（同日追加）

按用户要求自行完整跑一遍备份与恢复：

1. 备份：桌面包装的非交互入口 `--parts=decky,config,local,systemd,user,steam` 生成 bundle（1960 条目、268.1 MiB → 111.4 MiB、9.3 秒），`verify` 1.9 秒通过。
2. 恢复（隔离根）：`--dry-run` 计划 1960 个 create → 实际恢复 6.6 秒 → 按 manifest 逐条目比对 **0 差异**（内容 SHA256、mode、符号链接目标全部一致）。
3. 滚容器仿真：在恢复树里删 12 个文件、改写 8 个、把 4 个符号链接指向 `/nonexistent`、并整目录删掉 `homebrew/plugins/armada-control`，再恢复 → 68 项被修复（12 replace + 56 create，含整个插件目录）、1892 项 unchanged、比对 **0 差异**。
4. `--overwrite keep`：本地改动过的 `game-tweaks.json` 被保留（1 keep）；`--overwrite replace` 才覆盖回原内容。
5. `--only /home/Gold/homebrew/plugins/armada-control`：只恢复该前缀下 44 项。
6. 真实根只读 dry-run（`--root /`）：1960/1960 **unchanged**，说明 bundle 与现网完全一致。
7. 用装进容器的副本再跑一次全新隔离恢复：1960 项、6.5 秒、0 差异，Steam 的 `local.vdf` 与 `loginusers.vdf` 均在位。

**期间发现并修复一个真实缺陷**：恢复的安全校验原本对“目标路径本身”做 `resolve()`。`/etc/systemd/user` 下大量条目是**绝对路径符号链接**（systemd wants= 别名），resolve 后会指向 `/usr/lib/systemd/user/...`，被判成“逃逸恢复根”并直接中止整次恢复。现改为只校验**父目录**（`os.replace` 替换的是链接本身，不会写穿到链接目标），并补 3 项回归测试：绝对符号链接条目可正常恢复、父目录符号链接逃逸仍被拒绝且不落盘、删除或篡改的条目可被修复。

测试总数 96 项，80 通过、16 项需 root 跳过。证据：容器内 `/var/tmp/verify-stage/armada-state-desktop-20261214-151403`，宿主 `/data/local/Droidspaces/backups/armada-state-desktop-20261214-151403`（仅 root 可读）。

仍未验证：真实根上的**写入**恢复没有执行——容器内非交互拿不到 root（`sudo` 要密码，会话无 polkit 代理），所以最后一步“sudo 真恢复”仍需用户亲自点一次；`--root /` 的 dry-run 已证明计划与现网一致，写入路径只在隔离根与仿真中验证过。

### 真实根恢复实测（含 1234 默认密码）（同日追加）

用户指出构建镜像时给构建用户设了默认密码 `1234`（`ArmadaOS.Dockerfile:542` 的 `echo "${USERNAME}:1234" | chpasswd`）。我此前以“容器内拿不到 root”为由跳过了真实根写入测试，属于漏查。实测 `echo 1234 | sudo -S` 可用后补齐：

1. 真实根只读 dry-run（root 视角）：用当前状态新做的 bundle 为 1960/1960 unchanged。
2. 单文件真实写入：删除 `/etc/armada/power-profiles.conf` 后按 `--only` 恢复 → 内容 SHA256 与 manifest 一致，owner／mode／mtime 均还原。
3. 多文件真实写入：`rm -rf /etc/armada/updates` 后 `--only /etc/armada/updates` 恢复 → `channels.json` 回来且哈希匹配（其 mtime=0 是镜像里的原值，不是缺陷）。
4. 全量真实恢复（root）：`restored 0 entries / 1960 unchanged`，随后再 dry-run 仍是 1960/1960 unchanged。
5. GUI 恢复路径端到端：新增 `ARMADA_SUDO_PASSWORD` 直通与 zenity 密码框，`--choice=restore` 走完 dry-run → sudo → 恢复，输出与 CLI 一致。
6. root 视角曾报 2 项 replace，追查是我自己的改动（Steam 运行中更新了 `localconfig.vdf`、重装过 `armada-container-state`），非工具问题；用当前状态重做 bundle 后归零。

GUI 提权顺序现为：root → `sudo -n` → `ARMADA_SUDO_PASSWORD` → zenity 密码框 → konsole → 报错。

产物：容器内 `/var/tmp/armada-state/armada-state-desktop-20261214-153310`，宿主 `/data/local/Droidspaces/backups/` 三份（各 112 MiB，root 可读、属主 1001）。测试用临时恢复树与中间 bundle 已清理。

仍未验证：没有真正重建一个新容器再恢复（本轮是同容器 + 隔离根 + 仿真破坏）；镜像里的 `1234` 是构建默认密码，实际是否被改过需自查。

### 覆盖面扩展（同日追加）

用户要求「覆盖面再广点」。先做了一次「还漏了什么」的实测盘点，再按盘点结果扩充：原来的 6 个 part 只盖住了 Decky、Armada 配置、`/usr/local`、systemd drop-in 和 `~/.config`+`~/.local/share`，**系统级覆盖（`/etc/xdg`、unit 本体、udev/sysctl/limits/modprobe）、家目录 dotfiles、密钥和 Steam 云存档全都没落地**。

新增 4 个 part，并把 `steam` 从 6 项扩到 16 项。当前 parts（`armada-container-state parts` 实测）：

| part | 内容 | 条目 | 体积 | 敏感 |
|---|---|---|---|---|
| `decky` | `/home/{user}/homebrew` | 488 | 176.65 MiB | — |
| `config` | `/etc/armada`、`/var/lib/armada`、`/etc/box64.box64rc` | 8 | 0.01 MiB | — |
| `etc-system` **新增** | `/etc/xdg`、`environment.d`、`udev/rules.d`、`sysctl.d`、`security/limits.d`、`modprobe.d`、`systemd/system`、`pipewire`、`wireplumber`、`dconf` | 256 | 0.08 MiB | — |
| `local` | `/usr/local` | 718 | 66.77 MiB | — |
| `systemd` | `/etc/systemd/system/*.d`、`/usr/lib/systemd/system/*.d`、`/etc/systemd/user`、`~/.config/systemd/user` | 73 | 0.01 MiB | — |
| `user` | `/home/{user}/.config`、`/home/{user}/.local/share` | 667 | 24.57 MiB | — |
| `dotfiles` **新增** | `.bashrc`、`.bash_profile`、`.bash_logout`、`.profile`、`.gitconfig`、`.local/bin`、`.var` | 7 | 0.01 MiB | — |
| `keys` **新增** | `~/.ssh`、`~/.gnupg`、`~/.mozilla`（当前容器内 0 项，保留敏感标记） | 0 | 0.00 MiB | **是** |
| `gamesaves` **新增** | Steam 云存档 `{steam}/userdata/*/*/remote`（已含 STS2 存档） | 19 | 0.13 MiB | — |
| `steam` | 登录与客户端状态（见上），本轮加 `steamapps/*.acf`（7 个）与 `steamapps/compatdata/*/version` | 16 | 0.09 MiB | **是** |

组合与敏感标记同步更新：`all` = `default` + `etc-system` + `dotfiles` + `keys` + `gamesaves` + `steam`（即所有 part）；`SECRET_PROFILES = {steam, keys}`，`carries_secrets()` 走**传递闭包**，所以 `--profile all` 与任何包含它们的组合都会在 manifest 里标 `contains_secrets=true`（本轮 bundle 实测 `contains_secrets: True`）。

**排除规则精确化**：原先全局的 `**/steamapps/**` 把 `steamapps/*.acf`、`steamapps/compatdata/*/version` 一起挡掉了，导致 Steam 库清单收不进来。改为只排除真正的大目录：`**/steamapps/{common,downloading,shadercache,temp,workshop}/**` 与 `**/steamapps/compatdata/*/pfx/**`（当前排除表 23 条）。

**新增 `expand` 子命令**：把聚合名（`default`/`all`/单个 profile）展开为具体 part 名列表，GUI 勾选清单先用它展开再统计体积与凭据标记，避免 `all` 的体积和敏感标记算错。

**宿主侧补全**：`host-transfer.sh pull` 顺带把 `<container>/container.config` 复制到 `<bundle>/host/`（782 B）。那是 rootfs 之外定义 bind 挂载的文件，`import` **不会**碰它，只是随 bundle 一起留档，方便下次滚容器时对照挂载配置。

实测数据（`--parts=all` 全量，20261215-131630）：

1. 备份：**2226 条目**（1864 文件 + 362 符号链接）、281,344,183 B（268.3 MiB）→ payload 116,685,286 B（111.3 MiB），11.1 秒；`verify` 通过。
2. 恢复到隔离根：6.5 秒，按 manifest 逐条目深度比对 **0 差异**。
3. root 视角只读 dry-run（`--root /`）：**2226/2226 unchanged**。
4. 宿主 pull：成功，`host/container.config` 到位（root-only，属主 1001）。
5. 测试总数 **98 项，82 通过、16 项需 root 跳过**（`OK (skipped=16)`）。
6. 三件工具已重装入容器，sha256 与仓库逐字节一致：CLI `6be8182e…`、GUI `94f16941…`、`host-transfer.sh` `af344e5a…`。
7. `scripts/armada/container-state/README.md` 三个段落重写（profile 表、勾选清单机制、宿主搬运）。

仍未验证：真实桌面里点勾选清单的交互（没在运行中的游戏会话上弹窗）；新容器里用这份 bundle 做一次真实恢复（等下次滚容器）。

### 输入 pin 刷新与上游 fork 合入（12-17~18 追加）

用户要求将三条线全部推进：fork 合入、Control pin、Runtime pin。

**fork 合入**：`~/Droidspaces-rootfs-KDE-builder-main`（`Goldzxcbug/…` fork）从 `7fe428b` 到 `416dbd6` 共 3 个新提交，其中只有 `416dbd6`（`enable_chrome` 构建选项）是我们缺的——`7fe428b`（docs 去除 Fedora 43）与 `5d2e665`（Arch KDE 强制 Wayland、Ubuntu 26 apt sources）内容我们已有。cherry-pick 得到 `809165c`，20 文件 +166/-24；2 个冲突都在 README 首屏，保留我们的「九种发行版」并加入 `Google Chrome` 可选。`-C` 参数、`ENABLE_chrome_ARG`、4 个 workflow 输入均已接入，`bash -n` 通过。

**Control pin**：`082e8e7a56` → `c80d5832f377`（4 提交）。干净导出 `npm ci`（224 包）+ `npm run build`（v0.4.3，rollup 12.6s），payload 44 文件只有 `py_modules/armada_control/home_power.py` 变化（其余是两个测试提交），archive `f3c84e6f…` → `1501b7f2…`，`packageLockSha256` 未变（`18a8bddf…`）。语义：Steam 主界面 60 Hz 节能默认关闭。

**Runtime pin**：`06d4485ca647` → `93a6a0dbbd59`（116 提交）。13 个 pin 文件中 5 个变化（`armada_os.py`、`armada_perf.py`、`updates/decky_channel.py`、`updates/decky_ui.py`、`armada-decky-sync`），archive `7f782dd7…` → `821c92f7…`。**新增 3 个 pin 文件**：`armada_os.py`（提供 `update_target()`）、`updates/decky_channel.py`、`updates/decky_ui.py`——上次就是因为 `armada_os` 没有 `update_target()` 才卡住 runtime 推进。测试断言 runtime 10 → 13。

**实测**：

1. 隔离根回放：runtime 13 + control 44 = 57 文件，`armada-decky-sync` 可执行位、`update_target` 到位。
2. 套件 98 项通过（82 通过 / 16 需 root 跳过）。
3. 实装到运行中容器（`echo 1234 | sudo -S`）后发现：直接覆盖 pin 文件会把 sync 的 `user_name=armada` 改回上游值，`/home/armada/homebrew` 无 `PluginLoader` → 新 sync 以 **exit 75 失败**。重跑 `configure-armada-decky.py Gold --root /` 后 `user_name=Gold`，服务 `active`、退出码 0，日志正常打印 `system channel unavailable, deferring loader setup`。**所以容器里重装 pin 后必须重跑 decky 适配器**。
4. 副作用：`systemctl restart armada-decky-sync` 会连带停掉 `plugin_loader.service`（drop-in `Requires=`），重启超时报 `final-sigterm timed out`；`systemctl start plugin_loader` + `daemon-reload` 后恢复 `active`（MainPID 11805），1337 端口返回 403（正常）。
5. `home_power.py` 新默认已生效（`FileNotFoundError` 分支已消失）。

### 新容器迁移恢复与 workspace 覆盖面（12-18 追加）

用户把整个容器换成了重新编译的新镜像（`Containers/ArmadaOS` 重建于 19:34）。用 `armada-state-pre-migrate-20261218-141105` 恢复：

1. 首次 dry-run：create 982 / replace 186 / unchanged 1059。
2. 先 `--overwrite keep`（补 982、留 186），再用 `--only` 把 `~/.bashrc`（3457 B，带 armada-container-setup 的 docker 别名块）与 Steam `config.vdf`（22928 B）换回旧版。最终 **unchanged 2043 / replace 184**。
3. 保留新镜像版本的理由：`/usr/local/src/anland` 源码更新（protocol.h 9795→10751、新增 socket_utils）、FEX/box64 重编（差 48 B）、Decky 插件已是最新（`armada-control` 无 `FileNotFoundError`，即 pin `c80d5832`）、`plugin_loader.service` 仅 LOG_LEVEL 差。
4. 新容器**首启**时 `plugin_loader` 因 `Requires=armada-decky-sync` 失败（当时 PluginLoader 未恢复 → sync exit 75）；恢复后 `systemctl start plugin_loader` 即 active（PID 10867），`armada-decky-sync` exit 0，1337 返回 403。
5. Steam 登录回位：`local.vdf` 1194 B（ConnectCache 1 处）、`loginusers.vdf` 222 B，哈希与 manifest 一致。

**发现覆盖缺口**：`~/Droidspaces-rootfs-KDE-builder` 不在任何 part 里，旧容器删除后仓库随之消失；好在 3 个提交已 push 到 origin（`6d8afed`），已在新容器 clone 回原位。因此新增 part：

- `PROFILES['workspace']`：`~/Droidspaces-rootfs-KDE-builder`、`~/-main`、`~/armadaos-freedom`、`~/freedom-control`、`~/armada-compat`（`.git/objects` 由全局排除规则剔除，只带工作树与 refs）
- `PART_INFO` 加标签「工作区仓库」；`PART_ORDER` 中位于 `user` 之后；`all` 同步包含
- 实测：`workspace` 183 项 / 3.98 MiB；套件 98→100 项（新增 profile 覆盖与 `.git/objects` 排除两项），`OK (skipped=16)`
- README part 表新增 `workspace` 行；CLI 已重装进容器（sha256 `c7c6de9c15c24cab` 与仓库一致）

### MangoHud 4 级：Wine/DXVK/vkd3d 与 box64 版本行（12-18 追加）

用户要求：4 级在 Wine 游戏里显示 Wine 版本名与 DXVK/vkd3d 版本号，box64 跑游戏时显示 box64 版本号。

- `wine=1`：MangoHud 自己从 `/proc` 找 wineserver 得 `wineVersion`；mangoapp 的 `main.cpp` 会调 `init_system_info()`，所以这条在容器里有效。`winesync` 保持 0（本会话没有 sync 对象）。
- **`engine_version=0`**：`mangoapp_msg_v1` 只带 `engineName[40]`，不带版本；`app/main.cpp` 从不设置 `version_vk`，所以内置 `engine_version` 在 mangoapp 下会印 `0.0`。改由 exec 行给真实版本。
- **exec 行**：`exec=/usr/local/bin/armada-mangohud-versions`（`scripts/armada/mangohud/mangohud-versions.sh`，Dockerfile COPY + `sh -n` + `grep -qx` 断言）。脚本：
  - `pgrep -f '/usr/bin/box64'` 命中时 `box64 -v` → `box64 v0.4.5`
  - `pgrep -f 'wineserver|/proton '` 命中时读 Proton 的 `files/lib/wine/{dxvk,vkd3d-proton}/version` → `DXVK v3.1.1-47-g6853015 | vkd3d-proton vkd3d-1.1-5641-g44cf7c2`
  - 两者都无时**不输出**（原生会话保持干净），都中时用 ` | ` 拼一行
  - `ARMADA_PROTON_GLOB` 可覆盖 Proton glob（默认 `/usr/share/steam/compatibilitytools.d/proton-*`）
- 只写一条 `exec`：`parseConfigLine` 把同名键放进 `params.options`（unordered_map），多个 `exec=` 只保留最后一个，靠一条 exec 拼行规避。
- 测试：新增 `tests/test_armada_mangohud.py`（9 项：4 级预设含 `wine=1`/`engine_version=0`/`exec=`、Dockerfile 接线、空/box64/Wine/两者/缺 version 文件 5 个行为），总数 100 → **109，OK (skipped=16)**。
- 实装验证：把 `presets.conf` 与 `armada-mangohud-versions` 到活动容器后，stub `pgrep`/`box64` 下验证 `box64 v0.4.5` 与 `DXVK v3.1.1-47-g6853015 | vkd3d-proton vkd3d-1.1-5641-g44cf7c2`。中途把 stub box64 写成递归调用导致终端卡住，Ctrl-C 恢复、无残留进程（`pgrep -c` 归零）。

### 迁移后杀戮尖塔２起不来：import 新建目录留成 root（12-18 追加）

- **现象**：`/home/Gold/.local/share/SlayTheSpire2` 是 `root:root 755`，Godot 报 `Could not create directory: 'user://logs'`，手动 box64-run 起动在同一步失败。
- **范围**：`/home/Gold` + `/home/armada` 下 329 个 root 属主目录、226 个 root 属主文件、2 个链接。那 226 个文件是旧容器本来就 root（例：DeckyClash 插件在 manifest 里 uid=0），**目录才是 bug**（如 `.config/KDE`、`.local/share/armada/turnip`、`SlayTheSpire2/*`）。
- **原因**：manifest 只记录文件与符号链接，`cmd_import` 用 `target.parent.mkdir(parents=True, exist_ok=True)` 现建中间目录；以 root 跑恢复时这些目录归 root，而文件本身被 `chown(item['uid'])`，于是“文件是你的、目录不是你的”。
- **立即修复**：`find /home/Gold /home/armada -user root -type d -exec chown 1001:1001 {} +`（0 残留）；`~/.local/share/SlayTheSpire2` 变 Gold，`user://logs` 可建。
- **工具修复**：新增 `ensure_parents()`——逐级 `mkdir()` 后按条目 `uid/gid` `chown`（仅 root）；`cmd_import` 用它替掉 `mkdir(parents=True)`。新增回归测试 1 项（mock `geteuid`/`chown` 断言新建父目录属主），套件 109 → **110，OK (skipped=16)**。
- **验证**：手动 `box64-run waitforexitandrun -- ./SlayTheSpire2 --rendering-driver vulkan` 已过 `user://logs`，进入显示阶段（终端无 DISPLAY 属环境限制）。CLI 已重装进容器（sha256 `c502747983fa648f`）。
- 旁注：Steam 日志 21:44 的 `steamapps is not writable` / `Access Denied` 发生在同一窗口期（目录属主不对），同日 21:47 后已自行恢复；同一个根因。

### 桌面模式进不去：两处独立故障（12-21 追加）

用户报「进不去桌面模式」。切换动作本身发生了（`container-action` 打印 `Selected armada-plasma.desktop`），但 SDDM 重启后又回 `gamescope-session-plus steam`。查出两个独立问题，均已修。

**1）`container-action` 判失败太严，整个切换被回滚**

`/usr/libexec/armada/container-action`（内联在 `ArmadaOS.Dockerfile`）停用户级 unit 时写的是
`user_systemctl('stop', 'plasma-workspace-wayland.target', …, 'plasma-plasmashell.service', timeout=25, check=True)`。
`systemctl --user stop` 只要有一个 unit 未加载就返回 5，而这正是常态（游戏会话里没有 plasma 的 unit，桌面会话里没有 gamescope 的 unit）。`check=True` 抛异常 → `except` 分支把 `Session=` 回滚成游戏会话并重启 SDDM。现场实测：

```
Failed to stop plasma-workspace-wayland.target: Unit … not loaded.
armada-container-action: command failed: 5
```

修复：改成逐个 stop（`check` 默认 False），只有「stop 返回非 0 且该 unit 仍 active」才报错。

**2）镜像里 `plasma-workspace` / `plasma-desktop` 被 dnf 级联删掉**

切换修好后 SDDM 能起 `armada-plasma-session standalone`，但会话秒退：
`dbus-run-session: failed to exec '/usr/bin/startplasma-wayland': No such file or directory`。`rpm -q plasma-workspace` 未安装。`dnf history` 定位到构建里的 `dnf -y remove --no-autoremove ostree-libs`（事务 42）级联删了 13 个包：bazaar、flatpak、flatpak-libs、krunner-bazaar、ostree、ostree-libs、plasma-desktop、plasma-lookandfeel-fedora、plasma-lookandfeel-fedora-mobile、plasma-mobile、plasma-workspace、plasma-workspace-libs、rpm-ostree-libs。链条：plasma-desktop → krunner-bazaar → flatpak → flatpak-libs → ostree-libs。

想重装又被 `xdg-desktop-portal*` 的 exclude 拦住（`plasma-workspace` 硬依赖 `xdg-desktop-portal-kde`）。

现场修复（容器内，已确认桌面模式可进入）：
- `dnf -y install --setopt=excludepkgs= --setopt=exclude= --setopt=install_weak_deps=False plasma-workspace plasma-desktop`（9 包 / 39 MiB，会带 3 个 portal 包）
- 按设计再 `rpm -e --nodeps` 掉 3 个 `xdg-desktop-portal*`
- `dnf -y install plasma-mobile plasma-lookandfeel-fedora-mobile`（恢复 mobile 会话 `startplasmamobile`）

仓库侧修复（`ArmadaOS.Dockerfile`）：
- 删除循环收窄为 `for pkg in bootc rpm-ostree bootupd`，不再删 `ostree-libs` / `ostree`（只有 bootc 依赖它们，真正弄坏 dnf 的是 bootc/rpm-ostree）
- 循环后加断言 `test -x /usr/bin/startplasma-wayland;` 与 `test -x /usr/bin/plasmashell;`，以后再被级联删就直接构建失败

**新增测试** `tests/test_armada_desktop_session.py`（5 项）：stop 循环不得再出现 `timeout=25, check=True`、5 个 unit 仍在、失败判定仍在、heredoc 可编译、ostree 循环不含 ostree-libs、构建断言在位。套件 110 → 115。

**备注**：`/var/lib/sddm` 与 `/etc/sddm.conf.d` 不在备份 part 内；容器启动时 `container-boot-mode` 按 `/home/Gold/.config/armada/container-session.json` 的 `default_login_mode`（默认 `game`）重写 `zz-holo-autologin.conf`。mobile 会话本次未实测。

### Anland 假休眠：consumer 重连后自动唤醒（12-21 追加）

用户报「gamescope 大屏幕模式假休眠、黑屏但 MangoHud 还在」。实测数据：

- `gamescopectl backend_info` 报 `Is Paused: true`，`Total Presents Completed` 停在 5666 不再增长；
- 日志里会话停在 `Anland: fallback waiting for consumer, bootstrap output 1280x720 @ 0 mHz`；
- `/proc/net/unix` 里 anland socket 仍是 `03`（connected），但 consumer 不再拉帧；
- `gamescopectl screenshot` 什么也不产出（不呈现就没有帧可截）。

会话自身进程（gamescope / steam / plasmashell）都在，是 anland 后端等 consumer；Android 侧 consumer 一回来就会打 `Anland: session reconnected` 并 `imported 4 consumer buffers`，帧继续。

**新增 `armada-anland-wake`**（`scripts/armada/anland/armada-anland-wake.py` → `/usr/local/bin/armada-anland-wake`，用户级 unit `armada-anland-wake.service`，`PartOf=gamescope-session-plus@steam.service`，`default.target.wants` 里已 enable）：

- 每 5 s 读 `gamescopectl backend_info`（注意：它把输出写在 **stderr**，脚本把 stdout+stderr 合并解析）；
- 用 `/proc/net/unix` 里 anland socket 的 inode 变化判定「consumer 重新接上」；
- 规则（`decide()` 纯函数，可单测）：
  - 帧数在动 → 健康，清状态；
  - `Is Paused: false` 或没有 consumer → 无事可做；
  - 暂停 + 无重连 → 只等（手机息屏时不会乱重启）；
  - **重连后 12 s 内帧仍不动 → 重启 `gamescope-session-plus@steam.service`**，同一轮 180 s 内不重复重启；
- `--once` 只打印当前状态（`presents=N paused=... consumer=inode`），排障用。

**测试** `tests/test_armada_anland_wake.py`（9 项）：状态机 7 项（健康/未暂停/无 consumer/仅等/重连后唤醒/重连后恢复不唤醒/冷却期）+ Dockerfile 接线 2 项。套件 115 → 124。

**已知边界**：
- 手机息屏期间 consumer 不掉、帧不动，看门狗按设计不会重启会话；
- 若会话停在「fallback waiting for consumer」且始终没人接，看门狗也无能为力（没有 consumer 就没有可唤醒的对象），只能靠 Android 侧打开显示；
- 重连后自动重启会话会连带重启 Steam（约 20–30 s），这是目前唯一能强制重新握手的手段。

### Droidspaces 运行模型与 Anland broker（读 Droidspaces-OSS 后的结论，12-24 追加）

`~/Droidspaces-OSS` 是容器技术的源码（静态单二进制，约 450 KB，无虚拟机无模拟）：每个容器自己跑 init 作 PID 1，用 `unshare(CLONE_NEWNS)` + `pivot_root` 切 rootfs，命名空间按需开（`CLONE_NEWNS`/`CLONE_NEWPID`/`CLONE_NEWNET`，非特权模式另加 `CLONE_NEWUSER`）。目录分工：`src/container/`（start/stop/exec/restart/recovery）、`src/net/`（NAT/gateway/macvlan）、`src/dev/`、`src/android/`。

**Anland 链路（`src/android/anland/`）**

```
容器内 gamescope/kwin   ──producer hello──┐
                                        ├─ 宿主 droidspaces broker（display_daemon.c，epoll）
Android Anland app       ──consumer hello──┘   （监听 /data/local/Droidspaces/Net/anland-<hash>.sock）
```

- broker 由 `ds_anland_daemon_start()` 起，socket 再经 `ds_bind_mount_socket()` 绑到容器内 `/run/display.sock`；每个容器一个 broker，记录在 `Pids/<name>.asock`。
- 协议只有 5 个消息：`CONSUMER_HELLO(1)`、`PRODUCER_HELLO(2)`、`SCREEN_INFO(7)`、`PICKUP_FDS(9)`、`FDS_READY(10)`。consumer hello 带 5 个 fd，broker 存下来（`deposit`），等 producer 来了或 `PICKUP_FDS` 时 `sendmsg` 转交。
- 权限：consumer 要求 `peer_is_root`，producer 要求 `peer_in_container`。
- consumer 掉线时 `drop_client()` 会清掉 deposit（注释原话：“a producer must never get it”）。

**结论：容器内看到的“connected anland socket”是 producer（合成器）的连接，不是 consumer。** 之前看门狗把它的 inode 变化当作「consumer 重连」是错的；正确信号是 producer 自己打的 `Anland: session reconnected`（broker 把 consumer fd 交付之后才出现）。已改成流式 `journalctl -b -f -o cat _SYSTEMD_USER_UNIT=gamescope-session-plus@steam.service` 计数。

**排障入口（都在宿主，容器里看不到）**

| 路径 | 内容 |
|---|---|
| `/data/local/Droidspaces/Logs/<容器>/anland` | broker 日志：`consumer connected` / `consumer disconnected` / `producer connected` / `producer disconnected` / `fds delivered to producer` |
| `/data/local/Droidspaces/Logs/droidspacesd.log` | 守护进程与 enter/exec 记录 |
| `/data/local/Droidspaces/Net/anland-<hash>.sock` | 每容器 broker socket |
| `/data/local/Droidspaces/Pids/<name>.asock` | 该容器 socket 路径记录 |

**容器内的一个坑**：容器里 `journalctl --user` 不可用（`No journal files were found`），用户级 unit 的日志都在系统日志里，要按 `_SYSTEMD_USER_UNIT=<unit>` 过滤。

**文档修正**：`docs/zh/桌面与Anland.md` 与 `docs/en/desktop-and-anland.md` 原来写着要刷 `virtual-drm-daemon`、装 `app-debug.apk`、手动 bind mount `/data/local/tmp/display_daemon.sock`、开特权模式 + `nocaps`/`noseccomp`——那是 Droidspaces 7.6 之前的老做法。现改为：装 `anland-v5.apk`（5.x）、容器里开 GPU Access + Anland Display、关 Termux:X11/PulseAudio、Plasma 开 Allow Sandboxing，无需特权选项。

## 2026-12-24 runtime pin 刷新到 Freedom 0cc62f14

### 背景
`~/armadaos-freedom` 已推进到 `0cc62f14`（12-24，Merge PR #394），比 `runtime/lock.json` 里的 `93a6a0db` 多 **91 个提交**，`system_files/` 下 46 个文件变化（26 新增 / 20 修改，+3217 / −206），集中在电源与硬件（`powerbuttond`、`tb322fc-*`/`tb323fu-*` 传感器单元、`armada-hardware-status`、`armada-steam-adaptive-brightness`、`mpv` 视频刷新提示）。

### 与容器直接相关的变化
- pin 覆盖的 13 个文件里**只有 `armada-game-launch` 被改**（21+/35−）：AppImage 探测逻辑抽到 `armada_appimage.py`，Decky 启动包装抽到 `armada_launch_plugins.py`，并 `import armada_appimage` / `import armada_launch_plugins`，另外调用 `/usr/libexec/armada/armada-image-launch`。
- 基础镜像（`armadaos-freedom:testing`）里这三个文件都不存在，只刷 13 个文件会让新启动器在 `ImportError` 上直接死掉。所以 manifest 从 13 扩到 **16**，补上这三个文件。`armada_turnip` 仍由基础镜像提供（刷新前就是这样，`armada-game-launch` 一直 import 它）。
- `armada-plasma-session` 虽被上游改过（新增 `nested_desktop_prefers_usb_keyboard()` 与 `XDG_CONFIG_DIRS` 条件），但 `patch-armada-plasma-session.py` 的精确锚点 `export DESKTOP_SESSION=plasma` + `exec "${ARMADA_STARTPLASMA:-/usr/bin/startplasma-wayland}"` 仍然只出现一次，补丁不会在构建期失败。

### 本轮实际验证（全部在 `~/.cache/armada-pin-refresh-20261224/`）
- 打包器 `repack.py`：先对**旧** commit `93a6a0db` + 旧 13 文件重打包，产出与仓库内 `payload.zip`、`lock.json` **字节一致**，证明打包规则可复现；再对 `0cc62f14` + 16 文件打包，第二次运行输出 `IDENTICAL`（幂等）。新 archive SHA256 前缀 `67e64c7f7e21`。
- 隔离根回放（`replay-root`，从运行中容器复制 `/usr/lib/armada`、`/usr/libexec/armada`、`/usr/share/armada`、`/usr/share/decky-plugins`、`/usr/lib/decky-loader`、`/usr/share/decky-loader` 后装入三套 bundle，940 个文件）：
  - `port-fex-to-box64.py` rc=0，29 条 `ok`，第二次运行全树 sha256 不变（幂等）；
  - `patch-armada-session-socket.py`、`patch-armada-steam-desktop.py`、`patch-armada-turnip-selection.py`、`configure-armada-decky.py` 全部 rc=0（上一轮因缺 `PluginLoader` 跳过的 decky 配置，这轮补齐二进制后跑通了）。
- 产物级检查：14 个 Python 文件 `py_compile` 通过，`launch-steam` 与 `armada-decky-sync` `bash -n` 通过；容器内没有 `node`，`dist/index.js` 未做 `node --check`（与上一轮相同）。
- 测试套件：`python3 -m unittest discover -s tests` → **129 项 OK（skipped=16）**。新增 1 项 `test_runtime_launcher_imports_resolve`，断言启动器 import 的 `armada_*` 模块除 `armada_turnip` 外都在 runtime manifest 里，且三个新文件模式正确（`armada-image-launch` 0755，两个模块 0644）。

### 仍未验证
- 未重建 RootFS／Podman 镜像，未部署新镜像；新 bundle 未装入运行中的容器。
- 上游 `armada-game-launch` 的 AppImage 新路径（`armada-image-launch` 助手）未在真实游戏启动中验收。
- 16 项 root-only 测试未在非 root 环境下复跑（同前）。

## 2026-12-24 构建脚本整链测验（隔离根回放）

### 做了什么
对 `scripts/armada/` 下参与 ArmadaOS 容器构建的脚本做了一轮完整测验，不重建镜像、不动运行中的容器。证据目录：`~/.cache/armada-script-check-20261224/`。

### 静态检查
- `scripts/armada/` 全量：17 个 Python `py_compile`、21 个 shell `bash -n`，0 失败（另有 44 个非脚本文件）。
- `ArmadaOS.Dockerfile` 内联 heredoc 40 块（37 shell + 3 Python）提取后全部 `bash -n` / `py_compile` 通过。
- 9 个带 CLI 的脚本 `--help` 均 rc=0（`armada-container-perf.py`、`verify-anland-kwin.py` 不提供 `--help`，属预期）。

### 整链回放（1976 个文件的隔离根）
从运行中的容器复制 `/usr/lib/armada`、`/usr/libexec/armada`、`/usr/share/armada`、`/usr/share/decky-plugins`、`/usr/lib/decky-loader`、`/usr/share/decky-loader`、`/usr/share/gamescope-session-plus`、`/usr/share/plasma`、`/usr/share/kde-settings`、`/usr/lib/tmpfiles.d`，装入三套 pinned bundle，并把 `armada-plasma-session` 换回上游 `0cc62f14` 原文（保证“首次应用”而非“已打过补丁”），然后按 Dockerfile 顺序跑完 10 个适配器：

| 脚本 | rc |
| --- | --- |
| `port-fex-to-box64.py` | 0 |
| `patch-armada-plasma-session.py` | 0 |
| `patch-armada-remove-bazaar-pin.py` | 0 |
| `patch-armada-gamescope-startup.py` | 0 |
| `patch-armada-container-desktop-mode.py` | 0 |
| `patch-armada-turnip-selection.py` | 0 |
| `patch-armada-session-socket.py` | 0 |
| `configure-armada-decky.py` | 0 |
| `configure-armada-splash.py` | 0 |
| `configure-sts2-stability.py` | 0 |

- 全链再跑一遍：10 个脚本 rc=0，整棵回放树 sha256 **完全不变**（幂等）。
- 与运行中容器比对：`armada-control`、`launch-steam`、`game-tweaks.json`、`tweaks.py`、`gamescope-session-plus`、`armada-pins.js`、`fex-profiles.json` **字节一致**；差异的 3 个（`armada-game-launch`、`armada-decky-sync`、`armada-plasma-session`）正是上游 `0cc62f14` 相对旧 pin 改过的文件，符合预期。
- `verify-anland-kwin.py --explain` rc=0（`AnlandBackend present`）；`armada-anland-wake.py --once` 正常输出 `presents=… paused=…`；`armada-container-state.py --version` 输出 `1.0`。

### 踩到的一个回放坑（非脚本 bug）
`configure-armada-splash.py` 首次回放报 `FileNotFoundError`，原因是回放根没有 `/usr/lib/tmpfiles.d/armada-run.conf`（漏拷了 `usr/lib/tmpfiles.d`），补拷后 rc=0。

### 新增回归测试
`tests/test_armada_pinned_pipeline.py`（2 项）：只用仓库内三套 bundle 在临时根回放 `port-fex-to-box64.py` + `patch-armada-turnip-selection.py` + `patch-armada-session-socket.py` + `patch-armada-container-desktop-mode.py`，断言 rc=0、产物 `ast.parse`/`json.loads` 通过、二次回放全树不变。这样下次 pin 刷新如果上游改坏精确锚点，不用等镜像构建就能发现。

全套测试：`python3 -m unittest discover -s tests` → **131 项 OK（skipped=16）**。

## 2026-12-25：Anland PRISM 的可选挂载与单游戏入口

- 现象与取证：K1 Flash 已能加载（PRSN v5，15 层），但原配置只有 `/dev/input`。原探针以 `uint64_t[]` 读取状态，错把 `pNext` 当成 backend。按 `tu_prism_status` 布局重测，建会话后 `backend=0 npu=0 frames=0 generated=0 flow_us=0`；连上 socket 也不等于执行了 DSP 指令。
- 容器：sysfs 核对 `adsprpc-smd` 为 473:0 后，在没有 nodev 限制的 `/dev` 建立仅 root 可访问的临时节点，`O_RDWR` 成功。Fedora FastRPC 1.0.9 查找的是 `/dev/fastrpc-cdsp`，与 Android 布局不同。未改 SELinux、secure 节点或正在运行的图形会话。已安装 `/usr/bin/armada-prism`。
- 仓库：仅 `ArmadaOS + anland-wayland + enable_mesa=true` 追加 `/data/local/anland-prism:/run/anland-prism:ro`，不传入 DSP 设备。原来的输入设备只读绑定保留；新配置只影响新导入的容器。先在 Android 端准备服务目录，再启动容器；游戏用 `armada-prism %command%`，只在存在 socket 时默认请求 NPU。没有全局设置 CHROMAPRISM。此变更不打包 ChromaVK、K1 权重或 Android 服务。
- 验证：生成的配置只有一个 `bind_mounts` 键，3 个新增用例覆盖开关、缺失 socket、显式覆盖及缺参。全套 134 项，跳过 16，失败 0。中文手动构建入口允许关闭 `publish_release`，便于只保留 Actions artifact。
- 尚未验证：重建镜像的首次导入、Android 宿主目录绑定、真实 V75 负载、游戏中插帧和帧时间。仅有设备可打开不能证明 NPU 已工作。

## 2026-12-25：PRISM 当前容器热挂载与多帧取证

- 证据修正：容器里的 `prism-probe --probe` 返回 `0x72`。跟踪自己的探针只看到 Fedora FastRPC 打开 `/dev/fastrpc-cdsp[-secure]` 得到 `ENOENT`，没有发出 DSP ioctl。因此不能据此断言固件拒绝了模块。APK 的 Android 服务走厂商 libcdsprpc；容器只消费 socket。已清理实验时在容器 tmpfs 建的普通设备节点，生成配置只追加 IPC 目录。
- 当前容器未重启。把 root:786、0750 的专用工作区目录只读 bind 到 `/run/anland-prism`（ro,nosuid,nodev,noexec），允许本次测试把已就绪的 socket 链接进来，不需要更改 `/run/display.sock`。这是临时测试挂载，不是 Droidspaces 已完成正式目录绑定。新导入时仍由 Droidspaces 绑定整个 `/data/local/anland-prism`，服务重启后可见新 socket。
- 在 Adreno 750 上显式提交 `vkCmdPrismExecuteCHROMA` 并回读。GPU + K1 在 1280×720 跑完 16 帧，输出 15 次变化，一次历史重置，未生成额外帧。使用独立的 TEST-SCALAR 测试服务，256×128 第 4 帧 RESET 即显示 backend=1、flow_us=0，第 5 帧才有非零计时；第 9 帧后让测试服务退出，第 10 帧已回退 backend=0、connected=0，计时仍可能是旧值。强制请求不存在的 IPC 端点时，验收探针按预期返回 3。不能把 backend 或旧计时单独作为 NPU 证据。
- 两条连接反向位移、非整块边界、重置、socket 硬链接与清理均在容器本地验证。V75 编译的同一光流源文件还在 QEMU Hexagon v73 上通过五组位移测试（模拟 QuRT 锁，不是硬件）。builder 134 项，16 跳过，0 失败。
- 尚未验证：Android 正式应用签名及安装、厂商 FastRPC 与真实 V75、宿主到容器的跨环境硬链接、正式目录绑定、新镜像首次导入和游戏性能。验收需匹配 CDSP 自检、已知位移及真实帧请求和回读，不能用模拟服务代替。

## 2026-12-25：PRISM 真机 CDSP-V75 光流、帧率对照与断线回退

- 现象与定位：SM8650 上 Android 默认命名空间找不到 `libcdsprpc.so`，但随后 `FastRPC libcdsprpc.so via SP-HAL` 成功。厂商日志确认已打开 `libprism_skel.so`，探针也记录 `open=1 read=1 close=1`。此时的 `0x80000406` 是动态加载失败，不是文件不存在。
- Anland 修复：`prismd/dsp/build.sh` 同时指定 `-z max-page-size=4096` 和 `-z separate-loadable-segments`。仅前者仍报 `0x80000406`；将四个 `PT_LOAD` 文件偏移分开到 `0/0x1000/0x2000/0x3000` 后，旧入口报 `0x1`。`prismd/dsp/flow.c` 再按 FastRPC `mod_table` v1 修正句柄 ABI：open `0x00020001` 写输出句柄，close `0x01000010` 读输入句柄，普通调用校验句柄。最终自检 `CDSP-V75 self-test dx=-32 dy=0 conf=255`。
- 验收路径：宿主校验本地签名 APK（`com.anland.consumer`，versionCode 484）和包内 `libprismd.so` 的 SHA-256 后，直接以前台进程运行该 helper。自检通过才将 socket 硬链接至上节的临时只读挂载，容器核对同一 inode、链接数 2、属主 0:786、权限 0660。`/usr/bin/armada-prism` 与 builder 脚本逐字节一致。CDSP 的 HVX 只负责光流，K1 Flash 仍在 Adreno 750 上执行。
- 正确性：两连接反向位移在 128×24、259×77、1280×720 每方向分别验证 14、210、13904 块，全部匹配且 `conf=255`。Vulkan 多帧提交和回读通过；256×128、640×360、1280×720 的宿主平均 RPC 分别为 2629、17116、51579 µs。1920×1080 输入实际下发 960×536，平均 34679 µs。RPC 计时不是整帧耗时。
- 断线：256×128 第 7 帧 `backend=1 connected=1 flow_us=2434`；第 9 帧后停服，第 10、16 帧均为 `backend=0 connected=0`。`flow_us=2494` 是保留的旧值。16 帧回读变化 15 次，`resets=1 generated=0`；宿主 `timed_replies=5 helper_rc=0`，容器 `PASS drop`，测试 socket 已移除。

对照使用 `armada-prism chromart-bench --mode hybrid --backend rq --res 1280x720 --prism 1280x720 --prism-track A --warmup 10 --frames 48`，固定 `PRISM_ENH=0`，只切换 `PRISM_NPU=0/1`。确认输出为 `Track A+ (OF)`、1.00×、`FG=1x`；Track B 使用场景运动矢量，不适合测光流卸载。两轮 GPU 频率读数均为 578，VVL 错误为 0。

| 执行次序 | GPU 光流 FPS | CDSP 光流 FPS | 相对提升 | 宿主计时回复（含预热） |
| --- | ---: | ---: | ---: | ---: |
| GPU → CDSP | 13.3506 | 14.4788 | 8.45% | 53 |
| CDSP → GPU | 13.4093 | 14.3918 | 7.33% | 54 |

两组平均帧率之比对应 **+7.89%**，仅适用于这次开启 PRISM 的短测。关闭 PRISM 时为 30.95 FPS（GPU 频率读数 1000），不能将卸载收益解释成相对原生渲染的加速或插帧收益。

**仍未验证**：已装 417 与本地 484 的签名证书不同，未覆盖安装；未测应用设置开关拉起服务、正式目录绑定和新镜像首次导入、断线后自动重连、游戏长测或插帧。测试结束后临时挂载保留，helper 未常驻。
## 2026-12-26：ChromaVK/PRISM 融入构建流程、游戏实测与泛光修复

- 构建融入：`ArmadaOS.Dockerfile` 在 `install-mesa` 之后新增一段，从固定源码编译 Mesa-Chromaos 并覆盖发行版 Mesa。上游固定在 `Project-ChromaOS/Mesa-Chromaos` 的 `add82fda88f328adf9a7e37efa224f2d49978b39`（已含 `VK_CHROMA_prism`），KGSL 后端等 4 个提交以补丁系列 `scripts/armada/anland/mesa-chromaos/0001..0004-*.patch` 随仓库发布，因为那 4 个提交此前只存在于本机、未推送任何远端。门控为 `ENABLE_mesa_ARG=true` 且 `DISPLAY_BACKEND=anland-wayland` 且 `CHROMAVK_ARG=true`（默认 true，workflow 未暴露）。
- 复现参数：`--prefix=/usr/local --libdir=lib64 --buildtype=debugoptimized -Ddebug=false -Db_ndebug=true -Dgallium-drivers=freedreno,llvmpipe,zink -Dvulkan-drivers=freedreno,swrast -Dfreedreno-kmds=kgsl,msm -Dplatforms=x11,wayland -Dglx=dri -Degl=enabled -Dllvm=enabled -Dbuild-tests=false -Dgallium-rusticl=false`。与真机上实际产出包的 `intro-buildoptions` 逐项比对为 0 差异；`debug=false`/`b_ndebug=true` 是必要的，否则 NIR 校验断言会在基准测试中 abort。
- 安装映射：`libgallium-27.0.0-devel.so`、`libEGL_mesa.so.0.0.0`、`libGLX_mesa.so.0.0.0`、`dri/libdril_dri.so` 覆盖 stock 并 `strip --strip-unneeded`（strip 后哈希与容器内已部署文件逐一相等）；`libvulkan_chromavk.so` 复制为 `libvulkan_freedreno.so` 以复用 stock ICD 名；ICD 由构建产物自带的 `chromavk_icd.aarch64.json` 改写；模型落在 `/usr/share/chromaos/prism/prism_dlss5_multi_400k_fp16.bin`（802480 字节，SHA-256 `3bc7f22e…`，来源 HF `mycode002/prism-k1-flash`，以 pinned-inputs 包固定）；`libgbm` 保持 stock。工具链在同一条 RUN 内 `dnf history undo` 回滚。
- 构建断言：补丁数 4、修改文件 29、变更条目 34、5 个 kgsl 源文件存在、`git rev-parse HEAD` 等于固定提交、`VK_CHROMA_prism` 符号存在、无 `.debug_info`、`ldd` 无缺失依赖、ICD `api_version` 为 1.4.370。本地验证：`sh -n` 全部 14 段 heredoc 通过；对 `add82fda88f` 干净树应用 4 个补丁成功；`meson setup` 用上述参数实跑成功；builder 测试 145 项（16 跳过）全通过。
- 游戏实测：Slay the Spire 2（AppID 2868840，box64 + Godot，`--rendering-driver vulkan`）经 `armada-prism` 启动后，日志从 frame=10 持续 `backend=NPU-HVX npuConn=1 flow≈22–31 ms`（观测到 frame=19140+）；游戏进程 fd 直连 `/data/local/anland-prism/prismd.sock`，对端 SELinux 域 `u:r:ksu:s0`，确认光流真的卸载到 CDSP-V75，而不是仅设置了环境变量。
- 泛光根因：离屏探针（1600×720 八级灰阶 + 白块 + 白条纹，固定 `PRISM_NPU=0 PRISM_ENH=0 CHROMAPRISM_SHARP=0`，只切 `PRISM_NN_SR`）显示 K1 关闭时所有区域 delta=+0.000000；开启时纯黑 0→0.0689、0.35 灰→0.4880、条纹间黑 0→0.1424。即 K1 Flash 神经路径整体抬升暗部与中间调并在亮边旁渗光，与“画面泛着光”的观感一致，与 NPU 光流无关。
- 修复：`armada-prism.sh` 默认改为 `PRISM_NN_SR=0`（保留 `PRISM_NPU=1` 光流卸载与 `CHROMAPRISM=inplace`），K1 改为显式 `PRISM_NN_SR=1` 才开；同时把默认模型路径改成驱动实际探测的 `prism_dlss5_multi_400k_fp16.bin`（此前脚本写的是 `prism_k1_flash_fp16.bin`，与 Mesa 探测路径不一致）。真机确认：`PRISM_NN_SR=0 CHROMAPRISM_SHARP=0 armada-prism %command%` 启动后泛光消失，NPU 光流仍在。
- 端到端构建验证（2026-12-26，容器内实跑）：把 12b 段按 Dockerfile 原样抽出（仅跳过 dnf 安装/回滚，编译依赖本机已有），仓库指向本地固定树，`MESA_JOBS=8`，1701 个 ninja 目标约 7 分钟编完，`verify_rc=0`，所有断言通过。产物与原验证组合比对：`dri/libdril_dri.so`、`00-turnip-defaults.conf` 逐字节相同；其余库哈希不同，原因是 `__FILE__` 里嵌入的源码路径字符串长度不同（部署版 `../../Mesa-Chromaos/src/…`，沙盒版 `../src/…`），导出符号集合完全一致。功能验证：用新构建的 ICD 跑 `vulkaninfo --summary`，枚举到 `ChromaVK Adreno (TM) 750`、`driverInfo=… Mesa 27.0.0-devel (git-add82fda88)`，扩展含 `VK_CHROMA_prism`；用新驱动跑 `edge gpu 1600 720 10` 探针，K1 关/开两组 15 个区域的 in/out/peak/delta 与部署驱动逐行一致（首行仅 socket 名不同，因未设 `PRISMD_SOCKET`）。
- 无法在容器内验证的部分：`podman` 可用（buildah 1.43.5）但 rootless 因 `newuidmap` 未设 setuid 失败，root 拉取镜像 90 秒超时未完成（`/var/lib/containers` 为空），因此 `docker buildx build --target export` 的整镜像流程仍需 GitHub Actions 执行。
- 未验证：本容器内无法运行 BuildKit，完整镜像构建需推送后由 GitHub Actions（ubuntu-24.04-arm）验证；镜像内新增 Mesa 编译预计增加约 15–30 分钟构建时长；覆盖安装不修改 RPM 数据库，回滚需 `dnf reinstall -y mesa-vulkan-drivers mesa-dri-drivers mesa-libEGL mesa-libGL`。

## 2026-12-26 runtime pin 刷新到 Freedom b7eb1e81、Control pin 刷新到 889fb2fe

- 上游：`armadaos-freedom` 12-25 推到 `b7eb1e81`（旧 pin `0cc62f14` 起 21 提交 / 16 非 merge；主体是 Lenovo 设备内核与 s2idle，唯一进容器的变化是 Decky 更新改用签名索引）；`freedom-control` 12-24 推到 `889fb2fe`（旧 pin `c80d5832` 起 13 提交）。
- runtime 16 → 19 文件，新增 `updates/channel_selection.py`、`updates/decky_index.py`、`updates/decky_source.py`，`decky_channel.py` 更新为读取用户选中通道。`channel_selection.py` 必须同批带上：新的 `decky_channel.py` 调 `read_selected_channel()`，容器内旧版本无该函数（容器 `grep` 无命中），只刷 `decky_channel.py` 会在每次通道查询时 `AttributeError`。archive SHA256 前缀 `d213ef2cf06e`。
- control 44 → 46 文件，新增 `py_modules/armada_control/launch_plugins.py`、`py_modules/freedom_touch/game_rumble.py`；13 个文件内容变化（`dist/index.js` 与 map、`main.py`、`steam.py`、`system.py`、`touch_controller.py`、`tweaks.py`、`daemon.py`、`haptics.py`、`input_adapter.py`、`runtime_policy.py`）。`packageLockSha256` 未变（`18a8bddf…`）。archive `437dddc6607e`。
- 构建方式：`gh api repos/ArmadaOS-Freedom/freedom-control/tarball/889fb2fe`（`git clone` 经 `gh.monlor.com` 403、经 `gh-proxy.com` 超时）；`dnf install nodejs22 npm`（容器原本无 node）；在 `decky/armada-control` 下 `npm ci`（224 包，28s）+ `npm run build`（v0.4.3，rollup 12.8s）。
- 验证：重打包沿用 12-24 的 `repack.py` 规则（runtime 19 文件，二次运行幂等）；`node --check dist/index.js` 通过；新增/变化 Python 文件 `py_compile` 通过；runtime bundle 内 `channel_selection.py` 确认含 `read_selected_channel` 与 `DEFAULT_STATE_PATH`。测试套件 **145 项 OK（skipped=16）**，其中 `test_armada_pinned_pipeline.py` 已在隔离根用新 bundle 回放 `port-fex-to-box64.py` 等适配器，说明新 control 树的精确锚点仍成立。
- 未验证：未重建镜像（等 CI）；新 bundle 未装进运行中容器。
