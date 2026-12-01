# SPDX-License-Identifier: Apache-2.0
"""What the decorators do when the program runs.

The checker proves the rules hold in the code. These enforce them again while it runs, so a gap in the checker
can't become a real payment: a connector that moves money refuses unless a person approved this exact plan, a
check can't reach a real system, and a breaker that's OFF stays off.
"""

from __future__ import annotations

import contextvars
import copy
import functools
import inspect
import sys
import time

from wirewell.runtime.problems import BreakerOff, Declined, LiveData, NotApproved, WrongValue
from wirewell.runtime.session import APPROVED, current

KNOWN = ("Net", "Db", "Read", "Disk", "Clock", "Write", "MoveMoney", "SendExternal", "WriteForeign", "Destroy")
EFFECT_NAMES = {name: name for name in KNOWN}  # `@uses(Net)`: each effect is its own name
NEEDS_APPROVAL = frozenset({"MoveMoney", "SendExternal"})
GUARDED = frozenset({"MoveMoney", "SendExternal", "WriteForeign", "Destroy"})
REACHES_A_SYSTEM = frozenset(KNOWN) - {"Clock"}
WHAT = {"MoveMoney": "moves money", "SendExternal": "sends messages to people outside",
        "WriteForeign": "writes to another team's system", "Destroy": "deletes"}

_DEPTH: contextvars.ContextVar[int] = contextvars.ContextVar("ww_depth", default=0)
_DEADLINE: contextvars.ContextVar[float | None] = contextvars.ContextVar("ww_deadline", default=None)
# Set when a call stops after a problem (or the person says no): `only once per` must not count it as done.
_STOPPED: contextvars.ContextVar[list | None] = contextvars.ContextVar("ww_stopped", default=None)


def _sealed(run, fn):
    """Keep the real function out of reach: no `__wrapped__` back door around the guardrails."""
    run.__signature__ = inspect.signature(fn)
    run.__dict__.pop("__wrapped__", None)
    return run


def stopped_(problem=None):
    """`stop` after `if it fails with`: the action ends here without having finished."""
    holder = _STOPPED.get()
    if holder is not None:
        holder[0] = True
    return None


def connector_name(module: str) -> str:
    return module.rsplit(".", 1)[-1]


def uses(*effects: str):
    unknown = [e for e in effects if e not in KNOWN]
    if unknown:
        raise WrongValue(f"Unknown effect {unknown[0]!r}. Use one of: {', '.join(KNOWN)}.")
    declared = frozenset(effects)

    def mark(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            session = current()
            if session.setup.role(fn.__module__) == "adapter":
                return _adapter_call(session, fn, run, declared, args, kwargs)
            if _DEPTH.get() == 0:  # the outermost action: approvals given inside it last until it finishes
                depth, approved = _DEPTH.set(1), APPROVED.set(())
                try:
                    return fn(*args, **kwargs)
                except Declined:
                    return stopped_()  # the person said no: the whole action stops, and it didn't finish
                finally:
                    APPROVED.reset(approved)
                    _DEPTH.reset(depth)
            return fn(*args, **kwargs)

        run.__ww_effects__ = declared
        return _sealed(run, fn)

    return mark


def _adapter_call(session, fn, wrapper, effects, args, kwargs):
    module = sys.modules.get(fn.__module__)
    name = f"{connector_name(fn.__module__)}.{fn.__name__}"
    stand_in = session.fakes.get(id(module))
    if stand_in is None and session.in_check and effects & REACHES_A_SYSTEM:
        raise LiveData(f"This check reached the real {name}(). Add `pretend {connector_name(fn.__module__)} ...` "
                       "so it uses a stand-in.")
    needs = effects & NEEDS_APPROVAL
    if needs and not _approved(args, kwargs):
        raise NotApproved(f"{name}() {WHAT[sorted(needs)[0]]}, but no person approved this exact plan first. "
                          "Add `ask a person to confirm plan` before it, and send the plan they saw.")
    if session.setup.uses_breakers and not session.in_check:
        off = sorted((effects & GUARDED) - session.setup.breakers_on)
        if off:
            raise BreakerOff(f"{name}() {WHAT[off[0]]}, but that breaker is OFF in the panel. "
                             "Only the owner can switch it on, with a reason.")
    if stand_in is not None:
        return stand_in.call(fn, wrapper, args, kwargs)
    return fn(*args, **kwargs)


def _approved(args, kwargs) -> bool:
    """True only if every value being sent equals a plan a person approved during this action, as it was when
    they saw it. Approving "pay 5 dollars" doesn't cover a second value of 999999, and changing the plan after
    approval doesn't either."""
    plans = APPROVED.get() or ()
    if not plans:
        return False
    sent = list(args) + list(kwargs.values())
    return all(any(_same(p, s) for p in plans) for s in sent)


def snapshot(plan):
    """The plan exactly as the person saw it, so changing it afterwards can't change what was approved."""
    try:
        return copy.deepcopy(plan)
    except Exception:  # noqa: BLE001 - a plan that can't be copied can't be shown and approved
        raise NotApproved("This plan can't be shown to a person as it is. Make it a record, text or list.") from None


def _same(a, b) -> bool:
    try:
        return type(a) is type(b) and bool(a == b)
    except Exception:  # noqa: BLE001 - a value that can't be compared isn't the approved one
        return False


def errors(*kinds):
    """`@errors(Timeout, Offline)`: what a connector can fail with. A pretend failure uses the first one."""
    def mark(fn):
        fn.__ww_errors__ = kinds
        return fn
    return mark


def time_limit(seconds):
    """A connector function's own time limit: callers then need no `try for up to`."""
    def mark(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            with deadline(seconds=seconds):
                return fn(*args, **kwargs)
        return _sealed(run, fn)
    return mark


class deadline:  # noqa: N801 - it reads as a phrase in the compiled code: `with deadline(seconds=60):`
    """`try for up to 60 seconds`. Connectors read `remaining()` and give up in time (`http` uses it as its
    timeout). Work that finished is never turned into a Timeout afterwards: a retry could then repeat it."""

    def __init__(self, seconds):
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds <= 0:
            raise WrongValue("A time limit needs a number of seconds above zero.")
        self.seconds = seconds

    def __enter__(self):
        end = time.monotonic() + self.seconds
        outer = _DEADLINE.get()
        self.end = end if outer is None else min(end, outer)
        self.token = _DEADLINE.set(self.end)
        return self

    def __exit__(self, kind, error, tb):
        _DEADLINE.reset(self.token)
        return False


def remaining() -> float | None:
    """Seconds left before the nearest time limit, or None if there isn't one."""
    end = _DEADLINE.get()
    return None if end is None else max(0.0, end - time.monotonic())


def _bound(fn, args, kwargs) -> dict:
    bound = inspect.signature(fn).bind(*args, **kwargs)
    bound.apply_defaults()
    return dict(bound.arguments)


def _value_of(fn, path: str, args, kwargs):
    head, *rest = path.split(".")
    values = _bound(fn, args, kwargs)
    if head not in values:
        raise WrongValue(f"`{fn.__name__}` has no value called `{head}` (from `per {path}`).")
    value = values[head]
    for part in rest:
        value = getattr(value, part)
    return value


def identity(value) -> str:
    """A stable name for a value, so `only once per photo` knows the same photo next time."""
    ident = getattr(value, "__ww_identity__", None)
    if ident is not None:
        return ident()
    text = repr(value)
    if " at 0x" in text:
        raise WrongValue(f"WireWell can't tell one {type(value).__name__} from another. Use a field that names it, "
                         "e.g. `only once per photo.id`.")
    return text


def idempotent(key: str):
    """`only once per photo`: once it has finished for this photo, running it again does nothing."""
    def mark(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            session = current()
            ident = f"{fn.__module__}.{fn.__qualname__}:{identity(_value_of(fn, key, args, kwargs))}"
            with session.lock_for("once:" + ident):
                if session.once.seen(ident):
                    return None
                holder = [False]
                token = _STOPPED.set(holder)
                try:
                    result = fn(*args, **kwargs)
                finally:
                    _STOPPED.reset(token)
                if holder[0]:  # it stopped after a problem or a no: not done, so it can be tried again
                    stopped_()
                    return result
                session.once.mark(ident)
                return result
        return _sealed(run, fn)
    return mark


def serial_per(key: str):
    """`one at a time per survey`: a second run for the same survey waits for the first to finish."""
    def mark(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            session = current()
            ident = f"{fn.__module__}.{fn.__qualname__}:{identity(_value_of(fn, key, args, kwargs))}"
            with session.lock_for("serial:" + ident):
                return fn(*args, **kwargs)
        return _sealed(run, fn)
    return mark
