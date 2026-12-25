#!/usr/bin/bash
# Steam launch option: armada-prism %command% (never wrap gamescope itself).
if (( $# == 0 )); then
    printf 'Usage: armada-prism command [args...]\n' >&2
    exit 64
fi

# Keep an explicit override. A missing daemon is not a game startup error.
if [[ -z ${PRISMD_SOCKET:-} ]]; then
    if [[ -S /run/prismd.sock && ! -S /run/anland-prism/prismd.sock ]]; then
        PRISMD_SOCKET=/run/prismd.sock
    else
        PRISMD_SOCKET=/run/anland-prism/prismd.sock
    fi
fi
export PRISMD_SOCKET
if [[ -z ${PRISM_NPU:-} ]]; then
    if [[ -S $PRISMD_SOCKET ]]; then
        PRISM_NPU=1
    else
        PRISM_NPU=0
    fi
fi
export PRISM_NPU
export CHROMAPRISM=${CHROMAPRISM:-inplace}
# The weights ship under the name the Mesa-Chromaos PRISM loader probes first.
# Neural super-resolution stays off unless the player asks for it: the K1 model
# lifts shadows across the whole frame, which reads as a glow over the game.
model=${PRISM_SR_MODEL:-/usr/share/chromaos/prism/prism_dlss5_multi_400k_fp16.bin}
if [[ -f $model && -r $model ]]; then
    export PRISM_SR_MODEL=$model PRISM_NN_SR=${PRISM_NN_SR:-0}
fi
exec "$@"
