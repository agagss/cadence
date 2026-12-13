import asyncio
import re
from pathlib import Path
from urllib.parse import quote, urlparse

from llm.session.llm_session import ChatSession


class GLMSession(ChatSession):
    """
    Browser bot for chat.z.ai (Z.ai's GLM chat), built like DeepSeekSession.

    Two ways to run:
      - signed out (login_to_glm=False): a fresh Chromium as a guest. Nothing is kept
        between runs, so a later run cannot resume the chat.
      - signed in (login_to_glm=True): a persistent Chrome profile over CDP (port 9226,
        ~/.config/playwright-chrome-glm). The first time, run with headless=False and
        sign in in the window that opens; the run waits (ChatSession._wait_for_login)
        and the profile keeps the sign-in. Chats can be resumed and deleted.
    Project mode (signed in, project_name set): opens the chat.z.ai project
    (https://chat.z.ai/project/<id>; give its name or its URL), uploads the
    project_sync files to its "Files & sources", then starts a new chat inside the
    project. The bot does not create projects: make it on the site first.
    Chat URLs look like https://chat.z.ai/c/<id>.

    Verified: the chat address https://chat.z.ai/c/<id> (signed in); from the supplied
    HTML: the composer (textarea#chat-input), the Send button
    (#send-message-button), the Stop button (aria-label "Stop"), the reply's Copy button
    (button.copy-response-button), the project's empty "Files & sources" card with its
    Upload button, and the Chats / Sources tabs with "Add sources". Not in the HTML (marked
    "unverified"): the message list, the source-file list and its delete menu, the
    "Add sources" menu items, the sign-in button and the chat sidebar.
    """
    BASE_URL = "https://chat.z.ai"
    HOST = "chat.z.ai"
    LOGIN_ALWAYS = False                 # guest mode exists; login_to_glm turns the sign-in on

    # A chat's address (verified, signed in): https://chat.z.ai/c/<id>.
    # A project: .../project/<id>.
    CHAT_ID_RE = re.compile(r"^/c/([^/]+)")
    CHAT_URL_PATH = "/c/{id}"
    PROJECT_URL_RE = re.compile(r"/project/([^/?#]+)")

    DEFAULT_DEBUG_PORT = 9226            # ChatGPT 9222, Claude 9223, Gemini 9224, DeepSeek 9225
    PROFILE_DIR_NAME = "playwright-chrome-glm"

    NEW_TURN_TIMEOUT_SEC = 120           # wait for the reply to the sent prompt to start
    RESPONSE_TIMEOUT_SEC = 900           # wait for the reply to finish
    STOP_BUTTON_APPEAR_TIMEOUT_MS = 10000   # after sending: wait for the stop button

    # Verified: <textarea id="chat-input" placeholder="Send a Message"> (signed out and
    # signed in; signed in it has a "Plugins" bar above it).
    COMPOSER_SELECTORS = [
        "textarea#chat-input",
        "textarea[placeholder='Send a Message']",
        "form textarea",
    ]
    # No paste event: the textarea takes the text straight away, and a long paste could
    # be turned into a file attachment.
    PASTE_EVENT = False

    # Verified: <button type="submit" id="send-message-button" class="... sendMessageButton"
    # aria-label="Send Message" disabled=""> - disabled while the composer is empty.
    SEND_BUTTON_SELECTORS = [
        "button#send-message-button",
        "button.sendMessageButton",
        "button[aria-label='Send Message']",
    ]

    # Verified: while a reply is written, the Send button is replaced by
    # <button aria-label="Stop" data-variant="primary"> (a filled square icon, ws-stop).
    STOP_BUTTON_SELECTORS = [
        "button[aria-label='Stop'][data-variant='primary']",
        "button[aria-label='Stop']",
        "button:has(svg[data-icon='ws-stop'])",
    ]

    # Verified: the reply's action bar <div class="... _response-message-scope buttons">
    # holds button.copy-response-button (aria-label "Copy") and the Regenerate button.
    COPY_BUTTON_SELECTOR = "button.copy-response-button"

    # Unverified (the message list was not in the HTML): the site is built on Open WebUI,
    # whose messages carry class "chat-user" (or "user-message") / "chat-assistant". The
    # reply = the first assistant message after your last message; its Copy button is
    # inside it or right after it.
    USER_MSG_SELECTOR = ".chat-user, .user-message"
    REPLY_MSG_SELECTOR = ".chat-assistant"
    HISTORY_SELECTOR = ".chat-user, .user-message, .chat-assistant"

    # Unverified: a signed-out page shows a sign-in / log-in button or link; a signed-in
    # one does not (it shows the "Plugins" bar above the composer, verified).
    SIGN_IN_RE = re.compile(r"^\s*(sign\s*in|log\s*in|login|sign\s*up|登录|注册)\s*$", re.I)
    PLUGINS_BUTTON = "button:has(svg[data-icon='plug-secondary'])"

    # Unverified: sidebar row -> its "..." menu -> Delete -> confirm.
    MENU_DELETE = re.compile(r"^\s*delete\s*$", re.I)
    CONFIRM_DELETE = re.compile(r"^\s*(confirm|delete)\s*$", re.I)

    # ------------------------------------------------------------------
    # Project files ("Files & sources" of a chat.z.ai project)
    # ------------------------------------------------------------------
    SUPPORTS_PROJECT_FILES = True
    PROJECT_FILE_EXTS = ChatSession.TEXT_PROJECT_EXTS

    # Verified - an empty project: <li> card "Files & sources" with
    # <button aria-label="Upload">.
    PROJECT_EMPTY_CARD = "li:has(img[src*='project-source-files'])"
    PROJECT_UPLOAD_BUTTON = "button[aria-label='Upload']"
    # Verified - a project with files: a pill-tab radiogroup (aria-label "Project") with
    # "Chats" and "Sources", and beside it the "Add sources" menu button.
    PROJECT_TABS = "[role='radiogroup'][data-slot='pill-tabs']"
    PROJECT_SOURCES_TAB = re.compile(r"^\s*sources\s*$", re.I)
    PROJECT_CHATS_TAB = re.compile(r"^\s*chats\s*$", re.I)
    PROJECT_ADD_SOURCES = re.compile(r"add sources", re.I)
    # Unverified: the "Add sources" menu item that opens the file chooser.
    UPLOAD_MENU_ITEM = re.compile(r"upload|file|device|computer|local|上传|文件", re.I)
    UPLOAD_MENU_SKIP = re.compile(r"folder|url|link|web|text|paste|文件夹|网址|链接", re.I)
    # Unverified: a source file's row and its delete menu.
    SOURCE_ROW = "li, tr, [role='row'], [role='listitem'], [data-slot='card']"
    FILE_NAME_RE = r"^[^\s/\\]+\.[A-Za-z0-9]{1,10}$"
    SOURCE_DELETE = re.compile(r"delete|remove|删除|移除", re.I)
    UPLOAD_LIST_WAIT_SEC = 60            # wait for uploaded files to show in Sources

    # Every file name shown in the Sources list: the leaf elements whose whole text looks
    # like a file name, inside the block that holds the Chats / Sources tabs (the tabs'
    # own row left out). Unverified (the file list was not in the HTML).
    LIST_SOURCES_JS = r"""
        ([tabsSel, rx]) => {
            const re = new RegExp(rx);
            const tabs = document.querySelector(tabsSel);
            if (!tabs) return [];
            const row = tabs.parentElement;
            let box = row && row.parentElement;
            for (let i = 0; box && i < 3; i++, box = box.parentElement) {
                const names = [];
                for (const el of box.querySelectorAll('*')) {
                    if (row.contains(el) || el.children.length) continue;
                    const r = el.getBoundingClientRect();
                    if (!r.width || !r.height) continue;
                    const t = (el.innerText || el.textContent || '').trim();
                    if (re.test(t)) names.push(t);
                }
                if (names.length) return names;
            }
            return [];
        }
        """

    def __init__(
        self,
        headless: bool = False,
        login_to_glm: bool = False,
        profile_dir: str | Path | None = None,
        debug_port: int | None = None,
        agent_skill: str | None = None,
        chat_title: str | None = None,
        project_name: str | None = None,
        project_sync: list[str] | None = None,
        project_sync_root: str | Path | None = None,
        project_sync_exclude: list[str] | None = None,
    ):
        """
        Inputs: headless (bool); login_to_glm (bool) - persistent Chrome profile over CDP
        (keeps the sign-in), False = a fresh guest browser; profile_dir (str|Path|None) -
        that profile, default ~/.config/playwright-chrome-glm; debug_port (int|None) - CDP
        port, None = 9226; agent_skill (str|None); chat_title (str|None); project_name
        (str|None) - project mode: the chat.z.ai project (its name as shown on the site,
        or its URL) to run the chat in; it turns the login on, since a guest has no
        projects; project_sync (list[str]|None) - expand_patterns patterns of the files
        uploaded to the project first; project_sync_root (str|Path|None) - folder they
        are relative to (None = current folder); project_sync_exclude (list[str]|None) -
        names/globs never synced (None = SYNC_SKIP_NAMES).
        Output: None (configures the instance).
        """
        project_name = " ".join((project_name or "").split()) or None
        super().__init__(
            headless=headless,
            agent_skill=agent_skill,
            chat_title=chat_title,
            login=login_to_glm or bool(project_name),
            profile_dir=profile_dir,
            debug_port=debug_port,
        )
        self.project_name = project_name
        self.project_sync = list(project_sync or [])
        self.project_sync_root = project_sync_root
        self.project_sync_exclude = project_sync_exclude
        self.project_url: str | None = None
        self.project_info: dict = {}

    async def _initialize_provider(self):
        """
        Inputs: none.
        Output: None. Opens chat.z.ai (ChatSession._initialize_provider: waits for the
        sign-in when the login is on), then in project mode opens the project, syncs the
        files and leaves the page on the project, ready for a new chat
        (open_project_chat).
        """
        await super()._initialize_provider()
        if self.project_name:
            await self.page.wait_for_timeout(1500)
            await self.open_project_chat()

    # ------------------------------------------------------------------
    # Login
    # ------------------------------------------------------------------

    async def _composer_visible(self) -> bool:
        """Inputs: none. Output: bool - a COMPOSER_SELECTORS match is visible."""
        for selector in self.COMPOSER_SELECTORS:
            try:
                locator = self.page.locator(selector).first
                if await locator.count() and await locator.is_visible():
                    return True
            except Exception:
                pass
        return False

    async def is_logged_in(self) -> bool:
        """
        Inputs: none.
        Output: bool - True when signed in: not on a sign-in page, and either the
        "Plugins" bar is shown (signed-in only, verified) or the composer is visible with
        no sign-in / log-in button or link (SIGN_IN_RE, unverified). False otherwise,
        also while the page is loading.
        """
        self.ensure_running()
        url = self.page.url.lower()
        if any(x in url for x in ("/auth", "/login", "/signin", "/sign-in")):
            return False
        try:
            if await self.page.locator(self.PLUGINS_BUTTON).first.is_visible():
                return True
        except Exception:
            pass
        if not await self._composer_visible():
            return False
        try:
            sign_in = self.page.get_by_role("button", name=self.SIGN_IN_RE).or_(
                self.page.get_by_role("link", name=self.SIGN_IN_RE))
            for i in range(min(await sign_in.count(), 5)):
                if await sign_in.nth(i).is_visible():
                    return False
        except Exception:
            pass
        return True

    def _composer_hint(self) -> str:
        """
        Inputs: none.
        Output: str - a hint added to get_composer's error: the browser is on a sign-in
        page, else "".
        """
        url = (self.page.url if self.page is not None else "").lower()
        if any(x in url for x in ("/auth", "/login", "/signin", "/sign-in")):
            return ("the browser is on a sign-in page (tick \"Login to LLM\" and sign in "
                    "once in the window that opens)")
        return ""

    # ------------------------------------------------------------------
    # Prompt / response
    # ------------------------------------------------------------------

    async def send_prompt(self, prompt_text: str) -> str:
        """
        Inputs: prompt_text (str).
        Output: str - GLM's reply (markdown from its Copy button).
        Waits for the composer and for any running generation to end, fills the prompt,
        honours the pause hotkeys, sends (ChatSession.submit_prompt: the composer emptied,
        else a new message of yours / the Stop button is the proof), then waits for the
        first reply after your message to finish (no Stop button AND its Copy button is
        there) and reads it (get_response).
        """
        self.ensure_running()

        composer = await self.get_composer()
        await self.wait_composer_ready(composer)

        # Wait for a reply still being written (e.g. a resumed chat) before filling.
        await self.wait_not_generating(self.RESPONSE_TIMEOUT_SEC * 1000)

        print("[GLM] Prompt length:", len(prompt_text))
        composer = await self._insert_prompt(composer, prompt_text)
        print("[GLM] Prompt filled.")

        await self.pause_before_next_send(composer)

        # Your messages already in the page: none of them is this prompt.
        before = await self.mark_old_prompts()
        turns_before = await self._count(self.USER_MSG_SELECTOR)

        async def new_turn() -> bool:
            """Inputs: none. Output: bool - a message of yours was added since the send."""
            return await self._count(self.USER_MSG_SELECTOR) > turns_before

        how = await self.submit_prompt(
            composer, also=[("new message", new_turn), ("stop button", self._generating)])
        print(f"[GLM] Prompt sent ({how}).")

        try:
            reply, copy = await self.wait_reply_after_prompt(
                prompt_text, before, self.COPY_BUTTON_SELECTOR,
                start_timeout_ms=self.NEW_TURN_TIMEOUT_SEC * 1000,
                timeout_ms=self.RESPONSE_TIMEOUT_SEC * 1000,
                appear_ms=self.STOP_BUTTON_APPEAR_TIMEOUT_MS,
                what="GLM reply")
        except RuntimeError as exc:
            raise RuntimeError(f"Timed out waiting for the GLM reply: {exc}") from exc
        return await self.get_response(reply=reply, copy=copy, prompt_text=prompt_text)

    async def get_response(self, reply=None, copy=None, prompt_text: str | None = None) -> str:
        """
        Inputs: reply, copy (Locator | None) - the reply and its Copy button found by
        send_prompt (already finished); prompt_text (str|None) - the prompt it answers,
        to make sure the prompt itself was not copied.
        Output: str - that reply, copied with its Copy button (copy_with_button; keeps the
        markdown, e.g. code fences); falls back to the reply's page text if the copy stays
        empty. Without `reply` (called on its own): the LAST assistant message, waited for
        (wait_reply_done) until no Stop button is visible AND its Copy button is there.
        Raises RuntimeError after RESPONSE_TIMEOUT_SEC, or when the text read is the
        prompt itself.
        """
        self.ensure_running()

        if reply is not None:
            await self.refresh_reply_marks()  # the marks again, in case of a redraw
            answer, copy_button = reply, copy
        else:
            answer = self.page.locator(self.REPLY_MSG_SELECTOR).last
            # The action bar may sit inside the message or right after it.
            copy_button = self.page.locator(self.COPY_BUTTON_SELECTOR).last
            try:
                await self.wait_reply_done(copy_button, self.RESPONSE_TIMEOUT_SEC * 1000,
                                           appear_ms=self.STOP_BUTTON_APPEAR_TIMEOUT_MS,
                                           what="GLM reply")
            except RuntimeError as exc:
                raise RuntimeError(f"Timed out waiting for the GLM reply: {exc}") from exc

        text = await self.copy_with_button(copy_button, "reply")
        if not text:
            print("[GLM] Clipboard stayed empty; reading the page text.")
            # Page text loses markdown such as code fences (and may hold the thinking).
            text = (await answer.inner_text(timeout=10000)).strip()

        if not text:
            raise RuntimeError("Could not read the GLM reply.")
        if self.same_as_prompt(text, prompt_text):
            raise RuntimeError("Reading the GLM reply gave back the prompt itself; check "
                               "GLMSession.REPLY_MSG_SELECTOR / COPY_BUTTON_SELECTOR.")
        return text

    async def _resume_chat(self, chat_title: str) -> bool:
        """
        Inputs: chat_title (str).
        Output: bool - as ChatSession._resume_chat, but always False in project mode
        (every project run starts a new chat inside the project; the page is already
        there) and signed out (a guest chat lives only in the browser it was made in).
        """
        if self.project_name:
            print(f"[GLM] Project mode: starting a new chat in project '{self.project_name}'.")
            return False
        if not self.login:
            print("[GLM] Signed out: a guest chat cannot be resumed; starting a new chat.")
            return False
        return await super()._resume_chat(chat_title)

    # ------------------------------------------------------------------
    # Project mode: open the project, sync, new chat in it
    # ------------------------------------------------------------------

    def _project_url_of(self, href: str) -> str | None:
        """
        Inputs: href (str) - a link or URL.
        Output: str|None - BASE_URL/project/<id> when href points at a project, else None.
        """
        m = self.PROJECT_URL_RE.search(urlparse(href or "").path)
        return f"{self.BASE_URL}/project/{m.group(1)}" if m else None

    async def _is_project_page(self, timeout_ms: int = 15000) -> bool:
        """
        Inputs: timeout_ms (int) - how long to wait for the page.
        Output: bool - the page shows a project: its empty "Files & sources" card, or its
        Chats / Sources tabs (both verified).
        """
        marker = self.page.locator(f"{self.PROJECT_EMPTY_CARD}, {self.PROJECT_TABS}").first
        try:
            await marker.wait_for(state="visible", timeout=timeout_ms)
            return True
        except Exception:
            return False

    async def find_project(self, name: str) -> str | None:
        """
        Inputs: name (str) - the project's name as shown on chat.z.ai, or its URL.
        Output: str|None - the project URL (https://chat.z.ai/project/<id>), or None.
        A URL is used as it is. A name: first a project link (a[href*='/project/']) on the
        page whose text is exactly that name (whitespace collapsed); then the address
        BASE_URL/project/<name> (the id can be the name, e.g. /project/tokens), kept only
        when it shows a project page. The project list itself is unverified.
        """
        self.ensure_running()
        direct = self._project_url_of(name) if name.lower().startswith("http") else None
        if direct:
            return direct
        want = " ".join(name.split())
        print(f"[GLM] Looking for project: '{want}'")
        try:
            links = await self.page.locator("a[href*='/project/']").evaluate_all(
                "els => els.map(e => [e.getAttribute('href') || '', e.innerText || '', "
                "e.getAttribute('aria-label') || ''])")
        except Exception:
            links = []
        for href, text, label in links:
            url = self._project_url_of(href)
            lines = {" ".join(x.split()) for x in text.splitlines() if x.strip()}
            if label.strip():
                lines.add(" ".join(label.split()))
            if url and want in lines:
                print(f"[GLM] Project found in the sidebar: {url}")
                return url

        url = f"{self.BASE_URL}/project/{quote(want, safe='')}"
        await self.page.goto(url, wait_until="domcontentloaded")
        if await self._is_project_page():
            print(f"[GLM] Project found at {url}")
            return url
        print(f"[GLM] No project named '{want}'.")
        return None

    async def open_project_chat(self) -> str:
        """
        Inputs: none (uses project_name, project_sync, project_sync_root and
        project_sync_exclude).
        Output: str - the project URL (also self.project_url). Finds the project (it is
        never created: RuntimeError when it does not exist), uploads the project_sync
        files to its sources (new or changed ones only, via the shared hash manifest),
        then opens the project page so the next prompt starts a NEW chat inside it. The
        outcome goes to self.project_info and, during a run, to meta.json
        (record_run_progress). Missing / unsupported / not-listed files are printed as
        warnings, not raised; browser errors are raised.
        """
        name = self.project_name
        url = await self.find_project(name)
        if url is None:
            raise RuntimeError(
                f"[GLM] No chat.z.ai project '{name}'. Create it on chat.z.ai first, then "
                "give its name or its URL (https://chat.z.ai/project/<id>).")
        self.project_url = url

        result: dict = {}
        if self.project_sync:
            root = Path(self.project_sync_root or ".").resolve()
            print(f"[GLM] Syncing {len(self.project_sync)} pattern(s) from {root} "
                  f"to project '{name}'...")
            result = await self._sync_project_files(
                list(self.project_sync), root, url, force=False, dry_run=False,
                exclude=self.project_sync_exclude)
            for key, label in (("missing", "not found locally / not uploaded"),
                               ("unsupported", "extension not in PROJECT_FILE_EXTS"),
                               ("upload_failed", "uploaded but not listed afterwards")):
                if result.get(key):
                    print(f"[GLM] Sync warning - {label}: {result[key]}")
        else:
            print("[GLM] No files to sync for this project.")

        # A fresh project page: its composer starts a new chat inside the project.
        await self.page.goto(url, wait_until="domcontentloaded")
        await self.page.wait_for_timeout(1500)
        await self._select_tab(self.PROJECT_CHATS_TAB)
        await self.get_composer()
        print(f"[GLM] Project ready; the task starts a new chat in {url}")

        self.project_info = {"project_name": name, "project_url": url,
                             "project_created": False, "project_sync": result}
        if self.run_status.get("status") == "running":
            self.record_run_progress(self.run_status.get("pipeline") or "auto",
                                     "project ready: starting a new chat", **self.project_info)
        return url

    async def _select_tab(self, name: re.Pattern) -> bool:
        """
        Inputs: name (re.Pattern) - the pill tab's text (Chats / Sources).
        Output: bool - True when that tab is now selected (clicked if it was not);
        False when the project has no tabs (an empty project) or it did not switch.
        """
        tab = self.page.locator(self.PROJECT_TABS).get_by_role("radio", name=name).first
        try:
            if not await tab.count() or not await tab.is_visible():
                return False
            if await tab.get_attribute("aria-checked") != "true":
                await tab.click()
                for _ in range(20):
                    if await tab.get_attribute("aria-checked") == "true":
                        break
                    await asyncio.sleep(0.25)
            await self.page.wait_for_timeout(500)
            return await tab.get_attribute("aria-checked") == "true"
        except Exception:
            return False

    async def _open_project_files(self, project_url):
        """
        Inputs: project_url (str|None) - project page to open (None = current page).
        Output: None, or False for an empty project (only the "Files & sources" card with
        its Upload button). Otherwise selects the "Sources" tab, so the file list is
        shown. Raises RuntimeError when the page shows no project.
        """
        if project_url:
            await self.page.goto(project_url, wait_until="domcontentloaded")
            await self.page.wait_for_timeout(1500)
        if not await self._is_project_page():
            raise RuntimeError(f"[GLM] Not a project page: {self.page.url}")
        if not await self.page.locator(self.PROJECT_TABS).first.is_visible():
            print("[GLM] Project has no sources yet (only the Upload card is shown).")
            return False
        if not await self._select_tab(self.PROJECT_SOURCES_TAB):
            raise RuntimeError("[GLM] Could not open the project's Sources tab.")
        print("[GLM] Project sources opened.")

    async def _list_project_files(self):
        """
        Inputs: none.
        Output: list[str] - the file names in the project's Sources list (Sources tab
        selected first); [] for an empty project. Read by LIST_SOURCES_JS (unverified).
        """
        if not await self.page.locator(self.PROJECT_TABS).first.is_visible():
            return []
        await self._select_tab(self.PROJECT_SOURCES_TAB)
        try:
            return list(await self.page.evaluate(
                self.LIST_SOURCES_JS, [self.PROJECT_TABS, self.FILE_NAME_RE]) or [])
        except Exception as exc:
            print(f"[GLM] Could not read the Sources list: {exc}")
            return []

    async def _choose_files(self, trigger, payload, what: str) -> None:
        """
        Inputs: trigger (Locator) - the button that opens the file chooser, directly or
        through a menu; payload (list[dict]) - Playwright file payloads; what (str) - name
        for messages.
        Output: None. Clicks trigger; when a menu opens instead of a chooser, clicks its
        upload item (UPLOAD_MENU_ITEM, not UPLOAD_MENU_SKIP; unverified); sets the files.
        Raises RuntimeError when no file chooser opens.
        """
        chooser = asyncio.ensure_future(self.page.wait_for_event("filechooser", timeout=15000))
        await trigger.click()
        await self.page.wait_for_timeout(800)
        if not chooser.done():
            items = (self.page.get_by_role("menuitem")
                     .filter(has_text=self.UPLOAD_MENU_ITEM)
                     .filter(has_not_text=self.UPLOAD_MENU_SKIP))
            try:
                if await items.count():
                    await items.first.click()
            except Exception:
                pass
        try:
            fc = await chooser
        except Exception as exc:
            await self.page.keyboard.press("Escape")
            raise RuntimeError(f"[GLM] {what} opened no file chooser: {exc}") from exc
        await fc.set_files(payload)

    async def _upload_project_files(self, items):
        """
        Inputs: items - (remote_name, local_path) pairs.
        Output: None. Uploads to the project's sources, never to the chat composer: an
        empty project through its "Files & sources" Upload button, otherwise through
        "Add sources" (its upload menu item). Empty local files are skipped. Then waits up
        to UPLOAD_LIST_WAIT_SEC for the names to show in the Sources list (the sync
        checks the list afterwards). Raises RuntimeError when no upload button is found.
        """
        items = [(n, p) for n, p in items if Path(p).stat().st_size > 0]
        if not items:
            return
        payload = self._upload_payload(items)

        card = self.page.locator(self.PROJECT_EMPTY_CARD).first
        if await card.count() and await card.is_visible():
            await self._choose_files(card.locator(self.PROJECT_UPLOAD_BUTTON).first,
                                     payload, "'Upload'")
        else:
            await self._select_tab(self.PROJECT_SOURCES_TAB)
            add = self.page.get_by_role("button", name=self.PROJECT_ADD_SOURCES).first
            try:
                await add.wait_for(state="visible", timeout=10000)
            except Exception as exc:
                raise RuntimeError("[GLM] No 'Add sources' button on the project page.") from exc
            await self._choose_files(add, payload, "'Add sources'")
        print(f"[GLM] Uploading {len(items)} file(s) to the project.")

        names = {n for n, _ in items}
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.UPLOAD_LIST_WAIT_SEC
        while loop.time() < deadline:
            self.ensure_running()
            if names <= set(await self._list_project_files()):
                return
            await asyncio.sleep(2)
        print("[GLM] Not every uploaded file is listed yet; the sync checks again.")

    async def _delete_project_file(self, name):
        """
        Inputs: name (str) - exact remote filename.
        Output: None. Deletes every copy of that file from the Sources list: hovers its
        row, opens its last button (the "..." menu, or a delete button itself), clicks a
        Delete / Remove item when a menu opens, confirms a dialog if one appears, then
        waits for the copy to go. Raises RuntimeError when it cannot. Unverified (the
        file list and its menu were not in the HTML).
        """
        await self._select_tab(self.PROJECT_SOURCES_TAB)
        exact = re.compile(rf"^\s*{re.escape(name)}\s*$")
        rows = self.page.locator(self.SOURCE_ROW).filter(
            has=self.page.get_by_text(exact)).filter(
            has_not=self.page.locator(self.PROJECT_TABS))

        for _ in range(10):
            before = (await self._list_project_files()).count(name)
            if before == 0:
                return
            row = rows.last              # the innermost-listed row holding the name
            try:
                await row.scroll_into_view_if_needed(timeout=5000)
                await row.hover()
                await row.locator("button").last.click(timeout=5000)
            except Exception as exc:
                raise RuntimeError(f"[GLM] No menu button on the row of {name}: {exc}") from exc

            item = self.page.get_by_role("menuitem", name=self.SOURCE_DELETE).first
            try:
                await item.wait_for(state="visible", timeout=3000)
                await item.click()
            except Exception:
                pass                     # the row's button may delete at once
            try:
                await self.page.locator("[role='dialog'], [role='alertdialog']").last \
                    .get_by_role("button", name=re.compile(r"^\s*(delete|remove|confirm|删除|确认)",
                                                           re.I)).last.click(timeout=2000)
            except Exception:
                pass

            for _ in range(20):
                if (await self._list_project_files()).count(name) < before:
                    break
                await asyncio.sleep(0.5)
            else:
                raise RuntimeError(f"[GLM] {name} is still listed after delete")
            print(f"[GLM] Deleted project file: {name}")

    # ------------------------------------------------------------------
    # Chats: delete
    # ------------------------------------------------------------------

    async def delete_current_chat_from_recents(self) -> None:
        """
        Inputs: none.
        Output: None on success. Deletes the open chat via its sidebar row (hover the
        row -> its "..." button -> Delete -> confirm) and checks that the row is gone.
        Raises RuntimeError at the step that fails. The sidebar/menu/dialog selectors are
        unverified guesses; a guest chat may not be listed at all.
        """
        self.ensure_running()
        page = self.page

        chat_id = self._current_chat_id()
        print(f"[GLM] Preparing to delete chat {chat_id}.")

        link_selector = f"a[href*='/c/{chat_id}']"
        row = page.locator(link_selector).first
        try:
            await row.wait_for(state="visible", timeout=10000)
        except Exception as exc:
            raise RuntimeError(f"Chat {chat_id} was not found in the sidebar "
                               "(guest chats may not be listed).") from exc

        try:
            await row.hover()
            more = row.locator("button").last
            await more.wait_for(state="visible", timeout=5000)
            await more.click()
        except Exception as exc:
            raise RuntimeError(f"Could not open the menu of chat {chat_id}.") from exc

        try:
            delete_item = page.get_by_role("menuitem", name=self.MENU_DELETE).or_(
                page.locator("[role='menu'] button, [role='menu'] div[role='button']")
                .filter(has_text=self.MENU_DELETE)).last
            await delete_item.wait_for(state="visible", timeout=5000)
            await delete_item.click()
        except Exception as exc:
            raise RuntimeError("Could not click Delete in the chat menu.") from exc

        try:
            dialog = page.locator("[role='dialog'], [role='alertdialog']").last
            try:
                await dialog.wait_for(state="visible", timeout=5000)
                scope = dialog
            except Exception:
                scope = page
            confirm = scope.get_by_role("button", name=self.CONFIRM_DELETE).last
            await confirm.wait_for(state="visible", timeout=5000)
            await confirm.click()
        except Exception as exc:
            raise RuntimeError(
                f"Could not confirm deleting chat {chat_id}. Cause: {exc}") from exc

        await self._wait_link_gone(link_selector, chat_id)
