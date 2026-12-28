"""Service tests use small fake preview bytes. Media tests use the actual tools."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cutroom import media, report
from cutroom.workflow import LIMIT, Conflict, Workflow


def tiny_preview(folder):
    path = folder / "preview.mp4"
    path.write_bytes(b"synthetic test fixture")
    return media.fingerprint(path)


class Policies(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.flow = Workflow(tmp.name)
        self.job = self.flow.submit("demo-1", "orbit")
        self.folder = self.flow.folder(self.job)
        self.preview = self.folder / "preview.mp4"
        self.output = self.folder / "export.mp4"
        self.enterContext(patch.object(media, "preview", side_effect=tiny_preview))

    def approve(self):
        self.flow.work(self.job)
        self.flow.decide(self.job, approve=True)

    def state(self):
        return self.flow.status(self.job)["state"]

    def test_only_builtin_sample_and_short_keys(self):
        for key, sample in [
            ("", "orbit"),
            ("x" * 49, "orbit"),
            ("ok", "input.mov"),
            ("<b>", "orbit"),
            ("../", "orbit"),
            ("ok", "../orbit"),
        ]:
            with self.subTest(key=key, sample=sample), self.assertRaises(Conflict):
                self.flow.submit(key, sample)

    def test_concurrent_duplicate_keys_do_not_create_jobs_or_events(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = list(pool.map(lambda _: self.flow.submit("shared", "orbit"), range(6)))
        self.assertEqual(len(set(jobs)), 1)
        self.assertNotEqual(self.job, jobs[0])
        self.assertEqual(len(self.flow.status(jobs[0])["history"]), 1)

    def test_rejection_is_terminal(self):
        self.flow.work(self.job)
        self.flow.decide(self.job, approve=False)
        for operation in (
            lambda: self.flow.work(self.job, export=True),
            lambda: self.flow.decide(self.job, approve=True),
            lambda: self.flow.retry(self.job),
            lambda: self.flow.work(self.job),
        ):
            with self.assertRaises(Conflict):
                operation()
        self.assertEqual(self.state(), "rejected")
        self.assertFalse(self.output.exists())

    def test_cannot_skip_review(self):
        with self.assertRaises(Conflict):
            self.flow.decide(self.job, approve=True)
        with self.assertRaises(Conflict):
            self.flow.work(self.job, export=True)
        self.flow.work(self.job)
        with self.assertRaises(Conflict):
            self.flow.work(self.job, export=True)
        with self.assertRaises(Conflict):
            self.flow.decide(self.job, approve="yes")
        self.assertEqual(self.state(), "awaiting_review")
        self.assertFalse(self.output.exists())

    def test_wrong_id_and_fault_rejected(self):
        with self.assertRaises(Conflict):
            self.flow.work(999)
        with self.assertRaises(Conflict):
            self.flow.work(self.job, fault="after-promote")
        self.assertEqual(self.state(), "queued")

    def test_failed_preview_budget_survives_restart(self):
        for index in range(LIMIT):
            if index:
                self.flow.retry(self.job)
            with self.assertRaises(Conflict):
                self.flow.work(self.job, fault="fail")
            self.assertEqual(self.state(), "failed")
        restarted = Workflow(self.folder.parent)
        with self.assertRaises(Conflict):
            restarted.retry(self.job)
        with self.assertRaises(Conflict):
            restarted.work(self.job)
        self.assertIn("limit reached", report.timeline(restarted.status(self.job)))
        self.assertFalse(self.preview.exists())

    def test_export_failure_retries_without_new_approval_or_preview(self):
        self.approve()
        with self.assertRaises(Conflict):
            self.flow.work(self.job, export=True, fault="fail")
        self.assertFalse(self.output.exists())
        self.flow.retry(self.job)
        self.assertEqual(self.state(), "approved")
        self.flow.work(self.job, export=True)
        row = self.flow.status(self.job)
        self.assertEqual(row["attempts"], 2)
        self.assertEqual(row["state"], "exported")
        self.assertEqual(self.output.read_bytes(), self.preview.read_bytes())

    def test_export_budget_is_separate_and_bounded(self):
        self.approve()
        for n in range(LIMIT):
            if n:
                self.flow.retry(self.job)
            with self.assertRaises(Conflict):
                self.flow.work(self.job, export=True, fault="fail")
        with self.assertRaises(Conflict):
            self.flow.retry(self.job)
        self.assertFalse(self.output.exists())

    def test_changed_preview_cannot_be_approved(self):
        self.flow.work(self.job)
        self.preview.write_bytes(b"replacement")
        with self.assertRaises(Conflict):
            self.flow.decide(self.job, approve=True)
        self.assertEqual(self.state(), "awaiting_review")

    def test_changed_preview_cannot_be_exported_or_shown_as_approved(self):
        self.approve()
        self.preview.write_bytes(b"changed")
        with self.assertRaises(media.MediaError):
            report.snapshot(self.flow.status(self.job), self.folder)
        with self.assertRaises(Conflict):
            self.flow.work(self.job, export=True)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.state(), "failed")

    def test_export_rejects_a_redirected_preview_even_if_bytes_match(self):
        self.approve()
        self.preview.rename(self.folder / "other.mp4")
        self.preview.symlink_to("other.mp4")
        with self.assertRaises(Conflict):
            self.flow.work(self.job, export=True)
        self.assertFalse(self.output.exists())

    def test_result_is_rechecked_on_repeated_export(self):
        self.approve()
        self.flow.work(self.job, export=True)
        self.output.write_bytes(b"unexpected replacement")
        with self.assertRaises(Conflict):
            self.flow.work(self.job, export=True)
        self.assertEqual(self.output.read_bytes(), b"unexpected replacement")

    def test_never_overwrite_a_preexisting_file(self):
        self.approve()
        self.output.write_bytes(b"unknown")
        with self.assertRaises(Conflict):
            self.flow.work(self.job, export=True)
        self.assertEqual(self.output.read_bytes(), b"unknown")

    def test_after_rename_io_error_is_reconciled(self):
        self.approve()
        real = media.promote

        def uncertain(*args):
            real(*args)
            raise OSError("late failure")

        with patch.object(media, "promote", side_effect=uncertain), self.assertRaises(Conflict):
            self.flow.work(self.job, export=True)
        self.assertEqual(self.state(), "exporting")
        self.flow.recover(self.job)
        self.assertEqual(self.state(), "exported")

    def test_recovery_refuses_unknown_bytes(self):
        self.approve()
        with (
            patch.object(media, "deliver", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.flow.work(self.job, export=True)
        self.output.write_bytes(b"foreign")
        with self.assertRaises(Conflict):
            self.flow.recover(self.job)
        self.assertEqual(self.state(), "exporting")
        self.assertEqual(self.output.read_bytes(), b"foreign")

    def test_recover_before_rename_requires_retry(self):
        self.approve()
        with (
            patch.object(media, "deliver", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.flow.work(self.job, export=True)
        self.flow.recover(self.job)
        self.assertEqual(self.state(), "failed")
        self.flow.retry(self.job)
        self.assertEqual(self.state(), "approved")

    def test_busy_worker_cannot_be_recovered_or_double_claimed(self):
        other = Workflow(self.folder.parent)
        with self.flow.worker():
            for operation in (other.work, other.recover):
                with self.assertRaisesRegex(Conflict, "busy"):
                    operation(self.job)
        self.assertEqual(self.state(), "queued")

    def test_failed_event_write_rolls_back_job_transition(self):
        with (
            patch.object(self.flow, "_record", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.flow.work(self.job)
        self.assertEqual(self.state(), "queued")
        self.assertEqual(len(self.flow.status(self.job)["history"]), 1)
