# SPDX-License-Identifier: Apache-2.0
"""The list of rule modules `ww check` runs, in the order their findings are reported."""

from wirewell.rules import breakers, duplicates, effects, fallbacks, ownership, pages, sandbox, structure, testing

ALL = (ownership, structure, sandbox, effects, breakers, testing, fallbacks, duplicates, pages)
