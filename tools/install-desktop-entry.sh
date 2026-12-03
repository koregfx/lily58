#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_SCRIPT="${SCRIPT_DIR}/lily58_flasher.py"
DESKTOP_DIR="${HOME}/.local/share/applications"
DESKTOP_FILE="${DESKTOP_DIR}/lily58-flasher.desktop"

chmod +x "${APP_SCRIPT}"
mkdir -p "${DESKTOP_DIR}"

cat > "${DESKTOP_FILE}" <<EOF
[Desktop Entry]
Type=Application
Name=Halcyon Lily58 Flasher
Comment=Descargar y flashear firmware ZMK de Halcyon Lily58
Exec=/usr/bin/python3 ${APP_SCRIPT}
Icon=input-keyboard
Terminal=false
Categories=Utility;HardwareSettings;
StartupNotify=true
EOF

chmod +x "${DESKTOP_FILE}"
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${DESKTOP_DIR}" >/dev/null 2>&1 || true
fi

echo "Acceso directo instalado en: ${DESKTOP_FILE}"
echo "Ya puedes abrir 'Halcyon Lily58 Flasher' desde el menú de aplicaciones de Ubuntu."
