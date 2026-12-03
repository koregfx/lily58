# ZMK Config — Halcyon Lily58

Repositorio de configuración de firmware [ZMK](https://zmk.dev/) para **Halcyon Lily58 (rev2)**, basado en la plantilla oficial [splitkb/zmk-halcyon-config](https://github.com/splitkb/zmk-halcyon-config) y el módulo [splitkb/zmk-halcyon-module](https://github.com/splitkb/zmk-halcyon-module).

## Hardware configurado

| Componente | Valor |
| :--- | :--- |
| Teclado | Halcyon Lily58 (rev2) (`halcyon_lily58`) |
| Controlador | Halcyon Wireless (`halcyon_wireless//zmk`), sin dongle (mitad izquierda como central) |
| Batería | LiPo Battery board (`mod_battery_lipo`) en ambas mitades |
| Módulo mitad izquierda | Halcyon Epaper Display — Forest (`mod_display_epaper_forest` + `mod_epaper_caps` con porcentaje de batería compacto, icono de Caps Lock y logo K en la esquina) |
| Módulo mitad derecha | Halcyon Rotary Encoder (`mod_encoder_right`) — giro: volumen, clic: Play/Pausa |
| ZMK Studio | Habilitado en la mitad central (izquierda) |

## Compilar el firmware (GitHub Actions)

1. Crea un repositorio en GitHub y sube este repo (`git remote add origin <URL>` y `git push -u origin main`).
2. Cada `push` (o ejecución manual desde **Actions → Build ZMK firmware → Run workflow**) compilará automáticamente los archivos `.uf2` definidos en `build.yaml`.
3. Descarga el artefacto `firmware` desde la ejecución completada en la pestaña **Actions**.

El artefacto incluirá:
- Firmware para la mitad **izquierda** (`halcyon_lily58_left` + `mod_battery_lipo` + `mod_display_epaper_forest` + ZMK Studio).
- Firmware para la mitad **derecha** (`halcyon_lily58_right` + `mod_battery_lipo`).

## Flashear el teclado

1. Conecta una mitad por USB al ordenador.
2. Pulsa dos veces el botón de reset del controlador para entrar en modo bootloader (aparecerá como una unidad USB).
3. Copia el archivo `.uf2` correspondiente a esa mitad dentro de la unidad USB. El controlador se reiniciará automáticamente.
4. Repite el proceso con la otra mitad usando su `.uf2` correspondiente.

## Usar ZMK Studio

La mitad izquierda tiene ZMK Studio habilitado (`CONFIG_ZMK_STUDIO=y` y `studio-rpc-usb-uart`):

1. Conecta la mitad izquierda (central) por USB.
2. Abre [ZMK Studio](https://zmk.studio/) en un navegador compatible (Chrome/Edge/Brave) y conecta el dispositivo.
3. Desbloquea ZMK Studio desde el teclado entrando en la capa **Adjust** (mantén **NUMBER + SIMBOL**) y pulsa la tecla **6** (`&studio_unlock`).

## Capas incluidas (`config/halcyon_lily58.keymap`)

Layout adaptado desde tu configuración QMK de Corne a las 58 teclas de la Halcyon Lily58:

- **0 — Base (`QWERTY`):** fila superior numérica (`ESC`, `1–0`, `` ` ``), tap-dance en `LSHFT` (doble toque = `CAPS`), pulgares interiores del Corne (`LGUI`, `NUMBER`, `SPACE` | `RET`, `SIMBOL`, `LALT`) y exteriores (`LALT` / `RGUI`). Las 2 teclas centrales inferiores quedan libres (`&none`) para configurarlas en ZMK Studio.
- **1 — Number:** números, teclas `F1–F12` y flechas en `I/J/K/L`.
- **2 — Symbol:** todos tus símbolos del Corne (`{}`, `()`, `[]`, `<>`, operadores y puntuación).
- **3 — Adjust (`NUMBER + SIMBOL`):**
  - Fila superior izquierda: `BT_CLR` y perfiles Bluetooth `BT_SEL 0..4`.
  - Fila superior derecha: `6` = `&studio_unlock`, esquina derecha (`` ` ``) = `&bootloader` (mitad derecha).
  - Bootloader mitad izquierda (`TAB` → `&bootloader`), reset (`&sys_reset`), controles RGB, multimedia y accesos a las capas **Work** e **Isaac**.
- **4 — Isaac:** capa de juego (`WASD` + flechas); vuelve a Base con la tecla `T`.
- **5 — Work:** navegación con `HOME`/`END`, flechas y `RALT`; vuelve a Base con la tecla `T`.

## App de escritorio para descargar y flashear (`tools/lily58_flasher.py`)

Incluye una aplicación de escritorio GTK3 compatible con **WSL2 (Windows)** y **Ubuntu nativo** que consulta GitHub Actions, descarga la última build `.zip`, detecta automáticamente el teclado en modo bootloader (`INFO_UF2.TXT`, incluyendo unidades USB de Windows como `D:\`/`E:\` desde WSL2) y flashea izquierda o derecha con un botón:

```bash
# Ejecutar directamente (en WSL2 abre la ventana en Windows vía WSLg)
./tools/lily58_flasher.py

# Crear acceso directo en el escritorio de Windows (WSL2)
./tools/install-windows-shortcut.sh

# O en el menú de aplicaciones (Ubuntu nativo)
./tools/install-desktop-entry.sh
```

> Para descargar artefactos desde GitHub Actions, inicia sesión con `gh auth login` o guarda un Personal Access Token (permiso `Actions: Read-only`) en el botón **Token** de la propia app. También puedes cargar un `.zip` descargado manualmente desde el navegador.

## Personalización avanzada (opcional)

- **Keymap por código:** edita `config/halcyon_lily58.keymap`.
- **Opciones Kconfig:** para sobrescribir opciones de ZMK (RGB, tiempos de suspensión, etc.), añade `config/halcyon_lily58.conf`.
- **Reset de emparejamiento Bluetooth:** si necesitas desemparejar las mitades en algún momento, añade temporalmente a `build.yaml`:
  ```yaml
  - board: halcyon_wireless//zmk
    shield: settings_reset
  ```
