#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_SCRIPT="${SCRIPT_DIR}/lily58_flasher.py"
DISTRO="${WSL_DISTRO_NAME:-Ubuntu-22.04}"
PS_EXE="$(command -v powershell.exe || echo /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe)"

if [[ ! -x "${PS_EXE}" ]]; then
    echo "Error: no se encontró powershell.exe. Ejecuta este script desde WSL2." >&2
    exit 1
fi

chmod +x "${APP_SCRIPT}"

"${PS_EXE}" -NoProfile -NonInteractive -Command "
\$desktop = [Environment]::GetFolderPath('Desktop')
\$lnkPath = Join-Path \$desktop 'Halcyon Lily58 Flasher.lnk'
\$ws = New-Object -ComObject WScript.Shell
\$sc = \$ws.CreateShortcut(\$lnkPath)
\$wslg = Join-Path \$env:WINDIR 'System32\\wslg.exe'
if (Test-Path \$wslg) {
    \$sc.TargetPath = \$wslg
    \$sc.Arguments = '-d ${DISTRO} -- /usr/bin/python3 ${APP_SCRIPT}'
} else {
    \$sc.TargetPath = (Join-Path \$env:WINDIR 'System32\\wsl.exe')
    \$sc.Arguments = '-d ${DISTRO} -- /usr/bin/python3 ${APP_SCRIPT}'
    \$sc.WindowStyle = 7
}
\$sc.Description = 'Descargar y flashear firmware ZMK para Halcyon Lily58'
\$sc.IconLocation = '%SystemRoot%\\System32\\shell32.dll,12'
\$sc.Save()
Write-Host ('Acceso directo creado en: ' + \$lnkPath)
"
