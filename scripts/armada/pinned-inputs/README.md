# Pinned Armada runtime and Decky inputs

These three bundles are intentional image build inputs. Runtime and Control follow
upstream HEAD as of the last refresh; both passed their own gates plus an isolated
builder replay and a live container restart. A newer armada-decky-sync resolves its
track through updates/decky_channel.py and armada_os.update_target(), so runtime now
pins both of those plus updates/decky_ui.py. A Droidspaces container has no
rpm-ostree, so the lookup yields an empty target, the sync prints "system channel
unavailable" and skips loader seeding; it only exits 75 when no PluginLoader is
executable. configure-armada-decky.py rewrites the account and paths and still
masks the vendor channel drop-in. Compat pins the ds v0.0.1 release. No
node_modules, caches, test output, user settings or Steam data are included.

The 2026-12-24 refresh moved runtime to Freedom 0cc62f14, which refactored
armada-game-launch: the AppImage probing moved into armada_appimage.py, Decky
launch wrappers into armada_launch_plugins.py, and the AppImage helper itself is
armada-image-launch. The base image predates all three, so runtime now pins them
next to the launcher; armada_turnip stays base-image only, exactly as before.
Without them the refreshed launcher dies on ImportError before it can start a
game. The three new files are the only manifest change: the other twelve pinned
runtime paths were untouched upstream between 93a6a0db and 0cc62f14.

The 2026-12-26 refresh moved runtime to Freedom b7eb1e81 (Decky updates now
verify a signed release index) and Control to 889fb2fe (touch gamepad auto-hide,
Y700 resolution presets, sleep log CRLF fix, Steam library tracking). Runtime
now also pins updates/decky_index.py, updates/decky_source.py and
updates/channel_selection.py: the refreshed decky_channel.py reads the selected
channel through channel_selection.read_selected_channel(), which the base image
and the previous pin lack, so every lookup would raise AttributeError without
it. The other pinned runtime paths and every base-image Decky module are
unchanged upstream between the two commits. Control gained
py_modules/armada_control/launch_plugins.py and
py_modules/freedom_touch/game_rumble.py; package-lock.json is unchanged.

| Bundle | Files | Source |
| --- | ---: | --- |
| runtime | 19 | Freedom system_files at the commit recorded in runtime/lock.json |
| control | 46 | Control v2 at the commit recorded in control/lock.json |
| compat | 30 | Compat ds v0.0.1 release at the commit recorded in compat/lock.json |
| prism | 1 | PRISM K1 Flash FP16 weights (Hugging Face mycode002/prism-k1-flash) at the digest in prism/lock.json |

prism is a single binary weight file installed at
usr/share/chromaos/prism/prism_dlss5_multi_400k_fp16.bin, which is the first path
the Mesa-Chromaos PRISM loader probes. The bundle keeps the original upstream
file name and SHA-256 in its provenance block. The weights are only useful when
the ChromaVK driver is present, so the Dockerfile installs them under the same
ENABLE_mesa_ARG/CHROMAVK_ARG gate as the driver build. The launcher keeps neural
super-resolution off by default; the model is there for the opt-in.

Each lock.json records the source revision, build/provenance information, payload
ZIP SHA256, every installed path, file SHA256 and mode. Compat additionally records
the original release ZIP name, SHA256, version and droidspaces target. Its payload
contains every release member, including build-manifest.json, with only the common
armada-compat/ prefix replaced by usr/share/decky-plugins/armada-compat/.

Runtime also pins armada-decky-sync from the same immutable Freedom revision.
Its single-bundle seed path works without bootc/rpm-ostree; newer OS-channel
selection defers fresh Loader installation in a Droidspaces container. The Decky
account adapter masks the vendor 50-armada-decky-channel.conf drop-in so its
armada-specific read-only path and channel pre-start do not affect this image.

Control is captured before the box64 adapter. Runtime and Control are installed
before port-fex-to-box64.py. Compat is installed after the expensive native builds
to preserve their cache; the Dockerfile asserts its release version and target.
Later container patches select the session account and initialize Slay the Spire
2's conservative profile.

The ZIPs use sorted file names, a fixed 1980-01-01 timestamp, regular-file modes,
DEFLATE compression and no directory entries. install-pinned-armada.py validates
the entire archive and every destination before installation. Plugin directories
are replaced so removed upstream modules cannot remain in a newer image.

To update, build and test the selected immutable revisions first (Control: npm ci
then npm run build; Compat ds: npm ci then npm run check). Verify the release ZIP
with scripts/verify_package.py and SHA256SUMS; native ArmadaOS ZIPs are not suitable
for this image. Collect runtime from Freedom's system_files, Control from its
build tree and Compat from the verified release ZIP. Preserve destination paths
and deterministic ZIP rules, update provenance plus archive/per-file hashes, then
run the builder tests and replay the adapters in an isolated root. Do not pin a
local path or a moving branch.

Offline checks can run directly with:

```sh
python3 -m unittest discover -s tests -v
python3 scripts/armada/configure/install-pinned-armada.py --bundle scripts/armada/pinned-inputs/runtime --root /path/to/isolated-root
```

Compat pins the published ds v0.0.1 ZIP: the payload is rebuilt from that archive
with modes normalized to 0644 and verified through isolated installation. v0.0.2
is deliberately not pinned because it narrows the upstream-supported Proton
downloads behind the armada naming; v0.0.1 keeps the wider list. That ZIP was not
redeployed to the live container, so game/UI evidence still belongs to the
release candidate payload. File replay does not verify a complete RootFS build,
first-boot systemd ordering or an image deployment.