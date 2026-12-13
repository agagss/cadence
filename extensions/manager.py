"""
extensions/manager.py - finds the extensions in extensions/, keeps their settings and
starts / stops them with the app.

Every sub-folder of extensions/ with an __init__.py that sets EXTENSION (an Extension
subclass) is one extension. One that fails to import is still listed (ExtensionManager.
broken) so the 🧩 Extensions page can show why, and the others work as usual.
"""
from __future__ import annotations

import importlib
import json
import threading
import traceback
from pathlib import Path

from extensions.base import Extension, ExtensionHost

EXTENSIONS_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = EXTENSIONS_DIR / "settings.json"


class SettingsStore:
    """
    extensions/settings.json: {extension id: {setting: value}}. Thread-safe; every update
    is written at once.
    """

    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        """Inputs: path (Path) - the JSON file. Output: None (the file is read lazily)."""
        self.path = path
        self._lock = threading.RLock()
        self._data: dict | None = None

    def _load(self) -> dict:
        """Inputs: none. Output: dict - the whole file ({} when missing or unreadable)."""
        if self._data is None:
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self._data = data if isinstance(data, dict) else {}
            except (OSError, json.JSONDecodeError):
                self._data = {}
        return self._data

    def get(self, ext_id: str) -> dict:
        """Inputs: ext_id (str). Output: dict - a copy of that extension's settings."""
        with self._lock:
            entry = self._load().get(ext_id)
            return dict(entry) if isinstance(entry, dict) else {}

    def update(self, ext_id: str, values: dict) -> None:
        """
        Inputs: ext_id (str); values (dict) - settings to merge in.
        Output: None. Writes the file (via a temp file); a write error is printed only.
        """
        with self._lock:
            data = self._load()
            entry = data.get(ext_id) if isinstance(data.get(ext_id), dict) else {}
            entry.update(values)
            data[ext_id] = entry
            try:
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.replace(self.path)
            except OSError as exc:
                print(f"[Extensions] Could not save {self.path}: {exc}")


class ExtensionManager:
    """The extensions found in extensions/ (ready) and the ones that failed to load (broken)."""

    def __init__(self, host: ExtensionHost, folder: Path = EXTENSIONS_DIR,
                 store: SettingsStore | None = None) -> None:
        """
        Inputs: host (ExtensionHost) - handed to every extension; folder (Path) - where to
        look; store (SettingsStore | None) - the settings file (default extensions/settings.json).
        Output: None. Imports every extension at once (discover).
        """
        self.host = host
        self.folder = folder
        self.store = store or SettingsStore()
        self.extensions: list[Extension] = []
        self.broken: list[tuple[str, str]] = []      # (folder name, error)
        self._started = False
        self.discover()

    def discover(self) -> None:
        """
        Inputs: none.
        Output: None. Fills self.extensions (sorted by folder name) and self.broken.
        """
        self.extensions, self.broken = [], []
        for sub in sorted(p for p in self.folder.iterdir()
                          if p.is_dir() and (p / "__init__.py").is_file()
                          and not p.name.startswith(("_", "."))):
            try:
                module = importlib.import_module(f"extensions.{sub.name}")
                cls = getattr(module, "EXTENSION", None)
                if not (isinstance(cls, type) and issubclass(cls, Extension)):
                    raise TypeError("its __init__.py sets no EXTENSION (an Extension subclass)")
                if not cls.ID:
                    cls.ID = sub.name
                self.extensions.append(cls(self.host, self.store))
            except Exception as exc:
                self.broken.append((sub.name, f"{type(exc).__name__}: {exc}"))
                print(f"[Extensions] {sub.name} failed to load:\n{traceback.format_exc()}")

    def start_all(self) -> None:
        """Inputs: none. Output: None. Calls start_up() of each extension once (errors printed)."""
        if self._started:
            return
        self._started = True
        for ext in self.extensions:
            try:
                ext.start_up()
            except Exception:
                print(f"[Extensions] {ext.ID}: start-up failed:\n{traceback.format_exc()}")

    def stop_all(self) -> None:
        """Inputs: none. Output: None. Calls shut_down() of each extension (errors printed)."""
        for ext in self.extensions:
            try:
                ext.shut_down()
            except Exception:
                print(f"[Extensions] {ext.ID}: shut-down failed:\n{traceback.format_exc()}")
