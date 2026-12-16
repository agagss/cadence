import asyncio
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import gui.gui as gui_mod


def _make_cfg(tmp_path: Path, task: str = "do work") -> dict:
    root = tmp_path / "proj"
    root.mkdir(parents=True, exist_ok=True)
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    return {
        "llm": "ChatGPT",
        "task": task,
        "root": root,
        "output": out,
        "more_tasks": [],
        "prompt": "",
        "title": "test-run",
        "login": False,
        "headless": True,
        "delete_chat": False,
        "retries": 0,
        "project": None,
        "sync": [],
        "sync_only": False,
        "ignore": [],
        "include": [],
        "test_files": [],
        "docker": False,
        "docker_versions": {},
        "local_url": "",
        "local_model": "",
        "lang": "en",
    }


def test_start_run_registers_and_launches_worker(tmp_path, monkeypatch):
    started_event = threading.Event()
    release_event = threading.Event()

    async def fake_run_job(cfg):
        started_event.set()
        while not release_event.is_set():
            await asyncio.sleep(0.01)
        return True, "ok"

    monkeypatch.setattr(gui_mod, "run_job", fake_run_job)
    monkeypatch.setattr(gui_mod, "install_run_router", lambda: None)
    monkeypatch.setattr(gui_mod, "RunLog", MagicMock(return_value=MagicMock(id="run_test_1")))

    with gui_mod.RUNS_LOCK:
        gui_mod.RUNS.clear()

    root_dir = tmp_path / "src"
    root_dir.mkdir()
    out_dir = tmp_path / "dst"
    out_dir.mkdir()

    status_msg, ids = gui_mod.start_run(
        llm="ChatGPT",
        task="inspect files",
        root_s=str(root_dir),
        output_s=str(out_dir),
        title="t1",
        prompt="",
        login=False,
        headless=True,
        delete_chat=False,
        retries=0,
        lang="en",
    )

    assert "run_test_1" in ids
    assert started_event.wait(timeout=2.0)

    release_event.set()
    with gui_mod.RUNS_LOCK:
        run = gui_mod.RUNS.get("run_test_1")
    if run and run.get("thread"):
        run["thread"].join(timeout=2.0)

    assert status_msg is not None


def test_stop_run_and_force_stop_terminates_unshared_chrome(tmp_path, monkeypatch):
    with gui_mod.RUNS_LOCK:
        gui_mod.RUNS.clear()

    proc = MagicMock()
    proc.poll.return_value = None

    bot = MagicMock()
    bot.chrome_in_use_by_others.return_value = False
    bot.chrome_process = proc

    loop = asyncio.new_event_loop()
    run_id = "run_stop_1"
    run_entry = {
        "id": run_id,
        "cfg": _make_cfg(tmp_path),
        "lang": "en",
        "llm": "ChatGPT",
        "title": "stop-test",
        "where": "ChatGPT",
        "thread": None,
        "loop": loop,
        "task": None,
        "bot": bot,
        "stop_requested": None,
        "abandoned": False,
        "done": False,
        "status": "",
        "started": time.time(),
        "log": "",
        "rev": 0,
        "open": True,
        "run_log": MagicMock(),
        "lock": threading.RLock(),
    }

    with gui_mod.RUNS_LOCK:
        gui_mod.RUNS[run_id] = run_entry

    monkeypatch.setattr(gui_mod, "finish_run", lambda r, icon, msg: r.update({"done": True, "status": msg}))

    first_resp = gui_mod.stop_run(run_id, "en")
    assert first_resp is not None
    assert run_entry["stop_requested"] is not None

    second_resp = gui_mod.stop_run(run_id, "en")
    assert second_resp is not None
    assert run_entry["abandoned"] is True
    proc.terminate.assert_called_once()
    loop.close()
