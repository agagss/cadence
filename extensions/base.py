"""
extensions/base.py - what every Cadence extension is made of.

An extension is a class derived from Extension. The GUI shows it as a card on the
🧩 Extensions page (icon, name, description, on/off state); clicking the card opens the
extension's own small window, whose contents build() makes. The extension never imports
gui/gui.py (it runs as __main__): everything it needs from the app comes through the
host object (ExtensionHost), handed over when the manager creates it.
"""
from __future__ import annotations


class ExtensionHost:
    """
    What the app offers its extensions. gui/gui.py hands over its own subclass; this base
    only documents the calls (each raises NotImplementedError).
    """

    llm_names: list[str] = []          # the GUI names of the LLMs ("ChatGPT", "Claude", ...)

    def lang(self) -> str:
        """Inputs: none. Output: str - the interface language now ("en" / "zh")."""
        raise NotImplementedError

    def needs_login(self, llm: str) -> bool:
        """Inputs: llm (str). Output: bool - True when that LLM only works signed in."""
        raise NotImplementedError

    def browse_folder(self, current: str) -> str:
        """
        Inputs: current (str) - the folder typed now.
        Output: str - the folder picked in the file explorer (current when cancelled).
        """
        raise NotImplementedError

    def start_task(self, llm: str, task: str, folder: str, title: str, *, lang: str = "en",
                   login: bool = True, headless: bool = False, retries: int = 3,
                   local_url: str = "", local_model: str = "", delete_chat: bool = False
                   ) -> tuple[str | None, str | None, bool]:
        """
        Inputs: llm (str) - GUI name of the LLM; task (str) - the task text; folder (str) -
        the folder the run edits in place (created when missing); title (str) - the chat
        title (the same title resumes the same chat); lang (str) - language of the run's
        texts; login, headless (bool) - as on the New run form; retries (int) - follow-up
        rounds; local_url, local_model (str) - the Local LLM's server and model;
        delete_chat (bool) - delete the chat on the LLM's site when the run ends.
        Output: (run id, None, False) when the run started (it shows as a live log on the
        New run page), or (None, why it could not start, busy) - busy is True when only a
        run still going is in the way (it uses that folder or that chat), so trying again
        later can work.
        """
        raise NotImplementedError

    def run_state(self, run_id: str) -> dict | None:
        """
        Inputs: run_id (str) - from start_task.
        Output: dict | None - {"done": bool, "status": str (the result line once done),
        "session_dir": str (its log folder; "" before the session started)}, or None when
        the run is no longer listed (its live log was closed).
        """
        raise NotImplementedError

    def delete_history(self, run_id: str) -> str | None:
        """
        Inputs: run_id (str) - a run that has ended.
        Output: str | None - None when the local history of its chat title
        (log/<chat title>/, with its run logs) was deleted, else why not.
        """
        raise NotImplementedError


class Extension:
    """
    Base of every extension. Subclasses set ID (unique, the folder name), ICON, NAME,
    DESCRIPTION and TUTORIAL ({lang: text}) and override build(), and is_on() / start_up() /
    shut_down() when they run something in the background.
    """

    ID = ""
    ICON = "🧩"
    NAME: dict[str, str] = {"en": "Extension"}
    DESCRIPTION: dict[str, str] = {"en": ""}
    # A short how-to (Markdown, {lang: text}) shown at the top of the extension's window,
    # under "📖 How to use"; leave it empty for none.
    TUTORIAL: dict[str, str] = {}

    def __init__(self, host: ExtensionHost, store) -> None:
        """
        Inputs: host (ExtensionHost) - the app's calls; store (SettingsStore) - the shared
        settings file (extensions/manager.py); this extension reads and writes only its
        own entry (self.settings / self.save).
        Output: None.
        """
        self.host = host
        self._store = store

    # ---- texts ----
    @staticmethod
    def pick(texts: dict[str, str], lang: str | None) -> str:
        """
        Inputs: texts ({lang: text}); lang (str | None).
        Output: str - the text in that language, else the English one ("" when none).
        """
        return texts.get(lang or "en") or texts.get("en", "")

    def name(self, lang: str | None) -> str:
        """Inputs: lang (str | None). Output: str - the extension's name in that language."""
        return self.pick(self.NAME, lang)

    def description(self, lang: str | None) -> str:
        """Inputs: lang (str | None). Output: str - its one-line description."""
        return self.pick(self.DESCRIPTION, lang)

    def tutorial(self, lang: str | None) -> str:
        """Inputs: lang (str | None). Output: str - its how-to (Markdown; "" = none)."""
        return self.pick(self.TUTORIAL, lang) if self.TUTORIAL else ""

    # ---- settings (extensions/settings.json, under this extension's ID) ----
    @property
    def settings(self) -> dict:
        """Inputs: none. Output: dict - a copy of this extension's saved settings."""
        return self._store.get(self.ID)

    def save(self, **values) -> None:
        """
        Inputs: values - settings to store (merged into the saved ones).
        Output: None. Written to extensions/settings.json at once.
        """
        self._store.update(self.ID, values)

    # ---- state ----
    def is_on(self) -> bool:
        """Inputs: none. Output: bool - True while the extension is active (default False)."""
        return False

    def status_text(self, lang: str | None) -> str:
        """Inputs: lang (str | None). Output: str - the card's one-line state."""
        if self.is_on():
            return "● On" if lang != "zh" else "● 已开启"
        return "○ Off" if lang != "zh" else "○ 已关闭"

    # ---- life cycle ----
    def build(self, lang: str) -> list:
        """
        Inputs: lang (str) - the start language.
        Output: list[(component, fn(lang) -> gr.update)] - the components to re-label when
        the language changes. Called inside the extension's window (a gr.Column inside the
        app's gr.Blocks), so it creates its Gradio components and wires their events here.
        """
        return []

    def start_up(self) -> None:
        """Inputs: none. Output: None. Called once when the app starts (e.g. to restore 'on')."""

    def shut_down(self) -> None:
        """Inputs: none. Output: None. Called when the app quits: stop background work."""
