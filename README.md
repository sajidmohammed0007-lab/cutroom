# Cutroom

**A Python and SQLite video workflow that recovers an approved export after a worker crash.**

The worker saves the MP4, then dies before recording success. Should the next process render again? Cutroom checks the file against the approved preview, records completion if the bytes match and leaves a conflicting file untouched. You can trigger this failure locally and inspect the event history.

[Engineering case study](docs/case-study.md) · [Architecture and state machine](docs/architecture.md) · [Two-crash walkthrough](docs/verification.md#reproduce-both-crashes) · [Test results](docs/verification.md)

![Offline review of the two-second Orbit clip, with the job waiting for an explicit decision](docs/assets/review.png)

## What runs

- **Workflow orchestration** — A unique request key prevents duplicate jobs. SQLite records each state transition and its event together. A local lock protects worker claims and review decisions.
- **Media processing** — Python draws six seconds of synthetic footage. **Analysis is simulated** and always selects seconds 2–4. FFmpeg encodes and trims the video. ffprobe verifies 48 frames at 24 fps over exactly two seconds.
- **Review and recovery** — Approval binds the decision to the preview’s SHA-256 digest. Export checks a staged copy, then renames it. A retry checks the existing result before reporting success.

The demo runs offline on one Linux host. It needs no media downloads, GPU, credentials, model or network service.

## Run a review

Use Python 3.11+ with SQLite, FFmpeg and ffprobe with libx264, drawtext and DejaVu fonts. The [tested combinations](docs/verification.md) cover FFmpeg 6.1 and 7.1. On Ubuntu 24.04 the required packages are `python3`, `ffmpeg` and `fonts-dejavu-core`. There are no third-party Python dependencies.

From a fresh checkout, run these commands. If you already have jobs in `.cutroom/`, use a fresh request key and the job number returned by `submit`.

```sh
python3 -m cutroom submit --sample orbit --key review-01
python3 -m cutroom work 1
python3 -m cutroom status 1 --html
```

```text
Job 1 · awaiting_review · review-01
01  queued           Built-in sample · Orbit
02  processing       Attempt 1 of 3
03  awaiting_review  Simulated selection · 00:02–00:04 · preview.mp4
```

Open `.cutroom/job-1/awaiting_review.html` locally or play `.cutroom/job-1/preview.mp4`. The page is a read-only snapshot. To decline the preview, run `python3 -m cutroom reject 1`. Rejection closes the job. To approve and export, run the following commands.

```sh
python3 -m cutroom approve 1
python3 -m cutroom export 1
python3 -m cutroom status 1 --html
cmp .cutroom/job-1/preview.mp4 .cutroom/job-1/export.mp4
```

Expect `Job 1 · exported · review-01` and a silent `cmp` with exit code 0. The [completed snapshot](docs/assets/exported.png) shows all six events.

## Test failure recovery

Try the [two-crash walkthrough](docs/verification.md#reproduce-both-crashes) before cleanup, or run all 26 tests in temporary workspaces.

```sh
python3 -m unittest discover -s tests -v
```

The suite includes real CPU encodes, concurrent submissions, rejected and altered previews, bounded retries and a process exit between the file rename and database commit. The [compatibility investigation](docs/verification.md#why-counting-frames-was-insufficient) shows how a 48-frame clip could still end early.

After the worker exits, remove only the generated demo history and media from the checkout root if you no longer need them.

```sh
rm -rf -- .cutroom
```

## Scope and authorship

Cutroom assumes a trusted local directory and one worker. It has no authentication, distributed queue or publishing path. Approval records a decision about specific bytes. It cannot establish that someone watched the video.

This is an independent portfolio demonstration. OpenAI Codex assisted with implementation, testing and documentation. All screenshots and footage came from the synthetic example. The [case study](docs/case-study.md) distinguishes the original project evidence from the behaviour you can reproduce here.
