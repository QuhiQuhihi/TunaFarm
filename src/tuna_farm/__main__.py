"""CLI for the OpenBB connector, offline research and case collection."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

from . import fund_monitor, history_commands, rebalance_store, research_desk
from .analysis import identity
from .journal import record, records
from .report import render_case
from .workspace import calculate, launch, load, save


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m tuna_farm")
    commands = parser.add_subparsers(dest="action", required=True)
    history_commands.configure(commands)
    fund_monitor.configure(commands)
    rebalance_store.configure(commands)
    research_desk.configure(commands)
    backend = commands.add_parser("finos", aliases=["openbb"], help="serve Tuna Farm ETF in FINOS Workspace")
    backend.add_argument("inputs", type=Path, nargs="*")
    backend.add_argument("--demo", action="store_true", help="use only bundled synthetic examples")
    backend.add_argument("--open", action="store_true", help="open the Workspace Apps page")
    backend.add_argument("--out", type=Path, help="directory for run reports and journal")
    backend.add_argument("--db", type=Path, help="existing journal to continue")
    backend.add_argument("--sessions", type=Path, help="approved Trading-R1 inbox with manager subdirectories")
    backend.add_argument("--lab-source", type=Path, action="append", default=[],
                         help="approved local study JSON for the FINOS idea form (repeatable)")
    backend.add_argument("--port", type=int, help="FINOS demo 7791, other connections 7789")
    backend.add_argument("--origin", default="http://localhost:3000", help="allowed Workspace origin")
    app = commands.add_parser("app", help="open the local passive and active ETF workspace")
    app.add_argument("inputs", type=Path, nargs="+")
    app.add_argument("--out", type=Path, default=Path("runs/desk"))
    app.add_argument("--db", type=Path)
    app.add_argument("--port", type=int, default=0)
    app.add_argument("--open", action="store_true", help="launch in your browser")
    app.add_argument("--export", type=Path, help="export standalone HTML and exit")
    run = commands.add_parser("analyze", help="calculate a dated case and write a research draft")
    run.add_argument("input", type=Path)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--db", type=Path, help="also index this run in a local journal")
    add = commands.add_parser("record", help="add one resource, note or review")
    add.add_argument("input", type=Path)
    show = commands.add_parser("list", help="inspect the local journal")
    show.add_argument("--kind", choices=("run", "resource", "note", "review"))
    show.add_argument("--case-id")
    show.add_argument("--fund-id")
    show.add_argument("--data-kind", choices=("synthetic", "historical", "live"))
    show.add_argument("--owner")
    case = commands.add_parser("case", help="combine run highlights, notes and reviews into Markdown")
    case.add_argument("case_id")
    case.add_argument("--reports", type=Path, required=True)
    case.add_argument("--out", type=Path, required=True)
    for command in (add, show, case):
        command.add_argument("--db", type=Path, required=True)
    lab = commands.add_parser("lab", help="register an index experiment or append a decision")
    lab.add_argument("input", type=Path)
    log = commands.add_parser("lab-log", help="inspect the research ledger as JSON")
    log.add_argument("--experiment-id")
    log.add_argument("--events", action="store_true", help="show raw audit events in recording order")
    watch = commands.add_parser("lab-watch", help="consume approved, dated paper portfolio inputs")
    watch.add_argument("inbox", type=Path)
    watch.add_argument("--interval", type=int, default=0, help="poll seconds, 0 for a single pass")
    sample = commands.add_parser("lab-demo", help="load synthetic index research and paper portfolios")
    for command in (lab, log, watch, sample):
        command.add_argument("--db", type=Path, required=True)
        if command != sample:
            command.add_argument("--data-kind", choices=("synthetic", "historical", "live"), required=True)
        if command in (lab, watch):
            command.add_argument("--owner", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "research":
            return research_desk.command(args)
        if args.action == "rebalance":
            return rebalance_store.command(args)
        if args.action == "funds":
            return fund_monitor.command(args)
        if args.action == "history":
            return history_commands.command(args)
        if args.action.startswith("lab"):
            from .lab_commands import command
            return command(args)
        if args.action in ("finos", "openbb"):
            from .openbb import launch as serve_workspace
            if args.port is None:
                args.port = 7791 if args.demo and args.action == "finos" else 7789
            return serve_workspace(args)
        if args.action == "app":
            return launch(args)
        if args.action in ("list", "case") and not args.db.is_file():
            raise ValueError("journal does not exist")
        if args.action == "case":
            history = records(args.db, case_id=identity(args.case_id))
            reports = {}
            for run in history:
                if run["kind"] != "run":
                    continue
                path = args.reports / identity(run["id"]) / "result.json"
                result = load(path.read_text(encoding="utf-8"))
                if (result["run_id"] != run["id"] or result["case_id"] != args.case_id
                        or result["input_sha256"] != run["input_sha256"]
                        or result["version"] != run["version"]):
                    raise ValueError("report and journal run differ")
                reports[run["id"]] = result
            save(args.out, render_case(history, records(args.db, kind="resource"), reports))
            print(args.out)
            return 0
        if args.action == "list":
            items = records(args.db, kind=args.kind, case_id=args.case_id, owner=args.owner,
                            fund_id=args.fund_id, data_kind=args.data_kind)
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return 0
        data = load(args.input.read_text(encoding="utf-8-sig"))
        if args.action == "record":
            print("Added" if record(args.db, data) else "Already recorded")
            return 0
        result = calculate(data, args.out, args.db)
        print(args.out / result["run_id"] / "review.md")
        if result["checks_failed"]:
            print("Withheld sections:", ", ".join(result["checks_failed"]), file=sys.stderr)
            return 2
        print(f"Pending review. Warnings: {len(result['warnings'])}")
        return 0
    except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error, ArithmeticError) as exc:
        print(f"Cannot complete: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
