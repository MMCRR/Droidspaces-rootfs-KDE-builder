#!/system/bin/sh
# Move an armada-container-state bundle between the Droidspaces container rootfs
# and Android shared storage, so the curated environment survives a container
# rebuild. Run as root on the Android host (su -c ...).
#
#   host-transfer.sh list
#   host-transfer.sh pull <bundle> ...   # rootfs -> ${ARMADA_SHARED:-/data/local/Droidspaces/backups}
#   host-transfer.sh push <bundle> ...   # /sdcard/Download/... -> rootfs
set -u
ROOT=${ARMADA_ROOTFS:-/data/local/Droidspaces/Containers/ArmadaOS/rootfs}
STAGE=${ARMADA_STAGE:-$ROOT/var/tmp/armada-state}
# Default to a root-only directory on the data partition: bundles can carry
# Steam credentials, and /sdcard is readable by every app with storage access.
SHARED=${ARMADA_SHARED:-/data/local/Droidspaces/backups}
# container.config lives outside the rootfs but defines the bind mounts,
# so a backup that skips it cannot describe how the container was set up.
CONTAINER_CONFIG="${ARMADA_CONTAINER_CONFIG:-${ROOT%/rootfs}/container.config}"

if [ "$(id -u)" != "0" ]; then
    echo 'host-transfer: run as root (su -c)' >&2
    exit 4
fi

cmd=${1:-}
shift 2>/dev/null || true

case "$cmd" in
list)
    echo "stage:  $STAGE"
    ls -1 "$STAGE" 2>/dev/null || echo '  (none)'
    echo "shared: $SHARED"
    ls -1 "$SHARED" 2>/dev/null || echo '  (none)'
    ;;
pull|push)
    if [ "$cmd" = pull ]; then
        src=$STAGE
        dst=$SHARED
    else
        src=$SHARED
        dst=$STAGE
    fi
    if [ "$#" -eq 0 ]; then
        echo 'host-transfer: name at least one bundle' >&2
        ls -1 "$src" 2>/dev/null >&2 || true
        exit 2
    fi
    mkdir -p "$dst"
    rc=0
    for name in "$@"; do
        if [ ! -d "$src/$name" ]; then
            echo "host-transfer: missing $src/$name" >&2
            rc=2
            continue
        fi
        rm -rf "$dst/$name"
        if cp -R "$src/$name" "$dst/$name"; then
            # Bundles may contain credentials: hand them to the container user and
            # keep them private instead of widening the mode.
            chown -R "${ARMADA_OWNER:-1001:1001}" "$dst/$name" 2>/dev/null || true
            chmod -R u+rwX,go-rwx "$dst/$name" 2>/dev/null || true
            if [ "$cmd" = pull ] && [ -f "$CONTAINER_CONFIG" ]; then
                # Reference material only: the container cannot restore this.

                mkdir -p "$dst/$name/host"
                cp "$CONTAINER_CONFIG" "$dst/$name/host/container.config" 2>/dev/null || true
                chown -R "${ARMADA_OWNER:-1001:1001}" "$dst/$name/host" 2>/dev/null || true
                chmod -R u+rwX,go-rwx "$dst/$name/host" 2>/dev/null || true
            fi
            sync
            echo "ok  $name  $cmd  $dst/$name"
        else
            echo "host-transfer: copy failed for $name" >&2
            rc=1
        fi
    done
    exit "$rc"
    ;;
*)
    sed -n '2,9p' "$0" >&2
    exit 2
    ;;
esac
