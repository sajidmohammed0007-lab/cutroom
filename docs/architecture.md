# Cutroom architecture

[Overview](../README.md) · [Case study](case-study.md) · [Verification](verification.md)

Cutroom has two kinds of durable evidence. SQLite records what the operator decided. The file system holds the bytes that decision covered. The worker checks both before reporting success.

## Component boundaries

```mermaid
flowchart TD
    CLI["CLI · one command at a time"] --> Service["Workflow service"]
    Service <-->|events and decisions| DB[("SQLite")]
    Service -->|exclusive lock| Worker["Single CPU worker"]
    Service -->|status| View["Offline HTML snapshot"]
    Worker -->|generate and trim| Render["Orbit frames → FFmpeg → ffprobe"]
    Render --> Preview["Preview and poster"]
    Worker -->|after approval| Copy["Copy and check digest"]
    Preview --> Copy
    Copy -->|atomic rename| Final["Local MP4"]
    classDef media fill:#dcf6ec,stroke:#168270,color:#0f4b44
    class Preview,Final media
```

The CLI runs one command and exits. A worker is a synchronous invocation of the same program. There is no daemon, background polling, hosted model or HTTP listener. The reviewer chooses a job by its numeric ID. A repeated request key identifies the same job even after rejection or completion.

## State transitions

```mermaid
stateDiagram-v2
    [*] --> queued : submit
    queued --> processing : work
    processing --> awaiting_review : verified preview
    awaiting_review --> rejected : reject
    rejected --> [*]
    awaiting_review --> approved : approve matching bytes
    approved --> exporting : export
    exporting --> exported : commit or recover matching file
    exported --> [*]
    processing --> failed : error or recover interrupted work
    exporting --> failed : error or recover missing file
    failed --> queued : retry preview within budget
    failed --> approved : retry previously approved export within budget
```

The retry destination is recorded by the service. A caller cannot choose it. Each phase has three attempts including the first. Only a successful human decision starts the export budget. A failed preview can never take the recovery path to approved.

## What survives a crash

| Interruption | Durable evidence | Next command |
| --- | --- | --- |
| Before the claim commits | Previous state and timeline | Repeat the command |
| During preview processing | Processing claim, possibly leftover temporary files | `recover`, then `retry` and `work` |
| After writing a preview, before the review transaction commits | Processing claim, possibly a complete preview | Recover and retry processing. A file alone cannot advance the job |
| After the preview transaction commits | Preview digest and `awaiting_review` event | Watch the preview, then approve or reject |
| After approval commits | Approved event bound to the preview digest | Start export |
| During export before rename | Exporting claim, no final file | `recover`, then `retry` and `export` |
| After rename before the database update | Exporting claim and final file | `recover` adopts only matching bytes |
| After success | Exported event and final file | Repeated `export` checks the file without rewriting it |

Recovery requires a matching SHA-256 digest for the file at the final path. A mismatching file stops reconciliation. Preserve the directory for investigation. Nothing attempts an automatic repair of altered media.

## Why the order matters

1. A short SQLite write transaction checks the expected state and records the transition and event together. A unique key and a serialised submission transaction absorb duplicate requests.
2. A local advisory file lock excludes a second worker or decision during a claim. A crash releases the lock. The database stays readable while FFmpeg runs.
3. The worker builds temporary media inside the job directory. It counts decoded frames, checks nominal and average rates, measures the track in time-base units and checks the container duration. One transaction saves the preview’s SHA-256 fingerprint on the job and appends the `awaiting_review` event. Approval checks the same file again.
4. Export copies the preview into a temporary file, checks the copy, flushes it, atomically replaces the destination and flushes the containing directory. Only then does it commit success. The final file has a fixed name within the job.
5. The HTML report reads a snapshot of the event stream. Decision commands still go through the service. Refresh the report with `status --html` after a transition.

This design assumes a trusted local directory and workers that honour the same lock. It does not coordinate multiple hosts, guarantee recovery from storage loss or protect against an attacker with database write access. Interrupting the process can leave staging directories. The worker never searches them for an export.

## Code map

| Responsibility | Implementation |
| --- | --- |
| Commands and exit codes | [CLI](../cutroom/__main__.py) |
| Claims, review decisions and recovery | [Workflow](../cutroom/workflow.py) |
| Procedural fixture and moving geometry | [Pattern](../cutroom/pattern.py) |
| Encoding, probing and atomic file completion | [Media](../cutroom/media.py) |
| Event timeline and presentation | [Report](../cutroom/report.py) · [Template](../cutroom/review.html) |
