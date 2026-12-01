# SPDX-License-Identifier: Apache-2.0
"""`ww test`, `ww run` and `ww show`: run a project's checks, one of its actions, or draw one of its pages."""

from __future__ import annotations

import ast
import contextlib
import inspect
import os
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

from wirewell import project as proj
from wirewell.runtime.pages import FORCED, STATES, View, draw
from wirewell.runtime.problems import CheckFailed, Guardrail, Problem
from wirewell.runtime.program import Program, RunError


@dataclass
class CheckResult:
    sheet: str
    name: str
    passed: bool
    message: str = ""
    where: str = ""


def location(error: BaseException, root: Path) -> str:
    """The sheet and line where an error happened: the deepest frame that's in one of the project's sheets."""
    found = ""
    for frame, line in traceback.walk_tb(error.__traceback__):
        filename = Path(frame.f_code.co_filename)
        if filename.suffix == ".ww":
            try:
                found = f"{filename.resolve().relative_to(root).as_posix()}:{line}"
            except ValueError:
                continue
    return found


def explain(error: BaseException) -> str:
    if isinstance(error, RunError):
        return str(error)
    if isinstance(error, (CheckFailed, Problem, Guardrail)):
        return getattr(error, "message", None) or str(error)
    if isinstance(error, ImportError) and "circular import" in str(error):
        return "These sheets use each other in a circle, so neither can load first (#CIRCULAR!)."
    if isinstance(error, NameError):
        return f"`{error.name}` isn't defined. Is a `use` line missing?"
    return f"WireWell stopped with an unexpected {type(error).__name__}: {error}"


def run_checks(root: Path, data_dir: Path | None = None) -> list[CheckResult]:
    results: list[CheckResult] = []
    with Program(root, data_dir) as program:
        for name in sorted(n for n in program.sources if program.is_test(n)):
            rel = program.sources[name][1]
            try:
                module = program.module(name)
            except RunError as err:
                results.append(CheckResult(rel, "(the sheet didn't load)", False, str(err)))
                continue
            except (Exception, Guardrail) as err:  # noqa: BLE001 - report it against the sheet, then go on
                results.append(CheckResult(rel, "(the sheet didn't load)", False, explain(err), location(err, program.root)))
                continue
            for attr, fn in vars(module).items():
                if not (attr.startswith("test_") and callable(fn) and getattr(fn, "__module__", None) == name):
                    continue
                title = (fn.__doc__ or attr.removeprefix("test_").replace("_", " ")).strip()
                with program.running(in_check=True):
                    try:
                        fn()
                    except (Exception, Guardrail) as err:  # noqa: BLE001 - a failing check is a result, not a crash
                        results.append(CheckResult(rel, title, False, explain(err), location(err, program.root)))
                    else:
                        results.append(CheckResult(rel, title, True))
    return results


def open_questions(root: Path) -> list[tuple[str, int, str]]:
    """Every `ask the owner "..."` still in the project. Nothing runs live until each one is answered."""
    found = []
    for module in proj.load(root).source_modules():
        for node in ast.walk(module.tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "unknown":
                question = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else "?"
                found.append((module.rel, node.lineno, str(question)))
    return found


def parse_value(text: str):
    """A value typed on the command line: 7, 2.5, Yes, No, or text."""
    if text in ("Yes", "No"):
        return text == "Yes"
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text[1:-1] if len(text) >= 2 and text[0] == text[-1] == '"' else text


def _find(program: Program, name: str, want_page: bool):
    found = []
    for module_name in sorted(n for n in program.sources if not program.is_test(n)):
        module = program.module(module_name)
        value = vars(module).get(name)
        if callable(value) and getattr(value, "__module__", None) == module_name:
            if bool(getattr(value, "__ww_page__", None)) == want_page:
                found.append((program.sources[module_name][1], value))
    kind = "page" if want_page else "action"
    if not found:
        raise RunError(f"There's no {kind} called `{name}` in this project.")
    if len(found) > 1:
        raise RunError(f"`{name}` is defined in more than one sheet: {', '.join(r for r, _ in found)}.")
    return found[0][1]


@contextlib.contextmanager
def device_lock(data_dir: Path):
    """One live run at a time per project on this device, so two runs can't both save and lose each other's
    records, or both do something meant to happen only once."""
    data_dir.mkdir(parents=True, exist_ok=True)
    handle = open(data_dir / "run.lock", "a+b")  # noqa: SIM115 - held for the whole run
    told = False
    try:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if not told:
                    print("Another WireWell run is using this project's data. Waiting for it to finish...",
                          file=sys.stderr)
                    told = True
                time.sleep(0.2)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        handle.close()


def _check_values(fn, name: str, values: list) -> None:
    try:
        inspect.signature(fn).bind(*values)
    except TypeError:
        wanted = [p for p in inspect.signature(fn).parameters]
        raise RunError(f"`{name}` takes {len(wanted)} value{'s' if len(wanted) != 1 else ''}"
                       f"{' (' + ', '.join(wanted) + ')' if wanted else ''}, but got {len(values)}.") from None


def run_action(root: Path, name: str, values: list, who, data_dir: Path | None = None):
    with Program(root, data_dir) as program:
        action = _find(program, name, want_page=False)
        _check_values(action, name, values)
        with device_lock(program.setup.data_dir), program.running(in_check=False, who=who):
            return action(*values)


def show_page(root: Path, name: str, values: list, who, state: str | None = None, tap: int | None = None,
              data_dir: Path | None = None) -> list[str]:
    """Draw a page as text. `state` forces loading/empty/failed/ready; `tap` presses that button and redraws."""
    if state is not None and state not in STATES:
        raise RunError(f"--state is one of: {', '.join(STATES)}.")
    with Program(root, data_dir) as program:
        screen = _find(program, name, want_page=True)
        _check_values(screen, name, values)
        with device_lock(program.setup.data_dir), program.running(in_check=False, who=who):
            token = FORCED.set(state if state != "ready" else None)
            try:
                view = screen(*values)
                lines = [f"{name} ({screen.__ww_page__})", *draw(view, "  ")]
                if tap is not None:
                    buttons = view.buttons() if isinstance(view, View) else []
                    if not 1 <= tap <= len(buttons):
                        raise RunError(f"There's no button [{tap}] on this screen.")
                    buttons[tap - 1].props["on_tap"]()
                    lines += ["", f"(tapped [{tap}])", "", f"{name} ({screen.__ww_page__})", *draw(screen(*values), "  ")]
            finally:
                FORCED.reset(token)
            return lines
