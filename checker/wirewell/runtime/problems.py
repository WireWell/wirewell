# SPDX-License-Identifier: Apache-2.0
"""Everything that can go wrong while a WireWell program runs, each with a sentence a person can act on.

Two families:
- Problems a program expects and handles by name (`if it fails with Timeout, Offline`): Timeout, Offline, Rejected.
- Guardrails: the runtime refusing to do something the rules forbid (no approval, breaker off, live data in a check).
  A program never catches these. `anything` (Exception) doesn't either: they derive from Guardrail, not Problem.
"""

from __future__ import annotations


class Problem(Exception):
    """Something outside the program went wrong. Programs handle these by name."""

    def __init__(self, message: str = ""):
        super().__init__(message or self.__doc__ or type(self).__name__)
        self.message = message or (self.__doc__ or type(self).__name__).strip()


class Timeout(Problem):
    """It took longer than its time limit."""


class Offline(Problem):
    """The other system couldn't be reached."""


class Rejected(Problem):
    """The other system said no."""


class WrongValue(Problem):
    """A value isn't the kind this needs."""


class UnitMismatch(WrongValue):
    """Two amounts in units that can't be combined (inches and pounds)."""


TimedOut = Timeout  # the Python-syntax prototype's name for it


class Guardrail(BaseException):
    """The runtime refused, because a WireWell rule forbids this. Never caught by the program, even with `anything`."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotApproved(Guardrail):
    pass


class Declined(NotApproved):
    """The person said no. The action stops there, quietly: nothing after the question runs."""


class BreakerOff(Guardrail):
    pass


class LiveData(Guardrail):
    pass


class Unanswered(Guardrail):
    """`ask the owner "..."` was reached: the owner hasn't answered yet, so the program stops instead of guessing."""


class CheckFailed(AssertionError):
    """An `expect` in a check wasn't met."""
