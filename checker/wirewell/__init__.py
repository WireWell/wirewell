# SPDX-License-Identifier: Apache-2.0
"""WireWell: the checker that enforces its rules on .ww sheets, and the runtime that runs them.

From Python: `wirewell.load(project)` calls a project's formulas and actions; `Money`, `MONEY` and `CENTS` make the
exact amounts they take.
"""

__version__ = "0.5.0"

_LAZY = {"load": "wirewell.embed", "NotReady": "wirewell.embed", "Money": "wirewell.runtime.values",
         "MONEY": "wirewell.runtime.values", "CENTS": "wirewell.runtime.values"}


def __getattr__(name):  # loaded on first use, so `ww check` stays quick
    if name in _LAZY:
        import importlib
        return getattr(importlib.import_module(_LAZY[name]), name)
    raise AttributeError(f"module 'wirewell' has no attribute {name!r}")
