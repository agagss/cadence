"""
extensions/quick_ask/setup_env.py - "⚙ Set up for this computer" in the Quick Ask window.

detect() works out the operating system, and on Linux the session (X11 / Wayland) and the
desktop. auto_setup() then picks the trigger that can work there and does what it can:

    x11, windows   in-app Alt+A (pynput hears every key); checks what is missing
    macos          in-app Ctrl+Option+A (Option+A types "å"); opens the Accessibility
                   privacy settings, where the terminal / Python must be allowed
    gnome          Wayland + GNOME: adds the custom shortcut Alt+A -> shortcut.py
                   (shortcut.setup_gnome_shortcut, read back to be sure)
    kde, sway,     Wayland, other desktops: the System-shortcut trigger, and the exact
    hyprland,      steps / config line for that desktop (they cannot be set from here
    wayland        reliably)
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from extensions.quick_ask.listener import missing_dependency
from extensions.quick_ask.shortcut import setup_gnome_shortcut, shortcut_command

# the kind -> the trigger it uses ("shortcut" = a system shortcut runs shortcut.py)
KIND_TRIGGER = {"x11": "alt+a", "windows": "alt+a", "macos": "ctrl+alt+a",
                "gnome": "shortcut", "kde": "shortcut", "sway": "shortcut",
                "hyprland": "shortcut", "wayland": "shortcut"}


def _wayland_running() -> bool:
    """Inputs: none. Output: bool - a Wayland socket exists for this user (env may be missing)."""
    if os.environ.get("WAYLAND_DISPLAY"):
        return True
    if not hasattr(os, "getuid"):
        return False
    run = Path(f"/run/user/{os.getuid()}")
    return run.is_dir() and any(run.glob("wayland-*"))


def detect() -> dict:
    """
    Inputs: none.
    Output: dict - {"kind": a KIND_TRIGGER key, "label": what was detected, for the
    window ("Linux · GNOME · Wayland", "Windows", ...)}. On Linux the session comes from
    XDG_SESSION_TYPE (else a Wayland socket in /run/user/<uid>, else X11), the desktop
    from XDG_CURRENT_DESKTOP / SWAYSOCK / HYPRLAND_INSTANCE_SIGNATURE.
    """
    if sys.platform.startswith("win"):
        return {"kind": "windows", "label": "Windows"}
    if sys.platform == "darwin":
        return {"kind": "macos", "label": "macOS"}
    session = (os.environ.get("XDG_SESSION_TYPE") or "").lower()
    if session not in ("x11", "wayland"):
        session = "wayland" if _wayland_running() else "x11"
    desktop_raw = os.environ.get("XDG_CURRENT_DESKTOP") or os.environ.get("DESKTOP_SESSION") or ""
    desktop = desktop_raw.lower()
    name = desktop_raw.split(":")[-1] or "unknown desktop"
    if session == "x11":
        return {"kind": "x11", "label": f"Linux · {name} · X11"}
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or "hyprland" in desktop:
        kind, name = "hyprland", "Hyprland"
    elif os.environ.get("SWAYSOCK") or "sway" in desktop:
        kind, name = "sway", "Sway"
    elif "kde" in desktop or "plasma" in desktop:
        kind, name = "kde", "KDE Plasma"
    elif any(d in desktop for d in ("gnome", "ubuntu", "unity", "pop", "budgie", "zorin")):
        kind = "gnome"
    else:
        kind = "wayland"
    return {"kind": kind, "label": f"Linux · {name} · Wayland"}


def _open_macos_accessibility() -> bool:
    """Inputs: none. Output: bool - the Accessibility privacy settings were opened (macOS)."""
    try:
        subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security"
                                  "?Privacy_Accessibility"])
        return True
    except OSError:
        return False


def auto_setup() -> dict:
    """
    Inputs: none.
    Output: dict - {"kind", "label", "trigger" (the trigger to use here), "ok" (bool:
    ready, nothing left for the user), "result" (a key of the window's texts:
    "ready", "need", "macos", "gnome_ok", "gnome_fail", "kde", "sway", "hyprland",
    "wayland"), "detail" (the missing install, or why GNOME failed), "cmd" (the
    shortcut command)}. Does the set-up step of that kind (see the module docstring).
    """
    env = detect()
    kind = env["kind"]
    out = {**env, "trigger": KIND_TRIGGER[kind], "ok": False, "detail": "",
           "cmd": shortcut_command()}
    if kind in ("x11", "windows"):
        need = missing_dependency()
        out.update(ok=need is None, result="need" if need else "ready", detail=need or "")
    elif kind == "macos":
        need = missing_dependency()
        _open_macos_accessibility()
        out.update(result="need" if need else "macos", detail=need or "")
    elif kind == "gnome":
        ok, info = setup_gnome_shortcut("alt+a")
        out.update(ok=ok, result="gnome_ok" if ok else "gnome_fail", detail="" if ok else info)
    else:
        out.update(result=kind)
    return out
