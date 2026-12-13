"""
extensions/quick_ask/extension.py - ⚡ Quick Ask: select text anywhere, press Alt+A
(macOS: Ctrl+Option+A), and the chosen LLM explains it into a LaTeX file of your output
folder. How Alt+A is caught is picked from the system (setup_env.detect): Cadence listens
itself on X11 / Windows / macOS, a system shortcut runs shortcut.py on Wayland.

While it is on, every trigger (listener.py) takes the text selected at that moment and
queues a predefined task (QUICK_ASK_TASK) as a normal Cadence run: the LLM sees the output
folder's tree, adds the explanation to the .tex file whose subject fits (or creates a new
one) and the LaTeX agent checks it. Every ask is a new chat titled "quick_ask"; when it
ends, the chat is deleted on the LLM's site and its local history (log/<chat title>/) is
deleted too. The asks run one after another: the next starts when the one before ended. Each run shows
as a live log on the New run page, like any other run.
"""
from __future__ import annotations

import queue
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import gradio as gr

from extensions.base import Extension
from extensions.quick_ask.listener import (TriggerListener, missing_dependency,
                                           primary_command, trigger_label)
from extensions.quick_ask.setup_env import KIND_TRIGGER, auto_setup, detect
from extensions.quick_ask.shortcut import TOKEN_FILE, ShortcutServer, shortcut_command

# How the key is caught: an in-app trigger (listener.TRIGGERS, heard by pynput) or SHORTCUT,
# a system keyboard shortcut that runs extensions/quick_ask/shortcut.py - the only way on
# Wayland, where no program may watch the keyboard. Not a choice: setup_env.KIND_TRIGGER
# picks it for the system detected.
SHORTCUT = "shortcut"

MAX_SELECTION_CHARS = 6000     # a longer selection is cut to this (the LLM is told so)
CLASH_RETRY_SEC = 3            # a run that may not start yet (folder busy) is retried
CLASH_GIVE_UP_SEC = 1800       # ... for at most this long
RUN_POLL_SEC = 2               # how often a started ask is checked for its end
ACTIVITY_KEEP = 40             # lines kept in the window's activity list
DEFAULT_RETRIES = 3
CHAT_TITLE = "quick_ask"       # every ask is a new chat with this title, deleted when done

# The predefined task. {text} is the selection; {cut} a note when it was cut.
QUICK_ASK_TASK = r"""Quick Ask - explain a selected passage.

I selected the text below in another program and want it explained. Write the explanation
as LaTeX into this folder, which is my collection of explanations:
1. Look at the folder hierarchy first. If a .tex file already covers this subject, add the
   explanation to it where it fits (a new \section or \subsection next to the related
   ones); keep everything that is already there.
2. If no file fits, create a new .tex file named after the subject (lower case with
   underscores, e.g. linear_algebra.tex), inside the subfolder that fits when the folder is
   already sorted into subfolders. A new file is a complete document that compiles on its
   own: \documentclass{article}, the packages it needs (amsmath, amssymb, ...),
   \begin{document} ... \end{document}.
3. Each entry: a heading naming the topic, the selected text in a quote environment, then
   the explanation - what it means, the key terms, the reasoning or steps, and a short
   example where it helps. Write in the language of the selected text. Use proper LaTeX for
   formulas and escape special characters (% & # _ $ { } ~ ^ \).
4. Change nothing else, and create no files other than .tex files.{cut}

Selected text:
<<<
{text}
>>>"""

TEXTS = {
    "name": {"en": "Quick Ask", "zh": "快速提问"},
    "desc": {"en": "Select text anywhere, press Alt+A (or your shortcut): the LLM explains it "
                   "into a .tex file of your output folder.",
             "zh": "在任意程序中选中文字，按 Alt+A（或你设置的快捷键）：LLM 把解释写进输出文件夹中合适的 "
                   ".tex 文件。"},
    "tutorial": {
        "en": """1. **Pick the LLM** below. The first ask opens its browser window: sign in there
   once (the login is kept).
2. **Set the output folder**, e.g. `~/notes/explanations` - your collection of `.tex`
   explanations (created when missing).
3. Press **▶ Turn on**. The state line shows *● Listening*.
4. In any program - a PDF, a web page, the VS Code editor - **select** a word, a sentence
   or a formula, then press **{hotkey}**.
5. A notification says it is asking. The run's live log is on **＋ New run**; when it ends,
   the explanation is in the `.tex` file whose subject fits (or a new one).

*Example:* select “eigenvalue” in a linear-algebra PDF, press **{hotkey}** → a new
`\\subsection` explaining eigenvalues is added to `linear_algebra.tex`.

**Tips:** asks wait in line, one at a time. {hotkey} types nothing, so it works in
editors too. Needs `pip install pynput` (and `xclip` on Linux).

**{hotkey} does nothing?** Press **⚙ Set up for this computer** once: it detects your
system and sets {hotkey} up the way that works there (on Wayland, where no program can
hear the keyboard: a system shortcut that the desktop catches for you). Then turn Quick Ask
on.""",
        "zh": """1. 在下方**选择模型**。第一次提问会打开它的浏览器窗口：在其中登录一次（登录会被保存）。
2. **设置输出文件夹**，例如 `~/notes/explanations` - 你的 `.tex` 解释合集（不存在时会新建）。
3. 点击 **▶ 开启**。状态行显示 *● 监听中*。
4. 在任意程序（PDF、网页、VS Code 编辑器）中**选中**一个词、一句话或一个公式，然后按 **{hotkey}**。
5. 会弹出“正在提问”的通知。运行的实时日志在 **＋ 新建运行** 页；结束后，解释就写在主题相符的
   `.tex` 文件中（没有则新建）。

*例子：* 在线性代数 PDF 中选中 “eigenvalue”，按 **{hotkey}** → `linear_algebra.tex` 中会新增一个讲解特征值的
`\\subsection`。

**提示：** 提问会排队，一次一个。{hotkey} 不会输入任何字符，所以在编辑器中也能用。需要 `pip install pynput`
（Linux 上还需要 `xclip`）。

**按 {hotkey} 没反应？** 点击一次 **⚙ 为这台电脑设置**：它会检测你的系统，并用那里能用的方式设置 {hotkey}
（Wayland 上任何程序都听不到键盘：由桌面替你捕获按键的系统快捷键）。然后开启快速提问。""",
    },
    "llm": {"en": "LLM", "zh": "模型"},
    "local_url": {"en": "Local server URL", "zh": "本地服务器地址"},
    "local_model": {"en": "Model name", "zh": "模型名称"},
    "folder": {"en": "Output folder (the .tex files go here)",
               "zh": "输出文件夹（.tex 文件写在这里）"},
    "folder_ph": {"en": "e.g. ~/notes/explanations", "zh": "例如 ~/notes/explanations"},
    "login": {"en": "Login to LLM", "zh": "登录 LLM"},
    "headless": {"en": "Headless", "zh": "无头模式"},
    "turn_on": {"en": "▶ Turn on", "zh": "▶ 开启"},
    "turn_off": {"en": "⏹ Turn off", "zh": "⏹ 关闭"},
    "activity": {"en": "Activity", "zh": "活动记录"},
    "st_off": {"en": "○ Off", "zh": "○ 已关闭"},
    "st_on": {"en": "● Listening - select text, then press **{hotkey}**",
              "zh": "● 监听中 - 选中文字后按 **{hotkey}**"},
    "log_trigger": {"en": "Key: {hotkey}", "zh": "按键：{hotkey}"},
    "trig_shortcut": {"en": "Alt+A (system shortcut)", "zh": "Alt+A（系统快捷键）"},
    "trig_shortcut_on": {"en": "Alt+A", "zh": "Alt+A"},
    "sc_help": {"en": "**System shortcut** - for Wayland, where Cadence cannot hear the "
                      "keyboard (Alt+A does nothing). Your desktop catches the key and runs "
                      "this command, which sends the selected text to Cadence:\n\n"
                      "`{cmd}`\n\nOn GNOME, **⚙ Set up for this computer** above adds it for "
                      "you. On other desktops add a custom shortcut with that command in the "
                      "keyboard settings.",
                "zh": "**系统快捷键** - 用于 Wayland：在那里 Cadence 听不到键盘（按 Alt+A 没反应）。由桌面捕获按键并运行"
                      "下面的命令，它会把选中的文字发给 Cadence：\n\n`{cmd}`\n\nGNOME 上点上面的 **⚙ 为这台电脑设置** 即可自动添加。"
                      "其他桌面请在键盘设置中用这个命令添加一个自定义快捷键。"},
    "sc_btn": {"en": "⚙ Set up for this computer", "zh": "⚙ 为这台电脑设置"},
    "sc_btn_info": {"en": "Detected: **{env}**. One click, once: sets Alt+A up the way that works "
                          "here (on Wayland: a system shortcut).",
                    "zh": "检测到：**{env}**。只需点一次：用这里能用的方式设置 Alt+A（Wayland 上：系统快捷键）。"},
    "res_ready": {"en": "✅ Ready: Cadence hears the keyboard itself here, so **{key}** works in "
                        "every app. Turn Quick Ask on, select text and press {key}.",
                  "zh": "✅ 已就绪：这里 Cadence 能直接听到键盘，所以 **{key}** 在所有应用中都可用。开启快速提问，选中文字，"
                        "按 {key} 即可。"},
    "res_need": {"en": "⚠️ **{key}** is set, but one thing is missing: `{detail}`. "
                       "Install it, then turn Quick Ask off and on.",
                 "zh": "⚠️ **{key}** 已设置，但还缺少：`{detail}`。安装后关闭再开启快速提问。"},
    "res_macos": {"en": "✅ The key is **{key}** (Option+A would type “å”). In the window just opened (Privacy & "
                        "Security → Accessibility, then Input Monitoring) allow your terminal "
                        "or Python, then turn Quick Ask off and on.",
                  "zh": "✅ 按键为 **{key}**（Option+A 会输入 “å”）。在刚打开的窗口（隐私与安全性 → 辅助功能，以及输入监控）中允许你的终端或 "
                        "Python，然后关闭再开启快速提问。"},
    "res_kde": {"en": "KDE Plasma: System Settings → "
                      "Keyboard → Shortcuts → **Add New → Command or Script**, command "
                      "`{cmd}`, shortcut Alt+A.",
                "zh": "KDE Plasma：系统设置 → 键盘 → 快捷键 → **添加新项 → 命令或脚本**，"
                      "命令 `{cmd}`，快捷键 Alt+A。"},
    "res_sway": {"en": "Sway: add this line to "
                       "`~/.config/sway/config`, then reload (Super+Shift+C):\n\n"
                       "`bindsym Mod1+a exec {cmd}`",
                 "zh": "Sway：把这一行加到 `~/.config/sway/config`，然后重新加载"
                       "（Super+Shift+C）：\n\n`bindsym Mod1+a exec {cmd}`"},
    "res_hyprland": {"en": "Hyprland: add this line to "
                           "`~/.config/hypr/hyprland.conf` (it reloads by itself):\n\n"
                           "`bind = ALT, A, exec, {cmd}`",
                     "zh": "Hyprland：把这一行加到 `~/.config/hypr/hyprland.conf`"
                           "（会自动重新加载）：\n\n`bind = ALT, A, exec, {cmd}`"},
    "res_wayland": {"en": "In your desktop's keyboard "
                          "settings add a custom shortcut Alt+A that runs `{cmd}`.",
                    "zh": "请在桌面的键盘设置中添加自定义快捷键 Alt+A，运行 `{cmd}`。"},
    "sc_key": {"en": "Key", "zh": "按键"},
    "sc_ok": {"en": "✅ Set up: GNOME now runs Quick Ask on **Alt+A** (listed in Settings → "
                    "Keyboard → Custom Shortcuts as “Cadence Quick Ask”). Turn Quick Ask on, "
                    "select text and press Alt+A.",
              "zh": "✅ 已设置：GNOME 现在会在按下 **Alt+A** 时运行快速提问（在 设置 → 键盘 → 自定义快捷键 中显示为"
                    "“Cadence Quick Ask”）。开启快速提问，选中文字，按 Alt+A 即可。"},
    "sc_fail": {"en": "⚠️ Could not set it up: {why}. Add it by hand: Settings → Keyboard → "
                      "View and Customize Shortcuts → Custom Shortcuts → **+**, name "
                      "`Cadence Quick Ask`, command `{cmd}`, shortcut Alt+A.",
                "zh": "⚠️ 无法自动设置：{why}。请手动添加：设置 → 键盘 → 查看和自定义快捷键 → 自定义快捷键 → **+**，"
                      "名称 `Cadence Quick Ask`，命令 `{cmd}`，快捷键 Alt+A。"},
    "st_busy": {"en": " · {n} ask(s) waiting or running", "zh": " · {n} 个提问等待或运行中"},
    "need": {"en": "⚠️ Needs: `{what}`", "zh": "⚠️ 需要：`{what}`"},
    "err_folder": {"en": "⚠️ Set the output folder first.", "zh": "⚠️ 请先设置输出文件夹。"},
    "err_llm": {"en": "⚠️ Pick an LLM first.", "zh": "⚠️ 请先选择模型。"},
    "err_start": {"en": "⚠️ Could not start listening: {exc}", "zh": "⚠️ 无法开始监听：{exc}"},
    "log_on": {"en": "Turned on: {llm} → {folder}", "zh": "已开启：{llm} → {folder}"},
    "log_off": {"en": "Turned off.", "zh": "已关闭。"},
    "log_empty": {"en": "{hotkey} pressed, but no (new) text was selected - ignored.",
                  "zh": "按了 {hotkey}，但没有（新）选中的文字 - 已忽略。"},
    "log_queued": {"en": "Queued: “{snip}”", "zh": "已加入队列：“{snip}”"},
    "log_wait": {"en": "Waiting: {why}", "zh": "等待中：{why}"},
    "log_started": {"en": "Asking {llm}: “{snip}”", "zh": "正在问 {llm}：“{snip}”"},
    "log_failed": {"en": "Could not start: {why}", "zh": "无法启动：{why}"},
    "log_done": {"en": "Done: {status}", "zh": "完成：{status}"},
    "log_cleaned": {"en": "Chat and local history deleted.",
                    "zh": "对话和本地历史已删除。"},
    "log_clean_fail": {"en": "Could not delete the local history: {why}",
                       "zh": "无法删除本地历史：{why}"},
    "log_gone": {"en": "Its live log was closed before it ended.",
                 "zh": "它的实时日志在结束前被关闭了。"},
    "notify_ask": {"en": "Asking {llm} …", "zh": "正在问 {llm} …"},
}


def tx(text_id: str, lang: str | None, /, **kw) -> str:
    """
    Inputs: text_id (str) - a TEXTS key; lang (str | None); kw - placeholders (any
    name, "key" included: the first two arguments are positional-only).
    Output: str - the text in that language (English when missing).
    """
    texts = TEXTS[text_id]
    text = texts.get(lang or "en") or texts["en"]
    return text.format(**kw) if kw else text


def snippet(text: str, n: int = 60) -> str:
    """Inputs: text (str); n (int). Output: str - the text on one line, cut to n chars."""
    one = " ".join(text.split())
    return one if len(one) <= n else one[: n - 1] + "…"


def notify(title: str, body: str) -> None:
    """
    Inputs: title, body (str).
    Output: None. Shows a desktop notification where the system has a simple way to
    (notify-send on Linux, osascript on macOS); silently does nothing otherwise.
    """
    try:
        if sys.platform.startswith("linux") and shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", "Cadence", title, body],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif sys.platform == "darwin":
            esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.Popen(["osascript", "-e",
                              f'display notification "{esc(body)}" with title "{esc(title)}"'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def build_task(text: str) -> str:
    """
    Inputs: text (str) - the selected text.
    Output: str - QUICK_ASK_TASK filled in (the text cut to MAX_SELECTION_CHARS).
    """
    text = text.strip()
    cut = ""
    if len(text) > MAX_SELECTION_CHARS:
        text = text[:MAX_SELECTION_CHARS]
        cut = (f"\n(The selection was longer; only its first {MAX_SELECTION_CHARS} characters "
               "are below.)")
    return QUICK_ASK_TASK.replace("{cut}", cut).replace("{text}", text)


class QuickAskExtension(Extension):
    """⚡ Quick Ask: the double-"a" listener, its settings window and the ask queue."""

    ID = "quick_ask"
    ICON = "⚡"
    NAME = TEXTS["name"]
    DESCRIPTION = TEXTS["desc"]
    TUTORIAL = TEXTS["tutorial"]

    def tutorial(self, lang: str | None) -> str:
        """Inputs: lang (str | None). Output: str - the how-to, naming the trigger set now."""
        return super().tutorial(lang).replace("{hotkey}",
                                              self.trigger_name(self.config()["trigger"], lang))

    @staticmethod
    def trigger_name(trigger: str, lang: str | None) -> str:
        """
        Inputs: trigger (str) - a listener.TRIGGERS id or SHORTCUT; lang (str | None).
        Output: str - how it is shown: "Alt+A", "Ctrl+Option+A", "Alt+A (system shortcut)".
        """
        return tx("trig_shortcut", lang) if trigger == SHORTCUT else trigger_label(trigger)

    def __init__(self, host, store) -> None:
        """Inputs: host, store - see Extension. Output: None."""
        super().__init__(host, store)
        self._listener: TriggerListener | ShortcutServer | None = None
        self._queue: queue.Queue = queue.Queue()
        self._pending = 0                      # asks queued or running
        self._lock = threading.Lock()
        self._activity: list[str] = []
        self._worker = threading.Thread(target=self._work, daemon=True, name="quick-ask-queue")
        self._worker.start()

    # ---------------------------------------------------------------- state
    def is_on(self) -> bool:
        """Inputs: none. Output: bool - True while the listener runs."""
        return self._listener is not None

    def config(self) -> dict:
        """
        Inputs: none.
        Output: dict - the saved settings with defaults filled in: llm, folder, login,
        headless, local_url, local_model, on, trigger (how Alt+A is caught here:
        setup_env.KIND_TRIGGER for the system detected - not a setting).
        """
        s = self.settings
        names = list(self.host.llm_names)
        llm = s.get("llm") if s.get("llm") in names else (names[0] if names else "")
        return {"llm": llm, "folder": s.get("folder", ""), "login": s.get("login", True),
                "headless": bool(s.get("headless", False)),
                "local_url": s.get("local_url", ""), "local_model": s.get("local_model", ""),
                "on": bool(s.get("on", False)),
                "trigger": KIND_TRIGGER[detect()["kind"]]}

    def log(self, text: str) -> None:
        """Inputs: text (str). Output: None. Adds a timed line to the activity list (and stdout)."""
        line = f"{datetime.now():%H:%M:%S}  {text}"
        print(f"[Quick Ask] {text}")
        with self._lock:
            self._activity.append(line)
            del self._activity[:-ACTIVITY_KEEP]

    def activity_text(self) -> str:
        """Inputs: none. Output: str - the activity list, newest last."""
        with self._lock:
            return "\n".join(self._activity)

    def status_md(self, lang: str) -> str:
        """Inputs: lang (str). Output: str - the window's state line (Markdown)."""
        listener = self._listener
        if listener is None:
            text = tx("st_off", lang)
        else:
            text = tx("st_on", lang, hotkey=tx("trig_shortcut_on", lang)
                      if isinstance(listener, ShortcutServer) else listener.label)
        with self._lock:
            n = self._pending
        if n:
            text += tx("st_busy", lang, n=n)
        return text

    # ---------------------------------------------------------------- on / off
    def turn_on(self, lang: str) -> str | None:
        """
        Inputs: lang (str).
        Output: str | None - why it could not be turned on, or None when it listens now.
        It stays on until turned off or the app quits.
        """
        cfg = self.config()
        if not cfg["llm"]:
            return tx("err_llm", lang)
        if not cfg["folder"].strip():
            return tx("err_folder", lang)
        if self._listener is None:
            if cfg["trigger"] == SHORTCUT:
                listener = ShortcutServer(self._on_selection)
            else:
                listener = TriggerListener(self._on_selection, cfg["trigger"])
            try:
                listener.start()
            except Exception as exc:
                return tx("err_start", lang, exc=exc)
            self._listener = listener
            self.log(tx("log_on", lang, llm=cfg["llm"], folder=cfg["folder"]))
            self.log(tx("log_trigger", lang, hotkey=self.trigger_name(cfg["trigger"], lang)))
        self.save(on=True)
        return None

    def turn_off(self, lang: str, remember: bool = True) -> None:
        """
        Inputs: lang (str); remember (bool) - save "off" (False when the app just quits).
        Output: None. Stops listening; asks already queued still run.
        """
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
            self.log(tx("log_off", lang))
        if remember:
            self.save(on=False)

    def start_up(self) -> None:
        """
        Inputs: none.
        Output: None. Quick Ask always starts off (quitting the app turned it off): the
        saved state is set to off, and a shortcut token left by an app that was killed
        is removed, so the shortcut command says "Quick Ask is off" instead of failing.
        """
        self.save(on=False)
        try:
            TOKEN_FILE.unlink()
        except OSError:
            pass

    def shut_down(self) -> None:
        """
        Inputs: none.
        Output: None. The app quits: Quick Ask is turned off (listener / shortcut server
        stopped, token removed) and saved as off.
        """
        self.turn_off(self.host.lang(), remember=True)

    # ---------------------------------------------------------------- the asks
    def _on_selection(self, text: str) -> None:
        """
        Inputs: text (str) - the selection read on a trigger ("" = none).
        Output: None. Queues an ask for it (a snapshot of the settings now).
        """
        lang = self.host.lang()
        if not text.strip():
            self.log(tx("log_empty", lang,
                        hotkey=self.trigger_name(self.config()["trigger"], lang)))
            return
        cfg = self.config()
        with self._lock:
            self._pending += 1
        self._queue.put((text, cfg))
        self.log(tx("log_queued", lang, snip=snippet(text)))
        notify("⚡ Quick Ask", tx("notify_ask", lang, llm=cfg["llm"]) + "\n" + snippet(text, 120))

    def _work(self) -> None:
        """Inputs: none. Output: None. Thread body: runs the queued asks one after another."""
        while True:
            text, cfg = self._queue.get()
            try:
                self._ask(text, cfg)
            except Exception as exc:
                self.log(tx("log_failed", self.host.lang(), why=exc))
            finally:
                with self._lock:
                    self._pending -= 1

    def _ask(self, text: str, cfg: dict) -> None:
        """
        Inputs: text (str) - the selection; cfg (dict) - the settings when it was asked.
        Output: None. Starts the run as a new chat titled CHAT_TITLE (retrying while its
        folder or chat is busy, up to CLASH_GIVE_UP_SEC), waits for it to end and logs
        how it went. The run deletes its chat on the LLM's site when it ends (its
        "Delete chat when finished"); then the local history of the title is deleted too
        (host.delete_history: log/<chat title>/ with its run logs), so every ask starts
        a fresh chat and leaves nothing behind but the .tex files.
        """
        lang = self.host.lang()
        folder = str(Path(cfg["folder"].strip()).expanduser())
        title = CHAT_TITLE
        task = build_task(text)
        deadline = time.monotonic() + CLASH_GIVE_UP_SEC
        last_why = None
        while True:
            run_id, why, busy = self.host.start_task(
                cfg["llm"], task, folder, title, lang=lang,
                login=bool(cfg["login"]) or self.host.needs_login(cfg["llm"]),
                headless=cfg["headless"], retries=DEFAULT_RETRIES,
                local_url=cfg["local_url"], local_model=cfg["local_model"],
                delete_chat=True)
            if run_id:
                break
            if not busy or time.monotonic() > deadline:
                self.log(tx("log_failed", lang, why=why))
                return
            if why != last_why:
                self.log(tx("log_wait", lang, why=why))
                last_why = why
            time.sleep(CLASH_RETRY_SEC)
        self.log(tx("log_started", lang, llm=cfg["llm"], snip=snippet(text)))
        while True:
            time.sleep(RUN_POLL_SEC)
            state = self.host.run_state(run_id)
            if state is None:
                self.log(tx("log_gone", lang))
                return
            if state["done"]:
                self.log(tx("log_done", lang, status=state["status"]))
                notify("⚡ Quick Ask", state["status"])
                why = self.host.delete_history(run_id)
                self.log(tx("log_cleaned", lang) if why is None
                         else tx("log_clean_fail", lang, why=why))
                return

    # ---------------------------------------------------------------- the window
    def build(self, lang: str) -> list:
        """
        Inputs: lang (str) - the start language.
        Output: list[(component, fn(lang) -> update)] - the components to re-label on a
        language change. Builds the settings part of the window (the GUI adds the
        header and the tutorial above it): LLM, Local server / model, output
        folder (📂 picker), login / headless, Turn on / off, the state line and the
        activity list (refreshed every 1.5 s). Every change is saved at once.
        """
        cfg = self.config()
        names = list(self.host.llm_names)
        lang_state = gr.State(lang)

        def need_text(trigger, L):
            """
            Inputs: trigger (str); L (str) - language.
            Output: str - what is missing for that trigger ("" = nothing): the in-app
            triggers need pynput (and on Linux a selection reader); the system shortcut
            only a selection reader (its command reads the selection).
            """
            if trigger == SHORTCUT:
                missing = (None if not sys.platform.startswith("linux") or primary_command()
                           else "sudo apt install xclip")
            else:
                missing = missing_dependency()
            return tx("need", L, what=missing) if missing else ""

        need_md = gr.Markdown(need_text(cfg["trigger"], lang),
                              visible=bool(need_text(cfg["trigger"], lang)))
        llm_in = gr.Radio(names, value=cfg["llm"] or None, label=tx("llm", lang))
        with gr.Row(visible=cfg["llm"] == "Local") as local_row:
            url_in = gr.Textbox(cfg["local_url"], label=tx("local_url", lang), lines=1,
                                max_lines=1, scale=3, placeholder="http://127.0.0.1:8080/v1")
            model_in = gr.Textbox(cfg["local_model"], label=tx("local_model", lang), lines=1,
                                  max_lines=1, scale=2)
        with gr.Row(equal_height=True):
            folder_in = gr.Textbox(cfg["folder"], label=tx("folder", lang), lines=1,
                                   max_lines=1, scale=5, placeholder=tx("folder_ph", lang))
            browse = gr.Button("📂", size="sm", scale=0, min_width=48)
        with gr.Row():
            login_in = gr.Checkbox(value=bool(cfg["login"]) or self.host.needs_login(cfg["llm"]),
                                   interactive=not self.host.needs_login(cfg["llm"]),
                                   label=tx("login", lang))
            headless_in = gr.Checkbox(value=cfg["headless"], label=tx("headless", lang))
        # System shortcut only: the command to bind, and GNOME's automatic set-up.
        # The one-click set-up for this OS / desktop (setup_env.auto_setup).
        env = detect()
        with gr.Row(equal_height=True):
            sc_btn = gr.Button(tx("sc_btn", lang), variant="secondary", scale=1)
            sc_key = gr.Textbox(trigger_label(KIND_TRIGGER[env["kind"]])
                                if KIND_TRIGGER[env["kind"]] != SHORTCUT else "Alt+A",
                                label=tx("sc_key", lang), interactive=False,
                                scale=0, min_width=130)      # fixed: not editable
        sc_info = gr.Markdown(f"<small>{tx('sc_btn_info', lang, env=env['label'])}</small>")
        sc_status = gr.Markdown("")
        # System shortcut only: the command the shortcut runs (to bind it by hand).
        with gr.Column(visible=cfg["trigger"] == SHORTCUT):
            sc_help = gr.Markdown(tx("sc_help", lang, cmd=shortcut_command()))
        toggle = gr.Button(tx("turn_off" if self.is_on() else "turn_on", lang),
                           variant="stop" if self.is_on() else "primary")
        status = gr.Markdown(self.status_md(lang))
        activity = gr.Textbox(self.activity_text(), label=tx("activity", lang), lines=6,
                              max_lines=6, interactive=False, autoscroll=True)

        def on_llm(llm):
            """Inputs: llm (str). Output: updates - Local fields shown, login box locked or not."""
            self.save(llm=llm)
            locked = self.host.needs_login(llm)
            login = gr.update(value=True, interactive=False) if locked else \
                gr.update(interactive=True)
            return gr.update(visible=llm == "Local"), login

        llm_in.change(on_llm, inputs=llm_in, outputs=[local_row, login_in])
        url_in.change(lambda v: self.save(local_url=v.strip()), inputs=url_in)
        model_in.change(lambda v: self.save(local_model=v.strip()), inputs=model_in)
        folder_in.change(lambda v: self.save(folder=v.strip()), inputs=folder_in)
        login_in.change(lambda v: self.save(login=bool(v)), inputs=login_in)
        headless_in.change(lambda v: self.save(headless=bool(v)), inputs=headless_in)

        def pick(current):
            """Inputs: current (str). Output: str - the picked folder (saved)."""
            path = self.host.browse_folder(current)
            self.save(folder=(path or "").strip())
            return path

        browse.click(pick, inputs=folder_in, outputs=folder_in)

        def on_toggle(lang_now):
            """
            Inputs: lang_now (str).
            Output: (button, state line, activity) - turns the listener on or off; a
            reason it could not start is shown in the state line.
            """
            message = None
            if self.is_on():
                self.turn_off(lang_now)
            else:
                message = self.turn_on(lang_now)
            on = self.is_on()
            button = gr.update(value=tx("turn_off" if on else "turn_on", lang_now),
                               variant="stop" if on else "primary")
            return button, message or self.status_md(lang_now), self.activity_text()

        toggle.click(on_toggle, inputs=lang_state, outputs=[toggle, status, activity])

        def on_setup(lang_now):
            """
            Inputs: lang_now (str).
            Output: str - runs setup_env.auto_setup() for this OS / desktop and tells what it
            did or what is left to do.
            """
            res = auto_setup()
            key = self.trigger_name(res["trigger"], lang_now)
            texts = {"ready": "res_ready", "need": "res_need", "macos": "res_macos",
                     "gnome_ok": "sc_ok", "gnome_fail": "sc_fail", "kde": "res_kde",
                     "sway": "res_sway", "hyprland": "res_hyprland",
                     "wayland": "res_wayland"}
            text = tx(texts[res["result"]], lang_now, key=key, detail=res["detail"],
                      cmd=res["cmd"], why=res["detail"])
            self.log(f"Set up for {res['label']}: {res['result']}"
                     + (f" ({res['detail']})" if res["detail"] else ""))
            return text

        sc_btn.click(on_setup, inputs=lang_state, outputs=sc_status)

        seen = {"activity": self.activity_text(), "status": self.status_md(lang), "on": self.is_on()}

        def tick(lang_now):
            """
            Inputs: lang_now (str).
            Output: updates of the state line, activity and button - only what changed
            (so a message shown by Turn on stays until something happens).
            """
            act, st, on = self.activity_text(), self.status_md(lang_now), self.is_on()
            out = [gr.update(), gr.update(), gr.update()]
            if st != seen["status"]:
                out[0], seen["status"] = st, st
            if act != seen["activity"]:
                out[1], seen["activity"] = act, act
            if on != seen["on"]:
                seen["on"] = on
                out[2] = gr.update(value=tx("turn_off" if on else "turn_on", lang_now),
                                   variant="stop" if on else "primary")
            return out

        timer = gr.Timer(1.5)
        timer.tick(tick, inputs=lang_state, outputs=[status, activity, toggle],
                   show_progress="hidden")

        return [
            (lang_state, lambda L: L),
            (need_md, lambda L: need_text(self.config()["trigger"], L)),
            (llm_in, lambda L: gr.update(label=tx("llm", L))),
            (url_in, lambda L: gr.update(label=tx("local_url", L))),
            (model_in, lambda L: gr.update(label=tx("local_model", L))),
            (folder_in, lambda L: gr.update(label=tx("folder", L),
                                            placeholder=tx("folder_ph", L))),
            (login_in, lambda L: gr.update(label=tx("login", L))),
            (headless_in, lambda L: gr.update(label=tx("headless", L))),
            (sc_help, lambda L: tx("sc_help", L, cmd=shortcut_command())),
            (sc_key, lambda L: gr.update(label=tx("sc_key", L))),
            (sc_btn, lambda L: gr.update(value=tx("sc_btn", L))),
            (sc_info, lambda L: f"<small>{tx('sc_btn_info', L, env=env['label'])}</small>"),
            (toggle, lambda L: gr.update(value=tx("turn_off" if self.is_on() else "turn_on", L))),
            (status, lambda L: self.status_md(L)),
            (activity, lambda L: gr.update(label=tx("activity", L))),
        ]
