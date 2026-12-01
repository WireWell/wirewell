# SPDX-License-Identifier: Apache-2.0
"""Load a WireWell project so it can run: each sheet is compiled (readable ones to the Python-syntax form, with line
numbers pointing back at the sheet) and executed with the runtime's words in scope."""

from __future__ import annotations

import __future__
import ast
import builtins
import contextlib
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import operator
import sys
from pathlib import Path

from wirewell import project as proj
from wirewell import readable
from wirewell.rules.breakers import switched_on_panel
from wirewell.runtime import connectors, effects, pages, person, problems, tables, values
from wirewell.runtime.problems import CheckFailed, WrongValue
from wirewell.runtime.session import OnceStore, Session, Setup, enter, leave
from wirewell.runtime.values import as_text

DATA_FOLDER = ".ww-data"


class RunError(Exception):
    """The project can't be loaded to run (a sheet that doesn't compile, a name clash)."""


# ---------------------------------------------------------------- expect

_OPS = {"Eq": ("=", operator.eq), "NotEq": ("<>", operator.ne), "Lt": ("<", operator.lt), "LtE": ("<=", operator.le),
        "Gt": (">", operator.gt), "GtE": (">=", operator.ge)}


def _shown(value) -> str:
    if value is None:
        return "missing"
    try:
        text = as_text(value)
    except WrongValue:
        text = repr(value)
    return f'"{text}"' if isinstance(value, str) else text


def expect_(left, op: str, right, text: str) -> None:
    """`expect COUNT(...) = 1` -> expect_(COUNT(...), "Eq", 1, "..."): a failure says what the value actually was."""
    word, test = _OPS[op]
    if not test(left, right):
        raise CheckFailed(f"Expected {text}, but it was {_shown(left)}" + (f", not {_shown(right)}." if word == "=" else "."))


def expect_true_(value, text: str) -> None:
    if not value:
        raise CheckFailed(f"Expected {text}, but it wasn't so.")


class _Expectations(ast.NodeTransformer):
    """Turn each `assert` in a check into expect_(...) so a failure shows the value it got."""

    def __init__(self, lines: list[str]):
        self.lines = lines

    def _text(self, node: ast.AST) -> str:
        line = self.lines[node.lineno - 1].strip() if 0 < node.lineno <= len(self.lines) else ""
        for prefix in ("expect ", "assert "):
            if line.startswith(prefix):
                return line[len(prefix):].split(" --")[0].split("  #")[0].strip()
        return ast.unparse(node)

    def visit_Assert(self, node: ast.Assert):
        test, text = node.test, self._text(node)
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and type(test.ops[0]).__name__ in _OPS:
            call = ast.Call(ast.Name("expect_", ast.Load()),
                            [test.left, ast.Constant(type(test.ops[0]).__name__), test.comparators[0], ast.Constant(text)], [])
        else:
            call = ast.Call(ast.Name("expect_true_", ast.Load()), [test, ast.Constant(text)], [])
        return ast.copy_location(ast.Expr(ast.copy_location(call, node)), node)


# ---------------------------------------------------------------- fakes

@contextlib.contextmanager
def fakes(**stand_ins):
    """`with fakes(Photos=Photos.fake("..."), office_server=office_server.fake("fails once")):`"""
    from wirewell.runtime.session import current
    session = current()
    before = dict(session.fakes)
    for name, stand_in in stand_ins.items():
        if not hasattr(stand_in, "target"):
            raise WrongValue(f"`{name}` in fakes(...) isn't a stand-in. Use `{name}.fake(...)`.")
        session.fakes["person" if isinstance(stand_in, person.PersonStandIn) else id(stand_in.target)] = stand_in
    try:
        yield
    finally:
        session.fakes = before


# ---------------------------------------------------------------- the words every sheet can use

def runtime_names() -> dict[str, object]:
    names: dict[str, object] = {}
    names.update(effects.EFFECT_NAMES)
    names.update(values.FUNCTIONS)
    names.update({
        "uses": effects.uses, "errors": effects.errors, "idempotent": effects.idempotent,
        "serial_per": effects.serial_per, "time_limit": effects.time_limit, "deadline": effects.deadline,
        "Problem": problems.Problem, "Timeout": problems.Timeout, "TimedOut": problems.TimedOut,
        "Offline": problems.Offline, "Rejected": problems.Rejected,
        "join_text": values.join_text, "Quantity": values.Quantity,
        "row_": tables.row_, "stopped_": effects.stopped_,
        "approve": person.approve, "tell_owner": person.tell_owner, "unknown": person.unknown, "person": person.person,
        "kit": pages.kit, "load": pages.load, "given": pages.given, "page": pages.page, "reload": pages.reload,
        "Loading": pages.Loading, "Empty": pages.Empty, "Failed": pages.Failed, "Ready": pages.Ready,
        "View": pages.View, "fakes": fakes, "expect_": expect_, "expect_true_": expect_true_,
    })
    return names


# ---------------------------------------------------------------- what a sheet can reach

# Built-ins a sheet never gets, so code the checker missed still can't look things up by name, run text as
# code, open files, or reach inside the runtime.
_WITHHELD = frozenset({"getattr", "setattr", "delattr", "hasattr", "eval", "exec", "compile", "globals", "locals",
                       "vars", "open", "breakpoint", "input", "memoryview", "type", "object", "super", "help",
                       "exit", "quit", "copyright", "credits", "license", "dir", "id"})
_STANDARD_IMPORTS = frozenset({"__future__", "dataclasses", "typing", "decimal", "enum"})


def _builtins_for(program: "Program") -> dict:
    safe = {k: v for k, v in vars(builtins).items() if k not in _WITHHELD and not (k.startswith("__") and k not in
            ("__build_class__", "__name__"))}

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: A002 - Python's own names
        top = name.split(".")[0]
        if level or (top not in program.tops and top not in _STANDARD_IMPORTS):
            raise RunError(f"A sheet tried to import `{name}`, which isn't part of this project. "
                           "WireWell sheets only use other sheets.")
        return builtins.__import__(name, globals, locals, fromlist, level)

    safe["__import__"] = guarded_import
    return safe


def _refuse_back_doors(tree: ast.AST, rel: str) -> None:
    """The same escape hatches `ww check` reports, refused again when the sheet loads."""
    for node in ast.walk(tree):
        bad = None
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            bad = node.attr
        elif isinstance(node, ast.Name) and node.id.startswith("__") and node.id != "__name__":
            bad = node.id
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bad = "global"
        elif isinstance(node, ast.Try) and any(isinstance(n, (ast.Return, ast.Break, ast.Continue))
                                               for s in node.finalbody for n in ast.walk(s)):
            bad = "leaving from finally"
        if bad:
            raise RunError(f"{rel}:{node.lineno}: `{bad}` isn't allowed in WireWell (#NOT-ALLOWED!).")


# ---------------------------------------------------------------- loading

class Program:
    """A project, ready to run. Use as a context manager: its sheets import only while it's open."""

    def __init__(self, root: Path, data_dir: Path | None = None):
        self.root = Path(root).resolve()
        if not (self.root / proj.PANEL_FILE).exists():
            raise RunError(f"No {proj.PANEL_FILE} in {self.root}.")
        try:
            panel = {**proj.DEFAULT_PANEL, **proj._read_panel(self.root / proj.PANEL_FILE)}
        except proj.ProjectError as err:
            raise RunError(str(err)) from err
        self.sources = proj._sources(self.root)
        self.index = proj._sheet_index(self.sources)
        roles: dict[str, str] = {}
        for key, role in (("KIT_LAYERS", "kit"), ("PAGE_LAYERS", "page"), ("PURE_LAYERS", "pure"), ("ADAPTER_LAYERS", "adapter")):
            for layer in panel.get(key, []) or []:
                roles[layer] = role
        addresses = panel.get("ADDRESSES", {})
        # No breakers in the panel means every dangerous capability is OFF, not unguarded.
        self.setup = Setup(root=self.root, roles=roles, breakers_on=switched_on_panel(panel),
                           uses_breakers=True,
                           addresses=dict(addresses) if isinstance(addresses, dict) else {},
                           data_dir=Path(data_dir) if data_dir else self.root / DATA_FOLDER)
        self.tops = {name.split(".")[0] for name in self.sources}
        self.loaded: list[str] = []
        self._finder = _Finder(self)

    def __enter__(self) -> "Program":
        clashes = sorted(t for t in self.tops if t in sys.modules)
        if clashes:
            raise RunError(f"These sheet or folder names clash with something Python already loaded: {clashes}. "
                           "Rename them.")
        sys.meta_path.insert(0, self._finder)
        return self

    def __exit__(self, *exc) -> None:
        if self._finder in sys.meta_path:
            sys.meta_path.remove(self._finder)
        for name in self.loaded:
            sys.modules.pop(name, None)
        self.loaded.clear()

    def module(self, name: str):
        return importlib.import_module(name)

    def session(self, in_check: bool, who=None) -> Session:
        once = OnceStore(None if in_check else self.setup.data_dir / "once.json")
        return Session(setup=self.setup, in_check=in_check, person=who, once=once)

    @contextlib.contextmanager
    def running(self, in_check: bool, who=None):
        from wirewell.runtime.session import APPROVED
        session = self.session(in_check, who)
        token, approvals = enter(session), APPROVED.set(())
        try:
            yield session
        finally:
            APPROVED.reset(approvals)
            leave(token)

    def is_test(self, name: str) -> bool:
        return self.sources[name][1].endswith(proj.TEST_SUFFIX)

    def compile_sheet(self, name: str):
        path, rel, text, is_readable = self.sources[name]
        try:
            tree = readable.to_tree(text, self.index, name, rel) if is_readable else ast.parse(text, filename=rel)
        except readable.ReadableError as err:
            raise RunError(f"{rel}:{err.line}: {err.message}") from err
        except SyntaxError as err:
            raise RunError(f"{rel}:{err.lineno}: not valid WireWell (Python) syntax: {err.msg}") from err
        _refuse_back_doors(tree, rel)
        if is_readable:
            _sheet_positions(tree)
        if rel.endswith(proj.TEST_SUFFIX):
            tree = ast.fix_missing_locations(_Expectations(text.splitlines()).visit(tree))
        layouts = {k.value.id for node in ast.walk(tree) if isinstance(node, ast.Call)
                   for k in node.keywords if k.arg == "template" and isinstance(k.value, ast.Name)}
        # Types in signatures (`photo: Photo`) are for the checker and the reader; the runtime never evaluates them.
        flags = __future__.annotations.compiler_flag
        return compile(tree, str(path), "exec", flags=flags, dont_inherit=True), layouts


def _sheet_positions(tree: ast.AST) -> None:
    """Line numbers point at the sheet, but columns still count the compiled text. Keep lines, drop columns."""
    for node in ast.walk(tree):
        if hasattr(node, "lineno"):
            node.col_offset = 0
            node.end_lineno = max(node.lineno, getattr(node, "end_lineno", None) or node.lineno)
            node.end_col_offset = 0


class _Finder(importlib.abc.MetaPathFinder):
    def __init__(self, program: Program):
        self.program = program

    def find_spec(self, name, path=None, target=None):
        program = self.program
        if name.split(".")[0] not in program.tops:
            return None
        if name in program.sources:
            path_, _, _, _ = program.sources[name]
            return importlib.util.spec_from_loader(name, _Loader(program, name), origin=str(path_))
        if any(s.startswith(name + ".") for s in program.sources):  # a folder: a package with no code of its own
            spec = importlib.machinery.ModuleSpec(name, _Loader(program, None), is_package=True)
            spec.submodule_search_locations = []
            return spec
        return None


class _Loader(importlib.abc.Loader):
    def __init__(self, program: Program, name: str | None):
        self.program, self.name = program, name

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        self.program.loaded.append(module.__name__)
        if self.name is None:
            return
        ns = module.__dict__
        ns.update(runtime_names())
        ns["__builtins__"] = _builtins_for(self.program)
        ns["__ww_sheet__"] = self.program.sources[self.name][1]
        if self.program.setup.role(self.name) == "adapter":  # only connectors talk to the internet
            ns["fake"] = connectors.stand_in_for(module)
            ns["http"] = connectors.http
        code, layouts = self.program.compile_sheet(self.name)
        for layout in layouts:  # `@page(template=Detail)`: a layout is named by the design, not defined in code
            ns.setdefault(layout, layout)
        exec(code, ns)
        for key, value in list(ns.items()):
            if isinstance(value, type) and value.__module__ == self.name and isinstance(getattr(value, "FIELDS", None), dict):
                ns[key] = tables.Table(key, value.FIELDS, getattr(value, "SYNC", {}), getattr(value, "DEFAULTS", {}), self.name)
