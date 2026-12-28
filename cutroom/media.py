"""The only external programs used are local FFmpeg and ffprobe."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .pattern import FPS, HEIGHT, SECONDS, WIDTH, frames


class MediaError(Exception):
    pass


@dataclass(frozen=True)
class Segment:
    start: int
    seconds: int


def simulate_analysis():
    """The fixture always proposes the middle third. No model runs."""
    return Segment(start=2, seconds=2)


def fingerprint(path):
    if path.is_symlink() or not path.is_file():
        raise MediaError("Expected a regular media file")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect(path, seconds):
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-count_frames",
            "-threads",
            "1",
            "-show_entries",
            "stream=codec_type,width,height,nb_read_frames,r_frame_rate,avg_frame_rate,"
            "time_base,duration_ts:format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise MediaError("Could not probe the video")
    try:
        data = json.loads(result.stdout)
        (stream,) = data["streams"]
        # Count the entire track, including the last frame's display interval.
        track_seconds = Fraction(stream["time_base"]) * stream["duration_ts"]
        container_seconds = Fraction(data["format"]["duration"])
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as error:
        raise MediaError("Missing or invalid video stream metadata") from error
    if (
        stream.get("codec_type") != "video"
        or stream.get("width") != WIDTH
        or stream.get("height") != HEIGHT
        or stream.get("nb_read_frames") != str(seconds * FPS)
        or stream.get("r_frame_rate") != f"{FPS}/1"
        or stream.get("avg_frame_rate") != f"{FPS}/1"
        or track_seconds != seconds
        or abs(container_seconds - seconds) > Fraction(1, FPS)
    ):
        raise MediaError("Video did not meet the silent portrait fixture contract")
    return data


def encode(inputs, target, *, filters, raw=False):
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-filter_threads",
        "1",
        "-threads",
        "1",
        *inputs,
        "-vf",
        filters,
        "-an",
        "-map_metadata",
        "-1",
        "-c:v",
        "libx264",
        "-threads",
        "1",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "16",
        "-preset",
        "veryfast",
        "-movflags",
        "+faststart",
        str(target),
    ]
    # Keep stderr out of the input pipe and off the status timeline.
    with (
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(
            command, stdin=subprocess.PIPE if raw else subprocess.DEVNULL, stderr=errors
        ) as proc,
    ):
        try:
            if raw:
                with proc.stdin:
                    for picture in frames():
                        proc.stdin.write(picture)
            if proc.wait(timeout=45):
                raise MediaError("Encoding failed. Check FFmpeg, libx264 and drawtext")
        except BrokenPipeError as error:
            raise MediaError("Encoder stopped. Check FFmpeg, libx264 and drawtext") from error
        finally:
            if proc.poll() is None:
                proc.kill()


def generate(path):
    labels = (
        "drawtext=font='DejaVu Sans Bold':text=ORBIT:fontsize=19:x=22:y=25:fontcolor=white,"
        "drawtext=font='DejaVu Sans Mono':text='STUDY  01':fontsize=12:x=w-tw-22:y=29:fontcolor=0x82f8d3,"
        "drawtext=font='DejaVu Sans Mono':text='FRAME  %{n}':fontsize=12:x=22:y=603:fontcolor=white,"
        "drawtext=font='DejaVu Sans Mono':text='24 FPS':fontsize=12:x=w-tw-22:y=603:fontcolor=white"
    )
    encode(
        [
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgb24",
            "-video_size",
            f"{WIDTH}x{HEIGHT}",
            "-framerate",
            str(FPS),
            "-i",
            "pipe:0",
        ],
        path,
        filters=labels,
        raw=True,
    )
    inspect(path, SECONDS)


def promote(staged, final):
    with staged.open("rb") as stream:
        os.fsync(stream.fileno())
    os.replace(staged, final)
    directory = os.open(final.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def preview(folder):
    segment = simulate_analysis()
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        source = Path(temp) / "sample.mp4"
        staged = Path(temp) / "preview.mp4"
        generate(source)
        encode(
            ["-i", str(source)],
            staged,
            filters=f"trim=start={segment.start}:duration={segment.seconds},setpts=PTS-STARTPTS,fps={FPS}",
        )
        inspect(staged, segment.seconds)
        poster = Path(temp) / "poster.png"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-filter_threads",
                "1",
                "-threads",
                "1",
                "-i",
                str(staged),
                "-frames:v",
                "1",
                "-map_metadata",
                "-1",
                "-bitexact",
                "-threads",
                "1",
                str(poster),
            ],
            check=True,
            timeout=30,
        )
        promote(poster, folder / "poster.png")
        digest = fingerprint(staged)
        promote(staged, folder / "preview.mp4")
        return digest


def deliver(folder, approved):
    final = folder / "export.mp4"
    if final.exists() or final.is_symlink():
        raise MediaError("Export destination occupied. Inspect it before retrying")
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        staged = Path(temp) / "output.mp4"
        preview_path = folder / "preview.mp4"
        if preview_path.is_symlink() or not preview_path.is_file():
            raise MediaError("Expected a regular preview file")
        shutil.copyfile(preview_path, staged)
        if fingerprint(staged) != approved:
            raise MediaError("Preview changed after approval")
        promote(staged, final)
