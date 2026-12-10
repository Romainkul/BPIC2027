"""Read a log into per-item traces: either an extraction folder (events.duckdb, ocel.sqlite, source.json.gz) or a
variant of the release package (`full/` or `leak-safe/`: <name>.duckdb and <name>.ocel.sqlite), whose item headers
(kind, state, GitHub's opening, closing and merge times) come from the extraction folder it was built from (--extraction).
All datetimes are UTC."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import gzip
import json
from pathlib import Path

from common import ITEM_TYPES, OWN_ITEM, connect_duckdb


def dt(value):
    if not value:
        return None
    parsed=datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        parsed=parsed.astimezone(timezone.utc)
    return parsed.replace(tzinfo=None)


@dataclass
class Event:
    id: int
    time: datetime
    activity: str
    links: dict = field(default_factory=lambda:defaultdict(set))

    def agents(self):
        return self.links["actor"] | self.links["committer"] | self.links["creator"]


@dataclass
class LogFiles:
    db: Path
    ocel: Path
    extraction: Path   # the extraction folder: source.json.gz (item headers), manifest.json
    variant: str       # 'extraction', or the release variant's folder name ('full', 'leak-safe')


def log_files(folder, extraction=None):
    """The files of a log: an extraction folder, or a release variant with the extraction folder it was built from."""
    folder = Path(folder)
    if (folder/"events.duckdb").exists():
        return LogFiles(folder/"events.duckdb", folder/"ocel.sqlite", folder, "extraction")
    dbs = sorted(folder.glob("*.duckdb"))
    if len(dbs)==1 and dbs[0].with_suffix(".ocel.sqlite").exists():
        if extraction is None or not (Path(extraction)/"source.json.gz").exists():
            raise SystemExit(f"{folder} is a release variant: give --extraction, the extraction folder it was built from "
                             "(its recorded payloads hold the item headers)")
        return LogFiles(dbs[0], dbs[0].with_suffix(".ocel.sqlite"), Path(extraction), folder.name)
    raise SystemExit(f"{folder}: neither an extraction folder (events.duckdb) nor a release variant (<name>.duckdb, <name>.ocel.sqlite)")


def add_log_arguments(parser):
    parser.add_argument("folder", type=Path, help="extraction folder, or a release variant (modeler/release/full or leak-safe)")
    parser.add_argument("--extraction", type=Path, help="the extraction folder a release variant was built from")


class Study:
    def __init__(self, folder, *, extraction=None):
        folder = Path(folder)
        self.folder = folder
        self.files = log_files(folder, extraction)
        self.db, self.sqlite = self.files.db, self.files.ocel
        self.source = json.loads(gzip.decompress((self.files.extraction/"source.json.gz").read_bytes()))
        self.items = {i["header"]["number"]:i for i in self.source["items"]}
        self.traces = {n:[] for n in self.items}
        self.accounts = {}
        self.objects = {}
        with connect_duckdb(self.db,read_only=True) as c:
            self.accounts.update(c.sql("""select v.object_id,v.attribute_value from main.object_attribute_values v
                join main.object_attributes f on f.id=v.object_attribute_id and f.description='type'
                join main.object_types t on t.id=f.object_type_id and t.description='user'""").fetchall())
            self.objects = {i:(t,d) for i,t,d in c.sql("""select o.id,t.description,o.description from main.objects o
                join main.object_types t on t.id=o.object_type_id""").fetchall()}
            self.events = {i:Event(i,time,a) for i,time,a in c.sql("""select e.id,e.timestamp,t.description from
                main.events e join main.event_types t on t.id=e.event_type_id""").fetchall()}
            anchors = defaultdict(set)
            for eid,oid,qual in c.sql("""select l.event_id,l.object_id,q.description from main.event_to_object l
                    join main.relation_qualifiers q on q.id=l.qualifier_id order by l.id""").fetchall():
                if eid not in self.events or oid not in self.objects:
                    continue
                event = self.events[eid]
                typ, desc = self.objects[oid]
                if typ in ITEM_TYPES and qual in OWN_ITEM:
                    # an event belongs to the item it is recorded on, while its other links to items (`source` of a
                    # cross-reference, `closer` of a closing, `linked`, ...) are relations, not membership of a trace
                    anchors[eid].add(int(desc.lstrip("#")))
                else:
                    role = "creator" if event.activity=="created" and qual=="created" and typ=="user" else qual
                    event.links[role].add(oid)
            for eid,numbers in anchors.items():
                for n in numbers:
                    self.traces[n].append(self.events[eid])
        for rows in self.traces.values():
            rows.sort(key=lambda e:(e.time or datetime.min,e.id))
        self.complete = {n for n in self.items if str(n) not in self.source["skipped"]}   # the items in the log

    def header(self, n):
        return self.items[n]["header"]

    def actor_type(self, obj):
        return self.accounts.get(obj,"unknown")

    def bot(self, event):
        return any(self.actor_type(a)=="Bot" for a in event.agents())

    def opener(self, n):
        for event in self.traces[n]:
            if event.activity=="created":
                return next(iter(event.links["creator"]),None)
        return None


def source_activity(event):
    name = event.get("event")
    if name=="committed":
        stamp = (event.get("committer") or {}).get("date")
    elif name=="reviewed":
        stamp = event.get("submitted_at")
    else:
        stamp = event.get("created_at")
    return name, dt(stamp)
