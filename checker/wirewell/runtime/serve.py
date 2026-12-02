# SPDX-License-Identifier: Apache-2.0
"""`ww serve`: a project's pages as real screens, in a browser or on a phone, with every guardrail still on.

The pages run in the same runtime as `ww run`, so nothing about the rules changes on a screen:
- the project must pass inspection, with every `ask the owner` answered, before any page shows; after a sheet
  changes, it's inspected again before the next page shows;
- a button runs its action only when tapped, and only if the screen still shows that same button;
- `ask a person to confirm` shows the person the exact plan, field by field, with Yes and No. Only an answer to
  that question counts; with no answer within ten minutes, the answer is no;
- one action at a time, and the project's data is locked against other runs on this device while it works.

Only someone with the address `ww serve` prints can use it: the address carries a key, made fresh each time.
Pages and taps also refuse requests from other websites. By default it listens only on this computer; `--phone`
lets phones on the same Wi-Fi in.
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import http.server
import inspect
import secrets
import socket
import threading
import urllib.parse
from pathlib import Path

from wirewell import check
from wirewell import project as proj
from wirewell.findings import to_text
from wirewell.runtime.pages import FORCED, STATES, View
from wirewell.runtime.problems import Declined, Guardrail, NotApproved
from wirewell.runtime.program import Program, RunError
from wirewell.runtime.run import _check_values, device_lock, explain, location, open_questions, parse_value
from wirewell.runtime.screens import STYLE, Drawing, e, page_title, plan_html, words_of

ANSWER_WITHIN = 600  # seconds a person has to answer `ask a person to confirm` before the answer is no
COOKIE = "ww_key"


@dataclasses.dataclass
class Question:
    plan: str            # the plan as HTML, made from the snapshot the runtime will compare against
    nonce: str           # an answer must name this question, so a stale screen can't answer a newer one


@dataclasses.dataclass
class Job:
    """One tap: the action it runs, and how it went."""

    id: str
    page: str
    values: list
    button: int
    label: str
    state: str = "working"                # working, asking, done
    question: Question | None = None
    answer: bool | None = None
    answered: threading.Event = dataclasses.field(default_factory=threading.Event)
    ok: bool = True
    outcome: str = ""
    told_owner: list = dataclasses.field(default_factory=list)
    said_no: bool = False                 # a no stops the action quietly, so it's remembered here
    timed_out: bool = False


class ScreenPerson:
    """The person holding the screen, answering `ask a person to confirm` for the action their tap started."""

    def __init__(self, job: Job, wait: float = ANSWER_WITHIN):
        self.job, self.wait = job, wait

    def confirm(self, plan) -> bool:
        job = self.job
        job.answer = None
        job.answered.clear()
        job.question = Question(plan_html(plan), secrets.token_urlsafe(12))
        job.state = "asking"
        answered = job.answered.wait(self.wait)
        job.state, job.question = "working", None
        if not answered:
            job.timed_out = True
        if answered and job.answer is True:
            return True
        job.said_no = True
        return False


def _fingerprint(root: Path) -> tuple:
    found = []
    for path in sorted(root.rglob("*.ww")):
        rel = path.relative_to(root)
        if rel.parts and rel.parts[0].startswith("."):
            continue
        stat = path.stat()
        found.append((rel.as_posix(), stat.st_mtime_ns, stat.st_size))
    return tuple(found)


def lan_address() -> str | None:
    """This computer's address on the local network, for phones on the same Wi-Fi. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return None


class App:
    """Everything `ww serve` knows between requests. Runtime work happens one piece at a time, under `lock`."""

    def __init__(self, root: Path, data_dir: Path | None = None, wait: float = ANSWER_WITHIN):
        self.root = Path(root).resolve()
        self.data_dir = data_dir
        self.wait = wait
        self.busy_wait = 5.0  # how long a page waits for a running action before saying "Busy"
        self.key = secrets.token_urlsafe(18)
        self.form_token = hmac.new(self.key.encode(), b"forms", hashlib.sha256).hexdigest()[:32]
        self.lock = threading.Lock()
        self.program: Program | None = None
        self.seen: tuple | None = None
        self.blocked: str | None = None
        self.jobs: dict[str, Job] = {}
        self.active: Job | None = None
        self.jobs_lock = threading.Lock()
        self.allowed_hosts = {"localhost", "127.0.0.1", "::1"}
        try:
            panel = proj._read_panel(self.root / proj.PANEL_FILE)
        except proj.ProjectError:
            panel = {}
        self.name = str(panel.get("PROJECT") or self.root.name)

    # ------------------------------------------------------------------ the project, kept current

    def refresh(self) -> None:
        """Called under `lock`. If any sheet changed, inspect again before showing anything."""
        now = _fingerprint(self.root)
        if now == self.seen:
            return
        self.seen = now
        self.close()
        try:
            result = check.run(self.root)
            if result.findings:
                self.blocked = (to_text(result.findings, result.summary)
                                + "\n\nNothing shows until the project passes inspection.")
                return
            questions = open_questions(self.root)
            if questions:
                self.blocked = "The owner still needs to answer:\n" + "\n".join(
                    f"  {rel}:{line}  {q}" for rel, line, q in questions)
                return
            self.program = Program(self.root, self.data_dir).__enter__()
            self.blocked = None
        except (proj.ProjectError, RunError) as err:
            self.blocked = str(err)

    def close(self) -> None:
        if self.program is not None:
            self.program.__exit__(None, None, None)
            self.program = None

    def pages(self) -> dict:
        program = self.program
        found = {}
        for module_name in sorted(n for n in program.sources if not program.is_test(n)):
            for attr, value in vars(program.module(module_name)).items():
                if callable(value) and getattr(value, "__module__", None) == module_name and getattr(value, "__ww_page__", None):
                    found[attr] = value
        return found

    # ------------------------------------------------------------------ drawing a page

    def screen(self, name: str, values: list, state: str | None, preview: bool):
        """(title, body HTML, layout) for one page. Called under `lock`."""
        pages = self.pages()
        if name not in pages:
            raise RunError(f"There's no page called `{name}` in this project.")
        fn = pages[name]
        _check_values(fn, name, values)
        with device_lock(self.program.setup.data_dir), self.program.running(in_check=False, who=None):
            token = FORCED.set(state if state in ("loading", "empty", "failed") else None)
            try:
                view = fn(*values)
            finally:
                FORCED.reset(token)
        drawing = Drawing(None if preview else self._tap_form(name, values))
        return page_title(name), drawing.draw(view), fn.__ww_page__

    def _tap_form(self, name: str, values: list):
        hidden = self._hidden({"page": name}) + "".join(
            f'<input type="hidden" name="v" value="{e(_typed(v))}">' for v in values)

        def form(number: int, label: str, label_html: str) -> str:
            return (f'<form class="ww-tap" method="post" action="/tap">{hidden}'
                    f'<input type="hidden" name="button" value="{number}">'
                    f'<input type="hidden" name="label" value="{e(label)}">'
                    f'<button class="ww-btn" type="submit">{label_html}</button></form>')
        return form

    def _hidden(self, fields: dict) -> str:
        fields = {"token": self.form_token, **fields}
        return "".join(f'<input type="hidden" name="{e(k)}" value="{e(str(v))}">' for k, v in fields.items())

    # ------------------------------------------------------------------ taps and questions

    def start(self, name: str, values: list, button: int, label: str) -> Job:
        with self.jobs_lock:
            if self.active is not None and self.active.state != "done":
                return self.active  # one action at a time: show the one already going
            job = Job(secrets.token_urlsafe(9), name, values, button, label)
            self.jobs[job.id] = job
            self.active = job
        threading.Thread(target=self._run, args=(job,), daemon=True, name=f"ww-tap-{job.id}").start()
        return job

    def _run(self, job: Job) -> None:
        try:
            with self.lock:
                self.refresh()
                if self.blocked:
                    raise RunError("The project changed and doesn't pass inspection now, so the tap didn't run.")
                fn = self.pages().get(job.page)
                if fn is None:
                    raise RunError(f"There's no page called `{job.page}` any more.")
                with device_lock(self.program.setup.data_dir), \
                        self.program.running(in_check=False, who=ScreenPerson(job, self.wait)) as session:
                    view = fn(*job.values)
                    buttons = view.buttons() if isinstance(view, View) else []
                    if not 1 <= job.button <= len(buttons) or _label(buttons[job.button - 1]) != job.label:
                        raise RunError("The screen changed before the tap arrived, so nothing ran. "
                                       "Here it is again: check it and tap once more.")
                    tap = buttons[job.button - 1].props.get("on_tap")
                    if not callable(tap):
                        raise RunError("That button doesn't do anything.")
                    try:
                        tap()
                    finally:
                        job.told_owner += session.told_owner
            job.ok, job.outcome = True, "Done."
            if job.said_no:
                job.outcome = ("No one answered in time, so the answer was no. Nothing after the question ran."
                               if job.timed_out else "You said no, so it stopped there. Nothing after the question ran.")
        except Declined:
            job.ok, job.outcome = True, "You said no, so it stopped there. Nothing after the question ran."
        except NotApproved as err:
            job.ok, job.outcome = False, explain(err)
        except (Exception, Guardrail) as err:  # noqa: BLE001 - say what stopped it, in words, on the screen
            where = location(err, self.root)
            job.ok, job.outcome = False, explain(err) + (f"  ({where})" if where else "")
        finally:
            job.state = "done"

    def answer(self, job_id: str, nonce: str, yes: bool) -> bool:
        job = self.jobs.get(job_id)
        if job is None or job.state != "asking" or job.question is None:
            return False
        if not hmac.compare_digest(job.question.nonce, nonce):
            return False
        job.answer = yes
        job.answered.set()
        return True


def _label(button: View) -> str:
    return words_of(button.args[0]) if button.args else "Go"


def _typed(value) -> str:
    """A page value written back into a form, so it reads back as the same value."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, str) and (value in ("Yes", "No") or _looks_numeric(value)):
        return f'"{value}"'
    return words_of(value)


def _looks_numeric(text: str) -> bool:
    try:
        float(text)
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------- HTTP

def make_handler(app: App):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "WireWell"
        sys_version = ""

        def log_message(self, fmt, *args):  # quiet: the terminal shows what matters, not every request
            pass

        # -------------------------------------------------------------- who may use it

        def _host_ok(self) -> bool:
            try:
                host = urllib.parse.urlsplit("//" + (self.headers.get("Host") or "")).hostname
            except ValueError:
                return False
            return host in app.allowed_hosts

        def _cookie_key(self) -> str:
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE:
                    return v
            return ""

        def _allowed(self, query: dict) -> bool:
            if not self._host_ok():
                self._send(421, _shell("Wrong address", "<p>Open the address <code>ww serve</code> printed.</p>"))
                return False
            if hmac.compare_digest(self._cookie_key(), app.key):
                return True
            given = query.get("key", [""])[0]
            if given and hmac.compare_digest(given, app.key):
                rest = {k: v for k, v in query.items() if k != "key"}
                target = urllib.parse.urlsplit(self.path).path + ("?" + urllib.parse.urlencode(rest, doseq=True) if rest else "")
                self.send_response(303)
                self.send_header("Location", target)
                self.send_header("Set-Cookie", f"{COOKIE}={app.key}; Path=/; HttpOnly; SameSite=Strict")
                self._safety_headers()
                self.end_headers()
                return False
            self._send(403, _shell("Not for you", "<p>This screen needs the address <code>ww serve</code> printed, "
                                   "with its key. Open that address on this device.</p>"))
            return False

        def _same_site(self) -> bool:
            """A tap or an answer has to come from one of these screens, not from another website."""
            fetch_site = self.headers.get("Sec-Fetch-Site")
            if fetch_site is not None and fetch_site != "same-origin":
                return False
            origin = self.headers.get("Origin")
            return origin is None or urllib.parse.urlsplit(origin).netloc == self.headers.get("Host")

        # -------------------------------------------------------------- responses

        def _safety_headers(self):
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
                             "form-action 'self'; frame-src 'self'; frame-ancestors 'self'; manifest-src 'self'; base-uri 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("Cache-Control", "no-store")

        def _send(self, status: int, body: str, kind: str = "text/html; charset=utf-8"):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self._safety_headers()
            self.end_headers()
            self.wfile.write(data)

        def _redirect(self, target: str):
            self.send_response(303)
            self.send_header("Location", target)
            self._safety_headers()
            self.end_headers()

        def _busy(self) -> bool:
            """Wait briefly for the runtime; if an action holds it (say, waiting for a yes), say so instead."""
            if app.lock.acquire(timeout=app.busy_wait):
                return False
            job = app.active
            link = f'<p><a class="ww-btn" href="/job/{e(job.id)}">See what it\'s doing</a></p>' if job else ""
            self._send(503, _shell("Busy", f"<p>An action is running. Pages show again when it finishes.</p>{link}",
                                   app.name))
            return True

        # -------------------------------------------------------------- GET

        def do_GET(self):  # noqa: N802 - the name http.server calls
            parts = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(parts.query)
            if parts.path == "/manifest.webmanifest":
                return self._send(200, _manifest(app.name), "application/manifest+json")
            if parts.path == "/icon.svg":
                return self._send(200, ICON, "image/svg+xml")
            if not self._allowed(query):
                return
            path = parts.path
            if path.startswith("/job/"):
                return self._job(path.removeprefix("/job/"))
            if self._busy():
                return
            try:
                app.refresh()
                if app.blocked:
                    return self._send(200, _shell("Not ready", f'<div class="ww-problem" role="alert"><pre>{e(app.blocked)}</pre></div>',
                                                  app.name))
                if path == "/":
                    return self._index()
                if path.startswith("/p/"):
                    return self._page(path.removeprefix("/p/"), query)
                if path.startswith("/preview/"):
                    return self._preview(path.removeprefix("/preview/"), query)
                self._send(404, _shell("Not found", "<p>There's nothing here. <a href=\"/\">See every page</a>.</p>", app.name))
            finally:
                app.lock.release()

        def _index(self):
            rows = []
            for name, fn in app.pages().items():
                params = list(inspect.signature(fn).parameters)
                inputs = "".join(f'<label>{e(page_title(p))}<input name="v" required></label>' for p in params)
                rows.append(
                    f'<li class="ww-card"><form method="get" action="/p/{e(name)}"><h3>{e(page_title(name))}</h3>'
                    f'{inputs}<div class="ww-row"><button class="ww-btn" type="submit">Open</button>'
                    f'<button class="ww-btn ww-btn-quiet" type="submit" formaction="/preview/{e(name)}">'
                    f'Phone and web, every state</button></div></form></li>')
            body = (f'<ul class="ww-index">{"".join(rows)}</ul>' if rows
                    else '<p class="ww-message">This project has no pages yet.</p>')
            self._send(200, _shell(app.name, body, app.name, home=False))

        def _values(self, query: dict) -> list:
            return [parse_value(v) for v in query.get("v", [])]

        def _page(self, name: str, query: dict):
            state = query.get("state", [None])[0]
            preview = bool(query.get("preview")) or state is not None
            if state is not None and state not in STATES:
                return self._send(400, _shell("Not found", f"<p>state is one of: {', '.join(STATES)}.</p>", app.name))
            notice = ""
            note = app.jobs.get(query.get("done", [""])[0])
            if note is not None and note.state == "done":
                told = "".join(f"<p>For the owner: {e(t)}</p>" for t in note.told_owner)
                notice = f'<div class="ww-notice{"" if note.ok else " bad"}" role="status"><p>{e(note.outcome)}</p>{told}</div>'
            try:
                title, body, layout = app.screen(name, self._values(query), state, preview)
            except (Exception, Guardrail) as err:  # noqa: BLE001 - a page that stops shows why, in words
                where = location(err, app.root)
                title, layout = page_title(name), "Page"
                body = f'<div class="ww-problem" role="alert"><p>{e(explain(err))}</p>' \
                       f'{f"<p class=ww-muted>{e(where)}</p>" if where else ""}</div>'
            if state is not None:
                notice += f'<p class="ww-muted">Showing the {e(state)} state on purpose. Buttons are off in previews.</p>'
            elif preview:
                notice += '<p class="ww-muted">Preview: buttons are off.</p>'
            self._send(200, _shell(title, notice + body, app.name, layout=str(layout)))

        def _preview(self, name: str, query: dict):
            if name not in app.pages():
                return self._send(404, _shell("Not found", f"<p>There's no page called {e(name)}.</p>", app.name))
            values = query.get("v", [])
            base = f"/p/{urllib.parse.quote(name)}?" + urllib.parse.urlencode([("v", v) for v in values])

            def frames(cls: str) -> str:
                return "".join(f'<figure><figcaption>{e(s.capitalize())}</figcaption><div class="{cls}">'
                               f'<iframe title="{e(name)}, {e(s)}" src="{e(base)}&amp;state={s}" loading="lazy"></iframe>'
                               f"</div></figure>" for s in STATES)
            body = (f'<p class="ww-muted">{e(page_title(name))} in each of its four states. Buttons are off here; '
                    f'<a href="{e(base)}">open the live page</a> to use them.</p>'
                    f'<h2 class="ww-heading">Phone</h2><div class="ww-frames">{frames("ww-phone")}</div>'
                    f'<h2 class="ww-heading">Web</h2><div class="ww-frames">{frames("ww-web")}</div>')
            self._send(200, _shell(f"{page_title(name)}: every state", body, app.name, wide=True))

        def _job(self, job_id: str):
            job = app.jobs.get(job_id)
            if job is None:
                return self._send(404, _shell("Not found", "<p>That tap isn't running any more. "
                                              "<a href=\"/\">See every page</a>.</p>", app.name))
            if job.state == "done":
                back = f"/p/{urllib.parse.quote(job.page)}?" + urllib.parse.urlencode(
                    [("v", _typed(v)) for v in job.values] + [("done", job.id)])
                return self._redirect(back)
            question = job.question
            if job.state == "asking" and question is not None:
                hidden = app._hidden({"job": job.id, "question": question.nonce})
                body = (f'<div class="ww-card ww-ask"><h2>Before this goes ahead, check it</h2>'
                        f'<p class="ww-muted">These are the exact values it will use. Nothing changes until you say yes.</p>'
                        f'{question.plan}</div>'
                        f'<form method="post" action="/answer" class="ww-answer">{hidden}'
                        f'<button class="ww-btn" type="submit" name="yes" value="yes">Yes, go ahead</button>'
                        f'<button class="ww-btn ww-btn-quiet" type="submit" name="yes" value="no">No</button></form>')
                return self._send(200, _shell("Check this", body, app.name))
            self._send(200, _shell("Working", f'<div class="ww-placeholder" role="status" aria-label="Working">'
                                   f'<span class="ww-bar"></span></div><p class="ww-muted">{e(page_title(job.page))}: '
                                   f'working on it.</p>', app.name, refresh=1))

        # -------------------------------------------------------------- POST

        def do_POST(self):  # noqa: N802 - the name http.server calls
            parts = urllib.parse.urlsplit(self.path)
            if not self._allowed({}):
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length > 64_000:
                return self._send(413, _shell("Too much", "<p>That's more than a tap sends.</p>"))
            form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
            given = form.get("token", [""])[0]
            if not self._same_site() or not hmac.compare_digest(given, app.form_token):
                return self._send(403, _shell("Not from this screen", "<p>That didn't come from one of this "
                                              "project's screens, so it was ignored.</p>", app.name))
            if parts.path == "/tap":
                try:
                    button = int(form.get("button", ["0"])[0])
                except ValueError:
                    button = 0
                job = app.start(form.get("page", [""])[0], [parse_value(v) for v in form.get("v", [])],
                                button, form.get("label", [""])[0])
                return self._redirect(f"/job/{job.id}")
            if parts.path == "/answer":
                job_id = form.get("job", [""])[0]
                app.answer(job_id, form.get("question", [""])[0], form.get("yes", [""])[0] == "yes")
                return self._redirect(f"/job/{urllib.parse.quote(job_id)}")
            self._send(404, _shell("Not found", "<p>There's nothing here.</p>", app.name))

    return Handler


def _shell(title: str, body: str, project: str = "WireWell", home: bool = True, layout: str = "Page",
           refresh: int | None = None, wide: bool = False) -> str:
    back = '<a href="/">All pages</a>' if home else ""
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    extra = PREVIEW_STYLE if wide else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
            f'<meta name="theme-color" content="#1f5fd6"><meta name="apple-mobile-web-app-capable" content="yes">'
            f'<link rel="manifest" href="/manifest.webmanifest"><link rel="icon" href="/icon.svg">{meta}'
            f'<title>{e(title)} · {e(project)}</title><style>{STYLE}{extra}</style></head>'
            f'<body data-layout="{e(layout)}"><header class="ww-bar-top"><h1>{e(title)}</h1>{back}</header>'
            f'<main{" class=ww-wide" if wide else ""}>{body}</main></body></html>')


PREVIEW_STYLE = """
main.ww-wide { max-width: none; }
.ww-frames { display: flex; gap: 20px; overflow-x: auto; padding-bottom: 12px; }
.ww-frames figure { margin: 0; flex: none; }
.ww-frames figcaption { color: var(--muted); font-size: 15px; margin-bottom: 6px; }
.ww-phone { width: 390px; height: 760px; border: 10px solid #22252b; border-radius: 36px; overflow: hidden; }
.ww-phone iframe { width: 100%; height: 100%; border: 0; background: var(--bg); }
.ww-web { width: 640px; height: 400px; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
.ww-web iframe { width: 1280px; height: 800px; border: 0; transform: scale(.5); transform-origin: 0 0; background: var(--bg); }
"""

ICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#1f5fd6"/>'
        '<path d="M14 20l8 26 10-20 10 20 8-26" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round" '
        'stroke-linejoin="round"/></svg>')


def _manifest(name: str) -> str:
    import json
    return json.dumps({"name": name, "short_name": name[:12], "start_url": "/", "display": "standalone",
                       "background_color": "#f6f7f9", "theme_color": "#1f5fd6",
                       "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}]})


def serve(root: Path, port: int = 8765, phone: bool = False, open_browser: bool = True) -> int:
    """Run until Ctrl+C. Returns the exit code."""
    app = App(root)
    with app.lock:
        app.refresh()
    if app.blocked:
        print(app.blocked)
        print("\nNot serving: fix these first. Nothing shows until the project passes inspection.")
        app.close()
        return 1
    host = "0.0.0.0" if phone else "127.0.0.1"
    try:
        server = http.server.ThreadingHTTPServer((host, port), make_handler(app))
    except OSError as err:
        print(f"✗ Couldn't use port {port} ({err.strerror}). Try another: ww serve --port 8800", flush=True)
        app.close()
        return 2
    server.daemon_threads = True
    url = f"http://localhost:{port}/?key={app.key}"
    print(f"Serving {app.name}. Open this on this computer:\n  {url}")
    if phone:
        address = lan_address()
        if address:
            app.allowed_hosts.add(address)
            print(f"\nOn a phone on the same Wi-Fi, open:\n  http://{address}:{port}/?key={app.key}")
            print("Anyone with that address can use these screens while this runs, so share it only with "
                  "people who may.")
        else:
            print("\nCouldn't find this computer's Wi-Fi address, so phones can't connect.")
    print("\nPress Ctrl+C to stop.", flush=True)
    if open_browser:
        import webbrowser
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
        app.close()
    return 0

