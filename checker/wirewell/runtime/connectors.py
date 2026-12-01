# SPDX-License-Identifier: Apache-2.0
"""Connectors: `http` for hand-written ones, and the stand-ins checks use instead (`pretend office_server fails once`)."""

from __future__ import annotations

import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

from wirewell.runtime.effects import connector_name, remaining
from wirewell.runtime.problems import LiveData, Offline, Problem, Rejected, Timeout, Unanswered, WrongValue
from wirewell.runtime.session import current

DEFAULT_TIME_LIMIT = 30.0
_COUNTS = {"once": 1, "twice": 2, "three times": 3}


class Pretended:
    """What a pretend connector gives back when the check didn't say. Reading anything from it is a clear error."""

    def __init__(self, name: str):
        object.__setattr__(self, "_name", name)

    def __getattr__(self, field):
        if field.startswith("__"):
            raise AttributeError(field)
        raise WrongValue(f"The pretend {self._name}() doesn't say what it gives back, so `{field}` is unknown. "
                         f"Add `pretend {self._name.split('.')[0]} returns ...` to the check.")

    def __repr__(self):
        return f"(what the pretend {self._name}() gave back)"

    def __eq__(self, other):
        return isinstance(other, Pretended) and other._name == self._name

    def __hash__(self):
        return hash(self._name)

    def __deepcopy__(self, memo):
        return self


class ConnectorStandIn:
    """A pretend connector. Phrases: `fails once`, `fails 3 times`, `always fails`, `is offline`,
    `fails with Rejected`, `returns 42`, `returns "ok"`, `works`."""

    HELP = ('Write it like: `pretend office_server fails once`, `fails 2 times with Offline`, `always fails`, '
            '`is offline`, `returns "ok"` or `works`.')

    def __init__(self, module, description: str = "", fail_next: int = 0, returns=None):
        self.target = module
        self.name = connector_name(module.__name__)
        self.failures_left = fail_next
        self.failure: type[Problem] | None = None
        self.returns = returns
        self.has_returns = returns is not None
        self.calls: list[tuple[str, tuple, dict]] = []
        for clause in [c.strip() for c in description.split(";") if c.strip()]:
            self._clause(clause)

    def _clause(self, clause: str) -> None:
        text = clause.strip()
        if text == "works":
            return
        if text == "is offline":
            self.failures_left, self.failure = -1, Offline
            return
        m = re.fullmatch(r"(always fails|fails (once|twice|three times|(\d+) times))( with (\w+))?", text)
        if m:
            self.failures_left = -1 if m.group(1) == "always fails" else (
                int(m.group(3)) if m.group(3) else _COUNTS[m.group(2)])
            if m.group(5):
                self.failure = _problem(m.group(5), f"pretend {self.name} {clause}")
            return
        m = re.fullmatch(r'returns (.+)', text)
        if m:
            from wirewell.runtime.tables import _literal
            self.returns, self.has_returns = _literal(m.group(1).strip()), True
            return
        raise WrongValue(f"`pretend {self.name} {clause}`: WireWell didn't understand this. {self.HELP}")

    def call(self, fn, wrapper, args, kwargs):
        self.calls.append((fn.__name__, args, kwargs))
        if self.failures_left:
            if self.failures_left > 0:
                self.failures_left -= 1
            declared = getattr(fn, "__ww_errors__", None) or getattr(wrapper, "__ww_errors__", None) or (Offline,)
            kind = self.failure or declared[0]
            raise kind(f"(pretend) {self.name}.{fn.__name__}() failed.")
        if self.has_returns:
            return self.returns
        return Pretended(f"{self.name}.{fn.__name__}")


def _problem(name: str, where: str) -> type[Problem]:
    kinds = {k.__name__: k for k in (Timeout, Offline, Rejected)}
    kinds["TimedOut"] = Timeout
    if name not in kinds:
        raise WrongValue(f"`{where}`: `{name}` isn't a problem WireWell knows. Use Timeout, Offline or Rejected.")
    return kinds[name]


def stand_in_for(module):
    """`office_server.fake("fails once")` — added to every connector sheet when it loads."""
    def fake(description: str = "", **options):
        unknown = set(options) - {"fail_next", "returns"}
        if unknown:
            raise WrongValue(f"{connector_name(module.__name__)}.fake() doesn't know {sorted(unknown)}. "
                             "Use fail_next=N or returns=value.")
        return ConnectorStandIn(module, description, **options)
    return fake


# ---------------------------------------------------------------- http

class Http:
    """`http.post("/api/photos", body=...)` in a hand-written connector. The address comes from the panel:
    `address office_server "https://office.example.com"`."""

    def get(self, path: str, query: dict | None = None, headers: dict | None = None):
        return self._send("GET", path, None, query, headers)

    def post(self, path: str, body=None, query: dict | None = None, headers: dict | None = None):
        return self._send("POST", path, body, query, headers)

    def put(self, path: str, body=None, query: dict | None = None, headers: dict | None = None):
        return self._send("PUT", path, body, query, headers)

    def patch(self, path: str, body=None, query: dict | None = None, headers: dict | None = None):
        return self._send("PATCH", path, body, query, headers)

    def delete(self, path: str, query: dict | None = None, headers: dict | None = None):
        return self._send("DELETE", path, None, query, headers)

    def _send(self, method, path, body, query, headers):
        session = current()
        caller = _calling_connector()
        if session.in_check:
            raise LiveData(f"A check tried to reach the internet ({method} {path}). Pretend the connector instead.")
        url = self._url(session, caller, path)
        if query:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
        data, kind = _encode(body)
        request = urllib.request.Request(url, data=data, method=method, headers={**(headers or {})})
        if kind:
            request.add_header("Content-Type", kind)
        left = remaining()
        try:
            with urllib.request.urlopen(request, timeout=DEFAULT_TIME_LIMIT if left is None else max(left, 0.001)) as answer:
                raw = answer.read()
                if "json" in (answer.headers.get("Content-Type") or ""):
                    return json.loads(raw.decode("utf-8") or "null")
                return raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as err:
            if err.code in (408, 504):
                raise Timeout(f"{method} {path} timed out ({err.code}).") from err
            if err.code >= 500 or err.code == 429:
                raise Offline(f"{method} {path}: the other system had a problem ({err.code}).") from err
            raise Rejected(f"{method} {path} was refused ({err.code}).") from err
        except (TimeoutError, socket.timeout) as err:
            raise Timeout(f"{method} {path} took too long.") from err
        except urllib.error.URLError as err:
            if isinstance(err.reason, (TimeoutError, socket.timeout)):
                raise Timeout(f"{method} {path} took too long.") from err
            raise Offline(f"{method} {path}: couldn't reach it ({err.reason}).") from err

    @staticmethod
    def _url(session, caller: str, path: str) -> str:
        if re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", path) or path.startswith("//"):
            raise Unanswered(f"{caller} used a full address ({path}). Addresses are the owner's decision: they go in "
                             f'the panel (address {caller} "https://..."), and the connector uses a path like "/api/photos".')
        base = session.setup.addresses.get(caller)
        if not base:
            raise Unanswered(f"Where is {caller}? The owner adds its address to the panel: "
                             f'address {caller} "https://..."')
        return base.rstrip("/") + "/" + path.lstrip("/")


def _calling_connector() -> str:
    import sys
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_globals.get("__name__", "")
        if frame.f_globals.get("__ww_sheet__"):
            return connector_name(name)
        frame = frame.f_back
    return "this connector"


def _encode(body):
    if body is None:
        return None, None
    if isinstance(body, bytes):
        return body, "application/octet-stream"
    if isinstance(body, str):
        return body.encode("utf-8"), "text/plain; charset=utf-8"
    return json.dumps(body, default=_plain).encode("utf-8"), "application/json"


def _plain(value):
    """A record or other WireWell value as JSON: a record sends its fields."""
    from wirewell.runtime.tables import Record, _to_json
    if isinstance(value, Record):
        return {k: _to_json(v) for k, v in value.fields().items()}
    converted = _to_json(value)
    return converted if converted is not value else str(value)


http = Http()
