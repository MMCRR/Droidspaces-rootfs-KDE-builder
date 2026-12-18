#!/bin/sh
# One extra MangoHud level-4 row for the ArmadaOS container.
#
#   box64                an x86-64 game is running through box64-run
#                        (/usr/bin/box64): report the box64 build
#   DXVK / vkd3d-proton  a Wine/Proton game is running: report the renderer
#                        builds from the Proton tool's own version stamps
#
# MangoHud refreshes an exec row continuously, so this stays a couple of small
# reads and prints nothing while neither layer is active.
set -u

PROTON_GLOB=${ARMADA_PROTON_GLOB:-/usr/share/steam/compatibilitytools.d/proton-*}

proton_stamp() { # $1 = directory under lib/wine, $2 = label used in the row
    for dir in $PROTON_GLOB; do
        file="$dir/files/lib/wine/$1/version"
        [ -r "$file" ] || continue
        stamp=$(sed -nE "s/.*$1 \(([^)]*)\).*/$2 \1/p" "$file" | head -n 1)
        [ -n "$stamp" ] && printf '%s' "$stamp"
        return 0
    done
}

row=""
if pgrep -f '/usr/bin/box64' >/dev/null 2>&1; then
    version=$(box64 -v 2>/dev/null |
        sed -nE 's/.*[vV]([0-9][0-9.]*).*/box64 v\1/p' | head -n 1)
    [ -n "$version" ] && row=$version
fi
if pgrep -f 'wineserver|/proton ' >/dev/null 2>&1; then
    dxvk=$(proton_stamp dxvk DXVK)
    vkd3d=$(proton_stamp vkd3d-proton vkd3d-proton)
    for part in "$dxvk" "$vkd3d"; do
        [ -n "$part" ] || continue
        if [ -n "$row" ]; then row="$row | $part"; else row=$part; fi
    done
fi
[ -n "$row" ] && printf '%s\n' "$row"
exit 0
