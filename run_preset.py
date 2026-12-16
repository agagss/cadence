"""
run_preset.py - run a saved GUI preset (gui/presets.json) from the command line.

Put it in the project root and run:
    python run_preset.py --list               # list the presets, by group
    python run_preset.py test_python          # run one preset
    python run_preset.py test_python --headless --task "Add a --top N option"
    python run_preset.py --file my_presets.json --list        # presets from another file
    python run_preset.py --file my_presets.json test_python   # run one from that file
    python run_preset.py one_preset.json                      # a file holding one preset

A preset file is either the GUI's own layout {"presets": {name: preset}} (a copy of
gui/presets.json), a bare {name: preset} map, or a single preset object (with keys such
as "root", "llm", "task").

It uses the GUI's own code (gui/gui.py: migrate_preset, build_cfg, run_job), so a preset
runs exactly as it does after 📂 Load preset + ▶ Run: same folders, Include / Ignore
lists, LLM, login, Docker settings, Test files, extra tasks, Local LLM server and model,
rounds and retries - every field the preset saved in gui/presets.json. A field the
preset does not have (e.g. "ignore", "test_files") gets the GUI's default. The run's log goes to log/ as usual.
"""
import argparse
import asyncio
import inspect
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CALLER_CWD = os.getcwd()             # kept before chdir, for relative --file paths
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)                       # the sessions write to the relative folder log/

from gui.gui import (NORMAL_MODE, VMODE_AUTO, build_cfg, default_ignore,  # noqa: E402
                     default_prompt, input_kinds, load_presets, migrate_preset,
                     preset_group, run_job)


PRESET_KEYS = {"root", "output", "llm", "task", "include", "ignore", "mode"}


def read_preset_file(path: str) -> dict:
    """
    Inputs: path (str) - a JSON file: {"presets": {name: preset}} as the GUI writes it,
            a bare {name: preset} map, or one preset object.
    Output: dict - {name: preset}; a bare preset is named after the file's stem.
    Exits with a message when the file is missing, not valid JSON or not an object.
    """
    file = Path(path).expanduser()
    if not file.is_absolute():
        file = Path(CALLER_CWD) / file      # relative to where the user ran the command
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        sys.exit(f"No such preset file: {file}")
    except json.JSONDecodeError as e:
        sys.exit(f"{file} is not valid JSON: {e}")
    if not isinstance(data, dict):
        sys.exit(f"{file} must hold a JSON object.")
    if isinstance(data.get("presets"), dict):   # the GUI's layout: {"presets": {...}}
        data = data["presets"]
    if PRESET_KEYS & data.keys():           # one preset, not a map of presets
        return {file.stem: data}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def get_presets(args) -> dict:
    """Inputs: args (Namespace). Output: dict - presets from --file, else gui/presets.json."""
    return read_preset_file(args.file) if args.file else load_presets()


def list_presets(presets: dict, source: str) -> None:
    """
    Inputs: presets (dict) - {name: preset}; source (str) - where they came from.
    Output: None. Prints every preset as 'group / name  (LLM)'.
    """
    if not presets:
        print(f"No presets in {source}.")
    for name, p in sorted(presets.items(), key=lambda kv: (preset_group(*kv), kv[0])):
        print(f"{preset_group(name, p):>10} / {name}  ({p.get('llm', '?')})")


def preset_cfg(name: str, presets: dict, args) -> dict:
    """
    Inputs: name (str) - a preset name; presets (dict) - {name: preset};
            args (Namespace) - command-line overrides.
    Output: dict - the validated run config (build_cfg), as the GUI would build it.
    Exits with a message when the preset is missing or its values are not valid.
    """
    if name not in presets:
        sys.exit(f"No preset named {name!r}. Use --list to see them.")
    lang = args.lang
    p = migrate_preset(presets[name], lang)
    ignore = p.get("ignore")
    if ignore is None:                      # as the GUI: defaults for the root's languages
        ignore = default_ignore(input_kinds(p.get("root")))
    rounds = args.rounds if args.rounds is not None else p.get("rounds", 3)
    extra = {}
    if "rounds" in inspect.signature(build_cfg).parameters:   # older gui.py takes it
        extra["rounds"] = rounds
    cfg, error = build_cfg(
        args.llm or p.get("llm") or "ChatGPT",
        args.task if args.task is not None else p.get("task", ""),
        p.get("root", ""), p.get("output", ""), p.get("title", ""),
        default_prompt(lang),               # the prompt is fixed (shown only in the GUI)
        p.get("login", True), args.headless or p.get("headless", False),
        p.get("delete_chat", False),
        args.retries if args.retries is not None else p.get("retries", 6),
        mode=p.get("mode") or NORMAL_MODE, sync_s=p.get("sync", ""), lang=lang,
        ignore_s=ignore, include_s=p.get("include"), docker=p.get("docker", False),
        docker_vmode=p.get("docker_vmode") or VMODE_AUTO,
        docker_rows=p.get("docker_versions"), test_files_s=p.get("test_files"),
        more_tasks=p.get("more_tasks"), local_url=p.get("local_url", ""),
        local_model=p.get("local_model", ""), **extra)
    if error:
        sys.exit(f"Preset {name!r} cannot run: {error}")
    cfg.setdefault("rounds", int(rounds or 0))   # the preset's "rounds" (e.g. 5)
    return cfg


def main() -> None:
    """Inputs: command-line arguments. Output: None; exit code 0 on success, 1 otherwise."""
    ap = argparse.ArgumentParser(description="Run a saved Agent Console preset.")
    ap.add_argument("preset", nargs="?",
                    help="preset name (see --list), or a .json file holding presets")
    ap.add_argument("--file", "-f", help="read presets from this JSON file "
                    "instead of gui/presets.json")
    ap.add_argument("--list", action="store_true", help="list the presets and exit")
    ap.add_argument("--llm", help="override the preset's LLM (e.g. Gemini)")
    ap.add_argument("--task", help="use this task instead of the preset's")
    ap.add_argument("--headless", action="store_true", help="no browser window")
    ap.add_argument("--rounds", type=int, help="max rounds instead of the preset's")
    ap.add_argument("--retries", type=int, help="retries instead of the preset's")
    ap.add_argument("--lang", default="en", choices=["en", "zh"], help="prompt language")
    args = ap.parse_args()

    if args.preset and args.preset.lower().endswith(".json") and not args.file:
        args.file, args.preset = args.preset, None   # a file given as the preset
    presets = get_presets(args)
    source = args.file or "gui/presets.json"
    if not args.preset and args.file and len(presets) == 1 and not args.list:
        args.preset = next(iter(presets))            # the file's only preset
    if args.list or not args.preset:
        list_presets(presets, source)
        return
    cfg = preset_cfg(args.preset, presets, args)
    print(f"[CLI] Running preset {args.preset!r} with {cfg['llm']} in {cfg['output']}")
    try:
        ok, message = asyncio.run(run_job(cfg))
    except KeyboardInterrupt:
        sys.exit("[CLI] Stopped.")
    print(f"[CLI] {message}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
