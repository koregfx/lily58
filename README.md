# ZMK Config — Halcyon Lily58

Repositorio de configuración de firmware [ZMK](https://zmk.dev/) para **Halcyon Lily58 (rev2)**, basado en la plantilla oficial [splitkb/zmk-halcyon-config](https://github.com/splitkb/zmk-halcyon-config) y el módulo [splitkb/zmk-halcyon-module](https://github.com/splitkb/zmk-halcyon-module).

## Hardware configurado

| Componente | Valor |
| :--- | :--- |
| Teclado | Halcyon Lily58 (rev2) (`halcyon_lily58`) |
| Controlador | Halcyon Wireless (`halcyon_wireless//zmk`), sin dongle (mitad izquierda como central) |
| Batería | LiPo Battery board (`mod_battery_lipo`) en ambas mitades |
| Módulo mitad izquierda | Halcyon Epaper Display — Forest (`mod_display_epaper_forest`) |
| Módulo mitad derecha | Ninguno |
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
3. Desbloquea ZMK Studio desde el teclado usando la combinación configurada en el keymap por defecto de `halcyon_lily58`: mantén **Raise** y pulsa la tecla **5** (`&studio_unlock`).

## Personalización avanzada (opcional)

- **Keymap por código:** por defecto se utiliza el keymap incluido en `splitkb/zmk-halcyon-module` (`halcyon_lily58.keymap`). Si prefieres versionar tu keymap en Git, añade `config/halcyon_lily58.keymap`.
- **Opciones Kconfig:** para sobrescribir opciones de ZMK (RGB, tiempos de suspensión, etc.), añade `config/halcyon_lily58.conf`.
- **Reset de emparejamiento Bluetooth:** si necesitas desemparejar las mitades en algún momento, añade temporalmente a `build.yaml`:
  ```yaml
  - board: halcyon_wireless//zmk
    shield: settings_reset
  ```
