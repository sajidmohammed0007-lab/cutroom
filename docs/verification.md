# Verification record

[Quick start](../README.md) · [State machine](architecture.md#state-transitions) · [Case study](case-study.md)

## Local evidence · 28 December 2026

The same suite passed on two Linux media toolchains. Each isolated run used CPython 3.12.16, SQLite 3.55.0, one synchronous worker, CPU encoding, temporary storage and locally generated input. Network access, credentials and GPU devices were unavailable to the test process.

| FFmpeg and ffprobe build | Original suite at `c99db4f` | Corrected suite | Failed / skipped after fix |
| --- | ---: | ---: | ---: |
| Ubuntu 6.1.1 | 22/22 | 26/26 | 0 / 0 |
| Debian 7.1.6 | 19/22 | 26/26 | 0 / 0 |

Run `python3 -m unittest discover -s tests -v` from the checkout root. The [media tests](../tests/test_media.py) use real subprocesses for encoding, probing and worker exits. Four focused tests vary one probe field at a time. The [workflow tests](../tests/test_workflow.py) use small fake preview files to isolate state transitions and storage failures.

## Why counting frames was insufficient

On 7.1.6 the original filter produced all 48 frames. Its nominal rate was correct, but the track covered only 47 frame intervals. Three CLI tests failed when the worker refused the preview. The original GitHub job exercised only the 6.1 series.

| Preview on 7.1.6 | Frames | Nominal rate | Average rate | Track ticks at 1/12288 s | Container duration |
| --- | ---: | ---: | ---: | ---: | ---: |
| Trim and reset timestamps | 48 | 24/1 | 1152/47 | 24064 | 1.958333 s |
| Also apply `fps=24` | 48 | 24/1 | 24/1 | 24576 | 2.000000 s |

Applying the [fps filter](https://ffmpeg.org/ffmpeg-filters.html#fps-1) after resetting timestamps makes the output cadence explicit. With that change alone, the original 22 tests passed on 7.1.6. The [validator](../cutroom/media.py) retains the one-frame container tolerance and also checks average rate and exact track duration using integer ticks and a rational time base. The real-media tests require the precise expected track and container durations for this fixture.

## Media evidence

Python draws the Orbit fixture and feeds frames into FFmpeg. FFmpeg encodes six seconds of H.264, trims the chosen interval, encodes the preview and extracts a PNG. Only the choice of interval is simulated. The final export copies the approved bytes. The source is temporary.

| ffprobe result | Input | Preview | Final |
| --- | ---: | ---: | ---: |
| Duration | 6.000 s | 2.000 s | 2.000 s |
| Decoded frames | 144 | 48 | 48 |
| Dimensions | 360 × 640 | 360 × 640 | 360 × 640 |
| Frame rate | 24 fps | 24 fps | 24 fps |
| Audio streams | 0 | 0 | 0 |

The [review snapshot](assets/review.png), [first preview frame](assets/orbit.png) and completed view below come from the synthetic Orbit job. The browser check uses local HTML and Chromium at 1,120 and 390 CSS pixels. These are desktop viewport checks. Physical devices and production throughput remain untested.

![Six recorded events and the approved Orbit export](assets/exported.png)

## Reproduce both crashes

After finishing job 1 in the [quick start](../README.md), before cleanup, run these commands from the same directory. Use a disposable sample. Each command marked with exit 75 deliberately terminates its own worker. Run those lines individually in a shell without automatic exit on error.

```sh
python3 -m cutroom submit --sample orbit --key recovery-02
# Expected exit 75 after the processing claim
python3 -m cutroom work 2 --fault after-claim
python3 -m cutroom status 2
python3 -m cutroom recover 2
python3 -m cutroom retry 2
python3 -m cutroom work 2
python3 -m cutroom status 2 --html
```

The timeline should show an interrupted attempt followed by a second attempt and a fresh review decision point. Inspect the preview. If you approve it, continue.

```sh
python3 -m cutroom approve 2
# Expected exit 75 after the final rename
python3 -m cutroom export 2 --fault after-promote
python3 -m cutroom status 2
python3 -m cutroom recover 2
python3 -m cutroom export 2
cmp .cutroom/job-2/preview.mp4 .cutroom/job-2/export.mp4
ffprobe -v error -threads 1 -count_frames -show_entries stream=codec_type,width,height,nb_read_frames,r_frame_rate,avg_frame_rate,duration,time_base,duration_ts:format=duration -of json .cutroom/job-2/export.mp4
```

The recovery event reads `Recovered matching export without rewriting`. The automated test also compares the file's inode and nanosecond modification time across recovery and a repeat export. It finds exactly one final MP4.

## Other checks

| Scenario | Observed result |
| --- | --- |
| Concurrent submissions with one key | Six requests returned one job and one initial event |
| Early export or rejected preview | Refused with no final file |
| Preview replaced after approval | Copy refused and no file promoted |
| Injected worker error with `--fault fail` | Failure reason recorded, maximum three attempts per phase |
| Existing foreign file or mismatched recovery | Preserved for investigation |
| Second worker or recovery during a claim | Refused while the first held the lock |
| Event write failure | State change rolled back |

## Continuous integration

The [CI matrix](../.github/workflows/tests.yml) installs distribution tools in two separate, digest-pinned Linux containers on GitHub-hosted runners. Each job checks the actual FFmpeg and ffprobe series, prints the Python version and runs the full suite. Repository access is read-only. Checkout is pinned by commit and does not persist credentials.

Distribution updates may change patch versions. The test compares preview and export bytes within a job. It permits encoders on different machines to produce different files. The table above reports local results. Each hosted run records its own versions and test results.
