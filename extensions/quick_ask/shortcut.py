"""
extensions/quick_ask/shortcut.py - Quick Ask through a SYSTEM keyboard shortcut.

On Wayland no program may watch the keyboard, so pynput hears nothing and the in-app
triggers (Alt+A ... in listener.py) cannot work. Instead the desktop catches the shortcut
and runs this file as a command:

    <project>/.venv/bin/python <project>/extensions/quick_ask/shortcut.py

The command reads the selected text itself (in the desktop session: xclip / xsel /
wl-paste, listener.primary_command) and sends it to the running Cadence over a local
socket (127.0.0.1, SHORTCUT_PORT), with the token Cadence wrote to TOKEN_FILE when Quick
Ask was turned on, so no other program can send asks. Cadence's ShortcutServer receives
it and queues the ask like any other trigger.

setup_gnome_shortcut() adds the shortcut to GNOME (Settings → Keyboard → Custom
Shortcuts) with gsettings; other desktops get the command to bind by hand.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent.parent
TOKEN_FILE = HERE / ".shortcut_token"            # written by Cadence, read by the command
SHORTCUT_PORT = int(os.environ.get("CADENCE_QUICK_ASK_PORT", "47871"))
MAX_MESSAGE = 1_000_000                          # bytes one ask may carry
GNOME_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
GNOME_KEY_PATH = ("/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
                  "cadence-quick-ask/")
GNOME_BINDINGS = {"alt+a": "<Alt>a", "ctrl+alt+a": "<Control><Alt>a"}
LOG_FILE = PROJECT_ROOT / "log" / "quick_ask_shortcut.log"   # one block per command run
LOG_MAX = 200_000                                            # bytes; then started afresh


def shortcut_command() -> str:
    """
    Inputs: none.
    Output: str - the command line the system shortcut runs: this project's .venv Python
    (else the Python running now) on this file, both paths quoted.
    """
    venv = PROJECT_ROOT / ".venv" / ("Scripts/python.exe" if sys.platform.startswith("win")
                                     else "bin/python")
    python = venv if venv.exists() else Path(sys.executable)
    if sys.platform.startswith("win"):
        return f'"{python}" "{Path(__file__).resolve()}"'
    import shlex                        # quotes a path only when it needs it (spaces ...)
    return f"{shlex.quote(str(python))} {shlex.quote(str(Path(__file__).resolve()))}"


# ---------------------------------------------------------------- Cadence side
class ShortcutServer:
    """
    In Cadence while Quick Ask is on: accepts asks from the shortcut command on
    127.0.0.1:SHORTCUT_PORT and calls on_selection(text) for each (on its own thread).
    """

    def __init__(self, on_selection) -> None:
        """Inputs: on_selection (callable(str)) - gets the selected text. Output: None."""
        self.on_selection = on_selection
        self.token = ""
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """
        Inputs: none.
        Output: None. Writes a new token to TOKEN_FILE (readable by this user only) and
        listens. Raises RuntimeError when the port is taken (e.g. a second Cadence).
        """
        self.token = secrets.token_hex(16)
        try:
            TOKEN_FILE.write_text(self.token, encoding="utf-8")
            os.chmod(TOKEN_FILE, 0o600)
        except OSError as exc:
            raise RuntimeError(f"cannot write {TOKEN_FILE}: {exc}") from exc
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # quick off / on
        try:
            sock.bind(("127.0.0.1", SHORTCUT_PORT))
        except OSError as exc:
            sock.close()
            raise RuntimeError(f"port {SHORTCUT_PORT} is in use (set CADENCE_QUICK_ASK_PORT "
                               f"to another one): {exc}") from exc
        sock.listen(4)
        self._sock = sock
        self._thread = threading.Thread(target=self._serve, daemon=True,
                                        name="quick-ask-shortcut")
        self._thread.start()

    def stop(self) -> None:
        """Inputs: none. Output: None. Stops listening and removes the token (safe twice)."""
        sock, self._sock = self._sock, None
        if sock is not None:
            try:                                 # wakes the thread waiting in accept()
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
            if self._thread is not None:
                self._thread.join(2)
        try:
            TOKEN_FILE.unlink()
        except OSError:
            pass

    def _serve(self) -> None:
        """Inputs: none. Output: None. Thread body: one JSON message per connection."""
        while self._sock is not None:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.settimeout(5)
                    data = b""
                    while len(data) < MAX_MESSAGE:
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                    msg = json.loads(data.decode("utf-8"))
                    if not secrets.compare_digest(str(msg.get("token", "")), self.token):
                        conn.sendall(b"bad token")
                        continue
                    conn.sendall(b"ok")
                except (OSError, ValueError):
                    continue
            threading.Thread(target=self.on_selection, args=(str(msg.get("text") or ""),),
                             daemon=True, name="quick-ask-shortcut-ask").start()


# ---------------------------------------------------------------- GNOME setup
def session_env() -> dict:
    """
    Inputs: none.
    Output: dict - this process's environment, made to reach the desktop session's
    settings: when Cadence was started without the session bus (some launchers, a
    service), gsettings would quietly write to a throwaway in-memory store; the user's
    bus (/run/user/<uid>/bus) is added then, and a "memory" GSETTINGS_BACKEND dropped.
    """
    env = dict(os.environ)
    if not env.get("DBUS_SESSION_BUS_ADDRESS") and hasattr(os, "getuid"):
        bus = Path(f"/run/user/{os.getuid()}/bus")
        if bus.exists():
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
    if env.get("GSETTINGS_BACKEND") == "memory":
        env.pop("GSETTINGS_BACKEND")
    return env


def gvariant_str(text: str) -> str:
    """
    Inputs: text (str).
    Output: str - text as a GVariant string literal ('...', with \\ and ' escaped), the
    form `gsettings set` reads a string value in. A raw value with quotes in it (a command
    like "/a/python" "/b/x.py") is otherwise parsed as GVariant text and refused
    ("expected end of input").
    """
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def read_gvariant_str(printed: str) -> str | None:
    """
    Inputs: printed (str) - a string value as `gsettings get` prints it ('...', or "..."
    when it holds a ').
    Output: str | None - the string itself, or None when it cannot be read.
    """
    import ast
    try:
        value = ast.literal_eval(printed.strip())
    except (ValueError, SyntaxError):
        return None
    return value if isinstance(value, str) else None


def _gsettings(*args: str) -> subprocess.CompletedProcess:
    """Inputs: args - gsettings arguments. Output: CompletedProcess (text) in session_env()."""
    return subprocess.run(["gsettings", *args], capture_output=True, text=True,
                          env=session_env())


def gnome_available() -> bool:
    """Inputs: none. Output: bool - gsettings is there and knows GNOME's custom shortcuts."""
    if not shutil.which("gsettings"):
        return False
    return _gsettings("get", GNOME_SCHEMA, "custom-keybindings").returncode == 0


def setup_gnome_shortcut(trigger: str = "alt+a") -> tuple[bool, str]:
    """
    Inputs: trigger (str) - "alt+a" or "ctrl+alt+a" (GNOME_BINDINGS).
    Output: (ok, message). Adds (or updates) the custom shortcut "Cadence Quick Ask" in
    GNOME, bound to that key and running shortcut_command(); other custom shortcuts are
    kept. Every value is read back afterwards: ok only when GNOME really holds them
    (message = the binding), else the message says what did not arrive.
    """
    if not gnome_available():
        return False, "GNOME's gsettings was not found (is this a GNOME desktop?)"
    binding = GNOME_BINDINGS.get(trigger, GNOME_BINDINGS["alt+a"])
    raw = _gsettings("get", GNOME_SCHEMA, "custom-keybindings").stdout.strip()
    if raw.startswith("@as"):
        raw = raw[3:].strip()
    try:
        paths = json.loads(raw.replace("'", '"')) if raw else []
    except ValueError:
        paths = []
    if GNOME_KEY_PATH not in paths:
        paths.append(GNOME_KEY_PATH)
    value = "[" + ", ".join(gvariant_str(p) for p in paths) + "]"
    schema = f"{GNOME_SCHEMA}.custom-keybinding:{GNOME_KEY_PATH}"
    command = shortcut_command()
    steps = [(schema, "name", gvariant_str("Cadence Quick Ask")),
             (schema, "command", gvariant_str(command)),
             (schema, "binding", gvariant_str(binding)),
             (GNOME_SCHEMA, "custom-keybindings", value)]
    for sch, key, val in steps:
        res = _gsettings("set", sch, key, val)
        if res.returncode != 0:
            return False, (res.stderr or res.stdout).strip() or "gsettings failed"
    # Read back: a write that went to an in-memory store "succeeds" but changes nothing.
    got_list = _gsettings("get", GNOME_SCHEMA, "custom-keybindings").stdout
    got_bind = read_gvariant_str(_gsettings("get", schema, "binding").stdout)
    got_cmd = _gsettings("get", schema, "command").stdout.strip()
    if GNOME_KEY_PATH not in got_list or got_bind != binding or read_gvariant_str(got_cmd) != command:
        return False, ("the setting did not reach your desktop (Cadence may have been started "
                       "outside your desktop session)")
    return True, binding


# ---------------------------------------------------------------- the command
def log(text: str) -> None:
    """
    Inputs: text (str).
    Output: None. Appends a timed line to LOG_FILE (log/quick_ask_shortcut.log), started
    afresh past LOG_MAX bytes; errors ignored. Shows what happened when the desktop ran
    this command, where no terminal shows its output.
    """
    from datetime import datetime
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        mode = "w" if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_MAX else "a"
        with open(LOG_FILE, mode, encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {text}\n")
    except OSError:
        pass


def fix_x_env() -> list[str]:
    """
    Inputs: none.
    Output: list[str] - what was filled in. Linux: a command started by the desktop's
    own service (a GNOME custom shortcut) may lack DISPLAY / XAUTHORITY - on Wayland,
    XWayland starts on demand and that service is never told - so xclip / xsel could not
    read the selection. DISPLAY then comes from the X sockets in /tmp/.X11-unix (the
    lowest number), XAUTHORITY from GNOME's XWayland key in /run/user/<uid>
    (.mutter-Xwaylandauth.*, the newest).
    """
    filled = []
    if not os.environ.get("DISPLAY"):
        nums = sorted(int(p.name[1:]) for p in Path("/tmp/.X11-unix").glob("X*")
                      if p.name[1:].isdigit())
        if nums:
            os.environ["DISPLAY"] = f":{nums[0]}"
            filled.append(f"DISPLAY={os.environ['DISPLAY']}")
    if not os.environ.get("XAUTHORITY") and hasattr(os, "getuid"):
        keys = sorted(Path(f"/run/user/{os.getuid()}").glob(".mutter-Xwaylandauth.*"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
        if keys:
            os.environ["XAUTHORITY"] = str(keys[0])
            filled.append(f"XAUTHORITY={keys[0]}")
    return filled


def read_selection() -> str:
    """
    Inputs: none.
    Output: str - the text selected now: the PRIMARY selection on Linux (xclip, xsel or
    wl-paste, in the desktop session this command runs in; fix_x_env first); elsewhere
    copied with Ctrl+C / Cmd+C (listener.copy_selection). "" when nothing is selected.
    Every step is logged (log()).
    """
    sys.path.insert(0, str(PROJECT_ROOT))
    from extensions.quick_ask import listener
    if sys.platform.startswith("linux"):
        filled = fix_x_env()
        log("env: " + ", ".join(f"{k}={os.environ.get(k, '-')}" for k in
                                ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE"))
            + (f" (filled in: {', '.join(filled)})" if filled else ""))
        cmd = listener.primary_command()
        if not cmd:
            log("no selection reader can run here (xclip / xsel need DISPLAY, wl-paste "
                "needs WAYLAND_DISPLAY)")
            return ""
        text = listener.run_text(cmd, timeout=3.0)
        log(f"{cmd[0]}: " + ("failed" if text is None else f"{len(text)} chars"))
        return text or ""
    import time
    return listener.copy_selection(lambda: time.sleep(0.3))


def notify(text: str) -> None:
    """Inputs: text (str). Output: None. A desktop notification where notify-send exists."""
    print(f"[Quick Ask] {text}")
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        os.environ.update({k: v for k, v in session_env().items()
                           if k == "DBUS_SESSION_BUS_ADDRESS"})
    if shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "-a", "Cadence", "⚡ Quick Ask", text],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> int:
    """
    Inputs: none (run by the system shortcut).
    Output: int - exit code. Sends the selection to the running Cadence; tells the user
    (notification) when Quick Ask is off or nothing is selected.
    """
    log(f"run (python {sys.executable}, cwd {os.getcwd()})")
    try:
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        log("no token: Quick Ask is off")
        notify("Quick Ask is off: turn it on in Cadence (🧩 Extensions → ⚡ Quick Ask).")
        return 1
    try:
        text = read_selection()
    except Exception as exc:
        log(f"reading the selection failed: {type(exc).__name__}: {exc}")
        raise
    if not text.strip():
        log("nothing selected")
        notify("Nothing is selected: select some text first.")
        return 1
    try:
        with socket.create_connection(("127.0.0.1", SHORTCUT_PORT), timeout=5) as conn:
            conn.sendall(json.dumps({"token": token, "text": text}).encode("utf-8"))
            conn.shutdown(socket.SHUT_WR)
            answer = conn.recv(64)
    except OSError as exc:
        log(f"cannot reach Cadence on 127.0.0.1:{SHORTCUT_PORT}: {exc}")
        notify("Cadence is not running, or Quick Ask is off.")
        return 1
    if answer != b"ok":
        log(f"Cadence answered {answer!r}")
        notify("Cadence refused the ask: turn Quick Ask off and on again.")
        return 1
    log("sent to Cadence: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
