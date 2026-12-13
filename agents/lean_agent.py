import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from agents.pipeline_agent import PipelineAgent
from llm.protocols.lean_protocol import LEAN_AGENT_PROMPT

# The Lake folders typed in the GUI's ⚙️ Settings page (gui/settings.json "lake_dirs"):
# Lake projects anywhere on this machine (e.g. one with Mathlib) that a lone .lean file is
# checked in when plain `lean` cannot find its imports.
SETTINGS_FILE = Path(__file__).resolve().parent.parent / "gui" / "settings.json"
LAKEFILES = ("lakefile.lean", "lakefile.toml")
# Lean's output when an import cannot be resolved (no such module / package / .olean).
MISSING_IMPORT_RE = re.compile(
    r"unknown module prefix|unknown package '|object file .+ does not exist"
    r"|No directory '[^']*' or file '[^']*\.olean'")


def lake_dirs_setting() -> list[str]:
    """
    Inputs: none.
    Output: list[str] - the Lake folders saved in gui/settings.json ("lake_dirs"), in
    their order, as typed; [] when there are none or the file cannot be read. Read again
    at every check, so a change in ⚙️ Settings applies to running runs too.
    """
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = data.get("lake_dirs") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    return list(dict.fromkeys(str(i).strip() for i in items if str(i).strip()))


def is_lake_project(path: Path) -> bool:
    """Inputs: path (Path) - a folder. Output: bool - it holds a lakefile.lean / .toml."""
    return any((path / name).is_file() for name in LAKEFILES)


def missing_import(error_text: str) -> bool:
    """
    Inputs: error_text (str) - the output of a failed `lean` run.
    Output: bool - it failed because an import was not found (MISSING_IMPORT_RE), not
    because of an error in the file itself.
    """
    return bool(MISSING_IMPORT_RE.search(error_text or ""))


class LeanAgent(PipelineAgent):
    """
    Lean 4 coding agent. One entry point:

        ok = await agent.run(task, target_filename, folder_name,
                                                output_folder=None, run_cmd=None)

      folder_name     : input project folder (created if missing; default: the
                        target file's folder). Its file tree, with declaration
                        outlines, is put in every prompt.
      output_folder   : optional (empty = same as folder_name). Every file the
                        LLM creates/changes is written here. If it differs from
                        folder_name, files missing from it are first copied over
                        (existing ones are never overwritten), so folder_name
                        stays untouched and run_cmd runs on the output.
      target_filename : optional file (relative to the folder, or a full path)
                        whose full source is put in every prompt.
      run_cmd         : optional shell-free command (str or list) run in the
                        output folder after each apply; exit code 0 = success.
                        Default: `lake build` for a Lake project, else
                        `lean --run <file>` (if it has a `def main`) or
                        `lean <file>`, else none (success = the reply applied).
                        A lone file whose imports plain `lean` cannot find
                        (e.g. Mathlib) is checked again with `lake env lean`
                        in the Lake folders of ⚙️ Settings, one by one
                        (_check_lone).

    Flow (see PipelineAgent._run_check_loop): prompt -> apply -> run_cmd -> on failure
    send state + output back -> retry, up to bot.max_retries times.
    """

    AGENT_PROMPT = LEAN_AGENT_PROMPT
    PROJECT_EXTS = (".lean",)
    OUTLINE_EXTS = (".lean",)
    SKIP_DIRS = PipelineAgent.SKIP_DIRS | {".lake", ".mypy_cache", ".pytest_cache"}

    def __init__(self, bot, base_dir: str | Path = "."):
        """
        Inputs: bot (ChatSession); base_dir (str|Path) - root written paths stay inside.
        Output: None.
        """
        super().__init__(bot, base_dir)
        self.run_cmd: str | list[str] | None = None
        self.lake_dir: Path | None = None    # the Lake folder whose check worked last
        self._lake_warned: set[str] = set()  # Lake folders already reported as unusable

    # ------------------------------------------------------------------
    # Run
    # ------------------------------------------------------------------
    # Timeout reports (PipelineAgent._timeout_report): a Lean check is a build.
    TIMEOUT_STEPS = {**PipelineAgent.TIMEOUT_STEPS, "build": "checking the Lean project"}
    TIMEOUT_HINTS = {**PipelineAgent.TIMEOUT_HINTS, "build": (
        "lake build / lean did not finish. Usual causes: dependencies such as Mathlib "
        "are being built from source (the first build can take very long - fetch the "
        "prebuilt cache with `lake exe cache get`), or a proof is too slow: a tactic "
        "(simp, decide, omega, aesop, norm_num) searching for a long time, a large "
        "`decide` / `#eval`, or a recursive def that is expensive to check. Make the "
        "proof cheaper (simp only [...], explicit steps) or split it up.")}

    def _run(self, run_cmd: str | list[str], root: Path, timeout: int,
             cwd: Path | None = None) -> tuple[bool, str]:
        """
        Inputs: run_cmd (str | list[str]) - command; root (Path) - the project folder;
        timeout (int, sec); cwd (Path | None) - where it runs (None = root; a Lake
        folder for `lake env lean`).
        Output: (ok, error_text) - ok when exit code is 0; error_text is the
        tail of stdout+stderr on failure, "" on success. A timeout gives the full
        timeout report (_timeout_report: command, usual causes, the end of what
        it printed - the file / declaration it was on).
        """
        cmd = shlex.split(run_cmd) if isinstance(run_cmd, str) else list(run_cmd)
        workdir = cwd or root
        try:
            proc = subprocess.run(cmd, cwd=workdir, capture_output=True,
                                  text=True, timeout=timeout)
        except subprocess.TimeoutExpired as e:
            return False, self._timeout_error(e, cmd, workdir, root, "build", timeout)
        except OSError as e:
            return False, f"Cannot run command: {e}"
        if proc.returncode == 0:
            return True, ""
        out = (proc.stdout + "\n" + proc.stderr).strip()
        return False, f"exit code {proc.returncode}\n{out[-3000:]}"

    @staticmethod
    def _default_cmd(root: Path, target_path: Path | None) -> list[str] | None:
        """
        Inputs: root (Path) - working folder; target_path (Path|None).
        Output: list[str]|None - the check command:
          * Lake project (lakefile.lean / lakefile.toml): `lake build`
          * lone .lean target with a `def main`: `lean --run <file>` (runs it)
          * lone .lean target without one: `lean <file>` (type-checks; `#eval`
            lines run at that point)
          * otherwise None (success = the reply applied).
        """
        if (root / "lakefile.lean").exists() or (root / "lakefile.toml").exists():
            return ["lake", "build"]
        if target_path and target_path.suffix == ".lean":
            has_main = target_path.exists() and re.search(
                r"^def\s+main\b",
                target_path.read_text(encoding="utf-8", errors="replace"),
                re.MULTILINE)
            return ["lean", "--run", str(target_path)] if has_main \
                else ["lean", str(target_path)]
        return None

    def _check_project(self, root: Path, target_path: Path | None,
                       tests: dict[str, list[dict]], timeout: int):
        """
        Inputs: root (Path); target_path (Path|None); tests (dict) - unused
        (Lean has no `### Test case`); timeout (int, sec).
        Output: (ok, error_text). Runs run_cmd (or the default command); with
        no command at all the applied reply counts as success.
        """
        if self.run_cmd:
            print(f"\n[Pipeline] Running {self.run_cmd} ...")
            return self._run(self.run_cmd, root, timeout)
        cmd = self._default_cmd(root, target_path)
        if cmd is None:
            print("\n[Pipeline] No check command; the applied reply counts as success.")
            return True, ""
        if cmd[0] == "lean":                  # a lone file, not a Lake project
            return self._check_lone(cmd, root, timeout)
        print(f"\n[Pipeline] Running {cmd} ...")
        return self._run(cmd, root, timeout)

    def _lake_dirs(self) -> list[Path]:
        """
        Inputs: none.
        Output: list[Path] - the usable Lake folders of ⚙️ Settings (lake_dirs_setting),
        resolved, in order. A folder that is missing or has no lakefile is left out and
        reported once per run.
        """
        found = []
        for raw in lake_dirs_setting():
            path = Path(raw).expanduser().resolve()
            if path.is_dir() and is_lake_project(path):
                found.append(path)
            elif raw not in self._lake_warned:
                self._lake_warned.add(raw)
                why = "has no lakefile" if path.is_dir() else "does not exist"
                print(f"[Lean] Lake folder {raw} {why}; skipped.")
        return list(dict.fromkeys(found))

    def _run_in_lake(self, lake: Path, lean_args: list[str], root: Path,
                     timeout: int) -> tuple[bool, str]:
        """
        Inputs: lake (Path) - a Lake project folder; lean_args (list[str]) - lean's
        arguments (absolute file path, maybe --run); root (Path); timeout (int, sec).
        Output: (ok, error_text) of `lake env lean <args>` run in that folder, so its
        lean-toolchain picks the Lean version and its packages (Mathlib ...) are found.
        """
        cmd = ["lake", "env", "lean", *lean_args]
        print(f"\n[Lean] Running {cmd} in the Lake folder {lake} ...")
        return self._run(cmd, root, timeout, cwd=lake)

    def _check_lone(self, cmd: list[str], root: Path, timeout: int) -> tuple[bool, str]:
        """
        Inputs: cmd (list[str]) - `lean [--run] <file>` (_default_cmd); root (Path);
        timeout (int, sec).
        Output: (ok, error_text). Plain `lean` runs first. Only when it fails because an
        import is not found (missing_import) is the file checked with `lake env lean` in
        each Lake folder of ⚙️ Settings in turn; the first one that finds the imports
        gives the result (a pass, or the file's own errors) and is remembered, so the
        later checks of this run go to it straight away (and back to the list when it
        stops finding them). Any other failure of plain `lean` is the result as it is.
        """
        lean_args = [a if a.startswith("-") else str((root / a).resolve())
                     for a in cmd[1:]]
        remembered = self.lake_dir
        if remembered is not None:
            ok, error = self._run_in_lake(remembered, lean_args, root, timeout)
            if ok or not missing_import(error):
                return ok, error
            self.lake_dir = None

        print(f"\n[Pipeline] Running {cmd} ...")
        ok, error = self._run(cmd, root, timeout)
        if ok or not missing_import(error):
            return ok, error

        lakes = [lake for lake in self._lake_dirs() if lake != remembered]
        if not lakes:
            print("[Lean] An import was not found and no other Lake folder is set in "
                  "⚙️ Settings.")
            return False, error
        print(f"[Lean] An import was not found by plain lean; trying {len(lakes)} "
              "Lake folder(s).")
        for lake in lakes:
            ok, lake_error = self._run_in_lake(lake, lean_args, root, timeout)
            if ok or not missing_import(lake_error):
                self.lake_dir = lake
                return ok, lake_error
        print("[Lean] None of the Lake folders has the missing import.")
        return False, error

    def _seed_output(self, src: Path, dst: Path) -> None:
        """
        Inputs: src (Path) - input folder; dst (Path) - output folder.
        Output: None. Copies every file of src that dst lacks, skipping the
        Ignore list (ignore_rules: the GUI's Ignore field, else SKIP_DIRS;
        ignored folders are not entered); never overwrites, so earlier output
        edits survive a re-run or a resumed chat.
        """
        for rel in self.ignore_rules.iter_files(src, include=False):  # copy all but ignored
            f, out = src / rel, dst / rel
            if not f.is_file() or out.exists():
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out)

    # ------------------------------------------------------------------
    # The pipeline
    # ------------------------------------------------------------------
    async def run(
        self,
        task: str,
        target_filename: str | Path | None = None,
        folder_name: str | Path | None = None,
        output_folder: str | Path | None = None,
        run_cmd: str | list[str] | None = None,
        max_rounds: int = 3,
        extra_prompt: str | None = None,
        include_source: bool = True,
        include_cascade: bool = True,
        timeout: int = 120,
        del_chat_after_finish: bool = False,
        resume_url: str | None = None,
    ) -> bool:
        """
        Inputs: task (str); target_filename (str|Path|None); folder_name
        (str|Path|None) - the input project folder (default: the target file's
        folder); output_folder (str|Path|None) - where changes are written
        (empty = same as the input folder); run_cmd (str|list|None);
        max_rounds (int) - cap on consecutive extra-file requests; other inputs
        as in PipelineAgent._run_check_loop.
        Output: bool - True when the reply applied and the check command exited 0.
        """
        src, rel_file = self.split_target(target_filename, folder_name)
        if src.exists() and not src.is_dir():
            raise ValueError(f"folder is a file, not a folder: {src}")
        src.mkdir(parents=True, exist_ok=True)

        root = (Path(output_folder).expanduser().resolve()
                if output_folder and str(output_folder).strip() else src)
        self.base_dir = Path(os.path.commonpath([src, root]))
        root.mkdir(parents=True, exist_ok=True)
        if root != src:
            self._seed_output(src, root)

        target_path = self._resolve(rel_file, root) if rel_file else None
        self.run_cmd = run_cmd

        return await self._run_check_loop(
            task=task, root=root, target_path=target_path,
            max_extra_rounds=max_rounds, extra_prompt=extra_prompt,
            include_source=include_source, include_cascade=include_cascade,
            timeout=timeout, del_chat_after_finish=del_chat_after_finish,
            resume_url=resume_url,
        )
