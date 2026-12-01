# SPDX-License-Identifier: Apache-2.0
"""What a rule reports, and the two ways a finding is shown: text for people, JSON for an AI."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Finding:
    code: str
    path: str
    line: int
    message: str
    fix: str
    label: str = ""  # readable sheets: the spreadsheet-style name, e.g. #NO-TIME-LIMIT!

    def as_text(self) -> str:
        head = f"✗ {self.label}  {self.path}:{self.line}  ({self.code})" if self.label else f"✗ {self.code}  {self.path}:{self.line}"
        return f"{head}\n  {self.message}\n  Fix: {self.fix}"


def to_text(findings: list[Finding], summary: str) -> str:
    body = "\n\n".join(f.as_text() for f in findings)
    verdict = "no problems found" if not findings else f"{len(findings)} problem(s)"
    return (body + "\n\n" if body else "") + f"{summary}: {verdict}"


def to_json(findings: list[Finding], summary: str) -> str:
    return json.dumps({"summary": summary, "findings": [asdict(f) for f in findings]}, indent=2)
