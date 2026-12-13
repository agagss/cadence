# Extensions

Add-ons of Cadence. The GUI's **🧩 Extensions** page shows one card per extension found
here; clicking a card opens the extension's own small window.

| Extension | What it does |
|---|---|
| `quick_ask/` | ⚡ **Quick Ask**: select text in any program, press Alt+A, and the chosen LLM explains it into the fitting `.tex` file of your output folder. **⚙ Set up for this computer** in its window picks the trigger that works on your system (a GNOME system shortcut on Wayland). Needs `pip install pynput` for the in-app triggers, and on Linux `xclip` (or `xsel`, `wl-clipboard`). |

Settings (and whether an extension was on) are kept in `extensions/settings.json`.

## Writing one

Make a folder `extensions/<id>/` with an `__init__.py` that sets `EXTENSION`:

```python
# extensions/hello/__init__.py
import gradio as gr
from extensions.base import Extension


class HelloExtension(Extension):
    ID = "hello"
    ICON = "👋"
    NAME = {"en": "Hello", "zh": "你好"}
    DESCRIPTION = {"en": "Says hello.", "zh": "打个招呼。"}
    TUTORIAL = {"en": "1. Type your name.\n2. Press **Say it**.",
                "zh": "1. 输入你的名字。\n2. 点击 **Say it**。"}

    def build(self, lang):
        """Inputs: lang (str). Output: list - components to re-label on a language change."""
        name = gr.Textbox(self.settings.get("name", ""), label="Name")
        out = gr.Markdown("")
        name.change(lambda v: self.save(name=v), inputs=name)
        gr.Button("Say it").click(lambda v: f"Hello, {v}!", inputs=name, outputs=out)
        return []


EXTENSION = HelloExtension
```

- The card shows `ICON`, `NAME`, `DESCRIPTION` and ● On / ○ Off; the window opens with a
  header and, when `TUTORIAL` is set, a **📖 How to use** section (Markdown) above what
  `build` makes.
- `build(lang)` runs inside the extension's window while the page is built: create the
  Gradio components and wire their events there. Return `(component, fn(lang) -> update)`
  pairs for the texts to change when the language changes.
- `self.settings` / `self.save(**values)` read and write the extension's own entry of
  `settings.json`.
- `self.host` is how an extension uses the app (`extensions/base.py`, `ExtensionHost`):
  `start_task(...)` starts a normal Cadence run, `run_state(id)` tells when it ended,
  `browse_folder`, `lang()`, `llm_names`, `needs_login(llm)`.
- Override `is_on()`, `start_up()` (the app started) and `shut_down()` (the app quits) when
  the extension runs something in the background; the card shows `is_on()` as ● On / ○ Off.

An extension that fails to load is shown as a red card with the error; the others still work.
