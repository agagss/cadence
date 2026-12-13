"""
extensions/quick_ask/listener.py - the system-wide trigger of Quick Ask and the reading
of the text selected in any program.

TriggerListener watches the keyboard everywhere (pynput) and fires on the trigger picked
in the Quick Ask window (TRIGGERS):
  - "alt+a" (default; macOS: "ctrl+alt+a", since Option+A types "å") or "ctrl+alt+a": a
    shortcut that types nothing, so the selection is never overwritten, even in an editor;
  - "aa": the trigger key pressed twice within DOUBLE_PRESS_SEC, with no other key and no
    modifier in between (holding the key down, i.e. auto-repeat, does not count). It
    types "aa" where the cursor is.

The selected text is read without touching it:
  - Linux: the PRIMARY selection - whatever is highlighted, no copy needed.
    With xclip / xsel (X11, and Wayland desktops through XWayland, which mirrors the
    selection) it is polled in the background, so the text that was selected BEFORE the
    first "a" is used, even when that "a" typed over the selection in an editable field.
    Only a selection made after the last Quick Ask (and at most SELECTION_MAX_AGE old)
    counts, so typing "aa" in a word never re-asks an old one.
    wl-paste is only the last resort (no X tool, or no XWayland): on GNOME and other
    desktops without the data-control protocol it must open a tiny window for every read,
    which flashes an icon in the dock - so it is never polled, only run once per "aa",
    and the same text is not asked twice in a row.
  - Windows / macOS: there is no PRIMARY selection, so Ctrl+C / Cmd+C is sent once the
    keys are up, the copied text read, and the clipboard put back as it was.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time

TRIGGER_KEY = "a"
# trigger id -> pynput hotkey (None = double press of TRIGGER_KEY)
TRIGGERS = {"alt+a": "<alt>+a", "ctrl+alt+a": "<ctrl>+<alt>+a", "aa": None}
DOUBLE_PRESS_SEC = 0.4        # the 2nd press must come at most this long after the 1st
SELECTION_POLL_SEC = 0.25     # how often the Linux PRIMARY selection is read
SELECTION_MAX_AGE = 600       # a selection older than this (s) is not used
COPY_WAIT_SEC = 0.8           # Windows / macOS: how long to wait for Ctrl+C to land


def missing_dependency() -> str | None:
    """
    Inputs: none.
    Output: str | None - what to install for the listener to work here (pynput, and on
    Linux a selection reader), or None when everything is there.
    """
    try:
        import pynput  # noqa: F401
    except Exception as exc:              # ImportError, or no display on Linux
        if isinstance(exc, ImportError):
            return "pip install pynput"
        return f"pynput cannot start here: {exc}"
    if sys.platform.startswith("linux") and not primary_command():
        return ("a selection reader: sudo apt install xclip   (or xsel; works on Wayland "
                "desktops too. wl-clipboard is a fallback that flashes an icon on each read)")
    return None


def default_trigger() -> str:
    """Inputs: none. Output: str - "ctrl+alt+a" on macOS (Option+A types "å"), else "alt+a"."""
    return "ctrl+alt+a" if sys.platform == "darwin" else "alt+a"


def trigger_label(trigger: str) -> str:
    """
    Inputs: trigger (str) - a TRIGGERS id.
    Output: str - how to press it, as shown to the user ("Alt+A", "Ctrl+Option+A" on
    macOS, "a a").
    """
    alt = "Option" if sys.platform == "darwin" else "Alt"
    return {"alt+a": f"{alt}+A", "ctrl+alt+a": f"Ctrl+{alt}+A",
            "aa": "a a"}.get(trigger, trigger)


# ---------------------------------------------------------------- selection reading
def primary_command() -> list[str] | None:
    """
    Inputs: none.
    Output: list[str] | None - the command that prints the Linux PRIMARY selection, or
    None when none can be used: xclip, then xsel, whenever there is an X display (X11, or
    XWayland on a Wayland desktop: no window opens, so it can be polled), then wl-paste on
    Wayland (it may open a window per read: see the module docstring).
    """
    if os.environ.get("DISPLAY"):
        if shutil.which("xclip"):
            return ["xclip", "-o", "-selection", "primary"]
        if shutil.which("xsel"):
            return ["xsel", "-o", "-p"]
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        return ["wl-paste", "--primary", "--no-newline"]
    return None


def run_text(cmd: list[str], stdin: str | None = None, timeout: float = 2.0) -> str | None:
    """
    Inputs: cmd (list[str]); stdin (str | None) - text to feed in; timeout (s).
    Output: str | None - the command's output (UTF-8), or None when it failed.
    """
    try:
        res = subprocess.run(cmd, input=stdin.encode("utf-8") if stdin is not None else None,
                             capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0:
        return None
    return res.stdout.decode("utf-8", errors="replace")


def clipboard_get() -> str | None:
    """Inputs: none. Output: str | None - the clipboard text (None when it can't be read)."""
    try:
        import pyperclip
        return pyperclip.paste()
    except Exception:
        pass
    if sys.platform == "darwin":
        return run_text(["pbpaste"])
    if sys.platform.startswith("win"):
        out = run_text(["powershell", "-NoProfile", "-Command",
                        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"],
                       timeout=4)
        return None if out is None else out.removesuffix("\r\n")
    return run_text(["xclip", "-o", "-selection", "clipboard"])


def clipboard_set(text: str) -> None:
    """Inputs: text (str). Output: None. Puts text on the clipboard (errors ignored)."""
    try:
        import pyperclip
        pyperclip.copy(text)
        return
    except Exception:
        pass
    if sys.platform == "darwin":
        run_text(["pbcopy"], stdin=text)
    elif sys.platform.startswith("win"):
        run_text(["powershell", "-NoProfile", "-Command",
                  "[Console]::InputEncoding=[Text.Encoding]::UTF8; "
                  "Set-Clipboard -Value ([Console]::In.ReadToEnd())"], stdin=text, timeout=4)
    else:
        run_text(["xclip", "-i", "-selection", "clipboard"], stdin=text)


class PrimarySelectionWatcher:
    """
    Linux: polls the PRIMARY selection and keeps when each value appeared, so the text
    selected before a given moment can be found later (selection_before). With wl-paste
    (self.poll False) nothing is polled: the selection is read once per trigger.
    """

    def __init__(self) -> None:
        """Inputs: none. Output: None (start() begins the polling)."""
        self.cmd = primary_command()
        self.poll = bool(self.cmd) and self.cmd[0] != "wl-paste"
        self._last_used = ""                            # wl-paste: the text asked last
        self._history: list[tuple[str, float]] = []    # (text, wall time it appeared)
        self._used_since = 0.0                          # appearance time of the last one used
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        """
        Inputs: none.
        Output: None. Starts polling; the selection there now counts as already used (only
        a selection made after turning on is asked about). With wl-paste: nothing to start.
        """
        if not self.poll:
            return
        current = run_text(self.cmd) or ""
        now = time.time()
        with self._lock:
            self._history = [(current, now)]
            self._used_since = now
        self._stop.clear()
        self._thread = threading.Thread(target=self._poll, daemon=True, name="quick-ask-primary")
        self._thread.start()

    def stop(self) -> None:
        """Inputs: none. Output: None. Ends the polling thread."""
        self._stop.set()

    def _poll(self) -> None:
        """Inputs: none. Output: None. Thread body: records every new PRIMARY value."""
        while not self._stop.wait(SELECTION_POLL_SEC):
            text = run_text(self.cmd, timeout=1.0)
            if text is None:
                continue
            with self._lock:
                if text != self._history[-1][0]:
                    self._history.append((text, time.time()))
                    del self._history[:-8]

    def selection_now(self) -> str:
        """
        Inputs: none.
        Output: str - the selection there now (read at once, not waiting for the poll),
        when it is not empty and was made at most SELECTION_MAX_AGE ago; "" otherwise.
        For a shortcut trigger, which types nothing: the same text may be asked again.
        """
        text = run_text(self.cmd, timeout=2.0)
        if not self.poll:
            return text if text and text.strip() else ""
        if text is None:
            return ""
        now = time.time()
        with self._lock:
            if text != self._history[-1][0]:
                self._history.append((text, now))
                del self._history[:-8]
            at = self._history[-1][1]
            if not text.strip() or now - at > SELECTION_MAX_AGE:
                return ""
            self._used_since = max(self._used_since, at)
            return text

    def selection_before(self, moment: float) -> str:
        """
        Inputs: moment (float) - wall time of the first trigger press.
        Output: str - the selection that was current just before it, when it is new (made
        after the last one used) and at most SELECTION_MAX_AGE old; "" otherwise. The one
        returned is marked used. With wl-paste: the selection read now, "" when it is the
        same text as the last one asked.
        """
        if not self.poll:
            text = run_text(self.cmd, timeout=2.0) or ""
            if not text.strip() or text == self._last_used:
                return ""
            self._last_used = text
            return text
        with self._lock:
            older = [(txt, at) for txt, at in self._history if at < moment]
            if not older:
                return ""
            text, at = older[-1]
            if at <= self._used_since or moment - at > SELECTION_MAX_AGE or not text.strip():
                return ""
            self._used_since = at
            return text


def copy_selection(release_wait) -> str:
    """
    Inputs: release_wait (callable) - waits until the trigger key is up.
    Output: str - Windows / macOS: the selected text, got with Ctrl+C / Cmd+C ("" when
    nothing was copied). The clipboard is put back as it was.
    """
    from pynput.keyboard import Controller, Key

    release_wait()
    old = clipboard_get()
    marker = f"⁣cadence-quick-ask-{time.time()}"
    clipboard_set(marker)
    kb = Controller()
    with kb.pressed(Key.cmd if sys.platform == "darwin" else Key.ctrl):
        kb.press("c")
        kb.release("c")
    text = marker
    deadline = time.monotonic() + COPY_WAIT_SEC
    while time.monotonic() < deadline:
        time.sleep(0.05)
        text = clipboard_get()
        if text is not None and text != marker:
            break
    if old is not None:
        clipboard_set(old)
    return "" if text in (None, marker) else text


class TriggerListener:
    """
    The system-wide trigger: calls on_selection(text) on a worker thread each time the
    trigger (TRIGGERS) is pressed; text is the selected text ("" when nothing usable is
    selected).
    """

    MODIFIERS = ("ctrl", "ctrl_l", "ctrl_r", "alt", "alt_l", "alt_r", "alt_gr",
                 "cmd", "cmd_l", "cmd_r", "shift", "shift_l", "shift_r")

    def __init__(self, on_selection, trigger: str | None = None, key: str = TRIGGER_KEY,
                 gap: float = DOUBLE_PRESS_SEC) -> None:
        """
        Inputs: on_selection (callable(str)) - gets the selected text; trigger (str |
        None) - a TRIGGERS id (None / unknown = default_trigger()); key (str) - the key of
        the "aa" trigger (one character); gap (float) - the most seconds between its two
        presses.
        Output: None (start() begins listening).
        """
        self.on_selection = on_selection
        self.trigger = trigger if trigger in TRIGGERS else default_trigger()
        self.key = key.lower()
        self.gap = gap
        self._listener = None
        self._hotkey = None
        self._watcher: PrimarySelectionWatcher | None = None
        self._mods: set[str] = set()
        self._first: float | None = None        # "aa": monotonic time of the 1st press
        self._first_wall = 0.0                   # its wall time (for the selection history)
        self._key_down = False

    @property
    def method(self) -> str:
        """Inputs: none. Output: str - how the selection is read ("primary" or "copy")."""
        return "primary" if sys.platform.startswith("linux") else "copy"

    @property
    def label(self) -> str:
        """Inputs: none. Output: str - the trigger as shown to the user (trigger_label)."""
        return trigger_label(self.trigger)

    def start(self) -> None:
        """
        Inputs: none.
        Output: None. Starts the keyboard listener (and on Linux the PRIMARY watcher).
        Raises RuntimeError with what is missing when it cannot run here.
        """
        problem = missing_dependency()
        if problem:
            raise RuntimeError(problem)
        from pynput import keyboard
        if self.method == "primary":
            self._watcher = PrimarySelectionWatcher()
            self._watcher.start()
        combo = TRIGGERS[self.trigger]
        if combo:
            self._hotkey = keyboard.HotKey(keyboard.HotKey.parse(combo), self._on_hotkey)
        self._listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.daemon = True
        self._listener.start()

    def stop(self) -> None:
        """Inputs: none. Output: None. Stops listening (safe to call twice)."""
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None

    def _name(self, key) -> tuple[str | None, str | None]:
        """
        Inputs: key - a pynput key.
        Output: (char, special) - its character (lower case) or None, and the name of a
        special key ("ctrl_l", ...) or None.
        """
        char = getattr(key, "char", None)
        if char:
            return char.lower(), None
        return None, getattr(key, "name", None)

    def _on_press(self, key) -> None:
        """Inputs: key - the pressed key. Output: None. Detects the trigger."""
        char, special = self._name(key)
        if special in self.MODIFIERS:
            self._mods.add(special)
            self._first = None
        elif char == self.key:
            repeat = self._key_down              # auto-repeat while held: not a new press
            self._key_down = True
        if self._hotkey is not None:
            listener = self._listener
            if listener is not None:
                self._hotkey.press(listener.canonical(key))
            return
        if special in self.MODIFIERS:
            return
        if char != self.key or self._mods:
            self._first = None
            return
        if repeat:
            return
        now = time.monotonic()
        if self._first is not None and now - self._first <= self.gap:
            moment = self._first_wall
            self._first = None
            threading.Thread(target=self._fire, args=(moment, False), daemon=True,
                             name="quick-ask-trigger").start()
        else:
            self._first, self._first_wall = now, time.time()

    def _on_release(self, key) -> None:
        """Inputs: key - the released key. Output: None. Tracks modifiers and the trigger key."""
        char, special = self._name(key)
        if special in self.MODIFIERS:
            self._mods.discard(special)
        elif char == self.key:
            self._key_down = False
        if self._hotkey is not None and self._listener is not None:
            self._hotkey.release(self._listener.canonical(key))

    def _on_hotkey(self) -> None:
        """Inputs: none. Output: None. The shortcut was pressed: read the selection."""
        threading.Thread(target=self._fire, args=(time.time(), True), daemon=True,
                         name="quick-ask-trigger").start()

    def _keys_up(self, timeout: float = 1.0) -> None:
        """
        Inputs: timeout (float) - the most seconds to wait.
        Output: None. Waits until the trigger key and every modifier are released, so the
        Ctrl+C / Cmd+C sent next is not mixed with the keys still held.
        """
        deadline = time.monotonic() + timeout
        while (self._key_down or self._mods) and time.monotonic() < deadline:
            time.sleep(0.02)

    def _fire(self, moment: float, shortcut: bool) -> None:
        """
        Inputs: moment (float) - wall time of the (first) press; shortcut (bool) - the
        trigger types nothing (the selection there now is used), else "aa" (the
        selection from before the first "a").
        Output: None. Reads the selection and hands it to on_selection (errors printed).
        """
        try:
            if self._watcher is not None:
                text = (self._watcher.selection_now() if shortcut
                        else self._watcher.selection_before(moment))
            else:
                text = copy_selection(self._keys_up)
            self.on_selection(text or "")
        except Exception as exc:
            print(f"[Quick Ask] Could not read the selection: {exc}")


DoubleTapListener = TriggerListener      # the old name
