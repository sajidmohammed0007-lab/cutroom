"""Two views of the same durable event stream."""

from html import escape
from pathlib import Path
from string import Template

from . import media


def timeline(row):
    lines = [f"Job {row['id']} · {row['state']} · {row['request_key']}"]
    for index, event in enumerate(row["history"], 1):
        lines.append(f"{index:02}  {event['state']:<16} {event['detail']}")
    return "\n".join(lines)


def snapshot(row, folder):
    folder.mkdir(exist_ok=True)
    state = row["state"]

    def title(name):
        return escape(name.replace("_", " ").capitalize())

    events = "".join(
        f"<li><b>{title(e['state'])}</b><span>{escape(e['detail'])}</span></li>"
        for e in row["history"]
    )
    asset = "export.mp4" if state == "exported" else "preview.mp4"
    player = '<div class="empty">No preview yet</div>'
    if row["digest"]:
        if media.fingerprint(folder / asset) != row["digest"]:
            raise media.MediaError("Snapshot blocked by changed media")
        player = f'<video src="{asset}" poster="poster.png" preload="metadata" muted controls playsinline></video>'
    tips = {
        "queued": "Run the worker to render a preview.",
        "processing": "If the worker stopped, run recover.",
        "awaiting_review": "Watch the preview, then approve or reject in the terminal.",
        "rejected": "Review closed. No export is allowed.",
        "approved": "Approval recorded. Run export in the terminal.",
        "exporting": "If the worker stopped, run recover.",
        "exported": "The export matches the approved preview.",
        "failed": "Check the last event for retry availability.",
    }
    html = Template(Path(__file__).with_name("review.html").read_text(encoding="utf-8"))
    path = folder / f"{state}.html"
    path.write_text(
        html.substitute(
            job=f"{row['id']:03}",
            events=events,
            player=player,
            state=title(state),
            tip=tips[state],
            clip="Export" if state == "exported" else "Preview",
            length="2.00 s" if row["digest"] else "Pending",
            style=state,
        ),
        encoding="utf-8",
    )
    return path
