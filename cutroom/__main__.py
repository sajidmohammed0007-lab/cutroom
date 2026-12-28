"""Command line entry point. All policy lives in Workflow."""

import argparse
import sqlite3
import sys
from pathlib import Path

from . import media, report
from .workflow import Conflict, Workflow


def main():
    cli = argparse.ArgumentParser(
        prog="python3 -m cutroom",
        description="A local video review queue with simulated selection.",
    )
    sub = cli.add_subparsers(dest="command", required=True)
    submit = sub.add_parser("submit", help="Create or find one sample job")
    submit.add_argument("--key", required=True)
    submit.add_argument("--sample", required=True, choices=["orbit"])
    for action in ("work", "status", "approve", "reject", "export", "retry", "recover"):
        parser = sub.add_parser(action)
        parser.add_argument("job", type=int)
        if action == "status":
            parser.add_argument("--html", action="store_true", help="Save an offline snapshot")
        if action in ("work", "export"):
            stop = "after-promote" if action == "export" else "after-claim"
            parser.add_argument("--fault", choices=["fail", stop], help="Simulate a worker fault")
    args = cli.parse_args()
    action = args.command
    try:
        flow = Workflow(Path(".cutroom"))
        if action == "submit":
            job = flow.submit(args.key, args.sample)
        else:
            job = args.job
            if action in ("work", "export"):
                flow.work(job, export=action == "export", fault=args.fault)
            elif action in ("approve", "reject"):
                flow.decide(job, approve=action == "approve")
            elif action == "retry":
                flow.retry(job)
            elif action == "recover":
                flow.recover(job)
        row = flow.status(job)
        print(report.timeline(row))
        if action == "status" and args.html:
            print(report.snapshot(row, flow.folder(job)))
    except (OSError, sqlite3.Error, Conflict, media.MediaError, OverflowError) as exc:
        print(f"cutroom: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
