# Container state export and restore

The Droidspaces ArmadaOS container rootfs is a single directory on the Android
data partition (`/data/local/Droidspaces/Containers/ArmadaOS/rootfs`). There is no
separate bind mount for `/home` or `/etc`, so rebuilding or rolling the container
destroys every change made by hand: Decky plugins and their settings, `/etc/armada`
tweaks, `/usr/local` build output, systemd drop-ins and user configuration.

`armada-container-state.py` captures that curated delta into a verifiable bundle
and restores it into a fresh container.

## Profiles

`armada-container-state.py profiles` prints the table below.

| Profile | Roots |
| --- | --- |
| `decky` | `/home/<user>/homebrew` (loader, services, plugins, data) |
| `config` | `/etc/armada`, `/var/lib/armada`, `/etc/box64.box64rc` |
| `local` | `/usr/local` |
| `systemd` | `/etc/systemd/system/*.d`, `/usr/lib/systemd/system/*.d`, `/etc/systemd/user`, `~/.config/systemd/user` |
| `user` | `~/.config`, `~/.local/share` |
| `workspace` | Source checkouts under the home directory: `~/Droidspaces-rootfs-KDE-builder` (and its `-main` clone), `~/armadaos-freedom`, `~/freedom-control`, `~/armada-compat`; `.git/objects` stays excluded, so working trees and refs travel but object history does not |
| `etc-system` | `/etc/xdg`, `/etc/environment.d`, `/etc/udev/rules.d`, `/etc/sysctl.d`, `/etc/security/limits.d`, `/etc/modprobe.d`, `/etc/systemd/system`, `/etc/pipewire`, `/etc/wireplumber`, `/etc/dconf` |
| `dotfiles` | `~/.bashrc`, `~/.bash_profile`, `~/.bash_logout`, `~/.profile`, `~/.gitconfig`, `~/.local/bin`, `~/.var` |
| `keys` | `~/.ssh`, `~/.gnupg`, `~/.mozilla` (credentials; off by default) |
| `gamesaves` | Steam cloud saves: `<steam>/userdata/*/*/remote` |
| `steam` | Steam login and client state: `local.vdf` (ConnectCache token), `config/{config,loginusers,libraryfolders}.vdf`, `ssfn*`, `userdata/*/config/{localconfig,shortcuts,compat}.vdf`, `steamapps/*.acf`, `steamapps/compatdata/*/version` |
| `default` | `decky` + `config` + `local` + `systemd` + `user` |
| `all` | every part above, including `steam` and `keys` |

Caches, logs, `__pycache__`, git objects, Steam `compatdata` and `steamapps` are
excluded by default; add `--include`/`--exclude` for anything else. Steam libraries
are intentionally out of scope: they are large and belong to the game install,
not to the container layout.

`steam` and `keys` are never part of `default`: they carry credentials, so they
always have to be asked for explicitly. Steam libraries themselves (`steamapps`
`common`, `shadercache`, `compatdata/*/pfx`) stay out, but the small manifests
that let Steam re-detect installed games and prefixes are kept.

## Bundle format

```
armada-state-<label>-<stamp>/
  manifest.json     schema 1: provenance, roots, excludes, every entry
  payload.tar.zst   tar of the recorded paths (gzip with --no-compress)
  SHA256SUMS        digest of the two files above
```

Every manifest entry records type, mode, uid, gid, mtime and a SHA-256. The
manifest also stores the digest and byte size of the stored payload file, not of
the tar stream inside it.

## Usage

```sh
# capture the default profile into a staging directory
./armada-container-state.py export --out /var/tmp/armada-state --label pre-roll

# only one profile, with an extra path
./armada-container-state.py export --out /var/tmp/armada-state \
    --profile decky --include /home/Gold/.steam/steam/config

# inspect and verify without touching the system
./armada-container-state.py inspect /var/tmp/armada-state/armada-state-pre-roll-20261214-120000
./armada-container-state.py verify  /var/tmp/armada-state/armada-state-pre-roll-20261214-120000

# restore into a fresh container (system paths need root)
sudo ./armada-container-state.py import <bundle> --dry-run
sudo ./armada-container-state.py import <bundle> --overwrite replace
sudo ./armada-container-state.py import <bundle> --only /home/Gold/homebrew
```

`import` verifies the payload digest and every file hash before writing, refuses
paths that escape the restore root, writes through a temporary file plus
`os.replace` with a directory fsync, and reports `create`/`replace`/`unchanged`
counts. `--overwrite keep` leaves differing existing files alone;
`--skip-unwritable` skips paths that would need root instead of failing.

## Moving bundles off the container

The container has no host storage mounted, so a bundle written inside the rootfs
would die with it. Run `host-transfer.sh` on the Android host as root:

```sh
su -c 'sh host-transfer.sh list'
su -c 'sh host-transfer.sh pull armada-state-pre-roll-20261214-120000'
#   rootfs/var/tmp/armada-state/<bundle> -> /data/local/Droidspaces/backups/<bundle>
su -c 'sh host-transfer.sh push armada-state-pre-roll-20261214-120000'
#   /data/local/Droidspaces/backups/<bundle> -> rootfs/var/tmp/armada-state/<bundle>
```

The default destination is `/data/local/Droidspaces/backups`: it survives a
container rebuild and only root can read it. Copied bundles are handed to
`ARMADA_OWNER` (default `1001:1001`) with `u+rwX,go-rwx`, so the container user can
verify them while nobody else can read them. Override `ARMADA_ROOTFS`,
`ARMADA_STAGE`, `ARMADA_SHARED` or `ARMADA_OWNER` if the layout differs.

`/sdcard/Download/...` still works via `ARMADA_SHARED`, but every app with storage
access can read that location, so do not put bundles that contain credentials there.

`pull` also copies `<container>/container.config` into `<bundle>/host/container.config`.
That file lives outside the rootfs and defines the bind mounts, so a bundle without
it cannot describe how the container was configured. It is reference material: the
container-side `import` never touches it. Set `ARMADA_CONTAINER_CONFIG` when the
config sits elsewhere.

## Restore workflow after rolling the container

1. On the old container: `export` (default profile) into `/var/tmp/armada-state`.
2. On the host: `host-transfer.sh pull <bundle>`.
3. Roll or rebuild the container, boot it once so systemd creates the accounts.
4. On the host: `host-transfer.sh push <bundle>`.
5. In the new container: `sudo ./armada-container-state.py verify <bundle>` then
   `sudo ./armada-container-state.py import <bundle> --dry-run` and finally the
   real `import`.
6. Reload the user session (or reboot the container) so Decky and systemd pick up
   the restored units and plugins.

## Steam credentials

The Steam refresh token lives in `<steam>/local.vdf` under
`MachineUserConfigStore/Software/Valve/Steam/ConnectCache` (not in `config.vdf`,
which only holds client settings), and `<steam>/config/loginusers.vdf` records
`AutoLogin`/`RememberPassword`. Restoring both keeps the account signed in and
auto-logged-in after the container is rebuilt.

Because that token is account access, the tool:

* keeps `steam` out of `default`, so it is always an explicit choice;
* records `contains_secrets: true` in the manifest;
* writes the bundle directory `0700` and every file `0600`;
* prints a warning after the export.

Steam root resolution order: `STEAM_ROOT`, then `~/.steam/steam`, then
`~/.local/share/Steam`. In this container `~/.steam/steam` resolves to
`/home/armada/.local/share/Steam`.

## Safety and limits

Conventions are borrowed from armadaos-freedom: schema-1 manifests with strict
validation and type checks (`usr/lib/armada/updates/decky_transaction.py`),
streaming SHA-256, atomic replacement with directory fsync, and the
`/var/lib/armada` state convention.

The tool does not rebuild the image, does not start or stop services, and does not
verify first-boot ordering. It restores files only; a bundle from a different
image version may reference units or paths that no longer exist. Steam game data,
compatdata and shader caches are excluded on purpose.

## Desktop launcher

`armada-container-state.desktop` adds one entry (application menu and the build
user's desktop) that opens `armada-container-state-gui.sh`, a zenity-first wrapper
with a kdialog fallback:

| Menu item | What it does |
| --- | --- |
| 备份 | opens a checklist of the parts below (label, description, size, entry count) with `steam` unchecked, then exports exactly what was ticked |
| 从 bundle 恢复环境 | picks a bundle, shows the `--dry-run` plan, asks for confirmation, then imports with `--overwrite replace` |
| 校验已有 bundle | picks a bundle and runs `verify` |
| 查看 bundle | lists what is staged plus the exact host transfer commands |

Export needs no root. Restore writes `/etc` and `/usr/local`, and the container
session has no polkit authentication agent, so `pkexec` is not used: the wrapper
falls back to `sudo -n` when passwordless sudo works, otherwise it opens `konsole`
with `sudo <command>` and shows the result there.

The checklist is fed by `armada-container-state parts`, which prints one row per
selectable part with its size, entry count and whether it carries credentials, so
the picker never drifts from the profile definitions.

Automation can skip every dialog:

```sh
armada-container-state-gui --selftest                 # verify every staged bundle
armada-container-state-gui --choice=list              # one branch, no menu
armada-container-state-gui --parts=decky,steam        # back up these parts, no picker
```

The image build installs the CLI, the wrapper, the host helper and the desktop
entry (`/usr/local/bin/armada-container-state*`, `/usr/share/applications/`,
`~/Desktop/`). Because the `local` profile captures `/usr/local`, a restore also
brings the tool itself back.
