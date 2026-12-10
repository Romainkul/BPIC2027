"""Live extraction of one GitHub repository with PyStack't. It needs a token from GITHUB_TOKEN or the GitHub CLI login,
and never writes the token to disk.

  python -B scripts/extraction/extract.py camunda/camunda-modeler --out modeler/data [--limit 300]

Writes into a new folder: events.duckdb (Stack't tables), ocel.sqlite (OCEL 2.0 export), source.json.gz (the recorded
GitHub payloads, see record.py) and manifest.json (the run, the PyStack't code and PyStack't's summary of skipped items,
branch updates, timelines completed past GitHub's limit of 310 listed issue events and commits past its limit of 250).
Every issue and pull request is extracted, in any state, with the branch updates of the repository activity list.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction")]
import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time

from common import background_resources, resilient_duckdb

background_resources()
import duckdb
from record import OPTIONS, capture, export, pystackt_provenance, read_snapshot


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    for attempt in range(20):   # a virus scanner or an editor can hold the file for a moment
        try:
            return tmp.replace(path)
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)


class Progress:
    """Takes PyStack't's output and keeps only its progress in the manifest. PyStack't prints the payload of an event
    that it cannot map, which is not to be kept."""
    def __init__(self, path, meta):
        self.path, self.meta, self.pending = path, meta, ""

    def write(self, text):
        self.pending += text
        while "\n" in self.pending:
            line, self.pending = self.pending.split("\n", 1)
            done = re.search(r"issue #(\d+) done .*?(\d+(?:\.\d+)?)%", line)
            if done:
                self.meta.update(last_completed=int(done[1]), progress_pct=float(done[2]), updated_utc=now())
                write_json(self.path, self.meta)
        return len(text)

    def flush(self):
        pass


def run(repo, folder, limit):
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / "manifest.json"
    db, sqlite, snap = (folder / f for f in ("events.duckdb", "ocel.sqlite", "source.json.gz"))
    if any(p.exists() for p in (db, sqlite, snap, manifest)):
        raise SystemExit(f"{folder} already holds an extraction: extract into a new folder")
    meta = {"repo": repo, "status": "extracting", "started_utc": now(), "limit": limit, "options": OPTIONS,
            "pystackt": pystackt_provenance(), "duckdb": duckdb.__version__}
    write_json(manifest, meta)
    started = time.monotonic()
    try:
        with resilient_duckdb(), redirect_stdout(Progress(manifest, meta)):
            meta["summary"] = capture(db.resolve(), snap, repo, limit)
            meta.update(capture_seconds=round(time.monotonic() - started), status="exporting")
            write_json(manifest, meta)
            export(db.resolve(), sqlite.resolve())
        meta.update(status="complete", finished_utc=now(), total_seconds=round(time.monotonic() - started),
                    items=len(read_snapshot(snap)["items"]), bytes={p.name: p.stat().st_size for p in (db, sqlite, snap)})
    except Exception as exc:
        meta.update(status="failed", error_type=type(exc).__name__)
        raise
    finally:
        write_json(manifest, meta)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Extract one GitHub repository with PyStack't into a new folder.")
    p.add_argument("repo", help="owner/name")
    p.add_argument("--out", type=Path, required=True, help="folder for this extraction")
    p.add_argument("--limit", type=int, default=0, help="the number of most recent items to extract (0, the default, extracts all)")
    a = p.parse_args()
    run(a.repo, a.out, a.limit or None)
