# SPDX-License-Identifier: Apache-2.0
"""Command line: `python -m wirewell check|context|python|init|test|report|run|show|serve ...`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from wirewell import check, context
from wirewell.findings import to_json, to_text
from wirewell.project import ProjectError, compiled_python


def main(argv: list[str] | None = None) -> int:
    # Findings use ✗ and other non-ASCII marks; Windows consoles default to cp1252.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="ww", description="WireWell: check, test and run .ww projects")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("check", "check a project against the WireWell rules"),
                            ("context", "print the project map for an AI")):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("project", nargs="?", default=".", type=Path)
        if name == "check":
            cmd.add_argument("--json", action="store_true", help="machine-readable findings")
    show = sub.add_parser("python", help="print the Python-syntax WireWell a readable sheet compiles to")
    show.add_argument("sheet", type=Path)
    start = sub.add_parser("init", help="start a new project that already passes inspection")
    start.add_argument("folder", type=Path)
    start.add_argument("--name", help="the project name (default: from the folder)")
    test = sub.add_parser("test", help="run the project's checks")
    test.add_argument("project", nargs="?", default=".", type=Path)
    report = sub.add_parser("report", help="one plain page for the owner: inspection, checks, what it may do")
    report.add_argument("project", nargs="?", default=".", type=Path)
    report.add_argument("--out", type=Path, help="also save the page to this file, e.g. for a pull request")
    run = sub.add_parser("run", help="run one action, after the project passes inspection")
    run.add_argument("action")
    run.add_argument("values", nargs="*", help="the action's values: 7, 2.5, Yes, No or text")
    run.add_argument("--project", default=".", type=Path)
    screen = sub.add_parser("show", help="draw one page as text, after the project passes inspection")
    screen.add_argument("page")
    screen.add_argument("values", nargs="*")
    screen.add_argument("--project", default=".", type=Path)
    screen.add_argument("--state", choices=["loading", "empty", "failed", "ready"], help="show this state")
    screen.add_argument("--tap", type=int, help="press this numbered button, then draw the page again")
    serve = sub.add_parser("serve", help="open the project's pages as phone and web screens, after it passes inspection")
    serve.add_argument("project", nargs="?", default=".", type=Path)
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--phone", action="store_true", help="let phones on the same Wi-Fi open the screens too")
    serve.add_argument("--no-open", action="store_true", help="don't open a browser")
    args = parser.parse_args(argv)

    if args.command == "init":
        from wirewell.init import create
        try:
            print(create(args.folder, args.name), end="")
        except FileExistsError as err:
            print(f"✗ {err}", file=sys.stderr)
            return 2
        return 0
    if args.command == "report":
        from wirewell.report import build
        from wirewell.runtime.program import RunError
        try:
            page = build(args.project)
        except (ProjectError, RunError) as err:
            print(f"✗ {err}", file=sys.stderr)
            return 2
        print(page.text, end="")
        if args.out:
            args.out.write_text(page.text, encoding="utf-8")
        return 0 if page.ready else 1
    if args.command == "serve":
        from wirewell.runtime.serve import serve as run_server
        return run_server(args.project, port=args.port, phone=args.phone, open_browser=not args.no_open)
    if args.command in ("test", "run", "show"):
        from wirewell.runtime.cli import main as run_main
        return run_main(args)
    try:
        if args.command == "context":
            print(context.render(args.project), end="")
            return 0
        if args.command == "python":
            print(compiled_python(args.sheet), end="")
            return 0
        result = check.run(args.project)
    except ProjectError as err:
        print(f"✗ {err}", file=sys.stderr)
        return 2
    print(to_json(result.findings, result.summary) if args.json else to_text(result.findings, result.summary))
    return 1 if result.findings else 0


if __name__ == "__main__":
    sys.exit(main())
