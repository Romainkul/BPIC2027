"""Training and test logs of the release: the unbiased split of Weytjens and De Weerdt (2022) with pull requests as
cases (`split`), and the cut of the leak-safe OCEL 2.0 log to a period that makes each of them (`window`).

Commands (`python -B scripts/release/split.py <command> --help`):

  window     Cut the log to a time window [start, end) so that every relation in it belongs to that window. Writes
             <out>/<name>.ocel.sqlite, <name>.object-relations-dated.csv and <name>.window.json (its checks), and fails
             if a check fails. The cut has ids of its own, so its items are matched to cases.csv by `number`.
  split      Training and test logs by the unbiased split, as OCEL 2.0 files. Writes into --out train.ocel.sqlite and
             test.ocel.sqlite (each with .object-relations-dated.csv and .window.json), cases.csv, train.cases.csv,
             test.cases.csv and split.json. Fails if a check fails. (`release.py package` adds each log's
             .event-objects-dated.csv, the leak audit and PM4Py's checks.)

Both cut the leak-safe variant of a release: <log-dir>/<log-name>.ocel.sqlite, <log-name>.duckdb and
tables/object-relations-dated.csv.

window: OCEL 2.0 keeps object-to-object relations (O2O) without time and lists every relation ever made, so dropping
events alone would leave relations made later (a reviewer requested after the cutoff, a cross-reference from a later
PR) and objects that did not exist yet. The cut keeps:
- the events whose time is in [start, end) and whose items (issues and PRs) were opened before `end`. A case-based cut
  keeps only those linked to one of the cases or to no pull request outside the cases, so that the issues keep their
  history while the other pull requests appear only in links between them and a case (LINKS_BETWEEN_ITEMS): as the
  `source` of a case's `cross-referenced` event or the item of one whose source is a case, and likewise in a link of
  GitHub's development panel or a duplicate mark (the split fails if another event links them). An issue's closing
  stays when the pull request whose merge closed it is outside the cases, without its link to that pull request.
- the event-to-object links (E2O) of those events, which carry the event's time.
- the objects those links reach, with their attribute values up to `end` (a title renamed later keeps the earlier one).
- an O2O relation when it was active at some moment of the window according to the dated history in the DuckDB file
  (added before `end`, and not removed before `start`) and its source is one of the log's own objects, with its target
  added to the cut. In a case-based cut the log's own objects are the cases, their commits and the issues in the cut
  (an issue's relation only when its target is not a pull request outside the cases). In a time window they are all
  the objects in the cut.
- in <name>.object-relations-dated.csv, the dated history up to `end` of every relation whose source is such an object,
  from the variant's tables/object-relations-dated.csv (which also holds the requests, assignments and cross-references
  its `object_object` leaves out). Rows whose target is not in the cut are left out and counted, and `split` fails if
  there are any.
An object starts at its first link in the leak-safe log, which can be an event of an item the cut leaves out (a case
dropped by the split, or a training case for the test log): a commit merged in another pull request first, or an
account first active there. A pull request outside the cases starts at its opening, while the cut keeps only its
links with a case. The cut times every such object at its first link in the cut instead
(`leaksafe.early_objects`), with the value that each attribute has then, and dates no relation earlier than its two
objects, so that no object is there before the cut links it and the file shows nothing of items it does not contain. Event and object types without rows, and attribute columns without a value, are dropped
from the schema, which would otherwise name types and attributes that first occur after the end. Last, the cut numbers
its objects anew from 1, by the time of their initial row, and then its events, by time (ties in the order of the log),
and its SHA pseudonyms in the order of their first value, so that neither says anything of the rows it left out, and
stores every table in id order.

split: the procedure of Weytjens, H., De Weerdt, J.: Creating unbiased public benchmark datasets with data leakage
prevention for predictive process monitoring. BPM 2021 Workshops, LNBIP 436 (2022), with pull requests as cases. A case
runs from its opening to its last closing. The paper's code ends a case at its last event, but 99% of the Modeler's pull
requests have later events, such as a branch deletion or a cross-reference years later. A pull request still open at
the end of the log runs to the log's last event.
1. Drop the longest cases, at most 5% of them, at the cutoff that gives the largest training set.
2. End of data = the latest end of the remaining cases. The end window, the last period before the end of data as long
   as the cutoff, drops the cases that start inside it, because 'we cannot be 100% certain which cases are completed'.
   Pull requests still open are dropped too.
3. Separation time = the start of the last 20% of the remaining cases (TEST_SHARE).
4. Training: the cases completed before the separation. Test: the cases still running at the separation or started
   after it, from their start. A case that starts before the separation and ends after it is in the test set only.
Each log is cut with `window` to its own cases: the training log up to the separation, the test log up to the end of
data, so that every label can be computed. The two logs also keep, as context, the events of issues that are linked
to no other pull request (the paper's logs have one object type). cases.csv lists every case with its id in the
leak-safe log, and train.cases.csv and test.cases.csv the cases of each log with their ids in that log. As in the
paper, only test prefixes that end between the separation and the start of the end window are evaluated, since earlier
prefixes would miss the training cases still running and later ones the cases that start in the end window.

  python -B scripts/release/split.py window modeler/release/leak-safe --log-name modeler --end 2026-06-01 --out <folder> --name train
  python -B scripts/release/split.py split --log-dir modeler/release/leak-safe --log-name modeler \\
      --out modeler/release/leak-safe/split
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]
import argparse
from collections import Counter
from contextlib import closing
import csv
from datetime import datetime, timedelta
import json
from pathlib import Path
import shutil
import sqlite3

from common import OWN_ITEM, background_resources, connect_duckdb, event_times, initial_rows, open_ocel, sql_in, type_tables

background_resources()
from leaksafe import SHA_ATTRIBUTES, early_objects, openings, order_out_of_time, order_rows, state_changes


# ---------------- window ---------------------------------------------------------------------------------------------
def history(db, end):
    """(source, target, qualifier) -> [(time, added?)] up to end, from the native dated O2O table."""
    out = {}
    with connect_duckdb(db, read_only=True) as c:
        rows = c.sql("""select cast(o.source_object_id as varchar), cast(o.target_object_id as varchar), q.description,
                               o.timestamp, o.qualifier_value is not null
                        from main.object_to_object o join main.relation_qualifiers q on q.id = o.qualifier_id
                        where o.timestamp < ? order by o.timestamp, o.id""", params=[end]).fetchall()
    for s, t, q, ts, added in rows:
        out.setdefault((s, t, q), []).append((ts, added))
    return out


def history_csv(path, end):
    """(source, target, qualifier) -> [(time, added?)] up to end, from a variant's tables/object-relations-dated.csv."""
    out = {}
    with Path(path).open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            ts = datetime.fromisoformat(r["ocel_time"])
            if ts < end:
                out.setdefault((r["ocel_source_id"], r["ocel_target_id"], r["ocel_qualifier"]), []).append((ts, r["change"] == "added"))
    return out


def active(changes, start):
    """Was the relation active at some moment of [start, end)? changes are all before end, in time order."""
    on = False
    for ts, added in changes:
        if ts >= start and (added or on):
            return True
        on = added
    return on


def retime_objects(s):
    """Time each object whose initial row predates its first link in the cut (`early_objects`) at that link, the
    objects that no event links after the objects with a relation to them, and fold its attribute changes before that
    link into its initial row, so that the row holds the value of each attribute then. Returns {ocel_id: new time
    (datetime)}, the objects moved per type and the number of changes folded. Runs inside the cut's transaction."""
    tables, types = type_tables(s, "object"), dict(s.execute("select ocel_id, ocel_type from object"))
    moved, folded = {}, 0
    while early := early_objects(s):
        for o, t in sorted(early.items()):
            table = f"object_{tables[types[o]]}"
            for row, field in s.execute(f"""select rowid, ocel_changed_field from '{table}' where ocel_id = ?
                    and ocel_changed_field is not null and ocel_time < ? order by ocel_time, rowid""", (o, t)).fetchall():
                s.execute(f"""update '{table}' set "{field}" = (select "{field}" from '{table}' where rowid = ?)
                              where ocel_id = ? and ocel_changed_field is null""", (row, o))
                s.execute(f"delete from '{table}' where rowid = ?", (row,))
                folded += 1
            s.execute(f"update '{table}' set ocel_time = ? where ocel_id = ? and ocel_changed_field is null", (t, o))
            moved[o] = datetime.fromisoformat(t)
    return moved, dict(Counter(types[o] for o in moved).most_common()), folded


def prune_schema(s):
    """Drop the event and object types without rows in the cut, and attribute columns without a value: the schema of a
    log would otherwise name event types and attributes that first occur after its end. Returns what was dropped."""
    dropped = {"event_types": [], "object_types": [], "columns": []}
    for kind in ("event", "object"):
        for typ, m in type_tables(s, kind).items():
            table = f"{kind}_{m}"
            if s.execute(f"select count(*) from '{table}'").fetchone()[0] == 0:
                dropped[f"{kind}_types"].append(typ)
                s.execute(f"drop table '{table}'")
                s.execute(f"delete from {kind}_map_type where ocel_type_map = ?", (m,))
                continue
            for column in [r[1] for r in s.execute(f"pragma table_info('{table}')") if not r[1].startswith("ocel_")]:
                if s.execute(f"""select count("{column}") from '{table}'""").fetchone()[0] == 0:
                    dropped["columns"].append(f"{table}.{column}")
                    s.execute(f'alter table "{table}" drop column "{column}"')
    return dropped


def renumber(s):
    """Number the objects of a cut anew from 1, by the time of their initial row, then its events, by time (ties in the
    old order), and return {"objects": {old id: new id}, "events": {...}}. Runs inside the cut's transaction."""
    emap, omap = type_tables(s, "event"), type_tables(s, "object")
    order = lambda sql: [i for (i,) in s.execute(f"select ocel_id from ({sql}) order by ocel_time, cast(ocel_id as integer)")]
    objects, events = order(initial_rows(omap.values())), order(event_times(emap.values()))
    if len(objects) != s.execute("select count(*) from object").fetchone()[0]:
        raise SystemExit("renumbering: not every object has one initial row")
    ids = {"objects": {o: str(i) for i, o in enumerate(objects, 1)},
           "events": {e: str(i) for i, e in enumerate(events, len(objects) + 1)}}
    columns = [("object", "ocel_id", "objects"), *((f"object_{m}", "ocel_id", "objects") for m in omap.values()),
               ("event_object", "ocel_object_id", "objects"), ("object_object", "ocel_source_id", "objects"),
               ("object_object", "ocel_target_id", "objects"), ("event", "ocel_id", "events"),
               *((f"event_{m}", "ocel_id", "events") for m in emap.values()), ("event_object", "ocel_event_id", "events")]
    for kind, mapping in ids.items():
        s.execute(f"create temp table m_{kind} (old text primary key, new text)")
        s.executemany(f"insert into m_{kind} values (?, ?)", mapping.items())
    # through a prefix, so that no new id meets an old one while a table is rewritten
    for table, column, kind in columns:
        s.execute(f"""update "{table}" set "{column}" = '~' || (select new from m_{kind} where old = "{column}")""")
        if s.execute(f"""select count(*) from "{table}" where "{column}" is null""").fetchone()[0]:
            raise SystemExit(f"renumbering: {table}.{column} refers to a row that the cut does not hold")
    for table, column, _ in columns:
        s.execute(f"""update "{table}" set "{column}" = substr("{column}", 2)""")
    for kind in ids:
        s.execute(f"drop table m_{kind}")
    return ids


def renumber_pseudonyms(s):
    """Number the SHA pseudonyms of a cut anew (`sha-1`, `sha-2`, ...) in the order of their first value in it: by the
    event's time, then its id, then the attribute's place in SHA_ATTRIBUTES. Returns how many there are. Runs inside the
    cut's transaction, after `renumber`."""
    present = {m: [a for a in SHA_ATTRIBUTES if a in [r[1] for r in s.execute(f"pragma table_info('event_{m}')")]]
               for m in type_tables(s, "event").values()}
    values = sorted((t, int(e), SHA_ATTRIBUTES.index(a), v) for m, names in present.items() for a in names
                    for e, t, v in s.execute(f"""select ocel_id, ocel_time, "{a}" from 'event_{m}' where "{a}" is not null"""))
    new = {}
    for *_, v in values:
        new.setdefault(v, f"sha-{len(new) + 1}")
    s.execute("create temp table m_sha (old text primary key, new text)")
    s.executemany("insert into m_sha values (?, ?)", new.items())
    for m, names in present.items():
        for a in names:
            s.execute(f"""update 'event_{m}' set "{a}" = (select new from m_sha where old = "{a}") where "{a}" is not null""")
    s.execute("drop table m_sha")
    return len(new)


# the events that link two items: a cross-reference, a link in GitHub's development panel, a duplicate mark, and the
# closing of an issue by a pull request's merge or as a duplicate
LINKS_BETWEEN_ITEMS = ("cross-referenced", "connected", "disconnected", "marked_as_duplicate", "unmarked_as_duplicate", "closed")


def cut(log_dir, log_name, start, end, out, name, items=None):
    """Write <out>/<name>.ocel.sqlite, .object-relations-dated.csv and .window.json from the leak-safe variant in
    `log_dir`. With `items` (OCEL ids of pull requests, the cases of a case-based split), an event is kept when it is
    linked to one of them or to no other pull request, and an issue's relation when its target is not another pull
    request. Returns the report (window.json with the counts of the whole log and the pruned schema) and the ids
    (`renumber`)."""
    log, db = log_dir / f"{log_name}.ocel.sqlite", log_dir / f"{log_name}.duckdb"
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name}.ocel.sqlite"
    shutil.copyfile(log, target)
    s = sqlite3.connect(target, isolation_level=None)   # explicit transactions below
    s.execute("pragma foreign_keys = off")
    S, E = start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S")
    emap, omap = type_tables(s, "event"), type_tables(s, "object")
    s.execute(f"create temp table et as {event_times(emap.values())}")
    s.execute(f"create temp table opened as {openings(s, emap, omap)}")
    # the pull requests that are not cases of this log (none in a time window)
    excluded = set() if items is None else {o for (o,) in s.execute("select ocel_id from object where ocel_type = 'pull_request'")} - {str(i) for i in items}
    s.execute("create temp table excluded (ocel_id text primary key)")
    s.executemany("insert into excluded values (?)", [(i,) for i in sorted(excluded)])
    s.execute("create temp table items (ocel_id text primary key)")
    s.executemany("insert into items values (?)", [(str(i),) for i in sorted(items or [])])
    linked = lambda table, own="": (f"exists (select 1 from event_object l join {table} x on x.ocel_id = l.ocel_object_id "
                                    f"where l.ocel_event_id = et.ocel_id {own})")
    # an issue's closing by the merge of a pull request outside the cases stays, without its link to that pull request
    closing_of_issue = (f"(et.ocel_id in (select ocel_id from event where ocel_type = 'closed') "
                        f"and not {linked('excluded', f'and l.ocel_qualifier in {sql_in(OWN_ITEM)}')})")
    s.execute(f"""create temp table keep_e as select et.ocel_id from et where et.ocel_time >= ? and et.ocel_time < ?
                 and not exists (select 1 from event_object eo join opened o on o.ocel_id = eo.ocel_object_id
                                 where eo.ocel_event_id = et.ocel_id and o.ocel_time >= ?)
                 and ({linked('items')} or not {linked('excluded')} or {closing_of_issue})""",
              (S, E, E))
    s.execute("create index temp.ke on keep_e(ocel_id)")
    s.execute(f"""create temp table unlinked as select l.ocel_event_id, l.ocel_object_id, l.ocel_qualifier from event_object l
                  where l.ocel_event_id in (select ocel_id from keep_e) and l.ocel_object_id in (select ocel_id from excluded)
                  and l.ocel_qualifier not in {sql_in(OWN_ITEM)} and not exists (select 1 from event_object c
                      join items i on i.ocel_id = c.ocel_object_id where c.ocel_event_id = l.ocel_event_id)""")
    s.execute("""create temp table keep_o as select distinct ocel_object_id as ocel_id from event_object l
                 where ocel_event_id in (select ocel_id from keep_e) and not exists (select 1 from unlinked u
                     where u.ocel_event_id = l.ocel_event_id and u.ocel_object_id = l.ocel_object_id and u.ocel_qualifier = l.ocel_qualifier)""")
    in_cut = {r[0] for r in s.execute("select ocel_id from keep_o")}
    # relations are kept from the log's own objects: its cases and their commits, and the issues in it unless the target
    # is a pull request outside the cases (a time window: every object in it)
    issues = {o for (o,) in s.execute("select ocel_id from object where ocel_type = 'issue'") if o in in_cut}
    sources = in_cut if items is None else ({str(i) for i in items} | issues | {o for (o,) in s.execute(
        "select ocel_id from object where ocel_type = 'commit'") if o in in_cut})
    own = lambda k: k[0] in sources and not (k[0] in issues and k[1] in excluded)
    hist = history(db, end)
    kept = {k for k, ch in hist.items() if own(k) and active(ch, start)}
    s.execute("create temp table keep_r (s text, t text, q text)")
    s.executemany("insert into keep_r values (?, ?, ?)", sorted(kept))
    s.executemany("insert into keep_o select ? where ? not in (select ocel_id from keep_o)", sorted({(t, t) for _, t, _ in kept}))
    s.execute("create index temp.ko on keep_o(ocel_id)")
    full = {t: s.execute(f"select count(*) from {t}").fetchone()[0] for t in ("event", "object", "event_object", "object_object")}
    s.execute("begin")
    s.execute("delete from event_object where ocel_event_id not in (select ocel_id from keep_e)")
    s.execute("""delete from event_object where exists (select 1 from unlinked u where u.ocel_event_id = event_object.ocel_event_id
                 and u.ocel_object_id = event_object.ocel_object_id and u.ocel_qualifier = event_object.ocel_qualifier)""")
    for m in emap.values():
        s.execute(f"delete from 'event_{m}' where ocel_id not in (select ocel_id from keep_e)")
    s.execute("delete from event where ocel_id not in (select ocel_id from keep_e)")
    s.execute("""delete from object_object where not exists (select 1 from keep_r r where r.s = ocel_source_id and r.t = ocel_target_id
                 and r.q = ocel_qualifier)""")
    for m in omap.values():
        s.execute(f"delete from 'object_{m}' where ocel_id not in (select ocel_id from keep_o)")
        # attribute changes after the end were not known yet
        s.execute(f"delete from 'object_{m}' where ocel_changed_field is not null and ocel_time >= ?", (E,))
    s.execute("delete from object where ocel_id not in (select ocel_id from keep_o)")
    retimed, moved, folded = retime_objects(s)
    pruned = prune_schema(s)
    s.execute("commit")
    emap, omap = type_tables(s, "event"), type_tables(s, "object")
    # the events of the cut that link a pull request outside the cases: in a case-based cut, only links between such a
    # pull request and a case
    links, case_ids = {}, {str(i) for i in items or []}
    for e, o, q in s.execute("select ocel_event_id, ocel_object_id, ocel_qualifier from event_object"):
        links.setdefault(e, {})[o] = q
    types = dict(s.execute("select ocel_id, ocel_type from event"))
    other_prs = {o for (o,) in s.execute("select ocel_id from object where ocel_type = 'pull_request'")} - case_ids
    of_others = {e: objs for e, objs in links.items() if items is not None and objs.keys() & other_prs}
    report = {"window": {"start": S, "end": E}, "cases": None if items is None else len(items), "full": full,
              "cut": {t: s.execute(f"select count(*) from {t}").fetchone()[0] for t in full},
              "objects_timed_at_their_first_link_in_the_cut": moved, "attribute_changes_folded_into_the_first_link": folded,
              "schema_pruned": pruned,
              "other_pull_requests": len({o for objs in of_others.values() for o in objs.keys() & other_prs}),
              "cross_references_on_other_pull_requests": sum(1 for objs in of_others.values()
                                                             if any(objs[o] == "timeline_event" for o in objs.keys() & other_prs)),
              "links_to_other_pull_requests_left_out": s.execute("select count(*) from unlinked").fetchone()[0]}
    report["checks"] = {
        "event_times_within_window": s.execute(f"select min(ocel_time) >= ? and max(ocel_time) < ? from ({event_times(emap.values())})",
                                               (S, E)).fetchone()[0] == 1,
        "no_item_opened_at_or_after_end": s.execute(f"select count(*) from ({openings(s, emap, omap)}) where ocel_time >= ?",
                                                    (E,)).fetchone()[0] == 0,
        "events_of_other_pull_requests_are_links_with_a_case": all(
            types[e] in LINKS_BETWEEN_ITEMS and objs.keys() & case_ids for e, objs in of_others.items()),
        "no_object_row_at_or_after_end": sum(s.execute(f"select count(*) from 'object_{m}' where ocel_time >= ?", (E,)).fetchone()[0]
                                             for m in omap.values()) == 0,
        "o2o_rows_equal_relations_active_in_window": len(kept) == report["cut"]["object_object"],
        "no_object_timed_before_its_first_link": not early_objects(s),
        "no_case_retimed": not retimed.keys() & case_ids}
    objects = {o for (o,) in s.execute("select ocel_id from object")}
    s.execute("begin")
    ids = renumber(s)
    report["sha_pseudonyms"] = renumber_pseudonyms(s)
    s.execute("commit")
    s.close()
    order_rows(target)
    with closing(open_ocel(target)) as s:
        late = order_out_of_time(s, type_tables(s, "event"), type_tables(s, "object"))
        report["checks"].update({"ids_and_stored_order_follow_time": not any(late.values()),
                                 "foreign_key_violations": len(s.execute("pragma foreign_key_check").fetchall()),
                                 "integrity": s.execute("pragma integrity_check").fetchone()[0]})
    source = history_csv(log_dir / "tables" / "object-relations-dated.csv", end)
    floor = lambda k, ts: max([ts] + [retimed[o] for o in k[:2] if o in retimed])   # no earlier than its two objects
    rows = [(floor(k, ts), k, added) for k, ch in source.items() if own(k) for ts, added in ch]
    outside = [r for r in rows if r[1][1] not in objects]
    new = ids["objects"]
    rows = sorted(((ts, (new[k[0]], new[k[1]], k[2]), added) for ts, k, added in rows if k[1] in objects),
                  key=lambda r: (r[0], int(r[1][0]), int(r[1][1]), r[1][2]))
    with (out / f"{name}.object-relations-dated.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_source_id", "ocel_target_id", "ocel_qualifier", "ocel_time", "change"])
        w.writerows((k[0], k[1], k[2], ts.strftime("%Y-%m-%d %H:%M:%S"), "added" if added else "removed") for ts, k, added in rows)
    report["dated_relation_rows"] = len(rows)
    report["checks"]["every_dated_relation_between_objects_of_the_cut"] = not outside
    report["dated_rows_with_target_outside_cut"] = len(outside)
    # the counts of the whole log, and the types and columns pruned because they first occur later, stay with the
    # organisers (split.json), not next to the log
    (out / f"{name}.window.json").write_text(json.dumps({k: v for k, v in report.items() if k not in ("full", "schema_pruned")},
                                                        indent=2) + "\n",
                                             encoding="utf-8")
    return report, ids


# ---------------- split ----------------------------------------------------------------------------------------------
def cases(log):
    """Every pull request as a case: from its opening to its last closing, or, if it is open at the end of the log (no
    closing, or reopened after its last one), to the log's last event."""
    s = open_ocel(log)
    table = type_tables(s, "object").get("pull_request")
    if table is None:
        raise SystemExit(f"{log} has no pull requests")
    rows = s.execute(f"select ocel_id, number, ocel_time from 'object_{table}' where ocel_changed_field is null").fetchall()
    emap = type_tables(s, "event")
    end_of_log = s.execute(f"select max(ocel_time) from ({event_times(emap.values())})").fetchone()[0]
    per = state_changes(s, emap)
    s.close()
    out = {}
    for o, n, t in rows:
        closed, _, typ = per.get(o, [(None, None, None)])[-1]   # the last closing or reopening
        out[o] = {"number": n, "start": datetime.fromisoformat(t), "open": typ != "closed",
                  "end": datetime.fromisoformat(end_of_log if typ != "closed" else closed)}
    return out


TEST_SHARE, MOST_DROPPED = .2, .05   # the paper's test share and largest share of longest cases dropped


def wdw(cs, dropped):
    """Steps 1-4 of the split when the `dropped` longest cases are dropped."""
    cutoff = sorted(c["end"] - c["start"] for c in cs.values())[len(cs) - 1 - dropped]
    short = [o for o, c in cs.items() if c["end"] - c["start"] <= cutoff]
    end = max(cs[o]["end"] for o in short)
    window_start = end - cutoff
    kept = [o for o in short if cs[o]["start"] <= window_start and not cs[o]["open"]]
    starts = sorted(cs[o]["start"] for o in kept)
    separation = starts[int((1 - TEST_SHARE) * len(starts))] if starts else None
    return {"dropped": len(cs) - len(short), "cutoff": cutoff, "end_of_data": end, "window_start": window_start,
            "separation": separation, "train": {o for o in kept if cs[o]["end"] < separation},
            "test": {o for o in kept if cs[o]["end"] >= separation}}


def choose(cs):
    """The paper's rule: of the cutoffs that drop at most MOST_DROPPED of the cases (the longest), the one that gives
    the largest training set (among equals, the one that drops the fewest)."""
    candidates = [wdw(cs, k) for k in range(int(MOST_DROPPED * len(cs)) + 1)]
    return max(candidates, key=lambda c: (len(c["train"]), -c["dropped"])), candidates


LONG, WINDOW, OPEN = "dropped: longer than the duration cutoff", "dropped: starts in the end window", "dropped: open at the end of data"
CUT_SUMMARY = ("window", "cut", "dated_relation_rows", "objects_timed_at_their_first_link_in_the_cut",
               "attribute_changes_folded_into_the_first_link", "schema_pruned",
               "other_pull_requests", "cross_references_on_other_pull_requests", "links_to_other_pull_requests_left_out",
               "sha_pseudonyms")


def why(c, o, best):
    """The set a case went to, or why the split left it out."""
    for name, ids in (("train", best["train"]), ("test", best["test"])):
        if o in ids:
            return name
    if c["end"] - c["start"] > best["cutoff"]:
        return LONG
    return WINDOW if c["start"] > best["window_start"] else OPEN


def overlap(log, train, test):
    """Events and objects that are in both logs, by their ids in the leak-safe log (`train` and `test`: the ids that
    `cut` returns). An event that links a training case and a test case (such as a cross-reference between them) is in both,
    and so are the objects it reaches."""
    events, objects = (train[k].keys() & test[k].keys() for k in ("events", "objects"))
    with closing(open_ocel(log)) as s:
        types = Counter(t for e, t in s.execute("select ocel_id, ocel_type from event") if e in events)
        kinds = Counter(t for o, t in s.execute("select ocel_id, ocel_type from object") if o in objects)
    return {"events": len(events), "event_types": dict(types.most_common()), "objects": dict(kinds.most_common())}


def sets_against_duckdb(db, cases_csv, separation):
    """The training and test sets of cases.csv (as written) against the last closing or reopening of each pull request
    in the DuckDB file (ties in id order), read without the OCEL file and the code that made the sets: each case is
    listed once, every training case's last change is a closing before the separation, and every test case's a closing
    at or after it. It does not check which cases were dropped or the separation time. Returns the cases that fail, by
    reason."""
    with connect_duckdb(db, read_only=True) as c:
        last = {d: (ts, t) for d, ts, t in c.execute("""select o.description, e.timestamp, t.description from main.events e
            join main.event_types t on t.id = e.event_type_id and t.description in ('closed', 'reopened')
            join main.event_to_object l on l.event_id = e.id join main.relation_qualifiers q on q.id = l.qualifier_id and q.description = 'timeline_event'
            join main.objects o on o.id = l.object_id join main.object_types ot on ot.id = o.object_type_id and ot.description = 'pull_request'
            qualify row_number() over (partition by o.id order by e.timestamp desc, e.id desc) = 1""").fetchall()}
    with cases_csv.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    failed = {"listed_twice": sorted({r["number"] for r in rows if sum(x["number"] == r["number"] for x in rows) > 1})}
    for name, ok in (("train", lambda ts: ts < separation), ("test", lambda ts: ts >= separation)):
        failed[name] = [r["number"] for r in rows if r["set"] == name
                        and not (last.get(f"#{r['number']}", (None, ""))[1] == "closed" and ok(last[f"#{r['number']}"][0]))]
    return {k: v for k, v in failed.items() if v}


def failed_checks(checks, path=""):
    """Every failed check: false flags, foreign-key violations, an integrity result other than `ok`."""
    out = []
    for k, v in checks.items():
        if isinstance(v, dict):
            out += failed_checks(v, f"{path}{k}.")
        elif v is False or (k == "foreign_key_violations" and v) or (k == "integrity" and v != "ok"):
            out.append(f"{path}{k}: {v}")
    return out


# ---------------- command line ---------------------------------------------------------------------------------------
def cmd_window(argv=None):
    p = argparse.ArgumentParser(description="Cut the leak-safe OCEL 2.0 log to a time window [start, end) so that every "
                                            "relation in it belongs to that window.")
    p.add_argument("log_dir", type=Path, help="the leak-safe variant's folder, with <log-name>.ocel.sqlite, <log-name>.duckdb and tables/")
    p.add_argument("--log-name", required=True)
    p.add_argument("--start", type=datetime.fromisoformat, default=datetime(1970, 1, 1))
    p.add_argument("--end", type=datetime.fromisoformat, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--name", default="window")
    a = p.parse_args(argv)
    report, _ = cut(a.log_dir, a.log_name, a.start, a.end, a.out, a.name)
    print(json.dumps(report, indent=1))
    failed = failed_checks(report["checks"])
    if failed:
        raise SystemExit("window checks failed: " + ", ".join(failed))


def cmd_split(argv=None):
    p = argparse.ArgumentParser(description="Training and test logs by the unbiased split of Weytjens and De Weerdt "
                                            "(2022), as OCEL 2.0 files.")
    p.add_argument("--log-dir", type=Path, required=True, help="the leak-safe variant's folder")
    p.add_argument("--log-name", required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    log = a.log_dir / f"{a.log_name}.ocel.sqlite"
    cs = cases(log)
    best, candidates = choose(cs)
    if not (best["train"] and best["test"]):
        raise SystemExit(f"the split leaves {len(best['train'])} training and {len(best['test'])} test cases: the log is too short")
    shutil.rmtree(a.out, ignore_errors=True)
    train, train_ids = cut(a.log_dir, a.log_name, datetime(1970, 1, 1), best["separation"], a.out, "train", best["train"])
    test, test_ids = cut(a.log_dir, a.log_name, datetime(1970, 1, 1), best["end_of_data"] + timedelta(seconds=1), a.out, "test", best["test"])
    header = ["ocel_object_id", "number", "opened", "closed", "duration_days", "set"]
    rows = [[o, c["number"], f"{c['start']:%Y-%m-%d %H:%M:%S}", "" if c["open"] else f"{c['end']:%Y-%m-%d %H:%M:%S}",
             round((c["end"] - c["start"]).total_seconds() / 86400, 2), why(c, o, best)] for o, c in sorted(cs.items(), key=lambda x: x[1]["start"])]
    # cases.csv with the ids of the leak-safe log, train.cases.csv and test.cases.csv with those of their log
    own = lambda part, ids: [[ids["objects"][r[0]]] + r[1:] for r in rows if r[-1] == part]
    for name, selected in (("cases.csv", rows), ("train.cases.csv", own("train", train_ids)), ("test.cases.csv", own("test", test_ids))):
        with (a.out / name).open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows([header] + selected)
    disagree = sets_against_duckdb(a.log_dir / f"{a.log_name}.duckdb", a.out / "cases.csv", best["separation"])
    count = lambda r: sum(why(c, o, best) == r for o, c in cs.items())
    days = lambda d: round(d.total_seconds() / 86400, 1)
    res = {"method": "Weytjens and De Weerdt (2022), pull requests as cases, with the events of issues linked to no other pull request",
           "test_share": TEST_SHARE,
           "train_by_longest_dropped": [len(c["train"]) for c in candidates],
           "chosen": {"longest_dropped": best["dropped"], "trim": round(best["dropped"] / len(cs), 4),
                      "duration_cutoff_days": days(best["cutoff"]), "end_of_data": best["end_of_data"].isoformat(),
                      "end_window_start": best["window_start"].isoformat(), "separation": best["separation"].isoformat()},
           "cases_total": len(cs), "open_at_end_of_data": sum(c["open"] for c in cs.values()),
           "dropped_long": count(LONG), "dropped_end_window": count(WINDOW), "dropped_open": count(OPEN),
           "train_cases": len(best["train"]), "test_cases": len(best["test"]),
           "test_cases_started_before_separation": sum(cs[o]["start"] < best["separation"] for o in best["test"]),
           "sets_against_the_duckdb_file": disagree,
           "checks": {"sets_agree_with_the_duckdb_file": not disagree, "train_log": train["checks"], "test_log": test["checks"]},
           "train_log": {k: train[k] for k in CUT_SUMMARY}, "test_log": {k: test[k] for k in CUT_SUMMARY},
           "in_both_logs": overlap(log, train_ids, test_ids)}
    text = json.dumps(res, indent=2, default=str) + "\n"
    (a.out / "split.json").write_text(text, encoding="utf-8")
    print(text)
    failed = failed_checks(res["checks"])
    if failed:
        raise SystemExit("split checks failed: " + ", ".join(failed))


COMMANDS = {"window": cmd_window, "split": cmd_split}

if __name__ == "__main__":
    if len(_sys.argv) < 2 or _sys.argv[1] not in COMMANDS:
        _sys.exit(__doc__)
    COMMANDS[_sys.argv[1]](_sys.argv[2:])
