"""Real CPU encodes and separate CLI processes, including abrupt process exits."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cutroom import media

ROOT = Path(__file__).resolve().parents[1]


class PreviewTiming(unittest.TestCase):
    """Change one ffprobe field at a time while keeping all 48 frames."""

    def check_rejected(self, *, container="2.000000", **changes):
        stream = {
            "codec_type": "video",
            "width": 360,
            "height": 640,
            "nb_read_frames": "48",
            "r_frame_rate": "24/1",
            "avg_frame_rate": "24/1",
            "time_base": "1/12288",
            "duration_ts": 24576,
            **changes,
        }
        metadata = {"streams": [stream], "format": {"duration": container}}
        with patch.object(media.subprocess, "run") as probe:
            probe.return_value.returncode = 0
            probe.return_value.stdout = json.dumps(metadata)
            with self.assertRaises(media.MediaError):
                media.inspect(Path("preview.mp4"), 2)

    def test_nominal_rate_does_not_hide_wrong_average(self):
        self.check_rejected(avg_frame_rate="1152/47")

    def test_container_does_not_hide_short_track(self):
        self.check_rejected(duration_ts=24064)

    def test_track_does_not_hide_short_container(self):
        self.check_rejected(container="1.958333")

    def test_invalid_time_base_is_a_media_error(self):
        self.check_rejected(time_base="1/0")


class EndToEnd(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)
        self.folder = self.cwd / ".cutroom" / "job-1"

    def cli(self, *args, code=0):
        proc = subprocess.run(
            [sys.executable, "-m", "cutroom", *args],
            cwd=self.cwd,
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, code, proc.stderr)
        return proc.stdout if code == 0 else proc.stderr

    def submit(self):
        return self.cli("submit", "--sample", "orbit", "--key", "smoke")

    def probe(self, path, seconds):
        result = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-threads",
                "1",
                "-count_frames",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path),
            ]
        )
        data = json.loads(result)
        self.assertEqual([s["codec_type"] for s in data["streams"]], ["video"])
        stream = data["streams"][0]
        self.assertEqual((stream["width"], stream["height"]), (360, 640))
        self.assertEqual(stream["r_frame_rate"], "24/1")
        self.assertEqual(stream["avg_frame_rate"], "24/1")
        self.assertEqual(float(stream["duration"]), seconds)
        self.assertEqual(float(data["format"]["duration"]), seconds)
        self.assertEqual(int(stream["nb_read_frames"]), seconds * 24)
        self.assertAlmostEqual(float(data["format"]["duration"]), seconds, delta=1 / 24)

    def test_source_contract(self):
        source = self.cwd / "source.mp4"
        media.generate(source)
        self.probe(source, 6)

    def test_clean_run_duplicate_and_no_early_export(self):
        first = self.submit()
        self.assertEqual(first, self.submit())
        self.cli("work", "1")
        self.probe(self.folder / "preview.mp4", 2)
        self.assertIn("awaiting_review", self.cli("export", "1", code=1))
        self.assertFalse((self.folder / "export.mp4").exists())
        self.cli("status", "1", "--html")
        snapshot = (self.folder / "awaiting_review.html").read_text(encoding="utf-8")
        self.assertIn("Simulated selection", snapshot)
        self.assertNotIn("export.mp4", snapshot)
        self.cli("approve", "1")
        complete = self.cli("export", "1")
        self.assertEqual(complete, self.submit())
        self.assertEqual(complete, self.cli("export", "1"))
        self.probe(self.folder / "export.mp4", 2)
        self.assertEqual(
            (self.folder / "preview.mp4").read_bytes(), (self.folder / "export.mp4").read_bytes()
        )

    def test_worker_restart_and_exactly_one_export_on_retry(self):
        self.submit()
        self.cli("work", "1", "--fault", "after-claim", code=75)
        self.assertIn("processing", self.cli("status", "1"))
        self.assertIn("Worker interrupted", self.cli("recover", "1"))
        self.cli("retry", "1")
        self.assertIn("Attempt 2 of 3", self.cli("work", "1"))
        self.cli("approve", "1")
        self.cli("export", "1", "--fault", "after-promote", code=75)
        target = self.folder / "export.mp4"
        before = target.stat()
        self.assertIn("Recovered matching export", self.cli("recover", "1"))
        self.cli("export", "1")
        self.assertEqual(
            (before.st_ino, before.st_mtime_ns), (target.stat().st_ino, target.stat().st_mtime_ns)
        )
        self.assertEqual(list(self.cwd.rglob("export*.mp4")), [target])
        self.assertEqual(
            sorted(p.name for p in self.folder.iterdir()),
            ["export.mp4", "poster.png", "preview.mp4"],
        )
        self.probe(target, 2)

    def test_rejection_using_cli(self):
        self.submit()
        self.cli("work", "1")
        self.cli("reject", "1")
        self.assertIn("rejected", self.cli("export", "1", code=1))
        self.assertFalse((self.folder / "export.mp4").exists())
