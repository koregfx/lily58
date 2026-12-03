#!/usr/bin/env python3
"""
Halcyon Lily58 Flasher — Desktop app for Ubuntu / WSL2 (GTK3)
Downloads latest ZMK firmware artifacts from GitHub Actions and flashes
left/right halves automatically when a UF2 bootloader drive is detected
(supports both native Linux mounts and WSL2 -> Windows removable USB drives).
"""

from __future__ import annotations

import errno
import io
import json
import os
import platform
import shutil
import stat
import subprocess
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional

import gi
import requests

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

REPO_OWNER = "koregfx"
REPO_NAME = "lily58"
GITHUB_API = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}"

CONFIG_DIR = Path.home() / ".config" / "lily58-flasher"
CONFIG_FILE = CONFIG_DIR / "config.json"
CACHE_DIR = Path.home() / ".cache" / "lily58-flasher" / "latest"

UF2_MAGIC_START0 = b"UF2\n"
UF2_MAGIC_START1 = b"\x57\x51\x5d\x9e"

POWERSHELL_CANDIDATES = (
    "powershell.exe",
    "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
)

PS_FIND_UF2_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$res = @()
foreach ($d in Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=2') {
    $root = $d.DeviceID + '\'
    $info = Join-Path $root 'INFO_UF2.TXT'
    if (Test-Path -LiteralPath $info) {
        $lines = Get-Content -LiteralPath $info -TotalCount 5
        $model = ($lines | Where-Object { $_ -like 'Model:*' } | Select-Object -First 1)
        if ($model) { $model = $model.Substring(6).Trim() } else { $model = ($lines | Select-Object -First 1) }
        $res += [PSCustomObject]@{
            drive = $root
            label = if ($d.VolumeName) { $d.VolumeName } else { $d.DeviceID }
            model = if ($model) { $model } else { 'UF2 Bootloader' }
        }
    }
}
if ($res.Count -eq 0) { '[]' } else { ConvertTo-Json -InputObject @($res) -Compress }
"""

CSS = b"""
window {
    background-color: #1e1e2e;
    color: #cdd6f4;
}
.card {
    background-color: #28283d;
    border-radius: 10px;
    padding: 14px;
    border: 1px solid #3b3b58;
}
.title-label {
    font-size: 18px;
    font-weight: bold;
    color: #cdd6f4;
}
.subtitle-label {
    font-size: 12px;
    color: #a6adc8;
}
.section-title {
    font-size: 13px;
    font-weight: bold;
    color: #89b4fa;
}
.status-ok {
    color: #a6e3a1;
    font-weight: bold;
}
.status-warn {
    color: #f9e2af;
    font-weight: bold;
}
.status-err {
    color: #f38ba8;
    font-weight: bold;
}
.status-muted {
    color: #9399b2;
}
.flash-btn {
    background-image: none;
    background-color: #89b4fa;
    color: #11111b;
    font-weight: bold;
    font-size: 14px;
    padding: 12px 16px;
    border-radius: 8px;
    border: none;
}
.flash-btn:hover {
    background-color: #b4befe;
}
.flash-btn:disabled {
    background-color: #45475a;
    color: #7f849c;
}
.armed-btn {
    background-image: none;
    background-color: #f9e2af;
    color: #11111b;
    font-weight: bold;
    font-size: 14px;
    padding: 12px 16px;
    border-radius: 8px;
    border: none;
}
.secondary-btn {
    background-image: none;
    background-color: #313244;
    color: #cdd6f4;
    border: 1px solid #45475a;
    border-radius: 7px;
    padding: 7px 12px;
}
.secondary-btn:hover {
    background-color: #45475a;
}
textview, textview text {
    background-color: #181825;
    color: #bac2de;
    font-family: monospace;
    font-size: 11px;
}
"""


def is_wsl() -> bool:
    return bool(os.environ.get("WSL_DISTRO_NAME")) or "microsoft" in platform.release().lower()


def find_powershell() -> Optional[str]:
    for cand in POWERSHELL_CANDIDATES:
        resolved = shutil.which(cand) or (cand if Path(cand).is_file() else None)
        if resolved:
            return resolved
    return None


def to_windows_path(linux_path: Path) -> str:
    if shutil.which("wslpath"):
        res = subprocess.run(
            ["wslpath", "-w", str(linux_path)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    distro = os.environ.get("WSL_DISTRO_NAME", "Ubuntu-22.04")
    win_rel = str(linux_path.resolve()).replace("/", "\\")
    return f"\\\\wsl.localhost\\{distro}{win_rel}"


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    os.chmod(CONFIG_FILE, stat.S_IRUSR | stat.S_IWUSR)


def read_gh_hosts_token() -> Optional[str]:
    """Read oauth_token for github.com from ~/.config/gh/hosts.yml (supports gh 2.4.0+)."""
    gh_dir = Path(os.environ.get("GH_CONFIG_DIR") or (Path.home() / ".config" / "gh"))
    hosts_file = gh_dir / "hosts.yml"
    if not hosts_file.is_file():
        return None
    try:
        in_github = False
        for raw_line in hosts_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            indent = len(raw_line) - len(raw_line.lstrip(" "))
            if indent == 0:
                in_github = stripped.startswith("github.com:")
                continue
            if in_github and stripped.startswith("oauth_token:"):
                val = stripped.split(":", 1)[1].strip().strip("'\"")
                if val:
                    return val
    except Exception:
        pass
    return None


def find_gh_binary() -> Optional[str]:
    for cand in (
        "gh",
        "/usr/bin/gh",
        "/usr/local/bin/gh",
        "/snap/bin/gh",
        str(Path.home() / ".local" / "bin" / "gh"),
    ):
        resolved = shutil.which(cand) or (cand if Path(cand).is_file() else None)
        if resolved:
            return resolved
    return None


def get_github_token() -> Optional[str]:
    cfg = load_config()
    token = (cfg.get("github_token") or "").strip()
    if token:
        return token
    env_token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    if env_token:
        return env_token
    gh_bin = find_gh_binary()
    if gh_bin:
        try:
            res = subprocess.run(
                [gh_bin, "auth", "token"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except Exception:
            pass
    return read_gh_hosts_token()


def is_valid_uf2(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            header = f.read(8)
        return len(header) == 8 and header[:4] == UF2_MAGIC_START0 and header[4:8] == UF2_MAGIC_START1
    except Exception:
        return False


def find_uf2_drives_windows() -> list[dict]:
    """Detect removable Windows USB drives containing INFO_UF2.TXT from WSL."""
    ps = find_powershell()
    if not ps:
        return []
    try:
        res = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command", PS_FIND_UF2_SCRIPT],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        raw = json.loads(res.stdout.strip())
        if isinstance(raw, dict):
            raw = [raw]
        drives: list[dict] = []
        for item in raw:
            drive_root = item.get("drive")
            if not drive_root:
                continue
            drives.append(
                {
                    "backend": "windows",
                    "display_path": drive_root,
                    "win_root": drive_root,
                    "label": item.get("label") or drive_root,
                    "model": item.get("model") or "UF2 Bootloader",
                }
            )
        return drives
    except Exception:
        return []


def find_uf2_drives_linux() -> list[dict]:
    """Return mounted native Linux UF2 bootloader drives by checking for INFO_UF2.TXT."""
    candidates: list[Path] = []
    user = os.environ.get("USER", "")
    search_roots = [
        Path("/media") / user,
        Path("/run/media") / user,
        Path("/media"),
        Path("/mnt"),
    ]
    seen: set[Path] = set()
    for root in search_roots:
        if not root.is_dir():
            continue
        try:
            for entry in root.iterdir():
                if entry.is_dir():
                    resolved = entry.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        candidates.append(resolved)
        except PermissionError:
            continue

    drives: list[dict] = []
    for mount in candidates:
        info_file = mount / "INFO_UF2.TXT"
        if info_file.is_file():
            model = ""
            bootloader = ""
            try:
                for line in info_file.read_text(errors="ignore").splitlines():
                    if line.startswith("Model:"):
                        model = line.split(":", 1)[1].strip()
                    elif not bootloader and line.strip():
                        bootloader = line.strip()
            except Exception:
                pass
            drives.append(
                {
                    "backend": "linux",
                    "display_path": str(mount),
                    "path": mount,
                    "label": mount.name,
                    "model": model or bootloader or "UF2 Bootloader",
                }
            )
    return drives


def try_automount_uf2_block_device() -> Optional[str]:
    """On native Linux, if an unmounted USB bootloader partition exists, mount via udisksctl."""
    if is_wsl() or not shutil.which("lsblk") or not shutil.which("udisksctl"):
        return None
    try:
        res = subprocess.run(
            ["lsblk", "-J", "-o", "NAME,LABEL,MOUNTPOINT,TRAN,RM"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if res.returncode != 0:
            return None
        data = json.loads(res.stdout)
    except Exception:
        return None

    def walk(devices: list[dict], parent_usb: bool = False):
        for dev in devices:
            is_usb = parent_usb or (dev.get("tran") == "usb")
            label = (dev.get("label") or "").upper()
            mnt = dev.get("mountpoint")
            if is_usb and not mnt and any(
                k in label for k in ("BOOT", "HALCYON", "NICENANO", "UF2", "NRF52")
            ):
                dev_path = f"/dev/{dev['name']}"
                m = subprocess.run(
                    ["udisksctl", "mount", "-b", dev_path],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if m.returncode == 0:
                    return dev_path
            children = dev.get("children") or []
            found = walk(children, is_usb)
            if found:
                return found
        return None

    return walk(data.get("blockdevices") or [])


def find_uf2_bootloader_drives() -> list[dict]:
    if is_wsl():
        win_drives = find_uf2_drives_windows()
        if win_drives:
            return win_drives
    return find_uf2_drives_linux()


def discover_cached_uf2() -> tuple[Optional[Path], Optional[Path]]:
    left_uf2: Optional[Path] = None
    right_uf2: Optional[Path] = None
    if not CACHE_DIR.is_dir():
        return None, None
    for f in sorted(CACHE_DIR.glob("*.uf2")):
        name = f.name.lower()
        if "left" in name:
            left_uf2 = f
        elif "right" in name:
            right_uf2 = f
    return left_uf2, right_uf2


class Lily58FlasherWindow(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(title="Halcyon Lily58 Flasher")
        self.set_default_size(610, 630)
        self.set_border_width(14)

        self.wsl_mode = is_wsl()
        self.left_uf2: Optional[Path] = None
        self.right_uf2: Optional[Path] = None
        self.latest_run: Optional[dict] = None
        self.current_drive: Optional[dict] = None
        self.armed_side: Optional[str] = None  # "left" | "right" | None
        self.is_flashing: bool = False
        self.is_downloading: bool = False
        self._poll_busy: bool = False

        self._apply_css()
        self._build_ui()
        self._load_local_cache()

        if self.wsl_mode:
            ps = find_powershell()
            if ps:
                self._log("Modo WSL2 activo: detectando unidades bootloader USB de Windows.")
            else:
                self._log("⚠️ WSL2 detectado pero no se encontró powershell.exe en PATH.")

        # Poll bootloader drives in background thread every 1.5s (never blocks UI)
        GLib.timeout_add(1500, self._schedule_poll)
        self._refresh_github_status()

    def _apply_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add(root)

        # Header
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label="⌨️  Halcyon Lily58 Flasher")
        title.set_xalign(0)
        title.get_style_context().add_class("title-label")
        mode_tag = " · WSL2 → USB Windows" if self.wsl_mode else " · Linux"
        subtitle = Gtk.Label(label=f"github.com/{REPO_OWNER}/{REPO_NAME}{mode_tag}")
        subtitle.set_xalign(0)
        subtitle.get_style_context().add_class("subtitle-label")
        title_box.pack_start(title, False, False, 0)
        title_box.pack_start(subtitle, False, False, 0)
        header.pack_start(title_box, True, True, 0)

        self.token_btn = Gtk.Button(label="🔑 Token")
        self.token_btn.get_style_context().add_class("secondary-btn")
        self.token_btn.set_tooltip_text("Configurar token de GitHub para descargar builds automáticamente")
        self.token_btn.connect("clicked", self._on_configure_token)
        header.pack_end(self.token_btn, False, False, 0)

        self.refresh_btn = Gtk.Button(label="🔄 Actualizar")
        self.refresh_btn.get_style_context().add_class("secondary-btn")
        self.refresh_btn.connect("clicked", lambda *_: self._refresh_github_status())
        header.pack_end(self.refresh_btn, False, False, 0)
        root.pack_start(header, False, False, 0)

        # Card 1: GitHub Actions & Firmware files
        fw_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        fw_card.get_style_context().add_class("card")

        fw_title = Gtk.Label(label="1. Firmware (GitHub Actions)")
        fw_title.set_xalign(0)
        fw_title.get_style_context().add_class("section-title")
        fw_card.pack_start(fw_title, False, False, 0)

        self.build_status_lbl = Gtk.Label(label="Consultando última build en GitHub...")
        self.build_status_lbl.set_xalign(0)
        self.build_status_lbl.set_line_wrap(True)
        fw_card.pack_start(self.build_status_lbl, False, False, 0)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.download_btn = Gtk.Button(label="⬇ Descargar última build")
        self.download_btn.get_style_context().add_class("secondary-btn")
        self.download_btn.connect("clicked", self._on_download_latest)
        btn_row.pack_start(self.download_btn, True, True, 0)

        self.open_zip_btn = Gtk.Button(label="📂 Cargar .zip local")
        self.open_zip_btn.get_style_context().add_class("secondary-btn")
        self.open_zip_btn.connect("clicked", self._on_open_local_zip)
        btn_row.pack_start(self.open_zip_btn, False, False, 0)
        fw_card.pack_start(btn_row, False, False, 0)

        self.files_lbl = Gtk.Label(label="Sin archivos .uf2 descargados todavía.")
        self.files_lbl.set_xalign(0)
        self.files_lbl.set_line_wrap(True)
        self.files_lbl.get_style_context().add_class("subtitle-label")
        fw_card.pack_start(self.files_lbl, False, False, 0)

        root.pack_start(fw_card, False, False, 0)

        # Card 2: Bootloader status & Flash controls
        flash_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        flash_card.get_style_context().add_class("card")

        flash_title = Gtk.Label(label="2. Flashear teclado")
        flash_title.set_xalign(0)
        flash_title.get_style_context().add_class("section-title")
        flash_card.pack_start(flash_title, False, False, 0)

        self.drive_lbl = Gtk.Label(label="⚪ Esperando teclado en modo bootloader...")
        self.drive_lbl.set_xalign(0)
        self.drive_lbl.set_line_wrap(True)
        flash_card.pack_start(self.drive_lbl, False, False, 0)

        hints = Gtk.Label(
            label=(
                "Atajos bootloader por USB:\n"
                "• Izquierda: NUMBER + SIMBOL + TAB  (o doble clic al reset)\n"
                "• Derecha:  NUMBER + SIMBOL + `  (esquina sup. derecha, o doble clic al reset)"
            )
        )
        hints.set_xalign(0)
        hints.set_line_wrap(True)
        hints.get_style_context().add_class("subtitle-label")
        flash_card.pack_start(hints, False, False, 0)

        flash_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.flash_left_btn = Gtk.Button(label="⚡ Flashear Izquierda")
        self.flash_left_btn.get_style_context().add_class("flash-btn")
        self.flash_left_btn.connect("clicked", lambda *_: self._on_flash_clicked("left"))
        flash_btns.pack_start(self.flash_left_btn, True, True, 0)

        self.flash_right_btn = Gtk.Button(label="⚡ Flashear Derecha")
        self.flash_right_btn.get_style_context().add_class("flash-btn")
        self.flash_right_btn.connect("clicked", lambda *_: self._on_flash_clicked("right"))
        flash_btns.pack_start(self.flash_right_btn, True, True, 0)
        flash_card.pack_start(flash_btns, False, False, 0)

        self.cancel_arm_btn = Gtk.Button(label="Cancelar espera")
        self.cancel_arm_btn.get_style_context().add_class("secondary-btn")
        self.cancel_arm_btn.connect("clicked", self._on_cancel_arm)
        self.cancel_arm_btn.set_no_show_all(True)
        flash_card.pack_start(self.cancel_arm_btn, False, False, 0)

        root.pack_start(flash_card, False, False, 0)

        # Card 3: Log
        log_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        log_card.get_style_context().add_class("card")

        log_title = Gtk.Label(label="Registro")
        log_title.set_xalign(0)
        log_title.get_style_context().add_class("section-title")
        log_card.pack_start(log_title, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_min_content_height(130)
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_buf = self.log_view.get_buffer()
        scroll.add(self.log_view)
        log_card.pack_start(scroll, True, True, 0)

        root.pack_start(log_card, True, True, 0)

    def _log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")

        def _append():
            end_iter = self.log_buf.get_end_iter()
            self.log_buf.insert(end_iter, f"[{ts}] {msg}\n")
            mark = self.log_buf.create_mark(None, self.log_buf.get_end_iter(), False)
            self.log_view.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)
            return False

        GLib.idle_add(_append)

    def _load_local_cache(self) -> None:
        self.left_uf2, self.right_uf2 = discover_cached_uf2()
        self._update_files_ui()

    def _update_files_ui(self) -> None:
        parts = []
        if self.left_uf2 and self.left_uf2.exists():
            mtime = datetime.fromtimestamp(self.left_uf2.stat().st_mtime).strftime("%d/%m %H:%M")
            parts.append(f"• Izquierda: {self.left_uf2.name} ({mtime})")
        else:
            parts.append("• Izquierda: no disponible")

        if self.right_uf2 and self.right_uf2.exists():
            mtime = datetime.fromtimestamp(self.right_uf2.stat().st_mtime).strftime("%d/%m %H:%M")
            parts.append(f"• Derecha:   {self.right_uf2.name} ({mtime})")
        else:
            parts.append("• Derecha:   no disponible")

        self.files_lbl.set_text("\n".join(parts))
        self._update_buttons_state()

    def _update_buttons_state(self) -> None:
        busy = self.is_flashing or self.is_downloading
        self.download_btn.set_sensitive(not busy)
        self.open_zip_btn.set_sensitive(not busy)
        self.flash_left_btn.set_sensitive(not busy and self.left_uf2 is not None)
        self.flash_right_btn.set_sensitive(not busy and self.right_uf2 is not None)

        for side, btn, base_label in (
            ("left", self.flash_left_btn, "⚡ Flashear Izquierda"),
            ("right", self.flash_right_btn, "⚡ Flashear Derecha"),
        ):
            ctx = btn.get_style_context()
            if self.armed_side == side:
                ctx.remove_class("flash-btn")
                ctx.add_class("armed-btn")
                btn.set_label(f"⏳ Esperando bootloader ({'Izq' if side == 'left' else 'Der'})...")
            else:
                ctx.remove_class("armed-btn")
                ctx.add_class("flash-btn")
                btn.set_label(base_label)

        if self.armed_side and not self.is_flashing:
            self.cancel_arm_btn.show()
        else:
            self.cancel_arm_btn.hide()

    def _set_status_style(self, label: Gtk.Label, cls: str) -> None:
        ctx = label.get_style_context()
        for c in ("status-ok", "status-warn", "status-err", "status-muted"):
            ctx.remove_class(c)
        ctx.add_class(cls)

    def _refresh_github_status(self) -> None:
        self.build_status_lbl.set_text("Consultando última build en GitHub...")
        self._set_status_style(self.build_status_lbl, "status-muted")

        def worker():
            headers = {"Accept": "application/vnd.github+json"}
            token = get_github_token()
            if token:
                headers["Authorization"] = f"Bearer {token}"
            try:
                r = requests.get(f"{GITHUB_API}/actions/runs?per_page=5", headers=headers, timeout=10)
                if r.status_code != 200:
                    raise RuntimeError(f"GitHub API HTTP {r.status_code}: {r.text[:140]}")
                runs = r.json().get("workflow_runs") or []
                if not runs:
                    GLib.idle_add(self._set_build_status, "No hay ejecuciones de GitHub Actions aún.", "status-warn", None)
                    return
                latest = runs[0]
                status = latest.get("status")
                conclusion = latest.get("conclusion")
                sha = (latest.get("head_sha") or "")[:7]
                msg = (latest.get("head_commit") or {}).get("message", "").splitlines()[0]
                created = (latest.get("updated_at") or "").replace("T", " ").replace("Z", " UTC")

                if status == "completed" and conclusion == "success":
                    text = f"🟢 Última build lista ({sha}): {msg}\nActualizada: {created}"
                    cls = "status-ok"
                elif status in ("queued", "in_progress"):
                    text = f"🟡 Compilando ahora ({sha}): {msg}"
                    cls = "status-warn"
                else:
                    text = f"🔴 Última build: {status}/{conclusion} ({sha}): {msg}"
                    cls = "status-err"

                best_run = next(
                    (run for run in runs if run.get("status") == "completed" and run.get("conclusion") == "success"),
                    None,
                )
                GLib.idle_add(self._set_build_status, text, cls, best_run)
                self._log(f"Build más reciente: {sha} ({status}/{conclusion}) — {msg}")
            except Exception as e:
                GLib.idle_add(self._set_build_status, f"Error consultando GitHub: {e}", "status-err", None)
                self._log(f"Error al consultar GitHub: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def _set_build_status(self, text: str, cls: str, best_run: Optional[dict]) -> bool:
        self.latest_run = best_run
        self.build_status_lbl.set_text(text)
        self._set_status_style(self.build_status_lbl, cls)
        return False

    def _on_configure_token(self, *_) -> None:
        dialog = Gtk.Dialog(
            title="Token de GitHub",
            transient_for=self,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.add_buttons(
            "Cancelar", Gtk.ResponseType.CANCEL,
            "Guardar", Gtk.ResponseType.OK,
        )
        dialog.set_default_size(460, 180)
        box = dialog.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)

        info = Gtk.Label(
            label=(
                "GitHub exige autenticación para descargar artefactos de Actions.\n"
                "Si ya hiciste `gh auth login`, no hace falta poner nada aquí.\n"
                "Si no, pega un Personal Access Token (permiso Actions: Read-only):"
            )
        )
        info.set_xalign(0)
        info.set_line_wrap(True)
        box.pack_start(info, False, False, 0)

        entry = Gtk.Entry()
        entry.set_visibility(False)
        entry.set_placeholder_text("github_pat_... o ghp_...")
        existing = load_config().get("github_token", "")
        if existing:
            entry.set_text(existing)
        box.pack_start(entry, False, False, 0)

        dialog.show_all()
        resp = dialog.run()
        token_val = entry.get_text().strip()
        dialog.destroy()

        if resp == Gtk.ResponseType.OK:
            cfg = load_config()
            if token_val:
                cfg["github_token"] = token_val
                save_config(cfg)
                self._log("Token de GitHub guardado en ~/.config/lily58-flasher/config.json (chmod 600).")
            else:
                cfg.pop("github_token", None)
                save_config(cfg)
                self._log("Token local eliminado.")
            self._refresh_github_status()

    def _on_download_latest(self, *_) -> None:
        token = get_github_token()
        if not token:
            self._log("Se necesita token de GitHub (o `gh auth login`) para descargar artefactos.")
            self._on_configure_token()
            token = get_github_token()
            if not token:
                return

        self.is_downloading = True
        self._update_buttons_state()
        self._log("Descargando último artefacto 'firmware' de GitHub Actions...")

        def worker():
            headers = {
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
            }
            try:
                run = self.latest_run
                if not run:
                    r = requests.get(f"{GITHUB_API}/actions/runs?per_page=10", headers=headers, timeout=10)
                    r.raise_for_status()
                    runs = r.json().get("workflow_runs") or []
                    run = next(
                        (x for x in runs if x.get("status") == "completed" and x.get("conclusion") == "success"),
                        None,
                    )
                if not run:
                    raise RuntimeError("No se encontró ninguna build completada con éxito.")

                run_id = run["id"]
                sha = (run.get("head_sha") or "")[:7]
                ar = requests.get(f"{GITHUB_API}/actions/runs/{run_id}/artifacts", headers=headers, timeout=10)
                ar.raise_for_status()
                artifacts = ar.json().get("artifacts") or []
                fw_art = next((a for a in artifacts if not a.get("expired")), None)
                if not fw_art:
                    raise RuntimeError("La build no tiene artefactos disponibles (o expiraron).")

                dl_url = fw_art["archive_download_url"]
                self._log(f"Descargando artefacto '{fw_art['name']}' del commit {sha}...")
                zr = requests.get(dl_url, headers=headers, timeout=60, allow_redirects=True)
                if zr.status_code in (401, 403):
                    raise RuntimeError(
                        "Token sin permisos suficientes (HTTP "
                        f"{zr.status_code}). Asegúrate de dar permiso 'Actions: Read'."
                    )
                zr.raise_for_status()

                self._extract_zip_bytes(zr.content)
                self._log(f"✅ Firmware del commit {sha} descargado y listo para flashear.")
            except Exception as e:
                self._log(f"❌ Error descargando build: {e}")
            finally:
                def done():
                    self.is_downloading = False
                    self._load_local_cache()
                    return False

                GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _extract_zip_bytes(self, raw_bytes: bytes) -> None:
        if CACHE_DIR.exists():
            shutil.rmtree(CACHE_DIR)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

        extracted = 0
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            for member in zf.namelist():
                if member.lower().endswith(".uf2"):
                    out_name = Path(member).name
                    out_path = CACHE_DIR / out_name
                    out_path.write_bytes(zf.read(member))
                    if not is_valid_uf2(out_path):
                        out_path.unlink(missing_ok=True)
                        raise RuntimeError(f"Archivo .uf2 inválido: {out_name}")
                    extracted += 1
        if extracted == 0:
            raise RuntimeError("El .zip no contenía ningún archivo .uf2.")

    def _on_open_local_zip(self, *_) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Seleccionar firmware.zip",
            parent=self,
            action=Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            "Cancelar", Gtk.ResponseType.CANCEL,
            "Abrir", Gtk.ResponseType.OK,
        )
        # In WSL, start in Windows Downloads folder if accessible
        if self.wsl_mode:
            win_users = Path("/mnt/c/Users")
            if win_users.is_dir():
                for candidate in win_users.iterdir():
                    dl = candidate / "Downloads"
                    if dl.is_dir() and candidate.name not in ("Public", "Default", "All Users"):
                        dialog.set_current_folder(str(dl))
                        break

        flt = Gtk.FileFilter()
        flt.set_name("Archivos firmware (*.zip, *.uf2)")
        flt.add_pattern("*.zip")
        flt.add_pattern("*.uf2")
        dialog.add_filter(flt)

        resp = dialog.run()
        filename = dialog.get_filename()
        dialog.destroy()

        if resp != Gtk.ResponseType.OK or not filename:
            return

        path = Path(filename)
        try:
            if path.suffix.lower() == ".zip":
                self._extract_zip_bytes(path.read_bytes())
                self._log(f"✅ Extraídos .uf2 desde {path.name}")
            elif path.suffix.lower() == ".uf2":
                if not is_valid_uf2(path):
                    raise RuntimeError("El archivo seleccionado no es un .uf2 válido.")
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, CACHE_DIR / path.name)
                self._log(f"✅ Cargado {path.name}")
            self._load_local_cache()
        except Exception as e:
            self._log(f"❌ Error cargando archivo: {e}")

    def _schedule_poll(self) -> bool:
        if self.is_flashing or self._poll_busy:
            return True
        self._poll_busy = True

        def worker():
            try:
                drives = find_uf2_bootloader_drives()
                if not drives and not self.wsl_mode:
                    mounted_dev = try_automount_uf2_block_device()
                    if mounted_dev:
                        self._log(f"Montada automáticamente unidad bootloader ({mounted_dev}).")
                        drives = find_uf2_bootloader_drives()
                GLib.idle_add(self._apply_poll_result, drives)
            finally:
                self._poll_busy = False

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _apply_poll_result(self, drives: list[dict]) -> bool:
        if self.is_flashing:
            return False

        if drives:
            drv = drives[0]
            changed = (
                self.current_drive is None
                or self.current_drive["display_path"] != drv["display_path"]
            )
            self.current_drive = drv
            self.drive_lbl.set_text(
                f"🟢 Bootloader detectado: {drv['label']} ({drv['model']}) — {drv['display_path']}"
            )
            self._set_status_style(self.drive_lbl, "status-ok")
            if changed:
                self._log(f"Detectado teclado en bootloader: {drv['display_path']} ({drv['model']})")
            if self.armed_side:
                side = self.armed_side
                self.armed_side = None
                self._start_flash(side, drv)
        else:
            if self.current_drive is not None:
                self._log("Unidad bootloader desconectada.")
            self.current_drive = None
            if self.armed_side:
                side_es = "IZQUIERDA" if self.armed_side == "left" else "DERECHA"
                self.drive_lbl.set_text(
                    f"🟡 Esperando que pongas la mitad {side_es} en modo bootloader..."
                )
                self._set_status_style(self.drive_lbl, "status-warn")
            else:
                self.drive_lbl.set_text("⚪ Esperando teclado en modo bootloader...")
                self._set_status_style(self.drive_lbl, "status-muted")

        return False

    def _on_flash_clicked(self, side: str) -> None:
        uf2 = self.left_uf2 if side == "left" else self.right_uf2
        if not uf2 or not uf2.exists():
            self._log("❌ Descarga o carga primero el firmware.")
            return

        if self.current_drive:
            self._start_flash(side, self.current_drive)
        else:
            self.armed_side = side
            side_es = "izquierda" if side == "left" else "derecha"
            shortcut = "NUMBER + SIMBOL + TAB" if side == "left" else "NUMBER + SIMBOL + `"
            self._log(
                f"⏳ Armado para flashear mitad {side_es}. Conéctala por USB y pulsa {shortcut} (o doble reset)."
            )
            self._update_buttons_state()

    def _on_cancel_arm(self, *_) -> None:
        self.armed_side = None
        self._log("Espera de flasheo cancelada.")
        self._update_buttons_state()

    def _flash_via_windows(self, uf2: Path, drive: dict) -> None:
        ps = find_powershell()
        if not ps:
            raise RuntimeError("No se encontró powershell.exe para copiar a la unidad de Windows.")
        win_src = to_windows_path(uf2)
        win_dest = drive["win_root"] + uf2.name
        ps_cmd = (
            f"$ErrorActionPreference = 'Stop'; "
            f"Copy-Item -LiteralPath '{win_src}' -Destination '{win_dest}' -Force"
        )
        res = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if res.returncode != 0:
            err = (res.stderr or res.stdout or "").strip()
            # nRF52840 reboots immediately on last block; verify if drive disappeared (success)
            time.sleep(1.2)
            still_there = any(
                d["display_path"] == drive["display_path"] for d in find_uf2_drives_windows()
            )
            if still_there:
                raise RuntimeError(err or f"PowerShell error {res.returncode}")

    def _flash_via_linux(self, uf2: Path, drive: dict) -> None:
        dest = drive["path"] / uf2.name
        data = uf2.read_bytes()
        try:
            with dest.open("wb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
        except OSError as oe:
            if oe.errno not in (errno.EIO, errno.ENODEV, errno.EROFS, errno.ENXIO):
                raise
        os.sync()

    def _start_flash(self, side: str, drive: dict) -> None:
        uf2 = self.left_uf2 if side == "left" else self.right_uf2
        if not uf2 or not uf2.exists():
            return

        self.is_flashing = True
        self._update_buttons_state()
        side_es = "izquierda" if side == "left" else "derecha"
        self._log(
            f"⚡ Flasheando mitad {side_es}: copiando {uf2.name} → {drive['display_path']} ..."
        )

        def worker():
            try:
                if not is_valid_uf2(uf2):
                    raise RuntimeError("El archivo .uf2 no tiene cabecera válida.")
                if drive["backend"] == "windows":
                    self._flash_via_windows(uf2, drive)
                else:
                    self._flash_via_linux(uf2, drive)
                time.sleep(1.0)
                self._log(
                    f"✅ ¡Mitad {side_es} flasheada correctamente! El controlador se está reiniciando."
                )
            except Exception as e:
                self._log(f"❌ Error flasheando mitad {side_es}: {e}")
            finally:
                def done():
                    self.is_flashing = False
                    self.current_drive = None
                    self._update_buttons_state()
                    return False

                GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()


def main() -> None:
    win = Lily58FlasherWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
