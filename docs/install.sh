#!/usr/bin/env bash
set -euo pipefail

# Установщик DECUI и DECUI Studio для Linux
# Использование:
#   curl -fsSL https://leokud.github.io/decui/install.sh | bash

REPO_ARCHIVE_URL="https://github.com/Leokud/decui/archive/refs/heads/master.zip"
LOCAL_BIN="${HOME}/.local/bin"
APPS_DIR="${HOME}/.local/share/applications"
ICONS_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"

info() { printf '\033[1;34m[decui]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[decui]\033[0m %s\n' "$*"; }
err()  { printf '\033[1;31m[decui]\033[0m %s\n' "$*" >&2; }

ensure_path() {
    case ":${PATH}:" in
        *":${LOCAL_BIN}:"*) ;;
        *) export PATH="${LOCAL_BIN}:${PATH}" ;;
    esac
    if [[ -d "${HOME}/.cargo/bin" ]]; then
        case ":${PATH}:" in
            *":${HOME}/.cargo/bin:"*) ;;
            *) export PATH="${HOME}/.cargo/bin:${PATH}" ;;
        esac
    fi
}

install_uv() {
    ensure_path
    if command -v uv >/dev/null 2>&1; then
        info "uv уже установлен: $(uv --version)"
        return
    fi

    info "Устанавливаю uv (менеджер Python и пакетов)..."
    if command -v curl >/dev/null 2>&1; then
        curl -LsSf https://astral.sh/uv/install.sh | sh
    elif command -v wget >/dev/null 2>&1; then
        wget -qO- https://astral.sh/uv/install.sh | sh
    else
        err "Не найден curl или wget. Установите curl и повторите запуск."
        exit 1
    fi
    ensure_path

    if ! command -v uv >/dev/null 2>&1; then
        err "uv установлен, но не найден в PATH. Перезапустите терминал и повторите."
        exit 1
    fi
}

install_decui() {
    info "Устанавливаю Python 3.12+ и DECUI (включая DECUI Studio, PySide6, SQLAlchemy, PyInstaller)..."
    uv tool install --force --python ">=3.12" "decui @ ${REPO_ARCHIVE_URL}"
    uv tool update-shell >/dev/null 2>&1 || true
    ensure_path
}

register_desktop_app() {
    local tool_dir studio_bin icon_src desktop_file
    tool_dir="$(uv tool dir 2>/dev/null || echo "${HOME}/.local/share/uv/tools")/decui"
    studio_bin="${LOCAL_BIN}/decui-studio"
    if [[ ! -x "${studio_bin}" ]]; then
        studio_bin="$(command -v decui-studio || true)"
    fi

    if [[ -z "${studio_bin}" || ! -x "${studio_bin}" ]]; then
        warn "Исполняемый файл decui-studio не найден, ярлык меню приложений не создан."
        return
    fi

    icon_src="$(find "${tool_dir}" -path '*/decui/ui/studio_icon.svg' -print -quit 2>/dev/null || true)"
    mkdir -p "${APPS_DIR}" "${ICONS_DIR}"

    if [[ -n "${icon_src}" && -f "${icon_src}" ]]; then
        cp -f "${icon_src}" "${ICONS_DIR}/decui-studio.svg"
    fi

    desktop_file="${APPS_DIR}/decui-studio.desktop"
    cat > "${desktop_file}" <<EOF
[Desktop Entry]
Type=Application
Name=DECUI Studio
GenericName=Visual ERP Designer
Comment=Визуальный редактор и конструктор приложений DECUI
Exec=${studio_bin} %f
Icon=decui-studio
Terminal=false
Categories=Development;IDE;
StartupNotify=true
StartupWMClass=decui-studio
EOF
    chmod 0644 "${desktop_file}"

    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "${APPS_DIR}" >/dev/null 2>&1 || true
    fi
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -f -t "${HOME}/.local/share/icons/hicolor" >/dev/null 2>&1 || true
    fi

    info "DECUI Studio добавлена в меню приложений: ${desktop_file}"
}

check_linux_qt_note() {
    if command -v ldconfig >/dev/null 2>&1; then
        if ! ldconfig -p 2>/dev/null | grep -q "libxcb-cursor"; then
            warn "Если DECUI Studio не запустится из-за Qt xcb, установите системный пакет libxcb-cursor0 (Ubuntu/Debian: sudo apt install libxcb-cursor0)."
        fi
    fi
}

main() {
    if [[ "$(uname -s)" != "Linux" ]]; then
        err "Этот скрипт предназначен для Linux. Для Windows используйте install.ps1."
        exit 1
    fi

    install_uv
    install_decui
    register_desktop_app
    check_linux_qt_note

    echo ""
    info "Установка завершена!"
    info "Запуск студии из меню приложений: DECUI Studio"
    info "Запуск из терминала: decui-studio  или  decui studio"
    info "Проверка окружения:  decui doctor"
}

main "$@"
