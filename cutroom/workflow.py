"""A local state machine with explicit human decisions and restart recovery."""

import fcntl
import os
import re
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from pathlib import Path

from . import media

LIMIT = 3
PHASES = {"processing": "queued", "exporting": "approved"}
SAMPLE = "orbit"


class Conflict(Exception):
    """The requested change would violate the workflow."""


class Workflow:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs(
                    id INTEGER PRIMARY KEY,
                    request_key TEXT NOT NULL UNIQUE,
                    sample TEXT NOT NULL,
                    state TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    resume_at TEXT,
                    digest TEXT
                );
                CREATE TABLE IF NOT EXISTS events(
                    seq INTEGER PRIMARY KEY,
                    job INTEGER NOT NULL REFERENCES jobs(id),
                    state TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
            """)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.root / "history.sqlite")) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db

    @contextmanager
    def worker(self):
        # The OS releases the lock even if this process never runs a finally block.
        with (self.root / "worker.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise Conflict("Another worker is busy") from error
            yield

    def submit(self, key, sample):
        if sample != SAMPLE or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", key):
            raise Conflict("Use sample orbit and a short key made of letters, numbers, - or _")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            found = db.execute("SELECT id FROM jobs WHERE request_key=?", (key,)).fetchone()
            if found:
                return found["id"]
            job = db.execute(
                "INSERT INTO jobs(request_key,sample,state) VALUES (?,?,'queued')", (key, sample)
            ).lastrowid
            self._record(db, job, "queued", "Built-in sample · Orbit")
            return job

    @staticmethod
    def _record(db, job, state, detail):
        db.execute("INSERT INTO events(job,state,detail) VALUES (?,?,?)", (job, state, detail))

    @staticmethod
    def _read(db, job):
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
        if row is None:
            raise Conflict("Unknown job")
        return dict(row)

    def status(self, job):
        with self.connection() as db:
            db.execute("BEGIN")
            row = self._read(db, job)
            row["history"] = [
                dict(e)
                for e in db.execute(
                    "SELECT state,detail FROM events WHERE job=? ORDER BY seq", (job,)
                )
            ]
            return row

    def folder(self, job):
        return self.root / f"job-{int(job)}"

    def _change(self, job, expected, state, detail, **values):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = self._read(db, job)
            if row["state"] != expected:
                raise Conflict(f"Expected {expected}, found {row['state']}")
            row.update(values)
            db.execute(
                """UPDATE jobs SET state=?,attempts=?,resume_at=?,digest=?
                          WHERE id=?""",
                (state, row["attempts"], row["resume_at"], row["digest"], job),
            )
            self._record(db, job, state, detail)

    def decide(self, job, *, approve):
        if type(approve) is not bool:
            raise Conflict("Review requires an explicit decision")
        with self.worker():
            row = self.status(job)
            if row["state"] != "awaiting_review":
                raise Conflict("Only a preview awaiting review can be decided")
            if approve:
                if media.fingerprint(self.folder(job) / "preview.mp4") != row["digest"]:
                    raise Conflict("Preview changed before approval")
                self._change(
                    job, "awaiting_review", "approved", "Reviewer accepted this preview", attempts=0
                )
            else:
                self._change(job, "awaiting_review", "rejected", "Reviewer declined this preview")

    def retry(self, job):
        with self.worker():
            row = self.status(job)
            if row["state"] != "failed":
                raise Conflict("Only a failed attempt can be retried")
            if row["attempts"] >= LIMIT:
                raise Conflict("Attempt limit reached")
            self._change(job, "failed", row["resume_at"], "Retry requested", resume_at=None)

    def _fail(self, job, phase, attempt, message):
        outcome = "limit reached" if attempt >= LIMIT else "retry available"
        self._change(job, phase, "failed", f"{message} · {outcome}", resume_at=PHASES[phase])

    def _check_final(self, row):
        if media.fingerprint(self.folder(row["id"]) / "export.mp4") != row["digest"]:
            raise Conflict("Existing export does not match approval. Left untouched")

    def recover(self, job):
        with self.worker():
            row = self.status(job)
            phase = row["state"]
            if phase not in PHASES:
                raise Conflict("No interrupted attempt to recover")
            final = self.folder(job) / "export.mp4"
            if phase == "exporting" and (final.exists() or final.is_symlink()):
                self._check_final(row)
                self._change(job, phase, "exported", "Recovered matching export without rewriting")
            else:
                self._fail(job, phase, row["attempts"], "Worker interrupted")

    def work(self, job, *, export=False, fault=None):
        phase = "exporting" if export else "processing"
        if fault not in (None, "fail", "after-promote" if export else "after-claim"):
            raise Conflict("Unknown fault for this worker phase")
        with self.worker():
            row = self.status(job)
            if export and row["state"] == "exported":
                self._check_final(row)
                return
            attempt = row["attempts"] + 1
            self._change(
                job, PHASES[phase], phase, f"Attempt {attempt} of {LIMIT}", attempts=attempt
            )
            if fault == "after-claim":
                os._exit(75)  # Simulate process loss after the durable claim.
            folder = self.folder(job)
            try:
                folder.mkdir(exist_ok=True)
                if fault == "fail":
                    raise media.MediaError("Simulated worker failure")
                if export:
                    media.deliver(folder, row["digest"])
                else:
                    digest = media.preview(folder)
            except (OSError, media.MediaError, subprocess.SubprocessError) as error:
                if export and isinstance(error, OSError) and (folder / "export.mp4").exists():
                    raise Conflict("Export outcome uncertain. Run recover") from error
                message = (
                    str(error) if isinstance(error, media.MediaError) else type(error).__name__
                )
                self._fail(job, phase, attempt, message)
                raise Conflict(message) from error
            if fault == "after-promote":
                os._exit(75)  # File durable, database completion deliberately missing.
            if export:
                self._change(job, phase, "exported", "Approved bytes saved · export.mp4")
            else:
                self._change(
                    job,
                    phase,
                    "awaiting_review",
                    "Simulated selection · 00:02–00:04 · preview.mp4",
                    digest=digest,
                )
