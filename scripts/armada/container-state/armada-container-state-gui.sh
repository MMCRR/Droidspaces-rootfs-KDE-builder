#!/usr/bin/env bash
# armada-container-state-gui.sh — 给桌面图标用的图形界面
#
# 一个入口做一件事：备份时先列出可备份的各个部分（含体积与是否敏感），
# 由人勾选要备份哪些，再导出；恢复、校验、查看同理。
#
#   --selftest              不弹窗：列出已有 bundle 并逐个校验
#   --choice=backup|restore|verify|list   直接进入该分支
#   --parts=decky,steam     直接指定备份部分（不弹勾选，供自动化）
set -u
HERE="$(dirname -- "$(readlink -f -- "$0")")"
BIN="$HERE/armada-container-state.py"
[ -x "$BIN" ] || BIN="$HERE/armada-container-state"
[ -x "$BIN" ] || BIN="/usr/local/bin/armada-container-state"
HOST_HELPER="$HERE/host-transfer.sh"
[ -f "$HOST_HELPER" ] || HOST_HELPER="/usr/local/bin/armada-container-state-host"
TITLE="ArmadaOS 容器环境备份"
STAGE="${ARMADA_STAGE:-/var/tmp/armada-state}"
STATE="${XDG_DATA_HOME:-$HOME/.local/share}/armada-container-state"
LOG="$STATE/last-run.log"
mkdir -p "$STATE" "$STAGE" 2>/dev/null || true
SELFTEST=0
CHOICE_PRESET=""
PARTS_PRESET=""
for a in "$@"; do
    case "$a" in
        --selftest) SELFTEST=1 ;;
        --choice=*) CHOICE_PRESET="${a#--choice=}" ;;
        --parts=*) PARTS_PRESET="${a#--parts=}" ;;
    esac
done
have() { command -v "$1" >/dev/null 2>&1; }
interactive() { [ "$SELFTEST" = 0 ] && [ -z "$PARTS_PRESET" ] && { have zenity || have kdialog; }; }

if [ "$SELFTEST" = 1 ]; then
    found=0
    for b in "$STAGE"/armada-state-*; do
        [ -d "$b" ] || continue
        found=1
        echo "== $(basename "$b")"
        "$BIN" verify "$b" || echo "   verify FAILED"
    done
    [ "$found" = 1 ] || echo "no bundles in $STAGE"
    exit 0
fi

if ! interactive; then
    if [ -z "$CHOICE_PRESET" ] && [ -z "$PARTS_PRESET" ]; then
        if have konsole; then exec konsole -e "$BIN" profiles; fi
        exec "$BIN" profiles
    fi
fi

ui_info() {
    if interactive; then
        if have zenity; then zenity --info --title "$TITLE" --width 560 --text "$1" 2>/dev/null
        else kdialog --title "$TITLE" --msgbox "$1" 2>/dev/null; fi
    else
        echo "$1"
    fi
}
ui_error() {
    if interactive; then
        if have zenity; then zenity --error --title "$TITLE" --width 560 --text "$1" 2>/dev/null
        else kdialog --title "$TITLE" --error "$1" 2>/dev/null; fi
    else
        echo "ERROR: $1" >&2
    fi
}
ui_confirm() {
    if interactive; then
        if have zenity; then zenity --question --title "$TITLE" --width 600 --text "$1" 2>/dev/null
        else kdialog --title "$TITLE" --yesno "$1" 2>/dev/null; fi
    else
        return 0
    fi
}
ui_text() {
    if interactive; then
        if have zenity; then zenity --text-info --title "$TITLE" --width 780 --height 460 --filename "$1" 2>/dev/null
        else kdialog --title "$TITLE" --textbox "$1" 800 480 2>/dev/null; fi
    else
        cat "$1" 2>/dev/null
    fi
}
ui_busy() {   # $1=提示  $2...=命令
    local what=$1; shift
    if interactive && have zenity; then
        ( "$@" ) 2>&1 | zenity --progress --pulsate --no-cancel --auto-close \
            --title "$TITLE" --width 460 --text "$what" 2>/dev/null
        return "${PIPESTATUS[0]}"
    fi
    "$@"
}
ui_menu() {   # $1=提示  $2...=key|label
    local prompt=$1; shift
    if have zenity; then
        local args=() first=1
        while [ $# -ge 2 ]; do
            [ $first = 1 ] && { args+=("--column" "选项" "--column" "说明"); first=0; }
            args+=("$1" "$2"); shift 2
        done
        zenity --list --title "$TITLE" --text "$prompt" --width 640 --height 340 \
               --hide-header --print-column=1 "${args[@]}" 2>/dev/null
    else
        kdialog --title "$TITLE" --menu "$prompt" "$@" 2>/dev/null
    fi
}

human() { awk -v b="${1:-0}" 'BEGIN { if (b>=1073741824) printf "%.1f GiB", b/1073741824; else if (b>=1048576) printf "%.1f MiB", b/1048576; else if (b>=1024) printf "%.0f KiB", b/1024; else printf "%d B", b }'; }

host_hint() {
    cat <<EOF

bundle 在容器内：$STAGE
容器没有宿主存储挂载，滚容器前请在 Android 宿主上执行（需要 root）：

  su -c 'sh $HOST_HELPER pull <bundle 名>'

恢复时反向推送：

  su -c 'sh $HOST_HELPER push <bundle 名>'

宿主默认落到 /data/local/Droidspaces/backups（仅 root 可读）。含 Steam 凭据的
bundle 不要拉到 /sdcard：任何有存储权限的应用都能读。
EOF
}

list_bundles() {
    local out="" b
    for b in "$STAGE"/armada-state-*; do
        [ -d "$b" ] && out+="$(basename "$b")"$'\n'
    done
    printf '%s' "$out"
}

pick_bundle() {
    local list name args=() first=1
    list=$(list_bundles)
    if [ -z "$list" ]; then
        ui_error "$STAGE 里没有可用的 bundle。先做一次备份。"
        return 1
    fi
    while IFS= read -r name; do
        [ -n "$name" ] || continue
        if have zenity; then
            [ $first = 1 ] && { args+=("--column" "bundle" "--column" "时间"); first=0; }
            args+=("$name" "$(date -r "$STAGE/$name" '+%Y-%m-%d %H:%M' 2>/dev/null)")
        else
            args+=("$name" "$(date -r "$STAGE/$name" '+%Y-%m-%d %H:%M' 2>/dev/null)")
        fi
    done <<< "$list"
    if have zenity; then
        zenity --list --title "$TITLE" --text "选择要使用的 bundle" --width 660 --height 340 \
               --hide-header --print-column=1 "${args[@]}" 2>/dev/null
    else
        kdialog --title "$TITLE" --menu "选择要使用的 bundle" "${args[@]}" 2>/dev/null
    fi
}

# 列出可备份部分：name<TAB>label<TAB>desc<TAB>bytes<TAB>files<TAB>secret<TAB>state
pick_parts() {   # 输出选中的部分名（空格分隔）
    local rows name label desc bytes files secret state
    rows=$("$BIN" parts 2>/dev/null)
    if [ -z "$rows" ]; then
        ui_error "无法列出可备份部分（$BIN parts 无输出）"
        return 1
    fi
    if have zenity; then
        local args=() checked
        while IFS=$'\t' read -r name label desc bytes files secret state; do
            [ -n "$name" ] || continue
            [ "$secret" = yes ] && checked=FALSE || checked=TRUE
            args+=("$checked" "$name" "$label — $desc" "$(human "$bytes") ($files 项)")
        done <<< "$rows"
        zenity --list --checklist --title "$TITLE" --width 820 --height 420 \
            --text "选择要备份的部分（Steam 登录含账号凭据，默认不勾）" \
            --column "备份" --column "部分" --column "说明" --column "体积" \
            --separator " " --print-column 2 "${args[@]}" 2>/dev/null
    else
        local args=() checked
        while IFS=$'\t' read -r name label desc bytes files secret state; do
            [ -n "$name" ] || continue
            [ "$secret" = yes ] && checked=off || checked=on
            args+=("$name" "$label ($(human "$bytes"))" "$checked")
        done <<< "$rows"
        kdialog --title "$TITLE" --checklist "选择要备份的部分" "${args[@]}" 2>/dev/null | tr '\n' ' '
    fi
}

run_root() {   # $1=描述  $2...=命令
    local what=$1 pw; shift
    if [ "$(id -u)" = 0 ]; then
        "$@"
        return $?
    fi
    if sudo -n true 2>/dev/null; then
        sudo -n "$@"
        return $?
    fi
    # 镜像构建给构建用户设的默认密码是 1234；自动化可用环境变量直接喂给 sudo。
    if [ -n "${ARMADA_SUDO_PASSWORD:-}" ]; then
        printf '%s\n' "$ARMADA_SUDO_PASSWORD" | sudo -S -p '' "$@"
        return $?
    fi
    if interactive && have zenity; then
        pw=$(zenity --password --title "$TITLE" --text "$what 需要 root 密码" 2>/dev/null) || return 0
        [ -n "$pw" ] || return 0
        printf '%s\n' "$pw" | sudo -S -p '' "$@"
        return $?
    fi
    if have konsole; then
        konsole -e bash -lc "$(printf '%q ' sudo "$@"); echo; read -rp '按回车关闭窗口…' _" >/dev/null 2>&1 &
        ui_info "$what 需要 root，已在终端窗口里执行；输入密码并看结果。"
        return 0
    fi
    ui_error "$what 需要 root，但没有可用的终端或免密 sudo。请在终端手动执行：\nsudo $*"
    return 4
}

cmd_backup() {
    local selected args=() profile total=0 secrets=0 rows
    if [ -n "$PARTS_PRESET" ]; then
        selected=$(printf '%s' "$PARTS_PRESET" | tr ',' ' ')
    else
        selected=$(pick_parts) || return 0
    fi
    [ -n "$selected" ] || { ui_info "没有选择任何部分，已取消。"; return 0; }
    # 聚合名（all/default）必须先展开成具体部分，体积合计与凭据判断才准确。
    selected=$("$BIN" expand $selected 2>/dev/null)
    [ -n "$selected" ] || { ui_info "没有选择任何部分，已取消。"; return 0; }
    rows=$("$BIN" parts 2>/dev/null)
    for profile in $selected; do
        args+=(--profile "$profile")
        total=$((total + $(printf '%s\n' "$rows" | awk -F'\t' -v p="$profile" '$1==p{print $4}')))
        [ "$(printf '%s\n' "$rows" | awk -F'\t' -v p="$profile" '$1==p{print $6}')" = yes ] && secrets=1
    done
    local note=""
    if [ "$secrets" = 1 ]; then
        note="\n\n注意：包含 Steam 账号凭据，bundle 以 0700/0600 保存，请勿上传或分享。"
    fi
    if ! ui_confirm "备份到 $STAGE？\n\n部分：$selected\n约 $(human "$total")（未压缩）$note"; then
        return 0
    fi
    ui_busy "正在备份…" "$BIN" export --out "$STAGE" --label desktop "${args[@]}" >"$LOG" 2>&1
    local rc=$?
    { cat "$LOG"; host_hint; } >"$LOG.full" 2>&1
    ui_text "$LOG.full"
    [ "$rc" = 0 ] || ui_error "备份失败，见输出（$LOG）"
    return "$rc"
}

cmd_verify() {
    local bundle rc
    if [ -n "$PARTS_PRESET" ]; then bundle=$(list_bundles | tail -1); else bundle=$(pick_bundle) || return 0; fi
    [ -n "$bundle" ] || return 0
    "$BIN" verify "$STAGE/$bundle" >"$LOG" 2>&1
    rc=$?
    ui_text "$LOG"
    [ "$rc" = 0 ] || ui_error "校验失败：$bundle"
    return "$rc"
}

cmd_restore() {
    local bundle path
    if [ -n "$PARTS_PRESET" ]; then bundle=$(list_bundles | tail -1); else bundle=$(pick_bundle) || return 0; fi
    [ -n "$bundle" ] || return 0
    path="$STAGE/$bundle"
    "$BIN" import "$path" --dry-run >"$LOG" 2>&1
    ui_text "$LOG"
    if ! ui_confirm "按上面的计划恢复到 / 吗？\n\n已存在的不同文件会被替换。需要 root：会弹终端输密码。"; then
        return 0
    fi
    run_root "恢复" "$BIN" import "$path" --overwrite replace
}

cmd_list() {
    local list
    list=$(list_bundles)
    if [ -z "$list" ]; then
        ui_info "$STAGE 里还没有 bundle。"
        return 0
    fi
    { echo "容器内：$STAGE"; echo; ls -lh "$STAGE" | sed 's/^/  /'; host_hint; } >"$LOG" 2>&1
    ui_text "$LOG"
}

choice="$CHOICE_PRESET"
[ -n "$PARTS_PRESET" ] && choice="${choice:-backup}"
if [ -z "$choice" ]; then
    choice=$(ui_menu "选择操作\n\n备份会先列出可备份的部分让你勾选；恢复会写 /etc 与 /usr/local，需要 root。" \
        backup "备份（勾选要备份的部分）" \
        restore "从 bundle 恢复环境" \
        verify "校验已有 bundle" \
        list "查看 bundle 与宿主搬运命令") || exit 0
fi
case "$choice" in
    backup)  cmd_backup ;;
    restore) cmd_restore ;;
    verify)  cmd_verify ;;
    list)    cmd_list ;;
    *) exit 0 ;;
esac
