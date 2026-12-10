"""Validation of an extraction folder (events.duckdb, ocel.sqlite, source.json.gz, manifest.json). Each command writes
a JSON report to --out, and `all` writes a folder of them. `integrity` and `history` fail when a check fails.

  all        integrity.json, ocel-history-check.json and, live unless --offline, audit.json, one process at a time.
  integrity  The DuckDB tables (ids, references, times), their transfer into the OCEL file, and the log against the
             recorded payloads, item by item: every timeline event that PyStack't maps, at its time (`pushed` events
             come from the repository activity list and `released` and `prereleased` events from the releases, not
             from the timeline),
             what GraphQL adds to events (command
             lines, GitHub Apps, board statuses, target branches, and the links to projects, issue types and other
             items), the branches and diff of each pull request, and the `released` and `prereleased` events.
  history    Does the OCEL 2.0 file still tell who was assigned or asked to review when? OCEL 2.0 has no dated
             object-to-object relations, so the export keeps each (item, person, qualifier) once, while the DuckDB file
             keeps the dated history in `object_to_object` (an addition, or a removal with qualifier_value NULL). The
             check recovers that history from the OCEL file's events and their links (`created`, `review_requested`,
             `review_request_removed`, `assigned`, `unassigned`, and `cross-referenced` with its `source` link, which
             gives `referenced_by`) and compares it entry by entry with the DuckDB history of the log's items. The author
             of an item outside the log, an `external_issue`, has no event.
  ocel       PM4Py's OCEL 2.0 checks of an OCEL file, and what PM4Py actually opens (run in a Python with PM4Py). PM4Py's
             importer leaves out the objects that no event links to, with their object-to-object relations, so the check
             compares what it opens with the stored rows less those.
  audit      (live) Re-fetch a stratified sample through GitHub's REST API and compare it with the log.
  reviews    (live) For sampled pull requests, the `reviewed` timeline events (what PyStack't maps) against
             `GET /pulls/{n}/reviews`, with the reviews missing from the timeline classified.

  python -B scripts/release/validate.py all modeler/data --out modeler/results/validation
  python -B scripts/release/validate.py ocel modeler/release/full/modeler.ocel.sqlite --out <file.json>

`python -B scripts/release/validate.py <command> --help` gives each command's arguments.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
from importlib.metadata import version
import json
from pathlib import Path
import random
import re
import sqlite3
import subprocess
import sys
import time
import warnings

from common import (ITEM_TYPES, OWN_ITEM, RELATION_ADDS, RELATION_REMOVALS, RELATION_TARGETS, background_resources,
                    connect_duckdb, github_token, open_ocel, type_tables)

background_resources()
try:   # the PM4Py environment (command `ocel`) lacks the study packages
    import requests
    from logdata import dt, source_activity, Study
except ImportError:
    pass
try:   # and the study environment lacks PM4Py
    from pm4py.objects.ocel.importer.sqlite.variants import ocel20
    from pm4py.objects.ocel.validation import ocel20_rel_validation
except ImportError:
    pass


def validate(folder, out, live_audit=True):
    """Command `all`: each check in its own process."""
    if json.loads((folder / "manifest.json").read_text())["status"] != "complete":
        raise SystemExit(f"{folder} holds no finished extraction")
    out.mkdir(parents=True, exist_ok=True)
    for command, output in (("integrity", "integrity.json"), ("history", "ocel-history-check.json"),
                            *([("audit", "audit.json")] if live_audit else [])):
        subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), command, str(folder), "--out", str(out / output)], check=True)


# integrity
NOT_FROM_THE_TIMELINE = ("pushed", "released", "prereleased")   # from the repository activity list and from the releases


def integrity(study):
    with connect_duckdb(study.db, read_only=True) as c:
        def q(sql):
            return c.sql(sql).fetchall()
        names = [name for name, in q("select table_name from information_schema.tables where table_schema='main' and table_type='BASE TABLE'")]
        counts = {name: q(f"select count(*) from main.{name}")[0][0] for name in names}
        duplicates = {name: q(f"select count(*)-count(distinct id) from main.{name}")[0][0] for name in names}
        global_ids = " union all ".join(f"select id from main.{name}" for name in names)
        global_duplicate_ids = q(f"select count(*)-count(distinct id) from ({global_ids}) ids")[0][0]
        refs = {
            "events": {"event_type_id": "event_types"}, "objects": {"object_type_id": "object_types"},
            "event_to_object": {"event_id": "events", "object_id": "objects", "qualifier_id": "relation_qualifiers"},
            "object_to_object": {"source_object_id": "objects", "target_object_id": "objects", "qualifier_id": "relation_qualifiers"},
            "event_attributes": {"event_type_id": "event_types"}, "object_attributes": {"object_type_id": "object_types"},
            "event_attribute_values": {"event_id": "events", "event_attribute_id": "event_attributes"},
            "object_attribute_values": {"object_id": "objects", "object_attribute_id": "object_attributes"},
            "event_to_object_attribute_value": {"event_id": "events", "object_attribute_value_id": "object_attribute_values", "qualifier_id": "relation_qualifiers"}}
        orphans = {f"{t}.{col}": q(f"select count(*) from main.{t} l left join main.{target} r on l.{col}=r.id where r.id is null")[0][0]
                   for t, cols in refs.items() for col, target in cols.items()}
        native_e2o = Counter(q("""select cast(l.event_id as varchar),cast(l.object_id as varchar),q.description
            from main.event_to_object l join main.relation_qualifiers q on q.id=l.qualifier_id"""))
        native_o2o = set(q("""select cast(l.source_object_id as varchar),cast(l.target_object_id as varchar),q.description
            from main.object_to_object l join main.relation_qualifiers q on q.id=l.qualifier_id"""))
        missing_times = {t: q(f"select count(*) from main.{t} where timestamp is null")[0][0]
                         for t in ("events", "object_to_object", "object_attribute_values")}
    with closing(open_ocel(study.sqlite)) as lite:
        e2o = Counter(lite.execute("select ocel_event_id,ocel_object_id,ocel_qualifier from event_object"))
        o2o = Counter(lite.execute("select ocel_source_id,ocel_target_id,ocel_qualifier from object_object"))
        by_type = {}
        exported_events = {}
        for base in ("event", "object"):
            for typ, suffix in type_tables(lite, base).items():
                table = '"' + (base + "_" + suffix).replace('"', '""') + '"'
                base_ids = Counter(r[0] for r in lite.execute(f"select ocel_id from {base} where ocel_type=?", (typ,)))
                typed = Counter(r[0] for r in lite.execute(f"select ocel_id from {table}"))
                by_type[f"{base}_{suffix}"] = (base_ids == typed if base == "event" else set(base_ids) == set(typed))
                if base == "event":
                    exported_events.update({str(eid): (typ, dt(ts)) for eid, ts in lite.execute(f"select ocel_id,ocel_time from {table}")})
        ids = {t: {r[0] for r in lite.execute(f"select ocel_id from {t}")} for t in ("event", "object")}
        transfer = {"integrity": lite.execute("pragma integrity_check").fetchone()[0],
                    "event_ids_equal": ids["event"] == set(map(str, study.events)),
                    "event_activity_time_by_id_equal": exported_events == {str(e.id): (e.activity, e.time) for e in study.events.values()},
                    "object_ids_equal": ids["object"] == set(map(str, study.objects)),
                    "e2o_values_multiplicity_equal": native_e2o == e2o, "o2o_distinct_triples_equal": Counter(native_o2o) == o2o,
                    "typed_tables_disagree": [t for t, ok in by_type.items() if not ok],
                    "dangling_e2o": sum(v for (e, o, _), v in e2o.items() if e not in ids["event"] or o not in ids["object"]),
                    "dangling_o2o": sum(v for (a, b, _), v in o2o.items() if a not in ids["object"] or b not in ids["object"])}
    mismatched = []
    for n, item in study.items.items():
        if n not in study.complete:
            continue
        expected = Counter({("created", dt(item["header"]["created_at"])): 1})
        for raw in item["timeline"]:
            a, ts = source_activity(raw)
            if a and ts:
                expected[a, ts] += 1
        if expected != Counter((e.activity, e.time) for e in study.traces[n] if e.activity not in NOT_FROM_THE_TIMELINE):
            mismatched.append(n)
    # an item recorded twice (the listing repeats an item when a new one shifts its pages while it is read)
    twice = sorted(n for n, k in Counter(i["header"]["number"] for i in study.source["items"]).items() if k > 1)
    # each item's object type against GitHub's payload, which has a `pull_request` field for a pull request
    types = {int(d.lstrip("#")): t for t, d in study.objects.values() if t in ITEM_TYPES}
    wrong_type = sorted(n for n in study.complete
                        if types.get(n) != ("pull_request" if study.items[n]["header"]["kind"] == "pr" else "issue"))
    # the state at the end of the events, with the closings added from `closed_at`, against GitHub's header
    final_state = {}
    for n, item in study.items.items():
        changes = [raw["event"] for raw in item["timeline"] if raw.get("event") in ("closed", "reopened")]
        state = "closed" if changes and changes[-1] == "closed" else "open"
        merged = any(raw.get("event") == "merged" for raw in item["timeline"])
        head = item["header"]
        if state != head["state"] or merged != bool(head.get("merged_at")):
            final_state[n] = {"events": state + (", merged" if merged else ""),
                              "github": head["state"] + (", merged" if head.get("merged_at") else ""), "closed_at": head.get("closed_at")}
    added = added_fields(study)
    report = {"repository": study.source["repository"], "native_counts": counts, "duplicate_ids": duplicates,
              "ids_shared_across_tables": global_duplicate_ids, "dangling_refs": orphans, "missing_timestamps": missing_times,
              "sqlite": transfer, "recorded_payloads": {"items": len(study.items), "items_recorded_twice": twice,
                                                        "skipped_by_the_extraction": sorted(study.source["skipped"]),
                                                        "links_the_extraction_could_not_make": study.source.get("links_unresolved", {}),
                                                        "items_whose_events_differ_from_the_record": mismatched,
                                                        "items_whose_type_differs_from_github": wrong_type,
                                                        "events_added_to_the_timeline_by_source": dict(Counter(
                                                            e["completed_from"] for i in study.items.values() for e in i["timeline"]
                                                            if e.get("completed_from"))),
                                                        "closings_added_from_closed_at": sum(
                                                            1 for i in study.items.values() for e in i["timeline"] if e.get("inferred_from"))},
              "final_state_differs_from_github": final_state, "added_fields": added}
    report["failed"] = ([f"duplicate ids in {k}" for k, v in duplicates.items() if v] + [f"dangling {k}" for k, v in orphans.items() if v]
                        + [f"missing times in {k}" for k, v in missing_times.items() if v]
                        + (["ids shared across tables"] if global_duplicate_ids else [])
                        + [f"sqlite {k}: {v}" for k, v in transfer.items() if v is False or (k == "integrity" and v != "ok")
                           or (k != "integrity" and not isinstance(v, bool) and v)]
                        + ([f"{len(mismatched)} items whose events differ from the recorded payloads"] if mismatched else [])
                        + ([f"{len(wrong_type)} items whose object type differs from GitHub's"] if wrong_type else [])
                        + ([f"items recorded twice: {twice}"] if twice else [])
                        + ([f"links that the extraction could not make: {len(study.source['links_unresolved'])} (see recorded_payloads)"]
                           if study.source.get("links_unresolved") else [])
                        + [f"{k}: {len(v)} items differ from the record" for k, v in added["differ"].items() if v])
    return report


# What the review list and GraphQL add (PyStack't's `_enrich_batch`), against the record
ADDED_EVENT_ATTRIBUTES = ("commands", "via_app", "status_from", "status_to", "automated", "base_from", "base_to")
DETAIL_LINKS = ("project", "issue_type", "previous_issue_type", "linked", "sub_issue", "parent", "blocked_by", "blocking",
                "canonical", "duplicate", "closer", "duplicate_of")
PULL_REQUEST_ATTRIBUTES = ("head_branch", "from_fork", "base_branch", "additions", "deletions", "changed_files")


def recorded_additions(study, n):
    """(activity, time, field, value) of what the record says PyStack't adds to the events of item n: the attributes
    ADDED_EVENT_ATTRIBUTES, and the links DETAIL_LINKS with the key of the linked object."""
    repo, item, out = study.source["repository"].lower(), study.items[n], Counter()

    def key(payload):
        full = (payload.get("repository") or {}).get("full_name")
        number = payload.get("number")
        return f"#{number}" if (full or "").lower() == repo and number in study.complete else f"external:{full}#{number}"
    created, issue = dt(item["header"]["created_at"]), item["issue"]
    if issue.get("commands"):
        out["created", created, "commands", "\n".join(issue["commands"])] += 1
    if issue.get("performed_via_github_app"):
        out["created", created, "via_app", issue["performed_via_github_app"]["slug"]] += 1
    for raw in item["timeline"]:
        a, t = source_activity(raw)
        if not (a and t):
            continue
        d = raw.get("details") or {}
        values = {"commands": "\n".join(raw["commands"]) if raw.get("commands") else None,
                  "via_app": (raw.get("performed_via_github_app") or {}).get("slug"),
                  "automated": None if d.get("automated") is None else str(d["automated"]).lower(),
                  **{k: d.get(k) for k in ("status_from", "status_to", "base_from", "base_to")}}
        out.update((a, t, k, v) for k, v in values.items() if v is not None)
        if (d.get("project") or {}).get("url"):
            out[a, t, "project", f"project:{d['project']['url']}"] += 1
        for k, q in (("issue_type", "issue_type"), ("issue_type_from", "previous_issue_type")):
            if d.get(k):
                out[a, t, q, f"issue_type:{d[k]}"] += 1
        for k, q in (("target", d.get("qualifier")), ("closer", "closer"), ("duplicate_of", "duplicate_of")):
            if d.get(k) and q:
                out[a, t, q, key(d[k])] += 1
    return out


def added_fields(study):
    """The log against the record for what the review list and GraphQL add: event attributes and links per item
    (`recorded_additions`), each pull request's branches and diff (PULL_REQUEST_ATTRIBUTES, and its changed files),
    and the `released` and `prereleased` events, computed from the recorded releases and merges as PyStack't does."""
    with connect_duckdb(study.db, read_only=True) as c:
        attributes = defaultdict(list)
        for eid, name, value in c.sql(f"""select v.event_id, a.description, v.attribute_value from main.event_attribute_values v
                join main.event_attributes a on a.id = v.event_attribute_id where a.description in {tuple(ADDED_EVENT_ATTRIBUTES)}""").fetchall():
            attributes[eid].append((name, value))
        values = defaultdict(Counter)
        for desc, name, ts, value in c.sql(f"""select o.description, a.description, v.timestamp, v.attribute_value
                from main.object_attribute_values v join main.object_attributes a on a.id = v.object_attribute_id
                join main.objects o on o.id = v.object_id join main.object_types t on t.id = o.object_type_id
                where t.description = 'pull_request' and a.description in {tuple(PULL_REQUEST_ATTRIBUTES)}""").fetchall():
            values[desc][name, ts, value] += 1
        files = defaultdict(set)
        for source, target in c.sql("""select s.description, g.description from main.object_to_object r
                join main.relation_qualifiers q on q.id = r.qualifier_id and q.description = 'changed'
                join main.objects s on s.id = r.source_object_id join main.objects g on g.id = r.target_object_id""").fetchall():
            files[source].add(target)
    differ = {"event attributes and links": [], "pull request branches and diff": [], "released events": []}
    heads = {h["number"]: h for h in study.source.get("pull_heads", [])}
    listing = defaultdict(list)   # sha -> the recorded releases that list it, oldest first
    for release in study.source.get("releases", []):
        for sha in release["commits"] or []:
            listing[sha].append(release)
    for n in sorted(study.complete):
        logged = Counter()
        for e in study.traces[n]:
            logged.update((e.activity, e.time, k, v) for k, v in attributes.get(e.id, ()))
            logged.update((e.activity, e.time, q, study.objects[o][1]) for q in DETAIL_LINKS for o in e.links.get(q, ()))
        if logged != recorded_additions(study, n):
            differ["event attributes and links"].append(n)
        if study.header(n)["kind"] != "pr":
            continue
        item, head = study.items[n], heads.get(n, {})
        opened = dt(item["header"]["created_at"])
        changes = [(source_activity(r)[1], r["details"].get("base_from"), r["details"].get("base_to")) for r in item["timeline"]
                   if r.get("event") in ("base_ref_changed", "automatic_base_change_succeeded") and (r.get("details") or {}).get("base_from")
                   and r["details"].get("base_to")]
        diff = item["issue"].get("diff") or {}
        expected = Counter({(k, opened, v): 1 for k, v in (
            ("head_branch", head.get("head_ref")), ("from_fork", None if head.get("from_fork") is None else str(head["from_fork"]).lower()),
            ("base_branch", changes[0][1] if changes else head.get("base_ref")),
            *((k, None if diff.get(k) is None else str(diff[k])) for k in ("additions", "deletions", "changed_files"))) if v is not None})
        expected.update(("base_branch", t, after) for t, _, after in changes)
        if values.get(f"#{n}", Counter()) != expected or files.get(f"#{n}", set()) != {f"file:{p}" for p in diff.get("files") or []}:
            differ["pull request branches and diff"].append(n)
        # the first release and the first full release that list the merge commit, of those published at or after the merge
        merge = next((r for r in item["timeline"] if r.get("event") == "merged" and r.get("commit_id")), None)
        after = [r for r in listing.get(merge["commit_id"], [])
                 if dt(r["published_at"]) >= source_activity(merge)[1]] if merge else []
        earliest = after[0] if after else None
        wanted = sorted((activity, dt(release["published_at"]), f"release:{release['tag_name']}") for activity, release in (
            ("prereleased", earliest if earliest and earliest["prerelease"] else None),
            ("released", next((r for r in after if not r["prerelease"]), None))) if release)
        got = sorted((e.activity, e.time, study.objects[o][1]) for e in study.traces[n] if e.activity in ("released", "prereleased")
                     for o in e.links["release"])
        if got != wanted:
            differ["released events"].append(n)
    return {"differ": differ, "items_with_added_event_fields": sum(bool(recorded_additions(study, n)) for n in study.complete),
            "releases": len(study.source.get("releases", []))}


# ocel
def ocel_validation(path):
    """PM4Py's relational checks, and whether PM4Py's import gives every event, event-to-object link, object and
    object-to-object relation, less the objects that no event links to and their relations, which PM4Py leaves out."""
    passed, failed = ocel20_rel_validation.apply(str(path))
    with closing(open_ocel(path)) as db:
        counts = {t: db.execute("select count(*) from " + t).fetchone()[0]
                  for t in ("event", "object", "event_object", "object_object")}
        objects = dict(db.execute("select ocel_id, ocel_type from object"))
        stored_e2o = Counter(db.execute("select ocel_event_id,ocel_object_id,ocel_qualifier from event_object"))
        stored_o2o = Counter(db.execute("select ocel_source_id,ocel_target_id,ocel_qualifier from object_object"))
        unlinked = {o for (o,) in db.execute("select ocel_id from object where ocel_id not in (select ocel_object_id from event_object)")}
    expected_objects = {(o, t) for o, t in objects.items() if o not in unlinked}
    expected_o2o = Counter({k: n for k, n in stored_o2o.items() if k[0] not in unlinked and k[1] not in unlinked})
    report = {"pm4py": version("pm4py"), "sqlite": sqlite3.sqlite_version, "schema_passed": passed, "schema_failed": failed,
              "stored": counts, "objects_without_event_links": dict(Counter(objects[o] for o in unlinked)),
              "relations_of_objects_without_event_links": sum(stored_o2o.values()) - sum(expected_o2o.values())}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            log = ocel20.apply(str(path), parameters={"validation": True, "except_if_invalid": True})
        o2o = Counter(log.o2o[[log.object_id_column, log.object_id_column + "_2", log.qualifier]].itertuples(index=False, name=None)) if len(log.o2o) else Counter()
        report["strict_import"] = {
            "events": len(log.events), "objects": len(log.objects), "e2o": len(log.relations), "o2o": len(log.o2o),
            "events_equal": len(log.events) == counts["event"],
            "e2o_equal": Counter(log.relations[[log.event_id_column, log.object_id_column, log.qualifier]].itertuples(index=False, name=None)) == stored_e2o,
            "objects_equal_less_those_without_events": set(log.objects[[log.object_id_column, log.object_type_column]].itertuples(index=False, name=None)) == expected_objects,
            "o2o_equal_less_those_of_objects_without_events": o2o == expected_o2o}
    except Exception as exc:
        report["strict_import"] = {"opened": False, "error": str(exc)}
    report["passed"] = not failed and all(v for k, v in report["strict_import"].items() if k.endswith(("_equal", "_events")) or k == "opened")
    return report


# history
def from_duckdb(db):
    """The dated history of the relations whose source is an object of the log (not an `external_issue`), less the files
    of a pull request's diff at extraction (`changed`), which no event dates."""
    with connect_duckdb(db, read_only=True) as c:
        rows = c.sql("""select o.source_object_id, o.target_object_id, q.description, o.timestamp, o.qualifier_value is null
            from main.object_to_object o join main.relation_qualifiers q on q.id = o.qualifier_id
            join main.objects s on s.id = o.source_object_id join main.object_types t on t.id = s.object_type_id
            where t.description <> 'external_issue' and q.description <> 'changed'""").fetchall()
    return Counter((str(s), str(t), q, ts.strftime("%Y-%m-%d %H:%M:%S"), "remove" if removed else "add") for s, t, q, ts, removed in rows)


def from_ocel(sqlite):
    with closing(open_ocel(sqlite)) as db:
        types = type_tables(db, "event")
        object_type = dict(db.execute("select ocel_id, ocel_type from object"))
        out = Counter()
        for event_type in RELATION_ADDS + RELATION_REMOVALS:
            if event_type not in types:
                continue
            times = dict(db.execute(f'select ocel_id, ocel_time from "event_{types[event_type]}"'))
            links = db.execute("""select eo.ocel_event_id, eo.ocel_object_id, eo.ocel_qualifier from event_object eo
                join event e on e.ocel_id = eo.ocel_event_id where e.ocel_type = ?""", (event_type,)).fetchall()
            by_event = {}
            for eid, oid, q in links:
                by_event.setdefault(eid, []).append((oid, q))
            for eid, objs in by_event.items():
                issue = next((o for o, q in objs if q in OWN_ITEM and object_type[o] in ITEM_TYPES), None)
                for oid, q in objs:
                    if q in RELATION_TARGETS and oid != issue:
                        action = "remove" if event_type in RELATION_REMOVALS else "add"
                        out[(issue, oid, RELATION_TARGETS[q], str(times[eid])[:19], action)] += 1
    return out


def check(folder):
    native = from_duckdb(Path(folder) / "events.duckdb")
    recovered = from_ocel(Path(folder) / "ocel.sqlite")
    missing, extra = native - recovered, recovered - native
    return {"native_dated_rows": sum(native.values()), "recovered_from_ocel_events": sum(recovered.values()),
            "by_qualifier_and_action": dict(Counter(f"{k[2]} {k[4]}" for k in native.elements())),
            "missing_from_ocel": sum(missing.values()), "only_in_ocel": sum(extra.values()),
            "examples_missing": [list(k) for k in list(missing)[:3]], "examples_extra": [list(k) for k in list(extra)[:3]],
            "recoverable": not missing and not extra}


# live checks
def session():
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {github_token()}", "Accept": "application/vnd.github+json",
                      "X-GitHub-Api-Version": "2022-11-28"})
    return s


def get(s, url):
    """One GET, retried on rate limits and server errors. Any other failure raises an error."""
    for i in range(4):
        resp = s.get(url, timeout=(8, 40))
        if resp.status_code not in (429, 500, 502, 503, 504) or i == 3:
            resp.raise_for_status()
            return resp
        time.sleep(int(resp.headers.get("Retry-After", 2 ** i)))


def pages(s, url):
    out = []
    while url:
        resp = get(s, url)
        out += resp.json()
        url = resp.links.get("next", {}).get("url")
    return out


def strata(study, n):
    head = study.header(n)
    acts = {e.get("event") for e in study.items[n]["timeline"]}
    labels = ["issue" if head["kind"] == "issue" else "merged_pr" if head.get("merged_at") else "unmerged_pr"]
    labels += [k for k, a in (("reviewed", "reviewed"), ("reopened", "reopened"), ("cross_reference", "cross-referenced")) if a in acts]
    if head["state"] == "open":
        labels.append("open")
    if any(study.bot(e) for e in study.traces[n]):
        labels.append("bot_activity")
    return labels


def select(study, count):
    rng = random.Random(2027)
    numbers = sorted(study.complete)
    rng.shuffle(numbers)
    buckets = {k: [n for n in numbers if k in strata(study, n)] for k in
               ("open", "reopened", "unmerged_pr", "issue", "merged_pr", "reviewed", "bot_activity", "cross_reference")}
    chosen = []
    while len(chosen) < min(count, len(numbers)):
        before = len(chosen)
        for candidates in buckets.values():
            candidate = next((n for n in candidates if n not in chosen), None)
            if candidate is not None and len(chosen) < count:
                chosen.append(candidate)
        if before == len(chosen):
            break
    return chosen, {k: len(v) for k, v in buckets.items()}


def one_event_per_comment(raw):
    """`line-commented` and `commit-commented` records as one event per comment, as PyStack't's `_get_events` reads them."""
    for e in raw:
        if e.get("event") in ("line-commented", "commit-commented"):
            yield from ({"event": e["event"], "created_at": c.get("created_at"), "actor": c.get("user")} for c in e.get("comments") or [])
        else:
            yield e


def role_keys(raw):
    """The accounts and commits PyStack't links, from the live timeline (unresolved commit identities are not scored)."""
    for e in raw:
        a, t = source_activity(e)
        if not t or not a:
            continue
        actors = [("actor", e.get("user") if a == "reviewed" else e.get("actor"))] if a != "committed" else []
        if a in ("assigned", "unassigned"):
            actors.append(("assignee", e.get("assignee")))
        if a in ("review_requested", "review_request_removed"):
            actors.extend((k, e.get(k)) for k in ("requested_team", "requested_reviewer"))
        for role, actor in actors:
            if actor and actor.get("id") is not None:
                yield a, t, role, ("team:" if role == "requested_team" else "user:") + str(actor["id"])
        if a == "committed" and e.get("sha"):
            yield a, t, "commit", "sha:" + e["sha"]


COMMAND_LINE = re.compile(r"/[A-Za-z][A-Za-z0-9-]*(?:\s.*)?")


def command_lines(text):
    """The command lines of a text as the extraction keeps them, written here again to check PyStack't's: the lines
    that start with /word, outside HTML comments, cut at 100 characters, one per line (None if there are none)."""
    lines = (line.rstrip() for line in re.sub(r"<!--.*?-->", "", text or "", flags=re.S).splitlines())
    return "\n".join(line[:100] for line in lines if COMMAND_LINE.fullmatch(line)) or None


def audit(study, count):
    """Re-fetch a stratified sample and compare it with the log: header, events (activity, time), linked accounts and
    commits, and the command lines of the comments and reviews never edited (whose text now is the text as first
    written). Differences can also be changes on GitHub since the extraction."""
    chosen, pool = select(study, count)
    repo = study.source["repository"]
    root = f"https://api.github.com/repos/{repo}"
    out = []
    with connect_duckdb(study.db, read_only=True) as c:
        commands = dict(c.sql("""select v.event_id, v.attribute_value from main.event_attribute_values v
            join main.event_attributes a on a.id = v.event_attribute_id where a.description = 'commands'""").fetchall())
    with session() as s:
        for n in chosen:
            head = get(s, f"{root}/issues/{n}").json()
            # as the extraction reads it: one event per grouped comment, and the events it added past GitHub's listing
            # limit or from `closed_at` (taken from the record, since the timeline does not list them)
            raw = list(one_event_per_comment(pages(s, f"{root}/issues/{n}/timeline?per_page=100")))
            raw += [e for e in study.items[n]["timeline"] if e.get("completed_from") or e.get("inferred_from")]
            expected = Counter({("created", dt(head["created_at"])): 1})
            unsupported = Counter()
            for (a, t), num in Counter(source_activity(e) for e in raw).items():
                if a and t:
                    expected[a, t] += num
                else:
                    unsupported[str(a)] += num
            actual = Counter((e.activity, e.time) for e in study.traces[n] if e.activity not in NOT_FROM_THE_TIMELINE)
            target, observed = Counter(role_keys(raw)), Counter()
            for event in (e for e in study.traces[n] if e.activity not in NOT_FROM_THE_TIMELINE):
                for role, objects in event.links.items():
                    for o in objects:
                        typ, desc = study.objects[o]
                        if event.activity == "committed" and typ == "commit":
                            observed[event.activity, event.time, "commit", desc] += 1
                        elif role in ("actor", "requested_team", "requested_reviewer", "assignee"):
                            observed[event.activity, event.time, role, desc] += 1
            unedited = Counter((a, t, command_lines(e.get("body"))) for e in raw for a, t in [source_activity(e)]
                               if a in ("commented", "reviewed") and e.get("updated_at") == e.get("created_at" if a == "commented" else "submitted_at"))
            logged = Counter((e.activity, e.time, commands.get(e.id)) for e in study.traces[n]
                             if (e.activity, e.time) in {(a, t) for a, t, _ in unedited})
            out.append({"number": n, "url": head["html_url"], "strata": strata(study, n),
                        "kind_agrees": study.header(n)["kind"] == ("pr" if head.get("pull_request") else "issue"),
                        "created_at_agrees": study.header(n)["created_at"] == head["created_at"],
                        "closed_at_agrees": study.header(n).get("closed_at") == head.get("closed_at"),
                        "live_timeline": len(raw), "mapped_events": actual.total(), "unsupported": dict(unsupported),
                        "missing_expected_events": (expected - actual).total(), "extra_mapped_events": (actual - expected).total(),
                        "verified_role_instances": (target & observed).total(), "missing_expected_roles": (target - observed).total(),
                        "extra_mapped_roles": (observed - target).total(),
                        "unedited_texts": unedited.total(), "unedited_texts_with_other_commands": (unedited - logged).total()})
    return {"repository": repo, "audited_utc": datetime.now(timezone.utc).isoformat(), "stratum_population": pool, "rows": out}


def check_reviews(study, n, seed):
    """Sampled pull requests with reviews: the `reviewed` events of the timeline against GitHub's review list."""
    repo = study.source["repository"]
    prs = [i for k, i in study.items.items() if k in study.complete and i["header"]["kind"] == "pr"
           and any(e.get("event") == "reviewed" for e in i["timeline"])]
    random.Random(seed).shuffle(prs)
    rows, missing = [], Counter()
    with session() as s:
        for it in prs[:n]:
            num = it["header"]["number"]
            tl = {e["id"] for e in it["timeline"] if e.get("event") == "reviewed" and e.get("id")}
            api = pages(s, f"https://api.github.com/repos/{repo}/pulls/{num}/reviews?per_page=100")
            absent = [r for r in api if r["id"] not in tl]
            author = it["issue"]["user"].get("id")
            for r in absent:
                kind = "pending" if r["state"] == "PENDING" else ("inline-only comment (empty body)" if r["state"] == "COMMENTED" and not (r.get("body") or "").strip() else r["state"].lower())
                missing[kind] += 1
                missing["by PR author" if (r.get("user") or {}).get("id") == author else "by someone else"] += 1
            firsts = {}
            for r in api:
                uid = (r.get("user") or {}).get("id")
                if uid != author and r.get("submitted_at") and (uid not in firsts or r["submitted_at"] < firsts[uid]["submitted_at"]):
                    firsts[uid] = r
            missing["non-author first reviews absent from timeline"] += sum(1 for r in firsts.values() if r["id"] not in tl)
            rows.append({"number": num, "timeline_reviewed": len(tl), "reviews_endpoint": len(api), "absent_from_timeline": len(absent)})
    return {"repository": repo, "sampled_prs": len(rows), "timeline_reviewed": sum(r["timeline_reviewed"] for r in rows),
            "reviews_endpoint": sum(r["reviews_endpoint"] for r in rows), "absent_by_kind": dict(missing), "rows": rows}


# command line
def write(path, report, failed=None):
    path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    if failed:
        raise SystemExit(f"{path.name}: " + ", ".join(failed))


def parser(description, folder_help="extraction folder (events.duckdb, ocel.sqlite, source.json.gz, manifest.json)"):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("folder", type=Path, help=folder_help)
    p.add_argument("--out", type=Path, required=True)
    return p


def cmd_all(argv=None):
    p = parser("Validate a finished extraction, one check at a time.")
    p.add_argument("--offline", action="store_true", help="leave out the live audit")
    a = p.parse_args(argv)
    validate(a.folder, a.out, not a.offline)


def cmd_integrity(argv=None):
    a = parser("The DuckDB tables, their OCEL transfer, and the log against the recorded payloads.").parse_args(argv)
    r = integrity(Study(a.folder, extraction=a.folder))
    write(a.out, r, r["failed"])


def cmd_ocel(argv=None):
    a = parser("PM4Py's OCEL 2.0 checks of an OCEL file, and what PM4Py opens.", "OCEL 2.0 SQLite file").parse_args(argv)
    write(a.out, ocel_validation(a.folder))


def cmd_history(argv=None):
    a = parser("Does the OCEL 2.0 file still tell who was assigned or asked to review when?").parse_args(argv)
    r = check(a.folder)
    write(a.out, r, [] if r["recoverable"] else [f"{r['missing_from_ocel']} dated rows missing, {r['only_in_ocel']} extra"])


def cmd_audit(argv=None):
    p = parser("Re-fetch a stratified sample via GitHub REST and compare it with the log.")
    p.add_argument("--count", type=int, default=30)
    a = p.parse_args(argv)
    write(a.out, audit(Study(a.folder, extraction=a.folder), a.count))


def cmd_reviews(argv=None):
    p = parser("The `reviewed` timeline events of sampled pull requests against GitHub's review list.")
    p.add_argument("--n", type=int, default=30)
    p.add_argument("--seed", type=int, default=2027)
    a = p.parse_args(argv)
    write(a.out, check_reviews(Study(a.folder, extraction=a.folder), a.n, a.seed))


COMMANDS = {"all": cmd_all, "integrity": cmd_integrity, "ocel": cmd_ocel, "history": cmd_history, "audit": cmd_audit,
            "reviews": cmd_reviews}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
