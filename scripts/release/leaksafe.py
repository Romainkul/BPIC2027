"""The two variants of the release, how the leak-safe one is made, and the leak audit.

  full       PyStack't's output: the Stack't tables (DuckDB) with one added event attribute, `author_history`, and their
             OCEL 2.0 export. Each variant computes `author_history` from its own events. Fields that show something
             before it was known are kept and listed (LEAKING_FIELDS).
  leak-safe  the same tables with the fields that show something before it was known removed or replaced, and their
             OCEL 2.0 export, so that a model or a time-based analysis cannot use the future through them. The two
             kinds of such values that it keeps, events without an actor and the values at extraction of accounts,
             teams and the items outside the log that identify them, are in LEAKING_FIELDS too (`kept`, with the
             reason), and the audit counts the events without an actor.

`build_variants` (run by `release.py variants`) reads <extraction>/events.duckdb, an extraction of every item in any
state with branch updates (see extraction/record.OPTIONS), and writes <out>/<variant>/<name>.duckdb and
<name>.ocel.sqlite. Both OCEL files are made by PyStack't's own exporter from the DuckDB file next to them.

The leak-safe tables differ from the full ones as follows (`make_leak_safe`, then `renumber_in_time_order`):
  1. `author_association`, GitHub's value at extraction, is removed. `author_history`, computed as of the event from
     the earlier events that the leak-safe variant keeps, stays.
  2. `committed` events are removed: their time is git metadata, which predates the push and is rewritten by rebases.
     A commit is linked (qualifier `contains`) from the `merged` event of its pull request, where the commit list is
     final because a merge cannot be undone, so that the commit starts at its earliest merge (fix 8), with its relation
     `committed_by` (commit -> git identity) and the git date as the attribute `committer_date`. Commits of pull
     requests never merged are left out: a closing can be followed by a reopening, so a commit list shown at a closing
     would tell a final closing from one that will be reopened.
  3. Object-to-object relations that change over time (review requests, assignments, cross-references) are removed,
     because OCEL 2.0 stores them without time. Their dated history stays in the events (`review_requested`, `assigned`,
     `cross-referenced`, ...) and in tables/object-relations-dated.csv. `created` and `committed_by` stay, since they
     hold from the moment their source exists. The relation `changed` (pull request -> file) goes too, with the `file`
     objects, which nothing else links: a pull request's changed files are those of its diff at extraction.
  4. Links from `pushed` events (qualifier `head`) and `referenced` events (qualifier `commit`) to commit objects are
     removed. Such a link exists only when the commit survived into a final commit list, so its absence reveals a later
     rewrite. For the same reason the SHAs in event attributes (`commit_id`, `before_sha`, `after_sha`) become
     pseudonyms (`sha-1`, `sha-2`, ..., numbered in the order in which the SHAs first appear, ties in the order of the
     events of fix 10 and then of SHA_ATTRIBUTES), which no commit object and no GitHub page shows. The same SHA keeps
     the same pseudonym, so the heads of successive branch updates and the commit a review saw still match.
  5. Values at extraction are removed: the attributes of `external_issue` (`title`, `state`, `closed_at`, `merged_at`),
     a pull request's branches (`head_branch`, `base_branch`: GitHub renames a branch in the open pull requests when the
     branch is renamed, so a name could show that a pull request was still open then) and diff (`additions`,
     `deletions`, `changed_files`: the final diff of a closed pull request), and `inferred_from` of `closed` events. That
     attribute marks a closing that GitHub has no event for, added from the item's state at extraction, which can only be
     the item's last closing, so it would tell that the item is not reopened. The branches before and after a change of
     the target branch stay, as `base_from` and `base_to` of the change's event.
  6. Events that link an item before the item's opening are removed: branch updates made before their pull request was
     opened (updates count from the branch's creation), the events of a draft issue in a GitHub project before the
     issue made from it was opened, and the events of an item transferred from another repository before the transfer,
     which opens it in this repository and gives it its number there, with the cross-references that it made in other
     items before then. Each shows at its time that an item will be opened.
  7. Deleted accounts. GitHub shows every deleted account as the account `ghost` (GHOST_ID), so the events of an
     account deleted later link it from their time on, which shows the deletion. Every event that links `ghost` or an
     object whose `created` relation points to it (an item, or an item outside the log) is removed, then the other
     events of each assignment or review request that one of these events starts or ends, and then these objects.
  8. Objects start at their first link. PyStack't times an account at its creation, an item outside the log at its
     opening, a team or git identity at 1970-01-01 (no time known) and an item transferred from another repository at
     its opening there, often long before anything in the log links the object, so its presence shows at that time
     that it will be linked. The attribute values of an object that are earlier than its first link (the first event
     that links it, or the first event of an object with a relation to it if that is earlier) move to that link,
     keeping the latest value of each attribute, and each relation is timed no earlier than the first links of its two
     objects. Every account gets the attribute `created_at` at its first link: its creation
     date, empty for git identities and for accounts whose date GitHub does not give. Git identities, which have no
     other attribute, thus get a time too.
  9. The export copy that PyStack't leaves inside the DuckDB file (schema `ocel2`) is not shipped in either
     variant.
 10. Ids follow time. PyStack't numbers every row of every table from one counter while it works through the items one
     by one, so the ids of an item form one block whose size is its whole history, future included, and rows are stored
     in that order. The leak-safe variant numbers all rows anew in one sequence (SEQUENCE). Types, attributes and
     qualifiers come by name, objects by the time of their initial row (ties by a hash of their key), then their
     attribute values, events by time (ties by a hash of their item's key, then in the original order, which within an
     item is GitHub's, with the events that PyStack't adds to GitHub's timeline after GitHub's own of the same
     second), the rows that belong to an event, and object-to-object rows by time. Every table is stored in id order.
     The ids therefore differ from the full variant's: join the two by the objects' own keys (`number`, `sha`, `id`,
     `url`).
 11. Events that lost what they refer to are removed. PyStack't takes the other item of a link between items
     (`connected`, a sub-issue, a parent, a blocking or blocked issue, a duplicate mark), the project of a board event and
     the issue type of an issue type event from GraphQL, which no longer gives one that was deleted or is no longer
     visible, so an event without it would show a later deletion (REFERRING_EVENTS).

Fixes 6, 7 and 11 run before fix 4, so that the pseudonyms number only the SHAs that stay, fix 8 after every removal,
since the links that stay decide the times, and fix 10 last. Before fix 10, `check_commits` checks fix 2 against the
full variant, and `check_before_opening` checks fix 6 against the full variant's OCEL file. After it, `fingerprint`
(independent of ids) checks that the content is unchanged, and `ids_out_of_time_order` that ids follow time. Then
`export_counts` compares each OCEL file with the DuckDB file it was exported from. Titles (dated by their renames),
review states (as submitted) and branch updates (at GitHub's time) need no fix, because PyStack't records them as they
were known, and the audit checks that they stay so. So do the command lines of descriptions, comments and reviews
(taken from each text as first written), the GitHub App behind an event, the statuses of board events and the
`released` and `prereleased` events (at the publication of the first full release and the first prerelease that
contain a merge). Events without an actor, and the
values at extraction of accounts, teams, projects, issue types, releases and the items outside the log that identify
them, are kept (LEAKING_FIELDS).

`audit` checks the OCEL files of a release folder (each variant's log and its training and test logs) for these leaks,
and the DuckDB files for the export copies, `author_association`, `committed` events and SHAs in the columns that only
the DuckDB file has (descriptions and qualifier values). The rest of a DuckDB file is what the OCEL file next to it is
exported from, and `export_counts` compares their counts. Each check reports `ok`, `labelled` (a documented leak of the
full variant) or `LEAK`, and a note gives the counts of the events without an actor that the leak-safe variant
keeps.

  python -B scripts/release/leaksafe.py audit modeler/release --name modeler [--out <file.json>]
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile

from common import (ITEM_TYPES, OWN_ITEM, RELATION_REMOVALS, background_resources, connect_duckdb, event_times, initial_rows,
                    open_ocel, sql_in, type_tables)

background_resources()

STATIC_RELATIONS = ("created", "committed_by")        # hold from the moment their source exists
SURVIVING_COMMIT_LINKS = ("head", "commit")            # E2O to a commit object that exists only if the commit survived
EXTRACTION_TIME_ATTRIBUTES = {"external_issue": ("title", "state", "closed_at", "merged_at"),
                              "pull_request": ("head_branch", "base_branch", "additions", "deletions", "changed_files")}
EXTRACTION_TIME_EVENT_ATTRIBUTES = {"closed": ("inferred_from",)}
SHA_ATTRIBUTES = ("commit_id", "before_sha", "after_sha")   # fix 4: event attributes that hold a SHA
# fix 11: event type -> the qualifiers of the links of which it needs one (to the other item, the project or the issue type)
REFERRING_EVENTS = {**dict.fromkeys(("connected", "disconnected"), ("linked",)),
                    **dict.fromkeys(("sub_issue_added", "sub_issue_removed"), ("sub_issue",)),
                    **dict.fromkeys(("parent_issue_added", "parent_issue_removed"), ("parent",)),
                    **dict.fromkeys(("blocked_by_added", "blocked_by_removed"), ("blocked_by",)),
                    **dict.fromkeys(("blocking_added", "blocking_removed"), ("blocking",)),
                    **dict.fromkeys(("marked_as_duplicate", "unmarked_as_duplicate"), ("canonical", "duplicate")),
                    **dict.fromkeys(("added_to_project_v2", "removed_from_project_v2", "project_v2_item_status_changed",
                                     "converted_from_draft"), ("project",)),
                    **dict.fromkeys(("issue_type_added", "issue_type_removed", "issue_type_changed"), ("issue_type",))}
# author_history: the event types that get a value (with the qualifier of the account whose standing it is), and the
# actions on someone else's item that make a maintainer
HISTORY_EVENTS = {"created": "created", "commented": "actor", "reviewed": "actor", "line-commented": "actor",
                  "commit-commented": "actor"}
GHOST_ID = 10137   # GitHub's account `ghost`, which stands for every deleted account
# fix 7: the events that start a relation that an event of RELATION_REMOVALS ends, and the qualifiers of its target
EPISODE_STARTS, EPISODE_TARGETS = ("assigned", "review_requested"), ("assignee", "requested_reviewer", "requested_team")
MAINTAINER_ACTIONS = ("merged", "closed", "reopened", "labeled", "unlabeled", "assigned", "unassigned", "review_requested",
                      "review_request_removed", "milestoned", "demilestoned", "marked_as_duplicate", "locked")
EXPORT_COPIES = ("ocel2",)
CONTAINS_TEXT = "commit in the final commit list of the pull request this event merges"
REMOVED_TYPES = ("committed",)   # fix 2
ID_TABLES = ("events", "objects", "event_to_object", "object_to_object", "event_attribute_values", "object_attribute_values",
             "event_attributes", "object_attributes", "event_types", "object_types", "relation_qualifiers",
             "event_to_object_attribute_value")

# Fields of the full variant that show something before it was known: (where, field, what it reveals, leak-safe variant)
LEAKING_FIELDS = [
    ("events created, commented, reviewed, line-commented, commit-commented", "author_association",
     "GitHub's value at extraction: a newcomer whose pull request was merged shows CONTRIBUTOR on that pull request",
     "removed, while author_history stays"),
    ("event type committed", "the event and its time",
     "git metadata, which predates the push and is rewritten by rebases and squashes, so a pull request rewritten later "
     "shows its final commits from the start", "commits linked to the merge (contains), commits of pull requests never merged left out"),
    ("object commit", "row time (ocel_time) and attributes",
     "timed at the git date, before the commit reached GitHub", "timed at the earliest merge that lists it (its final commit list)"),
    ("object_object", "assignee, requested_reviewer, requested_team, referenced_by",
     "undated in OCEL 2.0: every relation ever made looks as if it held from the start", "removed, dated in the events and tables"),
    ("event_object", "head (pushed), commit (referenced)",
     "the link exists only when the commit survived into a final commit list", "removed"),
    ("event attributes", "commit_id, before_sha, after_sha",
     "a SHA can be matched with the commit objects, which exist only for commits that survived into a final commit list",
     "replaced by pseudonyms that keep equal SHAs equal"),
    ("object external_issue", "title, state, closed_at, merged_at", "values at extraction", "removed"),
    ("object pull_request", "head_branch, base_branch",
     "names at extraction: GitHub renames a branch in the open pull requests when the branch is renamed, so a name can "
     "show that a pull request was still open then", "removed, while base_from and base_to of a change's event stay"),
    ("object pull_request", "additions, deletions, changed_files, and the file objects with their relations (changed)",
     "the diff at extraction: the final diff of a closed pull request, shown from its opening", "removed"),
    ("events of links between items, board events and issue type events",
     "the other item, the project or the issue type (links qualified linked, sub_issue, parent, blocked_by, blocking, "
     "canonical, duplicate, project, issue_type)",
     "taken from GraphQL, which no longer gives one that was deleted or is no longer visible, so an event without it "
     "shows a later deletion", "the events without it removed"),
    ("event type closed", "inferred_from",
     "marks a closing that GitHub has no event for, added from the item's state at extraction: always the item's last "
     "closing, so it tells that the item is not reopened", "removed"),
    ("events", "no actor link",
     "a closing added from the item's state at extraction has no actor and is always the item's last closing, while only "
     "a few of GitHub's own closings lack an actor, so a closing without an actor can tell that the item is not "
     "reopened. GitHub gives no actor for some events of other types too, perhaps of accounts deleted later",
     "kept, since the events happened then (the audit gives the counts)"),
    ("event_object", "links to an item from events before its opening",
     "branch updates count from the branch's creation, so an update made before its pull request was opened is linked to "
     "it, an issue made from a draft issue in a GitHub project (converted_from_draft) is linked to the draft's earlier "
     "events, such as its addition (added_to_project_v2), and an item transferred from another repository keeps its "
     "events from there and is the source of the cross-references it made there: each shows at its time that an item "
     "will be opened, and a transferred item shows the number that the transfer gives it",
     "the events removed, with their links and attribute values (a transfer opens the item)"),
    ("object user", f"the account ghost (id {GHOST_ID})",
     "GitHub shows every deleted account as this one account, so the events of an account deleted later link it from "
     "their time on, which shows the deletion, and their authors' histories are pooled",
     "removed with every event that links it or an object it created, with those objects, and with the other events of "
     "the assignments and review requests that these events start or end"),
    ("objects", "row time (ocel_time) of accounts, teams, items outside the log and transferred items",
     "an account is timed at its creation, an item outside the log at its opening, a team or git identity at "
     "1970-01-01 and a transferred item at its opening in the other repository, often long before anything in the log "
     "links it, so its presence shows that it will be linked",
     "timed at its first link, with an account's creation date as created_at"),
    ("object user", "login, type, url", "values at extraction (no outcome information found)", "kept in both variants"),
    ("object team", "name, slug, privacy, url", "values at extraction (no outcome information found)", "kept in both variants"),
    ("objects project, issue_type, release", "number, title, url (project), name (issue_type), tag, url (release)",
     "values at extraction, which GitHub keeps no history of", "kept: they identify the object"),
    ("object external_issue", "repository, number, url",
     "the item's place at extraction, which is not the one at the reference if the item was moved later",
     "kept: they identify the object"),
    ("every table", "ids (ocel_id) and the order of rows",
     "extraction order, item by item: an item's ids form one block whose size reflects its whole history",
     "numbered anew in time order (ids differ from the full variant)"),
]

# Fix 10 and the SHA pseudonyms: every event with its time and a hash of its item's key, which orders the events of
# different items at the same second
EVENT_KEYS = f"""select e.id, e.timestamp as t, md5(min(o.description)) as h from main.events e
    join main.event_to_object l on l.event_id = e.id
    join main.relation_qualifiers q on q.id = l.qualifier_id and q.description in {sql_in(OWN_ITEM)}
    join main.objects o on o.id = l.object_id
    join main.object_types ot on ot.id = o.object_type_id and ot.description in {sql_in(ITEM_TYPES)}
    group by e.id, e.timestamp"""
# Fix 10. table -> {column: the table whose new ids it takes}
REMAP = {
    "object_types": {"id": "object_types"},
    "event_types": {"id": "event_types"},
    "relation_qualifiers": {"id": "relation_qualifiers"},
    "object_attributes": {"id": "object_attributes", "object_type_id": "object_types"},
    "event_attributes": {"id": "event_attributes", "event_type_id": "event_types"},
    "objects": {"id": "objects", "object_type_id": "object_types"},
    "object_attribute_values": {"id": "object_attribute_values", "object_id": "objects", "object_attribute_id": "object_attributes"},
    "events": {"id": "events", "event_type_id": "event_types"},
    "event_attribute_values": {"id": "event_attribute_values", "event_id": "events", "event_attribute_id": "event_attributes"},
    "event_to_object": {"id": "event_to_object", "event_id": "events", "object_id": "objects", "qualifier_id": "relation_qualifiers"},
    "object_to_object": {"id": "object_to_object", "source_object_id": "objects", "target_object_id": "objects",
                         "qualifier_id": "relation_qualifiers"},
    "event_to_object_attribute_value": {"id": "event_to_object_attribute_value", "event_id": "events",
                                        "object_attribute_value_id": "object_attribute_values", "qualifier_id": "relation_qualifiers"},
}
# Fix 10. The order of the new sequence: (table, rows with their sort keys, order)
SEQUENCE = [
    ("object_types", "select id as old, description as k from main.object_types", "k, old"),
    ("event_types", "select id as old, description as k from main.event_types", "k, old"),
    ("relation_qualifiers", "select id as old, description as k from main.relation_qualifiers", "k, old"),
    ("object_attributes", """select a.id as old, m.new as t, a.description as k from main.object_attributes a
                             join m_object_types m on m.old = a.object_type_id""", "t, k, old"),
    ("event_attributes", """select a.id as old, m.new as t, a.description as k from main.event_attributes a
                            join m_event_types m on m.old = a.event_type_id""", "t, k, old"),
    ("objects", """select o.id as old, coalesce(min(v.timestamp), timestamp '1970-01-01') as t, md5(o.description) as h
                   from main.objects o left join main.object_attribute_values v on v.object_id = o.id group by o.id, o.description""",
     "t, h, old"),   # old: only for git identities that share a key (no attributes, nothing else to order them by)
    ("object_attribute_values", """select v.id as old, v.timestamp as t, mo.new as o, ma.new as a from main.object_attribute_values v
                                   join m_objects mo on mo.old = v.object_id join m_object_attributes ma on ma.old = v.object_attribute_id""",
     "t, o, a, old"),
    ("events", f"select id as old, t, h from ({EVENT_KEYS})", "t, h, old"),
    ("event_attribute_values", """select v.id as old, me.new as e, ma.new as a from main.event_attribute_values v
                                  join m_events me on me.old = v.event_id join m_event_attributes ma on ma.old = v.event_attribute_id""",
     "e, a, old"),
    ("event_to_object", """select l.id as old, me.new as e, mo.new as o from main.event_to_object l
                           join m_events me on me.old = l.event_id join m_objects mo on mo.old = l.object_id""", "e, o, old"),
    ("object_to_object", "select id as old, timestamp as t from main.object_to_object", "t, old"),
    ("event_to_object_attribute_value", """select x.id as old, me.new as e from main.event_to_object_attribute_value x
                                           join m_events me on me.old = x.event_id""", "e, old"),
]


# ---------------- copies and exports -------------------------------------------------------------------------------
def compact_copy(src, dst):
    """Copy a DuckDB file without PyStack't's export copies (fix 8), into a new file that holds no deleted rows."""
    dst = Path(dst)
    dst.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work.duckdb"
        shutil.copyfile(src, work)
        with connect_duckdb(work) as c:
            for schema in EXPORT_COPIES:
                c.execute(f"drop schema if exists {schema} cascade")
        with connect_duckdb() as c:
            c.execute(f"attach '{work.as_posix()}' as w (read_only)")
            c.execute(f"attach '{dst.as_posix()}' as d")
            c.execute("copy from database w to d")
    return dst


def export_ocel(db, sqlite_path):
    """PyStack't's OCEL 2.0 export of a DuckDB file, made from a copy (the exporter writes a schema into the file)."""
    import pystackt
    sqlite_path = Path(sqlite_path)
    sqlite_path.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "export.duckdb"
        shutil.copyfile(db, copy)
        pystackt.export_to_ocel2(str(copy), "main", "ocel2", str(sqlite_path))
    order_rows(sqlite_path)
    return sqlite_path


def order_key(columns):
    """The order in which `order_rows` stores a table with these columns: by id (as a number), then the rest."""
    num = lambda c: f'cast("{c}" as integer), "{c}"'
    if "ocel_id" in columns:
        rest = [c for c in ("ocel_time", "ocel_changed_field") if c in columns]
        return ", ".join([num("ocel_id")] + [f'"{c}"' for c in rest] + [f'"{c}"' for c in columns if c not in rest and c != "ocel_id"])
    if "ocel_event_id" in columns:
        return ", ".join([num("ocel_event_id"), num("ocel_object_id"), '"ocel_qualifier"'])
    if "ocel_source_id" in columns:
        return ", ".join([num("ocel_source_id"), num("ocel_target_id"), '"ocel_qualifier"'])
    return ", ".join(f'"{c}"' for c in columns)


def order_rows(sqlite_path):
    """Store every table of an OCEL file in id order, rows unchanged. PyStack't's exporter writes rows in whatever order
    its queries return them (unique triples in hash order, pivots in thread order), which can differ between exports.
    In id order, the stored order says nothing that the ids do not (in the leak-safe variant: time order)."""
    s = sqlite3.connect(Path(sqlite_path), isolation_level=None)
    s.execute("pragma foreign_keys = off")
    s.execute("begin")
    for (t,) in s.execute("select name from sqlite_master where type = 'table' and name not like 'sqlite_%'").fetchall():
        columns = [r[1] for r in s.execute(f'pragma table_info("{t}")')]
        s.execute(f'create temp table _ordered as select * from "{t}" order by {order_key(columns)}')
        s.execute(f'delete from "{t}"')
        s.execute(f'insert into "{t}" select * from _ordered order by rowid')
        s.execute("drop table _ordered")
    s.execute("commit")
    s.execute("vacuum")
    s.close()


# ---------------- helpers on the Stack't tables --------------------------------------------------------------------
class Ids:
    """New ids above every id in the file (PyStack't numbers all rows of all tables from one counter)."""
    def __init__(self, c):
        maxima = " union all ".join(f"select max(id) as m from main.{t}" for t in ID_TABLES)
        self.last = c.execute(f"select max(m) from ({maxima})").fetchone()[0] or 0

    def __call__(self):
        self.last += 1
        return self.last


def type_id(c, table, name):
    row = c.execute(f"select id from main.{table} where description = ?", [name]).fetchone()
    return row[0] if row else None


def qualifier(c, ids, name):
    row = c.execute("select id from main.relation_qualifiers where description = ?", [name]).fetchone()
    if row:
        return row[0]
    new = ids()
    c.execute("insert into main.relation_qualifiers values (?, ?, 'varchar')", [new, name])
    return new


def event_attribute(c, ids, event_type, name):
    """Id of a varchar attribute of an event type, added if missing, or None if the event type does not exist."""
    row = c.execute("""select a.id from main.event_attributes a join main.event_types t on t.id = a.event_type_id
                       where t.description = ? and a.description = ?""", [event_type, name]).fetchone()
    if row:
        return row[0]
    event_type_id = type_id(c, "event_types", event_type)
    if event_type_id is None:
        return None
    new = ids()
    c.execute("insert into main.event_attributes values (?, ?, ?, ?)", [new, event_type_id, name, "varchar"])
    return new


def object_attribute(c, ids, object_type, name, datatype="varchar"):
    """Id of an attribute of an object type, added if missing."""
    row = c.execute("""select a.id from main.object_attributes a join main.object_types t on t.id = a.object_type_id
                       where t.description = ? and a.description = ?""", [object_type, name]).fetchone()
    if row:
        return row[0]
    new = ids()
    object_type_id = c.execute("select id from main.object_types where description = ?", [object_type]).fetchone()[0]
    c.execute("insert into main.object_attributes values (?, ?, ?, ?)", [new, object_type_id, name, datatype])
    return new


def drop_object_attribute(c, object_type, name):
    """Remove an attribute of an object type with its values. Returns how many values it had (None: no such attribute)."""
    row = c.execute("""select a.id from main.object_attributes a join main.object_types t on t.id = a.object_type_id
                       where t.description = ? and a.description = ?""", [object_type, name]).fetchone()
    if not row:
        return None
    n = c.execute("select count(*) from main.object_attribute_values where object_attribute_id = ?", [row[0]]).fetchone()[0]
    c.execute("delete from main.object_attribute_values where object_attribute_id = ?", [row[0]])
    c.execute("delete from main.object_attributes where id = ?", [row[0]])
    return n


def drop_event_attribute(c, event_type, name):
    """Remove an attribute of an event type with its values. Returns how many values it had (None: no such attribute)."""
    row = c.execute("""select a.id from main.event_attributes a join main.event_types t on t.id = a.event_type_id
                       where t.description = ? and a.description = ?""", [event_type, name]).fetchone()
    if not row:
        return None
    n = c.execute("select count(*) from main.event_attribute_values where event_attribute_id = ?", [row[0]]).fetchone()[0]
    c.execute("delete from main.event_attribute_values where event_attribute_id = ?", [row[0]])
    c.execute("delete from main.event_attributes where id = ?", [row[0]])
    return n


def remove_orphans(c):
    """The relations from objects that no event links any more (such as the commits of a removed merge), then the
    objects that no event and no relation reaches. Returns the objects removed per type and the relations removed."""
    linked = "select object_id from main.event_to_object"
    relations = c.execute(f"select count(*) from main.object_to_object where source_object_id not in ({linked})").fetchone()[0]
    c.execute(f"delete from main.object_to_object where source_object_id not in ({linked})")
    orphans = c.execute(f"""select o.id, t.description from main.objects o join main.object_types t on t.id = o.object_type_id
        where o.id not in ({linked}) and o.id not in (select target_object_id from main.object_to_object)""").fetchall()
    if orphans:
        c.execute("create temp table orphan (id bigint)")
        c.executemany("insert into orphan values (?)", [(o,) for o, _ in orphans])
        c.execute("delete from main.object_attribute_values where object_id in (select id from orphan)")
        c.execute("delete from main.objects where id in (select id from orphan)")
        c.execute("drop table orphan")
    return {"objects": dict(Counter(t for _, t in orphans)), "relations": relations}


def drop_events(c, table):
    """Remove the events whose ids are in the temporary table `table`, with their links and attribute values."""
    for t in ("event_attribute_values", "event_to_object_attribute_value", "event_to_object"):
        c.execute(f"delete from main.{t} where event_id in (select id from {table})")
    c.execute(f"delete from main.events where id in (select id from {table})")


# ---------------- transformations ----------------------------------------------------------------------------------
def ghosts(s):
    """The OCEL ids of the account `ghost` (GHOST_ID) in an open OCEL file."""
    table = type_tables(s, "object").get("user")
    if table is None or "id" not in [r[1] for r in s.execute(f"pragma table_info('object_{table}')")]:
        return set()
    return {o for (o,) in s.execute(f"select distinct ocel_id from 'object_{table}' where cast(id as integer) = ?", (GHOST_ID,))}


def author_history(ocel_sqlite):
    """{ocel event id: author_history} for the HISTORY_EVENTS: the author's standing as of the event, from earlier events
    of the log in `ocel_sqlite` only: `maintainer` (acted on someone else's item, MAINTAINER_ACTIONS), `contributor` (authored a merged
    pull request), `returning` (opened an issue or pull request), `first-time`. The account `ghost` (GHOST_ID) gets
    none, since it stands for every deleted account."""
    s = open_ocel(ocel_sqlite)
    users = {o for (o,) in s.execute("select ocel_id from object where ocel_type = 'user'")} - ghosts(s)
    tables = type_tables(s, "event")
    author, first_open, first_merge, first_maint = {}, {}, {}, {}
    created = {}
    for e, t, o in s.execute("""select c.ocel_id, c.ocel_time, eo.ocel_object_id from event_created c
                                join event_object eo on eo.ocel_event_id = c.ocel_id and eo.ocel_qualifier = 'created'"""):
        created.setdefault(e, [t, None, None])[1 if o in users else 2] = o
    for t, user, item in created.values():
        author[item] = user
        if user:
            first_open[user] = min(first_open.get(user, t), t)

    def earliest(d, k, t):
        d[k] = min(d.get(k, t), t)
    for t, item in s.execute("""select m.ocel_time, eo.ocel_object_id from event_merged m join event_object eo
                                on eo.ocel_event_id = m.ocel_id and eo.ocel_qualifier = 'timeline_event'"""):
        if author.get(item):
            earliest(first_merge, author[item], t)
    for et in MAINTAINER_ACTIONS:
        if et not in tables:
            continue
        for t, item, actor in s.execute(f"""select x.ocel_time, i.ocel_object_id, a.ocel_object_id from 'event_{tables[et]}' x
                join event_object i on i.ocel_event_id = x.ocel_id and i.ocel_qualifier = 'timeline_event'
                join event_object a on a.ocel_event_id = x.ocel_id and a.ocel_qualifier = 'actor'"""):
            if actor != author.get(item):
                earliest(first_maint, actor, t)
    values = {}
    for et, qual in ((et, qual) for et, qual in HISTORY_EVENTS.items() if et in tables):
        for e, t, user in s.execute(f"""select x.ocel_id, x.ocel_time, eo.ocel_object_id from 'event_{tables[et]}' x
                join event_object eo on eo.ocel_event_id = x.ocel_id and eo.ocel_qualifier = ?""", (qual,)):
            if user not in users:
                continue
            before = lambda d: d.get(user, "9999") < t
            values[e] = ("maintainer" if before(first_maint) else "contributor" if before(first_merge)
                         else "returning" if before(first_open) else "first-time")
    s.close()
    return values


def add_author_history(db, values):
    """Add `author_history` ({event id: value}, see `author_history`) to the HISTORY_EVENTS of a DuckDB file."""
    with connect_duckdb(db) as c:
        ids = Ids(c)
        c.execute("begin")
        rows = []
        for et in HISTORY_EVENTS:
            attribute = event_attribute(c, ids, et, "author_history")
            if attribute is None:
                continue
            c.execute("delete from main.event_attribute_values where event_attribute_id = ?", [attribute])
            for (event,) in c.execute("""select e.id from main.events e join main.event_types t on t.id = e.event_type_id
                                         where t.description = ? order by e.id""", [et]).fetchall():
                if values.get(str(event)) is not None:
                    rows.append((ids(), event, attribute, values[str(event)]))
        c.executemany("insert into main.event_attribute_values values (?, ?, ?, ?)", rows)
        c.execute("commit")
    return len(rows)


def drop_author_association(c):
    """Fix 1. Returns the number of values removed."""
    ids = [r[0] for r in c.execute("select id from main.event_attributes where description = 'author_association'").fetchall()]
    n = 0
    for i in ids:
        n += c.execute("select count(*) from main.event_attribute_values where event_attribute_id = ?", [i]).fetchone()[0]
        c.execute("delete from main.event_attribute_values where event_attribute_id = ?", [i])
        c.execute("delete from main.event_attributes where id = ?", [i])
    return n


def merges(c):
    """Pull request object id -> (event id, time) of its `merged` event (GitHub records at most one)."""
    rows = c.execute("""select l.object_id, e.id, e.timestamp
            from main.events e join main.event_types t on t.id = e.event_type_id and t.description = 'merged'
            join main.event_to_object l on l.event_id = e.id
            join main.relation_qualifiers q on q.id = l.qualifier_id and q.description = 'timeline_event'""").fetchall()
    out = {}
    for o, e, ts in rows:
        if o in out:
            raise SystemExit(f"object {o} has two merged events")
        out[o] = (e, ts)
    return out


def commit_facts(c):
    """From the `committed` events: (pull request, commit) pairs, (commit, git identity) pairs, earliest git date."""
    rows = c.execute("""select e.id, e.timestamp, l.object_id, q.description, ot.description
        from main.events e join main.event_types et on et.id = e.event_type_id and et.description = 'committed'
        join main.event_to_object l on l.event_id = e.id join main.relation_qualifiers q on q.id = l.qualifier_id
        join main.objects o on o.id = l.object_id join main.object_types ot on ot.id = o.object_type_id""").fetchall()
    per = {}
    for e, ts, o, q, ot in rows:
        per.setdefault(e, [ts, []])[1].append((o, q, ot))
    contains, committed_by, git_date = set(), set(), {}
    for ts, links in per.values():
        prs = [o for o, q, ot in links if q == "timeline_event" and ot == "pull_request"]
        commits = [o for o, q, ot in links if q == "timeline_event" and ot == "commit"]
        who = [o for o, q, ot in links if q == "committer"]
        for cm in commits:
            contains.update((p, cm) for p in prs)
            committed_by.update((cm, u) for u in who)
            git_date[cm] = min(git_date.get(cm, ts), ts)
    return {"events": set(per), "contains": contains, "committed_by": committed_by, "git_date": git_date}


def first_merges(f, close):
    """Commit -> the time of the earliest merge that lists it, and the (merged pull request, commit) pairs."""
    linked = {(p, cm) for p, cm in f["contains"] if p in close}
    first = {}
    for p, cm in linked:
        first[cm] = min(first.get(cm, close[p][1]), close[p][1])
    return first, linked


def commits_known_at_merge(c, ids):
    """Fix 2. Returns counts."""
    ct = type_id(c, "event_types", "committed")
    f = commit_facts(c)
    close = merges(c)
    first, linked = first_merges(f, close)
    q_contains, q_by = qualifier(c, ids, "contains"), qualifier(c, ids, "committed_by")
    e2o = [(ids(), close[p][0], cm, q_contains, CONTAINS_TEXT) for p, cm in sorted(linked)]
    o2o = [(ids(), cm, u, q_by, first[cm], "committed by") for cm, u in sorted(f["committed_by"]) if cm in first]
    c.execute("delete from main.event_attribute_values where event_id in (select id from main.events where event_type_id = ?)", [ct])
    c.execute("delete from main.event_to_object_attribute_value where event_id in (select id from main.events where event_type_id = ?)", [ct])
    c.execute("delete from main.event_to_object where event_id in (select id from main.events where event_type_id = ?)", [ct])
    c.execute("delete from main.events where event_type_id = ?", [ct])
    c.execute("delete from main.event_attributes where event_type_id = ?", [ct])
    c.execute("delete from main.event_types where id = ?", [ct])
    c.executemany("insert into main.event_to_object values (?, ?, ?, ?, ?)", e2o)
    c.executemany("insert into main.object_to_object values (?, ?, ?, ?, ?, ?)", o2o)
    date_attribute = object_attribute(c, ids, "commit", "committer_date", "timestamp")
    c.executemany("insert into main.object_attribute_values values (?, ?, ?, ?, ?)",
                  [(ids(), cm, date_attribute, first[cm], f["git_date"][cm].strftime("%Y-%m-%d %H:%M:%S")) for cm in sorted(first)])
    return {"committed_events_removed": len(f["events"]), "contains_links": len(e2o),
            "committed_by": len(o2o), "commits_known_at_merge": len(first),
            "pull_requests_with_commits": len({p for p, _ in f["contains"]}),
            "pull_requests_not_merged": len({p for p, _ in f["contains"] if p not in close}),
            "commits_only_in_pull_requests_not_merged": len({cm for _, cm in f["contains"]} - set(first))}


def keep_static_relations(c):
    """Fix 3. Returns the relations removed per qualifier."""
    rows = dict(c.execute(f"""select q.description, count(*) from main.object_to_object o join main.relation_qualifiers q
        on q.id = o.qualifier_id where q.description not in {sql_in(STATIC_RELATIONS)} group by 1""").fetchall())
    c.execute(f"""delete from main.object_to_object where qualifier_id in
        (select id from main.relation_qualifiers where description not in {sql_in(STATIC_RELATIONS)})""")
    return rows


def drop_events_before_opening(c):
    """Fix 6. Removes the events that link an item before the item's opening, with their links and attribute values.
    The opening is the time of the item's first attribute value (its initial row in OCEL), or of its last `transferred`
    event if that is later. Returns the events removed per type."""
    c.execute(f"""create temp table opening as select v.object_id, min(v.timestamp) as t from main.object_attribute_values v
        join main.objects o on o.id = v.object_id
        join main.object_types ot on ot.id = o.object_type_id and ot.description in {sql_in(ITEM_TYPES)} group by 1""")
    c.execute("""update opening set t = x.t from (select l.object_id, max(e.timestamp) as t from main.events e
            join main.event_types et on et.id = e.event_type_id and et.description = 'transferred'
            join main.event_to_object l on l.event_id = e.id
            join main.relation_qualifiers q on q.id = l.qualifier_id and q.description = 'timeline_event' group by 1) x
        where x.object_id = opening.object_id and x.t > opening.t""")
    # each link to an item with the item's opening, then each event against the openings of the items it links: two
    # joins on equality, since DuckDB has no statistics for a temporary table and would otherwise compare every event
    # with every opening
    c.execute("create temp table item_link as select l.event_id, i.t from main.event_to_object l join opening i on i.object_id = l.object_id")
    c.execute("""create temp table early as select distinct e.id from item_link k join main.events e on e.id = k.event_id
        and e.timestamp < k.t""")
    removed = dict(c.execute("""select t.description, count(*) from main.events e join main.event_types t on t.id = e.event_type_id
        where e.id in (select id from early) group by 1 order by 2 desc, 1""").fetchall())
    drop_events(c, "early")
    for table in ("early", "item_link", "opening"):
        c.execute(f"drop table {table}")
    return removed


def drop_deleted_accounts(c):
    """Fix 7. Removes the account `ghost` (GHOST_ID) and the objects whose `created` relation points to it, every event
    that links one of them, and the other events of each assignment or review request that such an event starts or
    ends: an episode runs from an event of EPISODE_STARTS to the next event of RELATION_REMOVALS on the same item with
    the same target. Returns the events and the objects removed per type."""
    c.execute(f"""create temp table ghost as select distinct v.object_id as id from main.object_attribute_values v
        join main.object_attributes a on a.id = v.object_attribute_id and a.description = 'id'
        join main.object_types t on t.id = a.object_type_id and t.description = 'user'
        where try_cast(v.attribute_value as bigint) = {GHOST_ID}""")
    c.execute("""create temp table gone as select id from ghost union select r.source_object_id from main.object_to_object r
        join main.relation_qualifiers q on q.id = r.qualifier_id and q.description = 'created'
        where r.target_object_id in (select id from ghost)""")
    c.execute("create temp table linking as select distinct event_id as id from main.event_to_object where object_id in (select id from gone)")
    # per item, target and qualifier in time order, each start opens an episode, and an end belongs to the last one
    c.execute(f"""create temp table episode as select e.id, i.object_id as item, x.object_id as target, x.qualifier_id as q,
            sum(case when t.description in {sql_in(EPISODE_STARTS)} then 1 else 0 end) over (partition by i.object_id,
                x.object_id, x.qualifier_id order by e.timestamp, e.id rows between unbounded preceding and current row) as k
        from main.events e
        join main.event_types t on t.id = e.event_type_id and t.description in {sql_in(EPISODE_STARTS + RELATION_REMOVALS)}
        join main.event_to_object i on i.event_id = e.id
        join main.relation_qualifiers qi on qi.id = i.qualifier_id and qi.description = 'timeline_event'
        join main.event_to_object x on x.event_id = e.id
        join main.relation_qualifiers qx on qx.id = x.qualifier_id and qx.description in {sql_in(EPISODE_TARGETS)}""")
    c.execute("""create temp table gone_events as select id from linking union select p.id from episode p
        join (select distinct item, target, q, k from episode where id in (select id from linking)) g using (item, target, q, k)""")
    events = dict(c.execute("""select t.description, count(*) from main.events e join main.event_types t on t.id = e.event_type_id
        where e.id in (select id from gone_events) group by 1 order by 2 desc, 1""").fetchall())
    objects = dict(c.execute("""select t.description, count(*) from main.objects o join main.object_types t on t.id = o.object_type_id
        where o.id in (select id from gone) group by 1 order by 2 desc, 1""").fetchall())
    drop_events(c, "gone_events")
    c.execute("delete from main.object_to_object where source_object_id in (select id from gone) or target_object_id in (select id from gone)")
    c.execute("delete from main.object_attribute_values where object_id in (select id from gone)")
    c.execute("delete from main.objects where id in (select id from gone)")
    for table in ("ghost", "gone", "linking", "episode", "gone_events"):
        c.execute(f"drop table {table}")
    return {"events": events, "objects": objects}


def drop_links_to_surviving_commits(c):
    """Fix 4. Returns the links removed per qualifier."""
    names = sql_in(SURVIVING_COMMIT_LINKS)
    rows = dict(c.execute(f"""select q.description, count(*) from main.event_to_object l join main.relation_qualifiers q
        on q.id = l.qualifier_id join main.objects o on o.id = l.object_id join main.object_types t on t.id = o.object_type_id
        where q.description in {names} and t.description = 'commit' group by 1""").fetchall())
    c.execute(f"""delete from main.event_to_object where qualifier_id in (select id from main.relation_qualifiers where description in {names})
        and object_id in (select o.id from main.objects o join main.object_types t on t.id = o.object_type_id and t.description = 'commit')""")
    return rows


def pseudonymise_shas(c):
    """Fix 4, the SHAs in event attributes, numbered in the order of their first value: by the event's place in the
    order of fix 10 (time, a hash of its item's key, id), then the attribute's place in SHA_ATTRIBUTES, and not by
    anything of the SHA itself. Returns the values and the distinct SHAs replaced."""
    names, place = sql_in(SHA_ATTRIBUTES), f"list_position({list(SHA_ATTRIBUTES)}, d.description)"
    c.execute(f"""create temp table sha_names as select sha, 'sha-' || row_number() over (order by t, h, e, a) as name
        from (select v.attribute_value as sha, k.t, k.h, k.id as e, {place} as a,
                     row_number() over (partition by v.attribute_value order by k.t, k.h, k.id, {place}) as r
              from main.event_attribute_values v join main.event_attributes d on d.id = v.event_attribute_id
              join ({EVENT_KEYS}) k on k.id = v.event_id where d.description in {names} and v.attribute_value is not null)
        where r = 1""")
    shas = c.execute("select count(*) from sha_names").fetchone()[0]
    values = c.execute(f"""select count(*) from main.event_attribute_values where attribute_value is not null and
        event_attribute_id in (select id from main.event_attributes where description in {names})""").fetchone()[0]
    c.execute(f"""update main.event_attribute_values set attribute_value = (select n.name from sha_names n where n.sha = attribute_value)
        where attribute_value is not null and event_attribute_id in (select id from main.event_attributes where description in {names})""")
    c.execute("drop table sha_names")
    return {"values": values, "shas": shas}


def drop_events_without_their_object(c):
    """Fix 11. Returns the events removed per type."""
    c.execute("create temp table needs (event_type varchar, qualifier varchar)")
    c.executemany("insert into needs values (?, ?)", [(t, q) for t, qs in REFERRING_EVENTS.items() for q in qs])
    c.execute("""create temp table lost as select e.id from main.events e join main.event_types t on t.id = e.event_type_id
        where t.description in (select event_type from needs) and not exists (select 1 from main.event_to_object l
            join main.relation_qualifiers q on q.id = l.qualifier_id join needs n on n.qualifier = q.description and n.event_type = t.description
            where l.event_id = e.id)""")
    removed = dict(c.execute("""select t.description, count(*) from main.events e join main.event_types t on t.id = e.event_type_id
        where e.id in (select id from lost) group by 1 order by 2 desc, 1""").fetchall())
    drop_events(c, "lost")
    c.execute("drop table lost")
    c.execute("drop table needs")
    return removed


def drop_extraction_time_attributes(c):
    """Fix 5. Returns the values removed per attribute."""
    removed = {}
    for typ, names in EXTRACTION_TIME_ATTRIBUTES.items():
        for name in names:
            n = drop_object_attribute(c, typ, name)
            if n is not None:
                removed[f"{typ}.{name}"] = n
    for typ, names in EXTRACTION_TIME_EVENT_ATTRIBUTES.items():
        for name in names:
            n = drop_event_attribute(c, typ, name)
            if n is not None:
                removed[f"{typ}.{name}"] = n
    return removed


def time_at_first_link(c, ids):
    """Fix 8. Returns the objects moved per type, the attribute values that a later value of the same attribute
    replaced, the relations moved, and the accounts with and without a creation date."""
    c.execute("""create temp table first_event as select l.object_id, min(e.timestamp) as t from main.event_to_object l
        join main.events e on e.id = l.event_id group by 1""")
    c.execute("""create temp table first_link as select object_id, min(t) as t from (select * from first_event union all
        select r.target_object_id, f.t from main.object_to_object r join first_event f on f.object_id = r.source_object_id)
        group by 1""")
    unlinked = c.execute("select count(*) from main.objects where id not in (select object_id from first_link)").fetchone()[0]
    if unlinked:
        raise SystemExit(f"{unlinked:,} objects that nothing links (remove_orphans runs first)")
    created_at = object_attribute(c, ids, "user", "created_at", "timestamp")
    accounts = c.execute("""select o.id, f.t, strftime(min(v.timestamp) filter (where v.timestamp > timestamp '1970-01-01'),
            '%Y-%m-%d %H:%M:%S')
        from main.objects o join main.object_types ot on ot.id = o.object_type_id and ot.description = 'user'
        join first_link f on f.object_id = o.id left join main.object_attribute_values v on v.object_id = o.id
        group by o.id, f.t order by o.id""").fetchall()
    c.executemany("insert into main.object_attribute_values values (?, ?, ?, ?, ?)",
                  [(ids(), o, created_at, t, date) for o, t, date in accounts])
    moved = dict(c.execute("""select ot.description, count(*) from (select v.object_id from main.object_attribute_values v
            join first_link f on f.object_id = v.object_id group by v.object_id, f.t having min(v.timestamp) < f.t) x
        join main.objects o on o.id = x.object_id join main.object_types ot on ot.id = o.object_type_id
        group by 1 order by 2 desc, 1""").fetchall())
    # of the values up to the first link, each attribute keeps the latest
    replaced = """select id from (select v.id, v.timestamp < f.t as early, row_number() over (partition by v.object_id,
            v.object_attribute_id order by v.timestamp desc, v.id desc) as r
        from main.object_attribute_values v join first_link f on f.object_id = v.object_id where v.timestamp <= f.t)
        where early and r > 1"""
    merged = c.execute(f"select count(*) from ({replaced})").fetchone()[0]
    c.execute(f"delete from main.object_attribute_values where id in ({replaced})")
    c.execute("""update main.object_attribute_values v set timestamp = f.t from first_link f
        where f.object_id = v.object_id and v.timestamp < f.t""")
    ends = """select r.id, greatest(s.t, g.t) as t from main.object_to_object r
        join first_link s on s.object_id = r.source_object_id join first_link g on g.object_id = r.target_object_id"""
    relations = c.execute(f"""select count(*) from main.object_to_object r join ({ends}) x on x.id = r.id
        where r.timestamp < x.t""").fetchone()[0]
    c.execute(f"""update main.object_to_object r set timestamp = x.t from ({ends}) x where x.id = r.id and r.timestamp < x.t""")
    c.execute("drop table first_link")
    c.execute("drop table first_event")
    return {"objects_moved": moved, "values_replaced": merged, "relations_moved": relations,
            "accounts_with_creation_date": sum(d is not None for *_, d in accounts),
            "accounts_without_creation_date": sum(d is None for *_, d in accounts)}


# ---------------- ids in time order (fix 10) -----------------------------------------------------------------------
def renumber_in_time_order(c):
    """Fix 10, on an open connection. Returns rows per table."""
    offset, counts = 0, {}
    for table, rows, order in SEQUENCE:
        c.execute(f"""create or replace temp table m_{table} as
            select old, {offset} + row_number() over (order by {order}) as new from ({rows})""")
        counts[table] = c.execute(f"select count(*) from main.{table}").fetchone()[0]
        mapped = c.execute(f"select count(*), count(distinct old) from m_{table}").fetchone()
        if mapped != (counts[table], counts[table]):
            raise SystemExit(f"renumbering {table}: {mapped[0]:,} of {counts[table]:,} rows mapped (a reference to a missing row?)")
        offset += counts[table]
    for table, columns in REMAP.items():
        described = c.execute(f"describe main.{table}").fetchall()
        select, joins = [], []
        for i, (column, datatype, *_) in enumerate(described):
            if column in columns:
                joins.append(f"left join m_{columns[column]} j{i} on j{i}.old = t.{column}")
                select.append(f"cast(j{i}.new as {datatype}) as {column}")
            else:
                select.append(f"t.{column}")
        c.execute(f"create or replace temp table n_{table} as select {', '.join(select)} from main.{table} t {' '.join(joins)}")
        for column in columns:
            before = c.execute(f"select count(*) from main.{table} where {column} is null").fetchone()[0]
            after = c.execute(f"select count(*) from n_{table} where {column} is null").fetchone()[0]
            if before != after:
                raise SystemExit(f"renumbering {table}.{column}: {after - before:,} references to rows that do not exist")
    for table in REMAP:   # rewritten in id order, so that the stored order says no more than the ids
        c.execute(f"delete from main.{table}")
        c.execute(f"insert into main.{table} select * from n_{table} order by id")
        c.execute(f"drop table n_{table}")
    for table, _, _ in SEQUENCE:
        c.execute(f"drop table m_{table}")
    return counts


def fingerprint(c):
    """A hash per kind of row that does not depend on ids: equal before and after renumbering iff the content is equal."""
    q = {
        "objects": """select t.description || '|' || o.description || '|' || coalesce((select string_agg(a.description || '@' ||
                          cast(v.timestamp as varchar) || '=' || coalesce(v.attribute_value, ''), ';' order by a.description, v.timestamp, v.attribute_value)
                          from main.object_attribute_values v join main.object_attributes a on a.id = v.object_attribute_id
                          where v.object_id = o.id), '') as x
                      from main.objects o join main.object_types t on t.id = o.object_type_id""",
        "events": """select t.description || '|' || cast(e.timestamp as varchar) || '|' || coalesce(e.description, '') || '|' ||
                         coalesce((select string_agg(a.description || '=' || coalesce(v.attribute_value, ''), ';' order by a.description, v.attribute_value)
                          from main.event_attribute_values v join main.event_attributes a on a.id = v.event_attribute_id where v.event_id = e.id), '') || '|' ||
                         coalesce((select string_agg(q.description || ':' || o.description || ':' || coalesce(l.qualifier_value, ''), ';'
                                                     order by q.description, o.description)
                          from main.event_to_object l join main.objects o on o.id = l.object_id
                          join main.relation_qualifiers q on q.id = l.qualifier_id where l.event_id = e.id), '') as x
                     from main.events e join main.event_types t on t.id = e.event_type_id""",
        "object_to_object": """select s.description || '|' || g.description || '|' || q.description || '|' || cast(r.timestamp as varchar)
                                   || '|' || coalesce(r.qualifier_value, '<null>') as x
                               from main.object_to_object r join main.objects s on s.id = r.source_object_id
                               join main.objects g on g.id = r.target_object_id join main.relation_qualifiers q on q.id = r.qualifier_id""",
        "object_links": """select o.description || '|' || (select count(*) from main.event_to_object l where l.object_id = o.id) || '|' ||
                               coalesce((select string_agg(cast(e.timestamp as varchar) || ':' || t.description, ';' order by e.timestamp, t.description)
                                         from main.event_to_object l join main.events e on e.id = l.event_id
                                         join main.event_types t on t.id = e.event_type_id where l.object_id = o.id), '') || '|' ||
                               (select count(*) from main.object_to_object r where r.source_object_id = o.id) || '|' ||
                               (select count(*) from main.object_to_object r where r.target_object_id = o.id) as x
                           from main.objects o""",
        "attributes": """select 'o|' || t.description || '|' || a.description || '|' || a.datatype as x from main.object_attributes a
                             join main.object_types t on t.id = a.object_type_id
                         union all select 'e|' || t.description || '|' || a.description || '|' || a.datatype from main.event_attributes a
                             join main.event_types t on t.id = a.event_type_id""",
        "event_to_object_attribute_value": "select cast(count(*) as varchar) as x from main.event_to_object_attribute_value",
    }
    return {k: c.execute(f"select count(*), md5(coalesce(string_agg(x, chr(10) order by x), '')) from ({sql})").fetchone()
            for k, sql in q.items()}


def ids_out_of_time_order(c):
    """Events whose id is above that of a later event, and objects whose id is above that of an object whose initial
    row is later. 0 and 0 when ids follow time."""
    events = c.execute("""select count(*) from (select timestamp, max(timestamp) over (order by id rows between unbounded
                          preceding and 1 preceding) as before from main.events) where timestamp < before""").fetchone()[0]
    objects = c.execute("""select count(*) from (select t, max(t) over (order by id rows between unbounded preceding and 1 preceding) as before
                           from (select o.id, coalesce(min(v.timestamp), timestamp '1970-01-01') as t from main.objects o
                                 left join main.object_attribute_values v on v.object_id = o.id group by o.id))
                           where t < before""").fetchone()[0]
    return {"events": events, "objects": objects}


def export_counts(db, ocel_sqlite):
    """The rows of a DuckDB file against those of the OCEL file exported from it: {what: (DuckDB, OCEL)} for events,
    objects, event-to-object and object-to-object triples (OCEL 2.0 holds each once) and event attribute values."""
    with connect_duckdb(db, read_only=True) as c:
        one = lambda sql: c.execute(sql).fetchone()[0]
        d = {"events": one("select count(*) from main.events"), "objects": one("select count(*) from main.objects"),
             "event_object": one("select count(*) from (select distinct event_id, object_id, qualifier_id from main.event_to_object)"),
             "object_object": one("""select count(*) from (select distinct source_object_id, target_object_id, qualifier_id
                                     from main.object_to_object)"""),
             "event_attribute_values": one("select count(attribute_value) from main.event_attribute_values")}
    s = open_ocel(ocel_sqlite)
    one = lambda sql: s.execute(sql).fetchone()[0]
    attributes = lambda t: [r[1] for r in s.execute(f"pragma table_info('{t}')") if not r[1].startswith("ocel_")]
    o = {"events": one("select count(*) from event"), "objects": one("select count(*) from object"),
         "event_object": one("select count(*) from event_object"), "object_object": one("select count(*) from object_object"),
         "event_attribute_values": sum(one(f"""select count("{a}") from 'event_{m}'""")
                                       for m in type_tables(s, "event").values() for a in attributes(f"event_{m}"))}
    s.close()
    return {k: (d[k], o[k]) for k in d}


# ---------------- the two variants ---------------------------------------------------------------------------------
def make_leak_safe(db):
    """Apply fixes 1-8 to a DuckDB file in place, in the order that the module's docstring gives, and remove the objects
    that no event reaches any more before fix 8. Returns what each fix changed."""
    with connect_duckdb(db) as c:
        ids = Ids(c)
        c.execute("begin")
        report = {"author_association_values_removed": drop_author_association(c),                # 1
                  "commits": commits_known_at_merge(c, ids),                                        # 2
                  "relations_removed": keep_static_relations(c),                                    # 3
                  "events_before_opening_removed": drop_events_before_opening(c),                   # 6
                  "deleted_accounts_removed": drop_deleted_accounts(c),                             # 7
                  "events_without_their_object_removed": drop_events_without_their_object(c),       # 11
                  "links_to_surviving_commits_removed": drop_links_to_surviving_commits(c),         # 4
                  "shas_in_event_attributes_replaced": pseudonymise_shas(c),                        # 4
                  "extraction_time_attributes_removed": drop_extraction_time_attributes(c),         # 5
                  "orphans_removed": remove_orphans(c),
                  "objects_at_first_link": time_at_first_link(c, ids)}                              # 8
        c.execute("commit")
    return report


def build_variants(folder, out, name):
    """<out>/full and <out>/leak-safe, each with <name>.duckdb and <name>.ocel.sqlite, from an extraction folder.
    Returns what each variant changed, and `checks`: the commit invariants (compared before the leak-safe ids change),
    the events removed before an item's opening, the renumbering (same content, ids in time order) and the export of
    each variant (`export_counts`). Each variant gets `author_history` from its own events: the full variant from the
    extraction's OCEL file, the leak-safe variant from an export of its events after fixes 1-8."""
    report = {"checks": {"export": {}}}
    with tempfile.TemporaryDirectory() as tmp:
        works = {}
        for variant in ("full", "leak-safe"):
            target = Path(out) / variant
            target.mkdir(parents=True, exist_ok=True)
            work = works[variant] = compact_copy(Path(folder) / "events.duckdb", Path(tmp) / f"{variant}.duckdb")
            if variant == "full":
                r = {"author_history_values": add_author_history(work, author_history(Path(folder) / "ocel.sqlite"))}
            else:
                r = make_leak_safe(work)
                kept = export_ocel(work, Path(tmp) / "kept.ocel.sqlite")
                r["author_history_values"] = add_author_history(work, author_history(kept))
                early = r["events_before_opening_removed"]
                removed = (Counter(early) + Counter(r["deleted_accounts_removed"]["events"])
                           + Counter(r["events_without_their_object_removed"]))
                report["checks"]["commits"] = check_commits(works["full"], work, removed)
                report["checks"]["before_opening"] = check_before_opening(Path(out) / "full" / f"{name}.ocel.sqlite", early)
                with connect_duckdb(work) as c:
                    before = fingerprint(c)
                    c.execute("begin")
                    r["ids_renumbered"] = renumber_in_time_order(c)
                    c.execute("commit")
                    after, order = fingerprint(c), ids_out_of_time_order(c)
                report["checks"]["renumbering"] = {"content_unchanged": before == after, "out_of_time_order": order,
                                                   "fingerprint": {k: v[0] for k, v in after.items()}}
            compact_copy(work, target / f"{name}.duckdb")
            export_ocel(target / f"{name}.duckdb", target / f"{name}.ocel.sqlite")
            counts = export_counts(target / f"{name}.duckdb", target / f"{name}.ocel.sqlite")
            report["checks"]["export"][variant] = {"counts": counts, "equal": all(a == b for a, b in counts.values())}
            report[variant] = r
    rn = report["checks"]["renumbering"]
    rn["all_passed"] = rn["content_unchanged"] and not any(rn["out_of_time_order"].values())
    return report


# ---------------- checks -------------------------------------------------------------------------------------------
def check_commits(full_db, safe_db, removed):
    """Invariants of fix 2 (with fix 8 for the times), comparing the two DuckDB files. `removed`: the events that fixes
    6, 7 and 11 removed, by type, which the other event types lack, and whose merges no longer list commits."""
    with connect_duckdb(full_db, read_only=True) as a, connect_duckdb(safe_db, read_only=True) as b:
        f = commit_facts(a)
        kept = {e for (e,) in b.execute("select id from main.events").fetchall()}
        close = {p: m for p, m in merges(a).items() if m[0] in kept}
        per_type = lambda c: dict(c.execute("""select t.description, count(*) from main.events e
            join main.event_types t on t.id = e.event_type_id group by 1""").fetchall())
        ta, tb = per_type(a), per_type(b)
        links = set(b.execute("""select l.event_id, l.object_id from main.event_to_object l
            join main.relation_qualifiers q on q.id = l.qualifier_id and q.description = 'contains'""").fetchall())
        expected = {(close[p][0], cm) for p, cm in f["contains"] if p in close}
        by = set(b.execute("""select o.source_object_id, o.target_object_id from main.object_to_object o
            join main.relation_qualifiers q on q.id = o.qualifier_id and q.description = 'committed_by'""").fetchall())
        kept = {cm for _, cm in expected}
        first, _ = first_merges(f, close)
        attr_times = b.execute("""select v.object_id, min(v.timestamp), max(v.timestamp), count(*), count(distinct a.description)
            from main.object_attribute_values v join main.object_attributes a on a.id = v.object_attribute_id
            join main.objects o on o.id = v.object_id join main.object_types t on t.id = o.object_type_id and t.description = 'commit'
            group by 1""").fetchall()
        dates = dict(b.execute("""select v.object_id, v.attribute_value from main.object_attribute_values v
            join main.object_attributes a on a.id = v.object_attribute_id and a.description = 'committer_date'""").fetchall())
        res = {
            "no_committed_events_left": "committed" not in tb,
            "other_event_types_unchanged": {k: v - removed.get(k, 0) for k, v in ta.items() if k not in REMOVED_TYPES
                                            and v > removed.get(k, 0)} ==
                {k: v for k, v in tb.items() if k not in REMOVED_TYPES},
            "every_contains_link_on_the_merge": links == expected,
            "committed_by_matches": by == {(cm, u) for cm, u in f["committed_by"] if cm in kept},
            "commit_attributes_timed_at_first_merge": all(lo == hi == first.get(o) for o, lo, hi, n, k in attr_times),
            "one_value_per_commit_attribute": all(n == k for o, lo, hi, n, k in attr_times),
            "committer_date_is_the_earliest_git_date": all(dates.get(cm) == f["git_date"][cm].strftime("%Y-%m-%d %H:%M:%S") for cm in kept),
            "counts": {"committed_events": len(f["events"]), "contains_links": len(links), "committed_by": len(by),
                       "commits": len(kept), "pull_requests_with_commits": len({p for p, _ in f["contains"]}),
                       "merged_pull_requests_with_commits": len({p for p, _ in f["contains"] if p in close})}}
    res["all_passed"] = all(v for v in res.values() if isinstance(v, bool))
    return res


def check_before_opening(full_ocel, removed):
    """Fix 6 against the full variant's OCEL file: the events removed, by type, equal the events of the full variant
    that link an item before the item's opening (`before_opening`), less the `committed` events that fix 2 removes."""
    s = open_ocel(full_ocel)
    expected = {t: n for t, n in before_opening(s, type_tables(s, "event"), type_tables(s, "object")).items() if t not in REMOVED_TYPES}
    s.close()
    return {"removed": removed, "in_the_full_variant": expected, "equal": expected == removed}


def state_changes(s, emap, types=("closed", "reopened")):
    """On an open OCEL file: {item: [(time, event id, event type)]} of its events of `types`, in time order, ties in id
    order (within an item, the order of GitHub's timeline)."""
    present = [t for t in types if t in emap]
    per = {}
    if not present:
        return per
    for o, e, typ, ts in s.execute(f"""select eo.ocel_object_id, e.ocel_id, e.ocel_type, t.ocel_time from event e
            join event_object eo on eo.ocel_event_id = e.ocel_id and eo.ocel_qualifier = 'timeline_event'
            join ({event_times(emap[t] for t in present)}) t on t.ocel_id = e.ocel_id
            order by eo.ocel_object_id, t.ocel_time, cast(e.ocel_id as integer)"""):
        per.setdefault(o, []).append((ts, e, typ))
    return per


def finality(per):
    """{closing event id: True when no reopening of its item follows it}, from the lists of `state_changes`."""
    final = {}
    for changes in per.values():
        reopened = False
        for _, e, typ in reversed(changes):
            if typ == "reopened":
                reopened = True
            elif typ == "closed":
                final[e] = not reopened
    return final


def closings_by_finality(s, emap):
    """On an open OCEL file: the qualifiers and attributes found on closings of one kind only (final, or followed by a
    reopening) with their shares, and the number of `pushed` events made while their item was closed. A link or an
    attribute value that only final closings carry, or only the others, tells a model at the closing whether the item
    will be reopened."""
    if "closed" not in emap:
        return [], 0
    per = state_changes(s, emap, ("closed", "reopened", "pushed"))
    kind = {e: "final" if f else "followed by a reopening" for e, f in finality(per).items()}
    pushes = 0
    for changes in per.values():
        # from each closing to the next reopening (none: to the end)
        periods = [(ts, next((t for t, _, x in changes[i + 1:] if x == "reopened"), None))
                   for i, (ts, _, typ) in enumerate(changes) if typ == "closed"]
        pushes += sum(1 for ts, _, typ in changes if typ == "pushed" and any(ts > a and (b is None or ts < b) for a, b in periods))
    n = Counter(kind.values())
    has = Counter()
    for e, q in s.execute("""select eo.ocel_event_id, eo.ocel_qualifier from event_object eo join event e on e.ocel_id = eo.ocel_event_id
                             where e.ocel_type = 'closed' group by 1, 2"""):
        has[(q, kind.get(e))] += 1
    table = f"event_{emap['closed']}"
    for a in [r[1] for r in s.execute(f"pragma table_info('{table}')") if not r[1].startswith("ocel_")]:
        for (e,) in s.execute(f"""select ocel_id from '{table}' where "{a}" is not null"""):
            has[(f"attribute {a}", kind.get(e))] += 1
    found = []
    a, b = "final", "followed by a reopening"
    for q in sorted({q for q, _ in has}):
        if not (n[a] and n[b]):
            continue
        share = {k: has[(q, k)] / n[k] for k in (a, b)}
        # absent from one kind where the other kind's rate expects at least 3
        if (has[(q, b)] == 0 and share[a] * n[b] >= 3) or (has[(q, a)] == 0 and share[b] * n[a] >= 3):
            found.append(f"{q} on {has[(q, a)]:,} of {n[a]:,} final closings and {has[(q, b)]:,} of {n[b]:,} followed by a reopening")
    return found, pushes


def order_out_of_time(s, emap, omap):
    """Rows of an open OCEL file that come after a later row. Events are checked by `ocel_id` and by their stored order
    in `event`, in each `event_<type>` table and in `event_object`. Objects are checked by `ocel_id` and by their stored
    order in each `object_<type>` table, against the time of their initial row."""
    s.execute("drop table if exists temp.et")
    s.execute(f"create temp table et as {event_times(emap.values())}")
    s.execute("create index temp.et_id on et(ocel_id)")
    late = lambda sql: s.execute(f"""select count(*) from (select t, max(t) over (order by k rows between unbounded preceding
                                     and 1 preceding) as before from ({sql})) where t < before""").fetchone()[0]
    return {"events by id": late("select cast(ocel_id as integer) as k, ocel_time as t from et"),
            "events by stored order": late("select e.rowid as k, et.ocel_time as t from event e join et on et.ocel_id = e.ocel_id"),
            "event tables by stored order": sum(late(f"select rowid as k, ocel_time as t from 'event_{m}'") for m in emap.values()),
            "event_object by stored order": late("""select eo.rowid as k, et.ocel_time as t from event_object eo
                                                    join et on et.ocel_id = eo.ocel_event_id"""),
            "objects by id": late(f"select cast(ocel_id as integer) as k, ocel_time as t from ({initial_rows(omap.values())})"),
            "object tables by stored order": sum(late(f"""select rowid as k, ocel_time as t from 'object_{m}'
                                                          where ocel_changed_field is null""") for m in omap.values())}


def early_objects(s):
    """{ocel_id: time of its first link} for the objects of an open OCEL file whose initial row is earlier. The first
    link of an object is the first event that links it, or the initial row of an object with a relation to it that
    holds from the start (STATIC_RELATIONS) if that is earlier."""
    emap, omap = type_tables(s, "event"), type_tables(s, "object")
    rows = s.execute(f"""with i as ({initial_rows(omap.values())}),
        ev as (select eo.ocel_object_id as o, min(t.ocel_time) as t from event_object eo
               join ({event_times(emap.values())}) t on t.ocel_id = eo.ocel_event_id group by 1),
        rel as (select r.ocel_target_id as o, i.ocel_time as t from object_object r join i on i.ocel_id = r.ocel_source_id
                where r.ocel_qualifier in {sql_in(STATIC_RELATIONS)}),
        first as (select o, min(t) as t from (select * from ev union all select * from rel) group by 1)
        select i.ocel_id, f.t from i join first f on f.o = i.ocel_id where i.ocel_time < f.t""")
    return dict(rows)


def openings(s, emap, omap):
    """SQL for the opening of every item of an open OCEL file, (ocel_id, ocel_time): the time of its initial row, or of
    its last `transferred` event if that is later (fix 6)."""
    items = initial_rows(omap[t] for t in ITEM_TYPES if t in omap)
    if "transferred" not in emap:
        return items
    return f"""select i.ocel_id, max(i.ocel_time, coalesce(x.t, i.ocel_time)) as ocel_time from ({items}) i
        left join (select eo.ocel_object_id as o, max(t.ocel_time) as t from 'event_{emap['transferred']}' t
                   join event_object eo on eo.ocel_event_id = t.ocel_id and eo.ocel_qualifier = 'timeline_event' group by 1) x
        on x.o = i.ocel_id"""


def before_opening(s, emap, omap):
    """On an open OCEL file: {event type: events that link an item before the item's opening}."""
    if not any(t in omap for t in ITEM_TYPES):
        return {}
    return dict(s.execute(f"""select e.ocel_type, count(distinct e.ocel_id) from event e
        join ({event_times(emap.values())}) t on t.ocel_id = e.ocel_id
        join event_object eo on eo.ocel_event_id = e.ocel_id
        join ({openings(s, emap, omap)}) o on o.ocel_id = eo.ocel_object_id where t.ocel_time < o.ocel_time
        group by 1 order by 2 desc, 1"""))


def numbers_out_of_opening_order(s, omap):
    """The items of an open OCEL file whose number is lower than that of an item opened earlier, among the items that a
    `created` or `transferred` event of the file opens. GitHub numbers the items of a repository in the order in which
    they are opened there, so an item dated before it got its number shows a number of the future. An item that no
    event opens, such as a pull request that a cut keeps only for its cross-references with a case, is there for its
    links, and `early_objects` checks those."""
    items = [omap[t] for t in ITEM_TYPES if t in omap]
    if not items:
        return 0
    rows = " union all ".join(f"""select ocel_id, cast(number as integer) as n, ocel_time from 'object_{m}'
        where ocel_changed_field is null""" for m in items)
    return s.execute(f"""select count(*) from (select n, max(n) over (order by ocel_time, n rows between unbounded preceding
        and 1 preceding) as before from ({rows}) where ocel_id in (select eo.ocel_object_id from event_object eo join event e
        on e.ocel_id = eo.ocel_event_id and e.ocel_type in ('created', 'transferred') where eo.ocel_qualifier in
        {sql_in(OWN_ITEM)})) where n < before""").fetchone()[0]


def audit_ocel(path):
    """Leaks found in one OCEL file: {check: finding}, an empty finding meaning none."""
    s = open_ocel(path)
    emap, omap = type_tables(s, "event"), type_tables(s, "object")
    cols = lambda t: [r[1] for r in s.execute(f"pragma table_info('{t}')")]
    found = {}
    found["author_association"] = ", ".join(f"event_{m}" for m in emap.values() if "author_association" in cols(f"event_{m}"))
    committed = s.execute(f"select count(*) from 'event_{emap['committed']}'").fetchone()[0] if "committed" in emap else None
    found["committed events (git dates)"] = f"{committed:,} events" if committed is not None else ""
    o2o = dict(s.execute(f"select ocel_qualifier, count(*) from object_object where ocel_qualifier not in {sql_in(STATIC_RELATIONS)} group by 1"))
    found["undated object-to-object relations that change over time"] = ", ".join(f"{k} {v:,}" for k, v in sorted(o2o.items()))
    links = dict(s.execute(f"""select eo.ocel_qualifier, count(*) from event_object eo join object o on o.ocel_id = eo.ocel_object_id
        where o.ocel_type = 'commit' and eo.ocel_qualifier in {sql_in(SURVIVING_COMMIT_LINKS)} group by 1"""))
    found["links to commits that exist only if the commit survived"] = ", ".join(f"{k} {v:,}" for k, v in sorted(links.items()))
    items = [omap[t] for t in ITEM_TYPES if t in omap and "title" in cols(f"object_{omap[t]}")]
    if items:
        renamed = s.execute(f"select count(*) from 'event_{emap['renamed']}'").fetchone()[0] if "renamed" in emap else 0
        changes = sum(s.execute(f"select count(*) from 'object_{m}' where ocel_changed_field = 'title'").fetchone()[0] for m in items)
        both = (s.execute(f"select count(*) from 'event_{emap['renamed']}' where title_from is not null and title_to is not null").fetchone()[0]
                if renamed and {"title_from", "title_to"} <= set(cols(f"event_{emap['renamed']}")) else 0)
        found["titles without their history"] = ("" if renamed == both else
            f"titles ({renamed - both:,} of {renamed:,} renames without both titles, {changes:,} dated changes)")
    else:
        found["titles without their history"] = ""
    fut = [f"{t}.{a}" for t, names in EXTRACTION_TIME_ATTRIBUTES.items() if t in omap for a in names if a in cols(f"object_{omap[t]}")]
    marked = {t: s.execute(f"select count({a}) from 'event_{emap[t]}'").fetchone()[0] for t, names in EXTRACTION_TIME_EVENT_ATTRIBUTES.items()
              if t in emap for a in names if a in cols(f"event_{emap[t]}")}
    found["closings added from the state at extraction (always the last)"] = ", ".join(f"{t} {n:,}" for t, n in marked.items() if n)
    # 40 hexadecimal digits in any text value outside the commit objects (whose messages may name the commit they revert)
    sha = "*" + "[0-9a-f]" * 40 + "*"
    shas = sum(s.execute(f"""select count(*) from '{kind}_{m}' where "{a}" glob ?""", (sha,)).fetchone()[0]
               for kind, tables in (("event", emap), ("object", omap)) for t, m in tables.items() if (kind, t) != ("object", "commit")
               for a in cols(f"{kind}_{m}") if not a.startswith("ocel_"))
    found["SHAs in values outside the commit objects (whether one is among them tells if it survived)"] = f"{shas:,} values" if shas else ""
    found["values at extraction of items in other repositories and of pull requests (branches, diff)"] = ", ".join(fut)
    files = s.execute("select count(*) from object where ocel_type = 'file'").fetchone()[0]
    found["files of the diff at extraction"] = f"{files:,} file objects" if files else ""
    lost = Counter()
    for t, quals in REFERRING_EVENTS.items():
        if t in emap:
            lost[t] = s.execute(f"""select count(*) from 'event_{emap[t]}' e where not exists (select 1 from event_object l
                where l.ocel_event_id = e.ocel_id and l.ocel_qualifier in {sql_in(quals)})""").fetchone()[0]
    found["events without what they refer to (deleted later)"] = ", ".join(f"{t} {n:,}" for t, n in lost.most_common() if n)
    found["releases before the merge they ship"] = released_before_merge(s, emap)
    types = dict(s.execute("select ocel_id, ocel_type from object"))
    early = Counter(types[o] for o in early_objects(s))
    found["objects timed before their first link"] = ", ".join(f"{t} {n:,}" for t, n in early.most_common())
    late = numbers_out_of_opening_order(s, omap)
    found["item numbers out of opening order (a number given later)"] = f"{late:,} items" if late else ""
    found["ids or row order in extraction order"] = ", ".join(f"{k} {v:,}" for k, v in order_out_of_time(s, emap, omap).items() if v)
    if "reviewed" in emap and "review_state" in cols(f"event_{emap['reviewed']}"):
        d = s.execute(f"select count(*) from 'event_{emap['reviewed']}' where review_state = 'dismissed'").fetchone()[0]
        found["review states at extraction (dismissed)"] = f"{d:,} events" if d else ""
    found["events before the opening of an item they link"] = ", ".join(f"{t} {n:,}" for t, n in before_opening(s, emap, omap).items())
    g = sorted(ghosts(s))
    links = dict(s.execute(f"""select ocel_qualifier, count(*) from event_object where ocel_object_id in ({", ".join("?" * len(g))})
                              group by 1 order by 2 desc""", g)) if g else {}
    found[f"the account ghost (id {GHOST_ID}) and its links"] = (", ".join(f"{q} {n:,}" for q, n in links.items()) or "the account") if g else ""
    final, pushes = closings_by_finality(s, emap)
    found["closings whose links tell whether the item will be reopened"] = ", ".join(final)
    found["pushed events while the item was closed"] = f"{pushes:,} events" if pushes else ""
    s.close()
    return found


def released_before_merge(s, emap):
    """`released` and `prereleased` events earlier than the merge of the pull request they link (the release's tag
    moved later)."""
    if "merged" not in emap:
        return ""
    early = sum(s.execute(f"""select count(*) from 'event_{emap[kind]}' r join event_object lr on lr.ocel_event_id = r.ocel_id
        and lr.ocel_qualifier = 'timeline_event' join event_object lm on lm.ocel_object_id = lr.ocel_object_id
        and lm.ocel_qualifier = 'timeline_event' join 'event_{emap['merged']}' m on m.ocel_id = lm.ocel_event_id
        where r.ocel_time < m.ocel_time""").fetchone()[0] for kind in ("released", "prereleased") if kind in emap)
    return f"{early:,} events" if early else ""


def actorless(path):
    """The closings without an `actor` link, how many of them and of all closings are final (`finality`), and the events
    of the other types without an actor link, by type, among the types that have one elsewhere. A closing added from
    the item's state at extraction is one of them and always final."""
    s = open_ocel(path)
    final = finality(state_changes(s, type_tables(s, "event")))
    with_actor = {e for (e,) in s.execute("select ocel_event_id from event_object where ocel_qualifier = 'actor'")}
    types = dict(s.execute("select ocel_id, ocel_type from event"))
    s.close()
    acting = {types[e] for e in with_actor}
    without = [e for e in final if e not in with_actor]
    return {"closings": len(final), "final": sum(final.values()), "without_actor": len(without),
            "without_actor_final": sum(final[e] for e in without),
            "other_types": dict(Counter(t for e, t in types.items() if t in acting and t != "closed" and e not in with_actor).most_common())}


def audit(folder, name):
    """The known leaks in a release folder: every check of `audit_ocel` on each OCEL file, and the export copies,
    `author_association`, `committed` events and SHAs in the columns that only the DuckDB file has, in each DuckDB file
    (see the module's docstring). Returns rows {variant, file, check, result}, with the result `ok`, or for a found
    leak `labelled` in the full variant (expected and documented) and `LEAK` anywhere else, and notes on the closings
    without an actor that the leak-safe variant keeps (`actorless`) and on `cases.csv`."""
    folder = Path(folder)
    rows = []

    def add(variant, file, check, finding):
        rows.append({"variant": variant, "file": file, "check": check,
                     "result": "ok" if not finding else ("labelled: " if variant == "full" else "LEAK: ") + finding})

    for variant in ("full", "leak-safe"):
        base = folder / variant
        ocels = [base / f"{name}.ocel.sqlite"] + [base / "split" / f"{p}.ocel.sqlite" for p in ("train", "test")]
        for path in ocels:
            if path.exists():
                for check, finding in audit_ocel(path).items():
                    add(variant, path.relative_to(folder).as_posix(), check, finding)
        db = base / f"{name}.duckdb"
        if db.exists():
            with connect_duckdb(db, read_only=True) as c:
                one = lambda sql: c.execute(sql).fetchone()[0]
                aa = one("""select count(*) from main.event_attribute_values v join main.event_attributes a on a.id = v.event_attribute_id
                            where a.description = 'author_association'""")
                add(variant, db.relative_to(folder).as_posix(), "author_association", f"{aa:,} values" if aa else "")
                cm = one("select count(*) from main.events e join main.event_types t on t.id = e.event_type_id where t.description = 'committed'")
                add(variant, db.relative_to(folder).as_posix(), "committed events (git dates)", f"{cm:,} events" if cm else "")
                sha = one("""select (select count(*) from main.events where regexp_matches(description, '[0-9a-f]{40}'))
                                + (select count(*) from main.event_to_object where regexp_matches(qualifier_value, '[0-9a-f]{40}'))
                                + (select count(*) from main.object_to_object where regexp_matches(qualifier_value, '[0-9a-f]{40}'))""")
                add(variant, db.relative_to(folder).as_posix(), "SHAs in the columns that only the DuckDB file has", f"{sha:,} values" if sha else "")
                sch = [r[0] for r in c.execute("select schema_name from information_schema.schemata").fetchall() if r[0] in EXPORT_COPIES]
                rows.append({"variant": variant, "file": db.relative_to(folder).as_posix(), "check": "export copies inside the file",
                             "result": "ok" if not sch else "LEAK: " + ", ".join(sch)})
        if variant == "leak-safe" and (base / f"{name}.ocel.sqlite").exists():
            n = actorless(base / f"{name}.ocel.sqlite")
            other = ", ".join(f"{t} {k:,}" for t, k in n["other_types"].items()) or "none"
            rows.append({"variant": variant, "file": f"{variant}/{name}.ocel.sqlite", "check": "events without an actor",
                         "result": f"note: {n['without_actor']:,} closings without an actor, {n['without_actor_final']:,} of them final, "
                                   f"against {n['final']:,} of all {n['closings']:,} closings. The closings added from the item's "
                                   f"state at extraction are among them and always final. Events of other types without an actor: {other}"})
        cases = base / "split" / "cases.csv"
        if cases.exists():
            rows.append({"variant": variant, "file": cases.relative_to(folder).as_posix(), "check": "outcomes of the test cases in the package",
                         "result": "note: closing times and durations of the test cases"})
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    au = sub.add_parser("audit", help="every known leak in a release folder")
    au.add_argument("folder", type=Path)
    au.add_argument("--name", required=True)
    au.add_argument("--out", type=Path)
    a = p.parse_args()
    res = audit(a.folder, a.name)
    text = json.dumps(res, indent=1, default=str)
    if a.out:
        a.out.write_text(text + "\n", encoding="utf-8")
    for r in res:
        print(f"{r['result'].split(':')[0]:9s} {r['file']}: {r['check']}" + ("" if r["result"] == "ok" else f" ({r['result'].split(': ', 1)[-1]})"))
