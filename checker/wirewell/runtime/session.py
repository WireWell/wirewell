# SPDX-License-Identifier: Apache-2.0
"""Who's running what: one live run, or one check. Everything the guardrails need to know at call time."""

from __future__ import annotations

import contextvars
import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from wirewell.runtime.problems import LiveData


@dataclass(frozen=True)
class Setup:
    """A loaded project's facts the runtime needs: layer roles, breakers, addresses, where data lives."""

    root: Path
    roles: dict[str, str]                 # top folder -> adapter | pure | page | kit | other
    breakers_on: frozenset[str]           # effects the owner switched ON (MoveMoney, SendExternal, ...)
    uses_breakers: bool                   # the panel has breakers at all
    addresses: dict[str, str]             # connector name -> base address
    data_dir: Path

    def role(self, module: str) -> str:
        return self.roles.get(module.split(".")[0], "other")


class OnceStore:
    """What `only once per ...` has already done. In memory for a check; a file in .ww-data for a live run."""

    def __init__(self, path: Path | None):
        self.path = path
        self.lock = threading.Lock()
        self.done: dict[str, bool] = {}
        if path is not None and path.exists():
            self.done = json.loads(path.read_text(encoding="utf-8"))

    def seen(self, key: str) -> bool:
        with self.lock:
            return key in self.done

    def mark(self, key: str) -> None:
        with self.lock:
            self.done[key] = True
            if self.path is not None:
                write_atomic(self.path, json.dumps(self.done, indent=1, sort_keys=True))


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class Session:
    setup: Setup
    in_check: bool
    person: object                         # answers `ask a person to confirm`: a terminal, or a pretend person
    once: OnceStore
    fakes: dict = field(default_factory=dict)      # id(table or connector module) -> stand-in
    told_owner: list = field(default_factory=list)
    locks: dict = field(default_factory=dict)
    locks_guard: threading.Lock = field(default_factory=threading.Lock)

    def lock_for(self, key: str) -> threading.RLock:
        with self.locks_guard:
            return self.locks.setdefault(key, threading.RLock())


_CURRENT: contextvars.ContextVar[Session | None] = contextvars.ContextVar("ww_session", default=None)
# The plans a person approved during the current outermost action. Reset when that action finishes.
APPROVED: contextvars.ContextVar[tuple | None] = contextvars.ContextVar("ww_approved", default=None)


def current() -> Session:
    session = _CURRENT.get()
    if session is None:
        raise LiveData("WireWell code ran outside `ww run` or `ww test`, so the runtime can't apply the rules. "
                       "Run it with `ww run` or `ww test`.")
    return session


def enter(session: Session) -> contextvars.Token:
    return _CURRENT.set(session)


def leave(token: contextvars.Token) -> None:
    _CURRENT.reset(token)
