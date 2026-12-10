"""Query the OCEL 2.0 file with Python's built-in sqlite3 module only.

    python load_sql.py modeler.ocel.sqlite

Prints the most frequent event types, then the dated history of review requests for the pull request that has
the most of them. OCEL 2.0 stores object-to-object relations without time, so the history is recovered from the
`review_requested` and `review_request_removed` events and their links to the pull request (qualifier
`timeline_event`) and to the person asked (qualifier `requested_reviewer`). Assignments work the same way with
`assigned`, `unassigned` and the qualifier `assignee`.
"""
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1])
print("most frequent event types", db.execute("select ocel_type, count(*) from event group by 1 order by 2 desc limit 5").fetchall())

table = dict(db.execute("select ocel_type, ocel_type_map from event_map_type"))
times = " union all ".join(f'select ocel_id, ocel_time from "event_{table[t]}"'   # the time of each event is in its type's table
                           for t in ("review_requested", "review_request_removed") if t in table)
history = f"""
    select pr.ocel_object_id as pr, person.ocel_object_id as person, e.ocel_type as action, t.ocel_time as at
    from event e
    join event_object pr on pr.ocel_event_id = e.ocel_id and pr.ocel_qualifier = 'timeline_event'
    join event_object person on person.ocel_event_id = e.ocel_id and person.ocel_qualifier = 'requested_reviewer'
    join ({times}) t on t.ocel_id = e.ocel_id"""

pr = db.execute(f"select pr from ({history}) group by pr order by count(*) desc, pr limit 1").fetchone()[0]
number = db.execute("select number from object_pull_request where ocel_id = ? and ocel_changed_field is null", (pr,)).fetchone()[0]
print(f"review-request history of PR #{number} (OCEL object {pr}):")
for person, action, at in db.execute(f"select person, action, at from ({history}) where pr = ? order by at", (pr,)).fetchall()[:8]:
    login = db.execute("select login from object_user where ocel_id = ? and ocel_changed_field is null", (person,)).fetchone()
    print(" ", at, action, login[0] if login else person)
