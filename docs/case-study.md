# Recovering a video export after the worker dies

[Run Cutroom](../README.md) · [State machine](architecture.md#state-transitions) · [Reproduce both crashes](verification.md#reproduce-both-crashes)

A reviewer accepts a cut. The worker writes the MP4 and exits before updating the job. The operator sees “exporting” beside a finished file. Starting over risks a duplicate. Marking the job complete risks delivering a different version. What evidence would make either decision safe?

## Original project · Clip Studio

Clip Studio is a self-hosted media workflow. A long recording can take several stages to turn into a download. A retry should preserve useful work and leave the operator in control of the final selection.

```mermaid
flowchart LR
    Input["Upload"] --> Preparation["Transcribe"]
    Preparation --> Analysis["Analyse"]
    Analysis --> Review["Review cuts"]
    Review -->|operator action| Batch["Export batch"]
    Analysis <-->|reuse| Cache[("Checkpoints")]
```

The manual path records a job in SQLite and checks for queued or running work on the same project. Preparation hands the job to analysis in a transaction. Analysis saves completed sections and can reuse them when the transcript and plan still match. On restart, queued jobs survive. An interrupted running job normally needs operator attention.

A historical test retained two analysis sections after interruption. The retry made exactly two fewer requests to the test double. A separate test checked that a missing input left the previous archive intact. These findings come from source and historical test evidence reviewed on 28 December 2026. No live job was interrupted for this study.

The operator selects cuts and requests an export. The worker builds the archive in a temporary location and replaces the download when complete. A fresh request can still create a new batch. That gap between completing a file and completing a job motivated the smaller experiment below.

## Independent demonstration · Cutroom

Cutroom makes that gap reproducible on a laptop. Python draws six seconds of test footage. A simulated analyser always selects the middle two seconds. FFmpeg creates a real preview and ffprobe checks its timing. The operator can approve or reject the exact file.

### One decision, one version

Rendering again after approval could produce a higher-resolution master, but it would also create bytes the reviewer never saw. Here the preview already meets the delivery specification. Cutroom records its fingerprint, checks it again at approval and verifies a staged copy before renaming it into place.

SQLite commits each state change with its event. A filesystem rename sits outside that transaction. Recovery therefore depends on what survived.

| Evidence after interruption during export | Decision |
| --- | --- |
| No final file | Record failure and allow a bounded retry from the approved state |
| File matches the approved digest | Record completion without rewriting the file |
| File differs | Stop and preserve the evidence for inspection |

### Testing the boundary

On 28 December 2026 a [CLI test](../tests/test_media.py) terminated the worker after the rename. A fresh process recovered the export. Repeating export left one file with the same inode and modification time. A separate [compatibility test](verification.md#why-counting-frames-was-insufficient) exposed a timing error despite a correct frame count. Both FFmpeg series now produce the intended two seconds.

The guarantee depends on a trusted directory and a single cooperating worker. Multiple hosts would need a claim that expires and a version check to prevent the old worker from committing after reassignment. That extension remains a proposal.

OpenAI Codex helped implement, test and document this independent demonstration. It uses synthetic media and performs no model inference.
