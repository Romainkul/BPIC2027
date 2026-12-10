"""The release package, built in two steps from a finished extraction (nothing is uploaded), and the data dictionary of
all packages. The training and test logs (split.py) are made between the two steps, from the leak-safe variant.

  variants  <out>/full/<name>.duckdb and <name>.ocel.sqlite hold PyStack't's tables with author_history and their OCEL 2.0
            export. <out>/leak-safe/ holds the same with the fields that show something before it was known removed
            or replaced (see leaksafe.py). Each variant gets tables/object-relations-dated.csv, the dated
            object-to-object history keyed to its ids (in the leak-safe variant also the relations it leaves out of
            object_object, recovered from its events). The checks (commit links, the events removed before an item's
            opening, a renumbering that keeps the content and puts ids in time order, the OCEL files against their
            DuckDB files, every recovered relation found in the full variant), the PyStack't revision and what each
            change did go to --summary.
  package   Everything around the variants (run `variants` and `split` first): each variant's tables/ keyed to its own
            ids (bots, dated event-to-object links, also of the training and test logs), the
            shared tables/leaking-fields.csv, examples/ and SHA256SUMS. Then the checks, written to
            --check: the leak audit of every file (leaksafe.audit, which the leak-safe files must pass), PM4Py's OCEL 2.0
            checks of the four OCEL files, the loading examples run on both variants, and that the data dictionary
            describes every type, attribute and qualifier of the log.
  dictionary  DATA_DICTIONARY.md of all packages (run `package` on each first), read from their files, with one count
            column per log.

  python -B scripts/release/release.py variants modeler/data --name modeler --out modeler/release --summary modeler/results/release/variants.json
  python -B scripts/release/release.py package --name modeler --out modeler/release --variants modeler/results/release/variants.json \\
      --pm-python <python with pm4py> --check modeler/results/release/release-check.json
  python -B scripts/release/release.py dictionary --log modeler camunda/camunda-modeler modeler/release modeler/results/release/variants.json \\
      --log kubernetes kubernetes/enhancements kubernetes/release kubernetes/results/release/variants.json --out DATA_DICTIONARY.md
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path[:0] = [str(_Path(__file__).resolve().parents[1] / d) for d in ("", "extraction", "release")]
import argparse
from collections import Counter
from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from common import (ITEM_TYPES, OWN_ITEM, RELATION_ADDS, RELATION_REMOVALS, RELATION_TARGETS, automated, background_resources,
                    connect_duckdb, env_without_venv, event_times, open_ocel, sql_in, type_tables)

background_resources()
from leaksafe import HISTORY_EVENTS, LEAKING_FIELDS, SHA_ATTRIBUTES, audit, build_variants
from split import failed_checks

VARIANTS = ("full", "leak-safe")
OBJECT_TYPES = {
    "issue": ("An issue of the repository, in any state. Issues and pull requests share one sequence of numbers.",
              "opening time (equals the time of its `created` event), and in the leak-safe variant, for an issue transferred "
              "from another repository, the transfer"),
    "pull_request": ("A pull request of the repository, in any state. GitHub's REST API gives a pull request as an issue "
                     "with a `pull_request` field, so the two share one sequence of numbers.",
                     "opening time (equals the time of its `created` event), and in the training and test logs, for a "
                     "pull request outside the cases, its first link there"),
    "commit": ("A commit in the final commit list of one or more pull requests, one object per SHA. The leak-safe "
               "variant keeps the commits of merged pull requests only.",
               "in the full variant the committer date from the commit's metadata, which can predate the push, and in "
               "the leak-safe variant the earliest merge that brought it in"),
    "user": ("Either a GitHub account (key `user:<id>`: a person, a bot or an organisation, attribute `type`) or a git "
             "identity that committed a commit (key `committer:<name>`, see below).",
             "in the full variant the account creation date for a GitHub account, with current attribute values, and "
             "1970-01-01 for a git identity, and in the leak-safe variant its first link (the creation date is the attribute "
             "`created_at`)"),
    "team": ("A GitHub team of the repository's organisation that was asked to review.",
             "in the full variant not known (1970-01-01), and in the leak-safe variant its first link"),
    "external_issue": ("An issue or pull request outside the log (in another repository, or one of this repository that "
                       "is not in the log) that mentions an item of the log (GitHub cross-reference). Only the referencing "
                       "side is in the log, not its own timeline.",
                       "in the full variant its opening time (`opened_at`), and in the leak-safe variant its first link"),
    "project": ("A GitHub project (board) that a board event refers to, key its address.",
                "the first event that links it"),
    "issue_type": ("An issue type that an issue type event sets, changes or removes, key its name.",
                   "the first event that links it"),
    "release": ("A published release of the repository, key its tag, linked from the `released` or `prereleased` "
                "events of the pull requests whose merge commit it was the first release of its kind to contain.",
                "its publication"),
    "file": ("Full variant: a file that one or more pull requests changed, key its path, linked from them (relation "
             "`changed`). The changed files are those of each pull request's diff at extraction.",
             "the opening of the first pull request that changed it"),
}

OBJECT_ATTRIBUTES = {
    ("issue", "number"): "number in the repository (`#number` on GitHub)",
    ("issue", "title"): "title, dated: the title at opening, then one change row per rename",
    ("pull_request", "number"): "number in the repository (`#number` on GitHub)",
    ("pull_request", "title"): "title, dated: the title at opening, then one change row per rename",
    ("pull_request", "timeline_url"): "API address of the item's timeline",
    ("commit", "committer_date"): "leak-safe variant: the commit's git committer date (the earliest over its pull requests), "
                                  "which the full variant gives its `committed` event",
    ("issue", "timeline_url"): "API address of the item's timeline",
    ("commit", "sha"): "commit SHA",
    ("commit", "commit_message"): "full commit message",
    ("commit", "url"): "web address of the commit",
    ("user", "id"): "GitHub account id (stable when the login changes)",
    ("user", "login"): "login at extraction time",
    ("user", "type"): "`User`, `Bot` or `Organization` (`tables/bots.csv` in each variant also flags automation accounts typed `User`)",
    ("user", "url"): "web address of the account",
    ("user", "created_at"): "leak-safe variant: the account's creation date, which the full variant gives as the time of "
                            "the account's row (empty for git identities and for accounts whose date GitHub does not give)",
    ("team", "id"): "GitHub team id",
    ("team", "name"): "team name",
    ("team", "slug"): "team slug (`@<organisation>/<slug>`)",
    ("team", "privacy"): "team visibility",
    ("team", "url"): "web page of the team",
    ("external_issue", "repository"): "`owner/name` of the other repository",
    ("external_issue", "number"): "its number there",
    ("external_issue", "kind"): "`issue` or `pull_request`",
    ("external_issue", "url"): "web address",
    ("external_issue", "title"): "its title at extraction (full variant)",
    ("external_issue", "state"): "`open` or `closed` at extraction (full variant)",
    ("external_issue", "opened_at"): "when it was opened",
    ("external_issue", "closed_at"): "when it was closed, as at extraction (full variant)",
    ("external_issue", "merged_at"): "when it was merged, as at extraction (full variant)",
    ("pull_request", "head_branch"): "full variant: the branch it was opened from, as named at extraction",
    ("pull_request", "from_fork"): "`true` if its branch is in a fork, `false` if in the repository itself (known at its opening)",
    ("pull_request", "base_branch"): "full variant: the target branch, dated: at opening, then one change row per change "
                                     "of the target, as named at extraction",
    ("pull_request", "additions"): "full variant: lines added by its diff at extraction (the final diff of a closed pull request)",
    ("pull_request", "deletions"): "full variant: lines removed by its diff at extraction",
    ("pull_request", "changed_files"): "full variant: files changed by its diff at extraction (GitHub lists at most 3,000 "
                                       "of them as `file` objects)",
    ("project", "number"): "the project's number among its owner's projects",
    ("project", "title"): "its title at extraction",
    ("project", "url"): "web address of the project",
    ("issue_type", "name"): "the type's name at extraction",
    ("release", "tag"): "the release's tag",
    ("release", "url"): "web address of the release",
    ("release", "prerelease"): "whether the release is a prerelease, such as an alpha or a release candidate (`true` or `false`)",
    ("file", "path"): "path of the file in the repository",
}

E2O = {
    "timeline_event": "the item whose timeline holds the event (an `issue` or `pull_request` object), and on `committed` events also the commit",
    "actor": "the account that did it (on `mentioned` and `subscribed`, the account that was mentioned or subscribed)",
    "created": "on `created` events: the item itself and its author",
    "source": "on `cross-referenced` events: the item that mentioned this one, inside the log (`issue` or `pull_request`) or outside it (`external_issue`)",
    "committer": "on `committed` events: the git identity that committed the commit (a `committer:<name>` user object, "
                 "not a GitHub account)",
    "assignee": "on `assigned` and `unassigned` events: the account assigned or unassigned",
    "requested_reviewer": "on `review_requested` and `review_request_removed` events: the account asked to review",
    "requested_team": "on `review_requested` and `review_request_removed` events: the team asked to review",
    "contains": "leak-safe variant, on `merged` events: the commits in the final commit list of the pull request the event "
                "merges",
    "head": "full variant, on `pushed` events: the commit at the branch head after the update, when it is an extracted commit",
    "commit": "full variant, on `referenced` events: the commit that made the reference, when it is an extracted commit",
    "project": "on `added_to_project_v2`, `removed_from_project_v2`, `project_v2_item_status_changed` and "
               "`converted_from_draft`: the project",
    "issue_type": "on `issue_type_added`, `issue_type_changed` and `issue_type_removed`: the type set, or removed",
    "previous_issue_type": "on `issue_type_changed`: the type before",
    "linked": "on `connected` and `disconnected`: the other item (inside the log, or an `external_issue`, as for all the "
              "links to items below)",
    "sub_issue": "on `sub_issue_added` and `sub_issue_removed`: the sub-issue",
    "parent": "on `parent_issue_added` and `parent_issue_removed`: the parent issue",
    "blocked_by": "on `blocked_by_added` and `blocked_by_removed`: the issue that blocks this one",
    "blocking": "on `blocking_added` and `blocking_removed`: the issue that this one blocks",
    "canonical": "on `marked_as_duplicate` and `unmarked_as_duplicate` of the duplicate: the original",
    "duplicate": "on those events of the original: the duplicate",
    "closer": "on `closed` of an issue: the pull request whose merge closed it",
    "duplicate_of": "on `closed` of an issue closed as a duplicate: the original",
    "release": "on `released` and `prereleased` events: the release",
}

O2O = {
    "created": ("author of the item", "the item's `created` event", "never"),
    ("created", "external_issue"): ("author of the item in the other repository", "its opening there (no event of the log)", "never"),
    "assignee": ("account assigned to the item", "`assigned`", "`unassigned`"),
    "requested_reviewer": ("account asked to review the pull request", "`review_requested`",
                           "`review_request_removed`, while a request answered by a review ends without a row (GitHub logs "
                           "no event for it), so pair the request with the reviewer's `reviewed` event"),
    "requested_team": ("team asked to review the pull request", "`review_requested`", "`review_request_removed`"),
    "referenced_by": ("the target mentioned the source item (the source is an item of the log, the target the mentioning item)",
                      "`cross-referenced`", "never"),
    "changed": ("full variant: a file that the pull request's diff at extraction changes", "the pull request's opening", "never"),
    "committed_by": ("leak-safe variant: the git identity that committed the commit (the source is the commit)",
                     "the earliest merge among the pull requests that list the commit (in the training and test "
                     "logs, the earliest in that log)", "never"),
}

EVENT_ATTRIBUTES = {
    "author_association": "the author's relation to the repository (`MEMBER`, `COLLABORATOR`, `CONTRIBUTOR`, `NONE`, ...) "
                          "at extraction time, not at the event",
    "label": "name of the label added or removed",
    "milestone": "title of the milestone",
    "review_state": "the state the review was submitted with: `approved`, `commented` or `changes_requested` (a later "
                    "dismissal is its own `review_dismissed` event)",
    "commit_id": "SHA of the commit: on `referenced` the commit that mentions the item, on `merged` and `closed` the "
                 "merge commit, on `reviewed` the commit reviewed (in the leak-safe variant a pseudonym, see below)",
    "review_id": "GitHub's id of the review, on `reviewed` and on the `review_dismissed` event that dismissed it",
    "inferred_from": "full variant, on `closed`: `closed_at` for a closing that GitHub has no event for, added at the "
                     "item's closing time without an actor",
    "state_reason": "why an issue was closed or reopened: `completed`, `not_planned`, `reopened`, ...",
    "author_history": "the author's standing as of the event, from earlier events of the log only (added by the release, "
                      "described below)",
    "title_from": "on `renamed`: the title before",
    "title_to": "on `renamed`: the title after",
    "push_type": "on `pushed`: `push`, `force_push`, `branch_creation` (the branch's first push), or `pr_merge` and "
                 "`merge_queue_merge` (another pull request merged into this branch, directly or through the merge queue)",
    "branch": "on `pushed`: the branch updated (`refs/heads/...`)",
    "before_sha": "on `pushed`, and on `head_ref_force_pushed` when matched to the repository activity list: the branch "
                  "head before (in the leak-safe variant a pseudonym)",
    "after_sha": "on `pushed`, and on `head_ref_force_pushed` when matched: the branch head after (in the leak-safe variant a pseudonym)",
    "commands": "on `created`, `commented` and `reviewed`: the command lines of the description, comment or review as "
                "first written, one per line, each cut at 100 characters: lines that start with /word, such as `/lgtm` "
                "or `/assign @someone`, which Prow carries out in Kubernetes (a later edit of the text does not change them)",
    "via_app": "the GitHub App through which the event was made, such as `kubernetes-prow`, `copilot-pull-request-reviewer` "
               "(an AI review) or `copilot-swe-agent` (the coding agent)",
    "status_from": "on `project_v2_item_status_changed`: the status before (none for the first)",
    "status_to": "on `project_v2_item_status_changed`: the status after",
    "automated": "on board events: `true` if the project's own automation made the change",
    "base_from": "on `base_ref_changed` and `automatic_base_change_succeeded`: the target branch before",
    "base_to": "on `base_ref_changed` and `automatic_base_change_succeeded`: the target branch after",
}

EVENT_GROUPS = [
    ("Opening and closing", {
        "created": "the item was opened (made from the item itself, since the timeline has no such event)",
        "closed": "closed, for a merged pull request in the same second as `merged`",
        "reopened": "reopened",
        "merged": "pull request merged",
        "ready_for_review": "draft pull request marked ready for review",
        "convert_to_draft": "pull request turned back into a draft",
        "transferred": "issue moved here from another repository",
        "locked": "conversation locked", "unlocked": "conversation unlocked",
        "pinned": "issue pinned", "unpinned": "issue unpinned", "user_blocked": "an account was blocked from the organisation"}),
    ("Conversation", {
        "commented": "a comment was posted",
        "mentioned": "an account was @mentioned (the `actor` is the account mentioned)",
        "subscribed": "an account subscribed to notifications (the `actor` is that account)",
        "unsubscribed": "an account unsubscribed",
        "comment_deleted": "a comment was deleted",
        "issue_comment_pinned": "a comment was pinned above the conversation", "issue_comment_unpinned": "a pinned comment was unpinned",
        "renamed": "the title changed"}),
    ("Review", {
        "review_requested": "a review was asked of an account or a team",
        "review_request_removed": "a review request was withdrawn",
        "reviewed": "a review was submitted (`review_state`)",
        "review_dismissed": "a review was dismissed",
        "line-commented": "a comment on a line of the pull request's diff (one event per comment, with its author)",
        "commit-commented": "a comment on a commit of the pull request (one event per comment, with its author)"}),
    ("Triage, assignment and planning", {
        "labeled": "a label was added (`label`)", "unlabeled": "a label was removed (`label`)",
        "assigned": "an account was assigned", "unassigned": "an account was unassigned",
        "milestoned": "added to a milestone (`milestone`)", "demilestoned": "removed from a milestone (`milestone`)",
        "marked_as_duplicate": "marked as a duplicate", "unmarked_as_duplicate": "duplicate mark removed",
        "issue_type_added": "issue type set", "issue_type_changed": "issue type changed", "issue_type_removed": "issue type removed",
        "issue_field_added": "a value set in a custom issue field", "issue_field_changed": "a value of a custom issue field changed",
        "issue_field_removed": "a value of a custom issue field removed",
        "parent_issue_added": "made a sub-issue of another issue", "parent_issue_removed": "parent issue removed",
        "sub_issue_added": "a sub-issue was added", "sub_issue_removed": "a sub-issue was removed",
        "blocking_added": "marked as blocking another issue", "blocking_removed": "no longer marked as blocking another issue",
        "blocked_by_added": "marked as blocked by another issue", "blocked_by_removed": "no longer marked as blocked by another issue",
        "added_to_project_v2": "added to a GitHub project", "removed_from_project_v2": "removed from a GitHub project",
        "project_v2_item_status_changed": "its status in a GitHub project changed",
        "added_to_project": "added to a classic GitHub project board", "removed_from_project": "removed from a classic project board",
        "moved_columns_in_project": "moved to another column of a classic project board",
        "converted_note_to_issue": "created from a note on a classic project board",
        "converted_from_draft": "created from a draft issue in a GitHub project",
        "converted_to_discussion": "converted into a GitHub discussion",
        "connected": "linked to an issue or pull request in the Development sidebar",
        "disconnected": "that link removed"}),
    ("Code", {
        "committed": "full variant: a commit of the pull request's final commit list (timed by the commit's metadata, "
                     "which can predate the push)",
        "pushed": "the pull request's branch was updated, at GitHub's time, from the repository activity list (branches "
                  "of the repository itself, from the date the list starts). Updates count from the branch's creation, so "
                  "some come before the pull request was opened (the leak-safe variant leaves these out), and updates "
                  "made after it closed are left out. A "
                  "force-push that the timeline already has stays `head_ref_force_pushed`",
        "head_ref_force_pushed": "the pull request's branch was force-pushed",
        "head_ref_deleted": "the pull request's branch was deleted", "head_ref_restored": "the branch was restored",
        "base_ref_changed": "the target branch was changed",
        "base_ref_force_pushed": "the target branch was force-pushed",
        "automatic_base_change_succeeded": "GitHub retargeted the pull request after its base branch was merged",
        "auto_rebase_enabled": "auto-rebase turned on", "auto_squash_enabled": "auto-merge with squash turned on",
        "auto_merge_enabled": "auto-merge turned on", "auto_merge_disabled": "auto-merge turned off",
        "added_to_merge_queue": "added to the merge queue", "removed_from_merge_queue": "removed from the merge queue",
        "base_ref_deleted": "the target branch was deleted",
        "deployed": "deployed to an environment", "deployment_environment_changed": "the deployment environment changed",
        "added_to_stack": "added to a stack of dependent pull requests",
        "released": "the first full release (not a prerelease) that contains the pull request's merge commit (`release`), at its "
                    "publication",
        "prereleased": "the first release that contains the pull request's merge commit, when that is a prerelease (`release`), at "
                       "its publication"}),
    ("Links between items", {
        "referenced": "a commit that mentions the item was pushed (`commit_id`)",
        "cross-referenced": "another issue or pull request mentioned the item (`source` link)"}),
    ("Copilot", {
        "copilot_work_started": "an AI review or coding session started on the pull request. The `via_app` value identifies "
                                "the reviewer (`copilot-pull-request-reviewer`) or coding agent (`copilot-swe-agent` or "
                                "`anthropic-code-agent`). The actor, if any, is the person who asked",
        "copilot_work_finished": "an AI review or coding session finished (`via_app` as above)",
        "copilot_work_finished_failure": "an AI review or coding session stopped with a failure (`via_app` as above)"}),
]

NATIVE_TABLES = {
    "events": "one row per event: `id`, `event_type_id`, `timestamp` (UTC), `description`",
    "event_types": "event type names",
    "event_attributes": "attribute names per event type (`event_type_id`, `description`, `datatype`)",
    "event_attribute_values": "attribute values of events",
    "objects": "one row per object: `id`, `object_type_id`, `description` (a readable key, see Identifiers)",
    "object_types": "object type names",
    "object_attributes": "attribute names per object type",
    "object_attribute_values": "attribute values of objects, with a `timestamp` (the object's `ocel_time`)",
    "event_to_object": "event-to-object links with `qualifier_id`",
    "object_to_object": "dated object-to-object relations: `timestamp`, and `qualifier_value` NULL when the relation was removed",
    "relation_qualifiers": "qualifier names for both link tables",
    "event_to_object_attribute_value": "links from events to attribute values (PyStack't writes none)",
}

CSV_FILES = {
    "<variant>/tables/bots.csv": [
        ("ocel_object_id", "OCEL id of the `user` object"), ("login", "login"),
        ("github_type", "GitHub account type"),
        ("automated", "`yes` (type Bot or a listed automation account), `likely` (login pattern) or `suspected`"),
        ("reason", "why it is listed")],
    "<variant>/tables/event-objects-dated.csv": [
        ("ocel_event_id", "OCEL id of the event"), ("ocel_activity", "its event type"),
        ("ocel_time", "its time, which is the time of the link (UTC, `YYYY-MM-DD HH:MM:SS`)"),
        ("ocel_object_id", "OCEL id of the object"), ("ocel_object_type", "its object type"),
        ("ocel_qualifier", "the link's qualifier, as in OCEL `event_object`")],
    "<variant>/tables/object-relations-dated.csv": [
        ("ocel_source_id", "OCEL id of the source object (an `issue` or `pull_request`, a `commit` for `committed_by`, an "
                           "`external_issue` for its `created`)"),
        ("ocel_target_id", "OCEL id of the target object (`user`, `team`, `issue`, `pull_request` or `external_issue`)"),
        ("ocel_qualifier", "relation, as in OCEL `object_object` (the leak-safe table also has the relations its `object_object` leaves out)"),
        ("ocel_time", "when it was added or removed (UTC, `YYYY-MM-DD HH:MM:SS`)"),
        ("change", "`added` or `removed`")],
    "tables/leaking-fields.csv": [
        ("where", "table, event type or object type"), ("field", "the field"),
        ("shown_before_it_was_known", "what the full variant shows before it was known"),
        ("leak_safe_variant", "what the leak-safe variant does with it")],
}

CONTENTS_PLACEHOLDER = "<contents>"
OCEL_TABLES = ["event", "object", "event_object", "object_object", "event_map_type", "object_map_type"]

SPLIT_FILES = [
    ("train.ocel.sqlite, test.ocel.sqlite", "the training and test logs in OCEL 2.0, with the schema of the leak-safe log less "
     "the event types, object types and attributes without data in the log (a log's schema names nothing that first occurs after its end)"),
    ("train.object-relations-dated.csv, test.object-relations-dated.csv", "the dated history, up to each log's end, of every relation whose source is one of its cases, their commits or its issues: requests, assignments, cross-references, authors and committers"),
    ("train.event-objects-dated.csv, test.event-objects-dated.csv", "each log's event-to-object links with their events' times"),
    ("train.window.json, test.window.json", "the period of each log, its row counts and its checks (the counts of the whole log, and the types it lacks because they first occur later, are in split.json only)"),
    ("cases.csv", "every candidate case and the set it went to, or why it was left out (it shows the test cases' outcomes)"),
    ("train.cases.csv, test.cases.csv", "the cases of each log, with their ids in that log (the training cases hold nothing after the separation time)"),
    ("split.json", "the parameters of the split (with the training set size for each number of longest cases dropped), "
                   "counts and the checks of both cuts"),
]
SPLIT_CASES = [
    ("ocel_object_id", "OCEL id of the case (a `pull_request` object) in the leak-safe log, and in `train.cases.csv` and `test.cases.csv` its id in that log"),
    ("number", "its number"),
    ("opened", "opening time (UTC)"), ("closed", "last closing time (UTC), empty if open at the end of the data"),
    ("duration_days", "closed − opened, in days (to the end of the log if open)"),
    ("set", "`train`, `test`, `dropped: longer than the duration cutoff`, `dropped: starts in the end window` or "
            "`dropped: open at the end of data`")]

CARE = """## Fields and structures to treat with care

The full variant keeps fields that show something before it was known. `tables/leaking-fields.csv` lists them with what
the leak-safe variant does with each: it removes or replaces them, apart from the account and team values and the
events without an actor, which both variants keep (see 'In both variants'). In the full variant:

- `author_association` (on `created`, `commented`, `reviewed`, `line-commented` and `commit-commented`) is GitHub's
  value at extraction time, not at the event: a newcomer whose pull request was merged shows `CONTRIBUTOR` on it. Use
  `author_history`, computed as of the event, which both variants hold.
- `committed` events are timed by commit metadata. A commit can be dated before the push that brought it, and later
  rebases and force-pushes rewrite commits, so a pull request shows its final commits from the start. `pushed` events
  give GitHub's time of every update of the branch.
- The OCEL `object_object` table lists every request, assignment and cross-reference ever made, without time, because
  OCEL 2.0 has no dated object-to-object relations. The dated history, removals included, is in the DuckDB file, in
  `tables/object-relations-dated.csv` of both variants, and in the events `review_requested`, `review_request_removed`,
  `assigned`, `unassigned` and `cross-referenced` with their links (`examples/load_sql.py` shows the query).
- `head` links (on `pushed`) and `commit` links (on `referenced`) to commit objects exist only when the commit survived
  into a final commit list, and a SHA in an event attribute (`commit_id`, `before_sha`, `after_sha`) is among the commit
  objects only then.
- Ids (`ocel_id`) and the stored order of rows follow the extraction, item by item and newest item first, so the ids of
  an item form one block whose size reflects its whole history. Do not use them as features. The leak-safe variant
  numbers them in time order.
- The `title`, `state`, `closed_at` and `merged_at` of `external_issue` objects are values at extraction.
- `inferred_from` marks a `closed` event that GitHub has no event for, added from the item's state at extraction. It is
  always the item's last closing.
- GitHub shows every deleted account as one account, `ghost` (id 10137). The events of an account deleted later link
  `ghost`, which shows the deletion from the event's time on. These events have no `author_history`, since `ghost`
  pools the histories of all deleted accounts. The leak-safe variant removes every event that links `ghost` or an
  object whose `created` relation points to it, with these objects, and the other events of each assignment or review
  request that one of these events starts or ends. In Kubernetes this removes the closing of issue #2279, which links
  a pull request of a deleted account, so leave that issue out when reading outcomes from the leak-safe variant.
- Updates of a pull request's branch count from the branch's creation, so `pushed` events made before the opening of
  a pull request are linked to it and show at their time that a pull request will be opened from the branch. An issue
  made from a draft issue in a GitHub project (`converted_from_draft`) is likewise linked to the draft's earlier events
  in the project, such as its addition (`added_to_project_v2`), and an item transferred from another repository keeps
  its events there, from its opening there, with the number that the transfer gave it, and is the source of the
  cross-references it made there. The leak-safe variant removes every event that links an item before the item's
  opening, which for a transferred item is the transfer. In the Camunda Modeler this removes the closing of issue
  #3330, closed before its transfer, so leave that issue out when reading outcomes from the leak-safe variant.
- An account is timed at its creation, an item outside the log at its opening, a team or git identity at 1970-01-01,
  often long before anything in the log links it, so the object's initial row shows that it will be linked. The
  leak-safe variant times every object at its first link and keeps an account's creation date as `created_at`.

In both variants:

- Items still open at extraction are in the log, and their traces are still running (right-censored).
- User and team attribute values are current values.
- An automation can change accounts. In Kubernetes, Prow acts as `k8s-ci-robot` up to 19 June 2026 and as
  `kubernetes-prow[bot]` from 20 June 2026, and the triage bot as `fejta-bot` up to 23 July 2021 and as
  `k8s-triage-robot` from 26 July 2021. To follow one automation, join its accounts.
- An object is known from the time of its initial row, while the OCEL `object` table lists every object without time.
  In the leak-safe variant every object starts at its first link, a commit object at the merge that lists it, and the
  SHAs in event attributes (`commit_id`, `before_sha`, `after_sha`) are pseudonyms (`sha-1`, `sha-2`, ..., numbered
  in the order in which they first appear): equal SHAs have equal pseudonyms, but no pseudonym matches a commit object.
- If GitHub has no event for an item's closing, a `closed` event is added at the item's closing time, without an
  actor, and it is always the item's last closing. Only a few of GitHub's own closings lack an actor, so a closing
  without an actor can tell that the item is not reopened. Leave such closings out when predicting reopenings. GitHub
  gives no actor for some events of other types too, perhaps of accounts deleted later (the leak audit counts them).
- Events in the same second have no reliable order, for example `merged` and `closed`, and many events share their
  second with another event of the same item (SAME_SECOND of all events).
- `pushed` events cover the branches of the repository itself (not forks), from the date the repository activity list
  starts, which is the time of the first `pushed` event.
"""

def bots(db, out):
    """Automated accounts (common.automated): GitHub type Bot, a curated list of automation accounts typed User, and name patterns."""
    with connect_duckdb(db, read_only=True) as c:
        rows = c.sql("""select o.id, max(case when a.description='login' then v.attribute_value end),
                               max(case when a.description='type' then v.attribute_value end)
                        from main.objects o join main.object_types t on t.id=o.object_type_id and t.description='user'
                        left join main.object_attribute_values v on v.object_id=o.id
                        left join main.object_attributes a on a.id=v.object_attribute_id
                        group by o.id order by o.id""").fetchall()
    n = 0
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_object_id", "login", "github_type", "automated", "reason"])
        for oid, login, typ in rows:
            flag, why = automated(login, typ)
            if flag:
                w.writerow([oid, login or "", typ, flag, why])
                n += 1
    return n


def leaking_fields(out):
    """The fields of the full variant that show something before it was known (leaksafe.LEAKING_FIELDS)."""
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["where", "field", "shown_before_it_was_known", "leak_safe_variant"])
        w.writerows(LEAKING_FIELDS)
    return len(LEAKING_FIELDS)


def dated_relations(db, out, full=None):
    """The dated history of object-to-object relations (review requests, team requests, assignments, creation, cross-references),
    keyed to the OCEL object ids of `db` (OCEL 2.0 keeps these relations without time). The full variant holds it in
    `object_to_object`. The leak-safe variant holds there only the relations that hold from the start (`created`,
    `committed_by`), so the others are recovered from its events and their links (RELATION_TARGETS), as `validate.py
    history` recovers them from an OCEL file. `full` (the full variant's DuckDB file) then checks each recovered row,
    matched by the keys of its objects (`objects.description`), against the full variant's rows. Returns (rows,
    recovered rows that the full variant lacks)."""
    rows_of = lambda d: f"""select r.source_object_id as so, r.target_object_id as tg, q.description as q, r.timestamp as ts,
            r.qualifier_value is null as removed, r.id as k
        from {d}.main.object_to_object r join {d}.main.relation_qualifiers q on q.id = r.qualifier_id"""
    targets = {k: v for k, v in RELATION_TARGETS.items() if k != "created"}   # `created` holds from the start
    recovered = f"""select i.object_id as so, x.object_id as tg, case qx.description {" ".join(f"when '{k}' then '{v}'" for k, v in targets.items())}
            end as q, e.timestamp as ts, et.description in {sql_in(RELATION_REMOVALS)} as removed, x.id as k
        from v.main.events e
        join v.main.event_types et on et.id = e.event_type_id and et.description in {sql_in(RELATION_ADDS + RELATION_REMOVALS)}
        join v.main.event_to_object i on i.event_id = e.id
        join v.main.relation_qualifiers qi on qi.id = i.qualifier_id and qi.description in {sql_in(OWN_ITEM)}
        join v.main.objects io on io.id = i.object_id
        join v.main.object_types it on it.id = io.object_type_id and it.description in {sql_in(ITEM_TYPES)}
        join v.main.event_to_object x on x.event_id = e.id and x.object_id <> i.object_id
        join v.main.relation_qualifiers qx on qx.id = x.qualifier_id and qx.description in {sql_in(targets)}"""
    with connect_duckdb() as c:
        c.execute(f"attach '{Path(db).as_posix()}' as v (read_only)")
        c.execute(f"create temp table r as {rows_of('v')}")
        missing = 0
        if full is not None:
            c.execute(f"attach '{Path(full).as_posix()}' as h (read_only)")
            c.execute(f"create temp table e as {recovered}")
            key = lambda d, t: f"""select s.description as s, g.description as g, x.q, x.ts, x.removed from {t} x
                join {d}.main.objects s on s.id = x.so join {d}.main.objects g on g.id = x.tg"""
            missing = c.sql(f"""select count(*) from ({key('v', 'e')} except all {key('h', f"({rows_of('h')})")})""").fetchone()[0]
            c.execute("insert into r select * from e")
        rows = c.sql("""select cast(so as varchar), cast(tg as varchar), q, ts, case when removed then 'removed' else 'added' end
            from r order by ts, so, tg, q, k""").fetchall()
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_source_id", "ocel_target_id", "ocel_qualifier", "ocel_time", "change"])
        w.writerows((s, t, q, ts.strftime("%Y-%m-%d %H:%M:%S"), ch) for s, t, q, ts, ch in rows)
    return len(rows), missing


def dated_event_objects(ocel_sqlite, out):
    """Every event-to-object link with the time and type of its event, as one table, which saves the join with the table
    of each event type that OCEL 2.0 keeps the time in."""
    s = open_ocel(ocel_sqlite)
    rows = s.execute(f"""select eo.ocel_event_id, e.ocel_type, t.ocel_time, eo.ocel_object_id, o.ocel_type, eo.ocel_qualifier
        from event_object eo join event e on e.ocel_id = eo.ocel_event_id
        join ({event_times(type_tables(s, "event").values())}) t on t.ocel_id = eo.ocel_event_id
        join object o on o.ocel_id = eo.ocel_object_id
        order by t.ocel_time, cast(eo.ocel_event_id as integer), eo.ocel_qualifier, cast(eo.ocel_object_id as integer)""")
    n = 0
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ocel_event_id", "ocel_activity", "ocel_time", "ocel_object_id", "ocel_object_type", "ocel_qualifier"])
        for r in rows:
            w.writerow(r)
            n += 1
    s.close()
    return n


def md(cell):
    """A value in a Markdown table, with a line break shown as ↵."""
    return str(cell).replace("|", "\\|").replace("\n", " ↵ ")


def counts(db, ocel_sqlite):
    """Sizes of a variant: its DuckDB file and its OCEL file."""
    with connect_duckdb(db, read_only=True) as c:
        one = lambda sql: c.sql(sql).fetchone()[0]
        out = {"events": one("select count(*) from main.events"), "event_types": one("select count(*) from main.event_types"),
               "objects": one("select count(*) from main.objects"), "e2o": one("select count(*) from main.event_to_object"),
               "dated_o2o": one("select count(*) from main.object_to_object"),
               "objects_by_type": c.sql("""select t.description, count(*) from main.objects o join main.object_types t
                   on t.id=o.object_type_id group by 1 order by 2 desc""").fetchall()}
    with closing(open_ocel(ocel_sqlite)) as s:
        out["ocel_o2o"] = s.execute("select count(*) from object_object").fetchone()[0]
        out["ocel_qualifiers"] = [q for (q,) in s.execute("select distinct ocel_qualifier from object_object order by 1")]
    return out


def describe_pystackt(ps):
    """`PyStack't <version>, commit <sha> on branch <b> [with uncommitted changes]` from a provenance record."""
    code = f"PyStack't {ps['version']}, commit `{ps['commit'][:7]}` on branch `{ps['branch']}`"
    if ps.get("uncommitted_src_changes_sha256"):
        code += f" with uncommitted changes (SHA-256 of the diff `{ps['uncommitted_src_changes_sha256'][:16]}`)"
    return code


def log_facts(release, name, report):
    """What the data dictionary reports of one package, read from its full variant (and the sizes of both variants),
    with `report`, the summary written by `variants`, and the split's split.json."""
    db, ocel_sqlite = release / "full" / f"{name}.duckdb", release / "full" / f"{name}.ocel.sqlite"
    F = SimpleNamespace(report=report, sizes={v: counts(release / v / f"{name}.duckdb", release / v / f"{name}.ocel.sqlite")
                                              for v in VARIANTS},
                        split=json.loads((release / "leak-safe" / "split" / "split.json").read_text(encoding="utf-8")))
    with connect_duckdb(db, read_only=True) as c:
        q = lambda sql: c.sql(sql).fetchall()
        F.objs = dict(q("""select t.description, count(*) from main.objects o join main.object_types t on t.id=o.object_type_id group by 1"""))
        F.oattrs = {(t, a): (d, n, k) for t, a, d, n, k in q(
            """select t.description, a.description, a.datatype, count(v.id), count(distinct v.attribute_value)
               from main.object_attributes a join main.object_types t on t.id=a.object_type_id
               left join main.object_attribute_values v on v.object_attribute_id=a.id group by all""")}
        F.committers, F.committer_names = q("""select count(*), count(distinct o.description) from main.objects o
                                               where o.description like 'committer:%'""")[0]
        F.web_flow = q("""select count(*) from main.event_to_object l join main.objects o on o.id=l.object_id
                          where o.description = 'committer:GitHub'""")[0][0]
        F.same_second = q(f"""select count(*) filter (where n > 1) / count(*) from (
            select count(*) over (partition by l.object_id, e.timestamp) n from main.event_to_object l
            join main.relation_qualifiers qq on qq.id=l.qualifier_id and qq.description in {sql_in(OWN_ITEM)}
            join main.objects o on o.id=l.object_id join main.object_types t on t.id=o.object_type_id and t.description in {sql_in(ITEM_TYPES)}
            join main.events e on e.id=l.event_id)""")[0][0]
        F.shared_logins = dict(q("""select v.attribute_value, count(*) from main.object_attribute_values v join main.object_attributes a
                                    on a.id=v.object_attribute_id and a.description='login' group by 1 having count(*) > 1"""))
        F.evs = {t: (n, a, b) for t, n, a, b in q("""select t.description, count(*), min(e.timestamp), max(e.timestamp) from main.events e
                                                    join main.event_types t on t.id=e.event_type_id group by 1""")}
        F.links = {(et, qq, ot): n for et, qq, ot, n in q(
            """select et.description, qq.description, ot.description, count(*) from main.event_to_object l
               join main.relation_qualifiers qq on qq.id=l.qualifier_id join main.events e on e.id=l.event_id
               join main.event_types et on et.id=e.event_type_id join main.objects o on o.id=l.object_id
               join main.object_types ot on ot.id=o.object_type_id group by all""")}
        no_actor = dict(q("""select et.description, count(*) from main.events e join main.event_types et on et.id=e.event_type_id
                             where not exists (select 1 from main.event_to_object l join main.relation_qualifiers qq on qq.id=l.qualifier_id
                                               where l.event_id=e.id and qq.description='actor') group by 1"""))
        F.inferred = q("""select count(*) from main.event_attribute_values v join main.event_attributes a on a.id=v.event_attribute_id
                          where a.description='inferred_from'""")[0][0]
        eattr_filled = q("""select a.description, et.description, count(v.id) from main.event_attributes a
                            join main.event_types et on et.id=a.event_type_id left join main.event_attribute_values v on v.event_attribute_id=a.id
                            group by all order by 1, 3 desc""")
        F.top_values = {}
        for a, v, n in q("""select a.description, v.attribute_value, count(*) n from main.event_attribute_values v
                            join main.event_attributes a on a.id=v.event_attribute_id group by 1, 2
                            qualify row_number() over (partition by a.description order by n desc, v.attribute_value) <= 5 order by 1, 3 desc"""):
            F.top_values.setdefault(a, []).append(f"{md(v)} ({n:,})")
        F.attr_distinct = dict(q("""select a.description, count(distinct v.attribute_value) from main.event_attribute_values v
                                    join main.event_attributes a on a.id=v.event_attribute_id group by 1"""))
        F.dated = {(qq, st, tt): (added, removed) for qq, st, tt, added, removed in q(
            """select qq.description, st.description, tt.description,
                      count(*) filter (where o.qualifier_value is not null), count(*) filter (where o.qualifier_value is null)
               from main.object_to_object o join main.relation_qualifiers qq on qq.id=o.qualifier_id
               join main.objects s on s.id=o.source_object_id join main.object_types st on st.id=s.object_type_id
               join main.objects t on t.id=o.target_object_id join main.object_types tt on tt.id=t.object_type_id group by all""")}
        F.multi_pr_commits = q("""select count(*) from (select l.object_id from main.event_to_object l
                                  join main.relation_qualifiers qq on qq.id=l.qualifier_id and qq.description='timeline_event'
                                  join main.objects o on o.id=l.object_id join main.object_types t on t.id=o.object_type_id and t.description='commit'
                                  group by 1 having count(*) > 1)""")[0][0]
    with closing(open_ocel(ocel_sqlite)) as s:
        tables = [r[0] for r in s.execute("select name from sqlite_master where type='table' order by name")]
        F.columns = {t: [r[1] for r in s.execute(f"pragma table_info('{t}')")] for t in tables}
        F.rows = {t: s.execute(f"select count(*) from '{t}'").fetchone()[0] for t in OCEL_TABLES}
        F.emap, omap = type_tables(s, "event"), type_tables(s, "object")
        F.static = dict(((qq, st, tt), n) for qq, st, tt, n in s.execute(
            """select oo.ocel_qualifier, a.ocel_type, b.ocel_type, count(*) from object_object oo join object a on a.ocel_id=oo.ocel_source_id
               join object b on b.ocel_id=oo.ocel_target_id group by 1, 2, 3"""))
        F.changes = {t: n for t, n in s.execute(" union all ".join(
            f"select '{t}', count(*) from 'object_{m}' where ocel_changed_field is not null" for t, m in omap.items())) if n}
        F.hist_types = [et for et in HISTORY_EVENTS if "author_history" in F.columns.get(f"event_{F.emap.get(et, et)}", [])]
        F.hist = Counter()
        for et in F.hist_types:
            F.hist.update(dict(s.execute(f"select author_history, count(*) from 'event_{F.emap[et]}' group by 1")))
    F.n_tables = [sum(1 for t in tables if t.startswith(f"{k}_") and t not in OCEL_TABLES) for k in ("event", "object")]
    F.qualifiers = Counter()
    for (_, qq, _), n in F.links.items():
        F.qualifiers[qq] += n
    F.filled_on, F.values, F.declared_empty = {}, Counter(), {}   # per event attribute
    for a, et, n in eattr_filled:
        if n:
            F.filled_on.setdefault(a, []).append(et)
            F.values[a] += n
        else:
            F.declared_empty.setdefault(a, []).append(et)
    F.empty_columns = {a: sum(1 for et in ets if a in F.columns.get(f"event_{F.emap.get(et, et)}", [])) for a, ets in F.declared_empty.items()}
    F.no_actor = {t: n - (F.inferred if t == "closed" else 0) for t, n in no_actor.items()   # less the closings added from the state
                  if t not in ("created", "committed")}
    return F


def undescribed(F):
    """The types, attributes and qualifiers of a log that the data dictionary has no meaning for."""
    described = {t for _, types in EVENT_GROUPS for t in types}
    keys = ([t for t in F.objs if t not in OBJECT_TYPES] + [k for k in F.oattrs if k not in OBJECT_ATTRIBUTES]
            + [t for t in F.evs if t not in described] + [qq for _, qq, _ in F.links if qq not in E2O]
            + [qq for qq, st, _ in F.dated if (qq, st) not in O2O and qq not in O2O]
            + [a for a in F.filled_on | F.declared_empty if a not in EVENT_ATTRIBUTES])
    return sorted(set(map(str, keys)))


def write_dictionary(logs, out):
    """DATA_DICTIONARY.md of the packages in `logs` (name → (repository, log_facts)), with one count column per log."""
    names = list(logs)
    F = {n: logs[n][1] for n in names}
    lab = {n: n.capitalize() for n in names}
    headings = []

    def H(text):
        headings.append(text)
        return f"## {len(headings)}. {text}"

    def meaning(table, key):
        v = table.get(key, "(not yet described)")
        return v if isinstance(v, str) else v[0]

    cells = lambda fn: " | ".join(fn(F[n]) for n in names)
    per_log = lambda fn: ", ".join(f"{lab[n]} {fn(F[n])}" for n in names)
    num = "|".join("---:" for _ in names)
    listed = lambda d: ", ".join(f"`{k}` {v:,}" for k, v in d.items()) or "none"
    ticks = lambda xs: ", ".join(f"`{x}`" for x in xs)
    union = lambda key: sorted({k for f in F.values() for k in key(f)})
    total = lambda d: lambda k: (-sum(d(f).get(k, 0) for f in F.values()), k)   # sort key: the count over all logs, then the name

    repos = " and ".join(f"`{n}/release/` (`{logs[n][0]}`)" for n in names)
    L = ["# BPI Challenge 2027: data dictionary", "",
         f"What every file, table, column, type, qualifier and relation of the packages means: {repos}. The packages have "
         "the same structure, and `<log>` in a file name stands for the package's name. Counts, value lists and table layouts "
         "were read from the packages' files when this dictionary was built: the full variant, unless a passage names the "
         "leak-safe one, with one column per log. [RELEASE.md](RELEASE.md) explains how the logs were extracted and checked.", "",
         CONTENTS_PLACEHOLDER, ""]

    L += [H("Files"), "", "Paths are relative to the package folder, `<log>/release/`.", "", "| File | Role |", "|---|---|",
          "| `full/<log>.duckdb` | PyStack't's native Stack't tables (DuckDB) with `author_history`: everything extracted, with the dated object-to-object history |",
          "| `full/<log>.ocel.sqlite` | its OCEL 2.0 export (relational SQLite) |",
          "| `leak-safe/<log>.duckdb`, `leak-safe/<log>.ocel.sqlite` | the same log with the fields that show something before it was known removed or replaced (apart from those `tables/leaking-fields.csv` marks kept), with ids in time order |",
          "| `<variant>/tables/` | companion tables keyed to that variant's OCEL ids: `bots.csv`, `object-relations-dated.csv` (the dated object-to-object history), `event-objects-dated.csv` (every event-to-object link with its event's time and type) |",
          "| `leak-safe/split/` | training and test logs made from the leak-safe log by the unbiased split of Weytjens and De Weerdt |",
          "| `tables/leaking-fields.csv` | the fields of the full variant that show something before it was known, and what the leak-safe variant does with them |",
          "| `examples/` | loading examples with PM4Py (`load_pm4py.py`) and with Python's `sqlite3` (`load_sql.py`), run on both variants by the build, which fails if one fails |",
          "| `SHA256SUMS` | SHA-256 checksums of every file of the package (`sha256sum -c SHA256SUMS`) |", "",
          "PM4Py, Ocelot and other OCEL 2.0 tools open the OCEL files. PM4Py's importer leaves out the objects that no event "
          "links to, with their object-to-object relations: every `file` object of the full variant (only pull requests link "
          "to files, and the leak-safe variant has none), the accounts that only authored items outside the log and, in the "
          "leak-safe variant, the git identities of commits (`committed_by`). The SQLite and DuckDB files hold them.", ""]

    r = lambda f: f.report["leak-safe"]

    def commits(f):
        cm, cc = r(f)["commits"], f.report["checks"]["commits"]["counts"]
        extra = cm["commits_known_at_merge"] - cc["commits"]
        return (f"{cm['committed_events_removed']:,} events removed, {cc['contains_links']:,} `contains` links, "
                f"{cc['committed_by']:,} `committed_by` relations, {cc['commits']:,} commits kept, "
                f"{cm['commits_only_in_pull_requests_not_merged']:,} commits of the {cm['pull_requests_not_merged']:,} pull "
                "requests never merged left out" + (f", {extra:,} more with the pull requests that `ghost` opened" if extra > 0 else ""))

    def ghost(f):
        g = r(f)["deleted_accounts_removed"]
        return (f"{sum(g['events'].values()):,} events ({listed(g['events'])}), objects: {listed(g['objects'])}"
                if g["objects"] else "not in the log")

    def times(f):
        t = r(f)["objects_at_first_link"]
        return (f"{listed(t['objects_moved'])} moved, {t['values_replaced']:,} earlier attribute "
                f"value{'' if t['values_replaced'] == 1 else 's'} left out, "
                f"{t['relations_moved']:,} relations moved, {t['accounts_with_creation_date']:,} accounts with a creation "
                f"date and {t['accounts_without_creation_date']:,} without")

    diffs = [
        ("`author_association`", "values removed, while `author_history` stays, computed from the earlier events that the "
                                 "leak-safe variant keeps", lambda f: f"{r(f)['author_association_values_removed']:,} values"),
        ("Commits", "`committed` events removed. In their place, `contains` links on the `merged` events, `committed_by` "
                    "relations and commit objects that start at the earliest merge that lists them, with `committer_date`. "
                    "The commits of pull requests never merged are left out: a closing can be followed by a reopening, and a "
                    "commit list shown only at the last closing would tell which closings are final", commits),
        ("Relations that change over time", "removed from the object-to-object tables (dated rows of the DuckDB file). Their "
                                            "dated history is in the events and in `leak-safe/tables/object-relations-dated.csv`",
         lambda f: listed(dict(sorted(r(f)["relations_removed"].items())))),
        ("Links that exist only if a commit survived", "removed",
         lambda f: listed(dict(sorted(r(f)["links_to_surviving_commits_removed"].items())))),
        ("SHAs in event attributes", "the values of `commit_id`, `before_sha` and `after_sha` replaced by pseudonyms "
                                     "(`sha-1`, `sha-2`, ..., in the order in which they first appear), which keep equal "
                                     "SHAs equal but match no commit object",
         lambda f: f"{r(f)['shas_in_event_attributes_replaced']['values']:,} values of "
                   f"{r(f)['shas_in_event_attributes_replaced']['shas']:,} SHAs"),
        ("Values at extraction", "removed", lambda f: listed(r(f)["extraction_time_attributes_removed"])),
        ("Events before the opening of an item they link", "removed: branch updates made before their pull request was "
                                                           "opened, the events of a draft issue before the issue made from it "
                                                           "was opened, and the events of a transferred item and its "
                                                           "cross-references before the transfer",
         lambda f: listed(r(f)["events_before_opening_removed"])),
        ("Deleted accounts (`ghost`)", "removed: the events that link the account `ghost` or an object it created, the other "
                                       "events of the assignments and review requests these start or end, and these objects", ghost),
        ("Events without what they refer to", "removed: links between items, board events and issue type events whose other "
                                              "item, project or issue type GraphQL no longer gives, since it was deleted or is "
                                              "no longer visible, so that the event would show a later deletion",
         lambda f: listed(r(f)["events_without_their_object_removed"])),
        ("Objects that nothing links any more", "removed with their relations: the commits above that no merge lists, and the "
                                                "accounts, git identities and items outside the log that only removed events, "
                                                "commits or items linked",
         lambda f: f"{listed(r(f)['orphans_removed']['objects'])}, {r(f)['orphans_removed']['relations']:,} relations"),
        ("Object times", "every object starts at its first link, with the value that each attribute has then, and each "
                         "relation at the later of its objects' first links. Every account has `created_at`, its creation "
                         "date, empty for git identities and accounts whose date GitHub does not give", times),
        ("Ids", "all rows numbered anew in time order (events by time, ties by a hash of their item's key, objects by the time "
                "of their initial row), and every table stored in that order (in the DuckDB and the OCEL file). In the full "
                "variant the ids follow the extraction, item by item, so that an item's ids form one block whose size "
                "reflects its whole history", lambda f: f"{sum(r(f)['ids_renumbered'].values()):,} rows"),
    ]
    size = lambda key, fmt="{:,}": " | ".join(fmt.format(F[n].sizes[v][key]) for n in names for v in VARIANTS)
    revisions = {describe_pystackt(f.report["exported_with"]) for f in F.values()}
    L += [H("The two variants"), "",
          "Each package holds its log twice, each time as a DuckDB file in PyStack't's Stack't format (it can be loaded and "
          "exported again with PyStack't) and as an OCEL 2.0 file exported from it by PyStack't. The leak-safe variant has fewer "
          "events, objects (no commits of pull requests never merged, no account `ghost` and nothing it created), links and "
          "relations, other times for objects, and other ids (below). To relate the two, use the objects' own keys "
          "(`number`, `sha`, `id`, `url`).", "",
          "- **`full/`** is PyStack't's output, with one added event attribute, `author_history`. It keeps everything, including "
          "fields that show something before it was known (`tables/leaking-fields.csv`, and the last section). Use it for "
          "discovery, descriptive analysis and further exports.",
          "- **`leak-safe/`** removes or replaces these fields, so that a model or a time-based analysis cannot use the future "
          "through them. It keeps two kinds of values, the account and team values and the events without an actor, which "
          "`tables/leaking-fields.csv` marks `kept` with the reason. Use it for prediction and any analysis of what was known "
          "when. The training and test logs are made from it.", "",
          "| | " + " | ".join(f"{lab[n]} `{v}/`" for n in names for v in VARIANTS) + " |",
          "|---|" + "|".join("---:" for _ in names for _ in VARIANTS) + "|",
          f"| Events | {size('events')} |", f"| Event types | {size('event_types')} |", f"| Objects | {size('objects')} |",
          f"| Event-to-object links | {size('e2o')} |",
          f"| Object-to-object relations in the OCEL file (undated) | {size('ocel_o2o')} |",
          f"| Dated object-to-object rows in the DuckDB file | {size('dated_o2o')} |", "",
          "The object-to-object relations of the OCEL file have the qualifiers "
          + " in the full variant and ".join(ticks(union(lambda f: f.sizes[v]["ocel_qualifiers"])) for v in VARIANTS)
          + " in the leak-safe variant. In both variants, the OCEL file is `pystackt.export_to_ocel2` of the DuckDB file next "
          "to it, with its rows then stored in id order (a new export holds the same rows, not necessarily in that order). "
          + (f"Every package was exported with {revisions.pop()}." if len(revisions) == 1 else
             "The exports were made with " + per_log(lambda f: describe_pystackt(f.report["exported_with"])) + "."), "",
          "What the leak-safe variant changes:", "", f"| Field | Change | {' | '.join(lab[n] for n in names)} |",
          f"|---|---|{'|'.join('---' for _ in names)}|"] + [f"| {a} | {b} | {cells(fn)} |" for a, b, fn in diffs] + [""]

    L += [H("Identifiers"), "",
          "- In each variant, the OCEL `ocel_id` of an event or object is its DuckDB `events.id` or `objects.id`, written as text. The CSV files "
          "of a variant (`<variant>/tables/`) use that variant's ids (`ocel_object_id`, `ocel_source_id`, `ocel_target_id`), "
          "and those of `leak-safe/split/` the ids of their log, except `cases.csv`, which uses the leak-safe log's.",
          "- The ids differ between the variants. In the full variant they are PyStack't's, given in the order of extraction, "
          "item by item: the ids of an item form one block whose size reflects its whole history, so they must not be used "
          "as features. The leak-safe variant numbers all rows anew in time order (events by time, objects by the time of "
          "their initial row). The training and test logs number their objects anew from 1 and then their events, each in "
          "time order. In every file, every table is stored in id order.",
          "- The DuckDB `objects.description` is a readable key: `#<number>` (issue or pull request), `sha:<SHA>` (commit), `user:<GitHub id>` or "
          "`committer:<git name>` (user), `team:<GitHub id>` (team), `external:<owner>/<repo>#<number>` (external_issue). "
          "The OCEL file does not carry these keys: the attributes `number`, `sha`, `id` and `url` identify the objects there.",
          "- Issues and pull requests share one number sequence in the repository, and `number` of an `issue` or `pull_request` is that number.",
          "- All times are UTC with second precision.", ""]

    holds = {"event": "every event and its type", "object": "every object and its type",
             "event_object": "event-to-object links (E2O) with qualifier",
             "object_object": "object-to-object relations (O2O) with qualifier, **without time**",
             "event_map_type": "event type → table-name suffix", "object_map_type": "object type → table-name suffix"}
    first = F[names[0]]
    renamed = {a: b for f in F.values() for a, b in f.emap.items() if a != b}
    L += [H("OCEL 2.0 tables"), "",
          "`<log>.ocel.sqlite` follows the OCEL 2.0 relational SQLite format, with declared primary and foreign keys:", "",
          f"| Table | Columns | {' | '.join(f'{lab[n]} rows' for n in names)} | Holds |", f"|---|---|{num}|---|"]
    L += [f"| `{t}` | {ticks(first.columns[t])} | {cells(lambda f: f'{f.rows[t]:,}')} | {holds[t]} |" for t in OCEL_TABLES]
    L += [f"| `event_<type>` | `ocel_id`, `ocel_time`, then the type's attributes in alphabetical order | "
          f"{cells(lambda f: f'{f.n_tables[0]} tables')} | one row per event of the type |",
          f"| `object_<type>` | `ocel_id`, `ocel_time`, `ocel_changed_field`, then the type's attributes in alphabetical order | "
          f"{cells(lambda f: f'{f.n_tables[1]} tables')} | one initial row per object (`ocel_changed_field` "
          "empty), then one row per attribute change |", "",
          "Rows that change an attribute (`ocel_changed_field` set), by object type. "
          + " ".join(f"{lab[n]}: " + (", ".join(f"`{t}` {k:,}" for t, k in F[n].changes.items()) or "none") + "." for n in names), "",
          "`<type>` is the `ocel_type_map` value: the type name with characters SQLite table names cannot hold replaced ("
          + (", ".join(f"`{a}` → `event_{b}`" for a, b in sorted(renamed.items())) or "none") + "). "
          "Times are stored as text `YYYY-MM-DD HH:MM:SS`.", ""]

    count_of = lambda d, k: lambda f: f"{getattr(f, d).get(k, 0):,}"
    L += [H("Object types"), "", f"| Type | {' | '.join(lab[n] for n in names)} | What one object is | `ocel_time` of its row |",
          f"|---|{num}|---|---|"]
    for t in sorted(union(lambda f: f.objs), key=total(lambda f: f.objs)):
        L.append(f"| `{t}` | {cells(count_of('objs', t))} | {meaning(OBJECT_TYPES, t)} | {OBJECT_TYPES.get(t, ('', 'not described'))[1]} |")
    L += ["",
          f"- The `user` objects with a key `committer:<name>` ({per_log(lambda f: f'{f.committers:,} with {f.committer_names:,} distinct names')}) "
          "are git identities, not GitHub accounts: PyStack't makes one per committer e-mail found in commit metadata (the e-mail is "
          "not stored) and links them only through `committer` (full) or `committed_by` (leak-safe). In the full variant they "
          "have no attributes, so their OCEL row has time 1970-01-01 and empty values. In the leak-safe variant their row is "
          "timed at the first merge of one of their commits, with an empty `created_at`. The same person usually also has a "
          "`user:<id>` object, and the two are not linked. `committer:GitHub` "
          f"({per_log(lambda f: f'{f.web_flow:,} commits')}) is GitHub's own identity for commits made in the web interface "
          "(for example applied review suggestions or merges with the button 'Update branch')."]
    for login in union(lambda f: f.shared_logins):
        L.append(f"- GitHub accounts with different ids share the login `{login}` ({per_log(count_of('shared_logins', login))}): "
                 "use `id` to tell accounts apart.")
    L += [f"- Commits that belong to more than one pull request ({per_log(lambda f: f'{f.multi_pr_commits:,}')}) are one object "
          "with several `committed` events, and in the leak-safe variant have one `contains` link per merged pull request.", "",
          "Object attributes, with the number of values and of distinct values in each log:", "",
          f"| Type | Attribute | Type of value | {' | '.join(f'{lab[n]}: values (distinct)' for n in names)} | Meaning |",
          f"|---|---|---|{'|'.join('---' for _ in names)}|---|"]
    for k in union(lambda f: f.oattrs):
        datatype = next(f.oattrs[k][0] for f in F.values() if k in f.oattrs)
        filled = lambda f: f"{f.oattrs[k][1]:,} ({f.oattrs[k][2]:,})" if f.oattrs.get(k, (0, 0))[1] else "none"
        L.append(f"| `{k[0]}` | `{k[1]}` | {datatype} | {cells(filled)} | {meaning(OBJECT_ATTRIBUTES, k)} |")
    L += [f"| `{t}` | `{a}` | timestamp | {cells(lambda f: 'leak-safe only')} | {OBJECT_ATTRIBUTES[(t, a)]} |"
          for t, a in (("commit", "committer_date"), ("user", "created_at"))]

    sep = " / ".join(lab[n] for n in names)
    events = lambda f: {t: v[0] for t, v in f.evs.items()}
    L += ["", H("Event types"), "",
          "Every event links to its item (`timeline_event`) and, where GitHub names one, to the account that did it (`actor`). "
          "The columns of the logs give the number of events with the months of the first and the last, *Links* every link "
          f"of the type with its count in each log ({sep}), and *Attributes* the attributes with values.", ""]
    span = lambda t: lambda f: f"{f.evs[t][0]:,} ({str(f.evs[t][1])[:7]} to {str(f.evs[t][2])[:7]})" if t in f.evs else "none"

    def row(t, what):
        kinds = sorted({(qq, ot) for f in F.values() for et, qq, ot in f.links if et == t},
                       key=lambda k: (-sum(f.links.get((t, *k), 0) for f in F.values()), k))
        links = ", ".join(f"`{qq}`→`{ot}` " + " / ".join(f"{F[n].links.get((t, qq, ot), 0):,}" for n in names) for qq, ot in kinds)
        attrs = ticks(sorted({a for f in F.values() for a, ets in f.filled_on.items() if t in ets})) or "none"
        return f"| `{t}` | {what} | {cells(span(t))} | {links} | {attrs} |"

    present = set(union(lambda f: f.evs))
    for group, types in EVENT_GROUPS:
        if present & set(types):
            L += [f"### {group}", "", f"| Event type | Meaning | {' | '.join(lab[n] for n in names)} | Links | Attributes |",
                  f"|---|---|{'|'.join('---' for _ in names)}|---|---|"]
            L += [row(t, types[t]) for t in sorted(present & set(types), key=total(events))] + [""]
    rest = sorted(present - {t for _, types in EVENT_GROUPS for t in types}, key=total(events))
    if rest:
        L += ["### Other", "", f"| Event type | Meaning | {' | '.join(lab[n] for n in names)} | Links | Attributes |",
              f"|---|---|{'|'.join('---' for _ in names)}|---|---|"] + [row(t, "(not yet described)") for t in rest] + [""]
    L += ["`created` and `committed` events carry the author or committer under their own qualifier instead of `actor`. "
          "GitHub's payload names no account for the events below, which therefore have no `actor` link. "
          + " ".join(f"{lab[n]}: " + (", ".join(f"{k:,} `{t}`" for t, k in sorted(F[n].no_actor.items(), key=lambda x: -x[1]) if k)
                                      or "none") + "." for n in names)
          + f" The closings added from the item's state at extraction (`inferred_from`: {per_log(lambda f: f'{f.inferred:,}')}) "
          "have no `actor` link either.", ""]

    L += [H("Event-to-object qualifiers (OCEL `event_object`)"), "",
          "An event-to-object link has no time of its own: it holds at its event's time (`ocel_time` in the event's table). "
          "`tables/event-objects-dated.csv` in each variant lists every link with that time. A log cut to a period keeps the links of the "
          "events in that period and no others.", "",
          "An event is linked to every item it involves. An item's own events are those linked to it with `timeline_event` (and its "
          "opening with `created`), while `source`, `closer`, `duplicate_of`, `linked`, `sub_issue`, `parent`, `blocked_by`, `blocking`, "
          "`canonical` and `duplicate` link an event of one item to another item. GitHub often records one action on both items: a "
          "sub-issue added to a parent is a `sub_issue_added` event of the parent and a `parent_issue_added` event of the sub-issue, a "
          "`connected` link and a duplicate mark appear on both items, and an issue's closing comes with the merge of the pull request "
          "that closed it. A log flattened on one object type with every link therefore shows such an action twice in an item's trace. "
          "For an item's own trace, keep the `timeline_event` and `created` links.", "",
          f"| Qualifier | Meaning | Object types | {' | '.join(f'{lab[n]} links' for n in names)} |", f"|---|---|---|{num}|"]
    for qq in sorted(union(lambda f: f.qualifiers), key=total(lambda f: f.qualifiers)):
        types = sorted({ot for f in F.values() for _, q_, ot in f.links if q_ == qq})
        L.append(f"| `{qq}` | {meaning(E2O, qq)} | {ticks(types)} | {cells(lambda f: f'{f.qualifiers[qq]:,}')} |")
    L.append(f"| `contains` | {E2O['contains']} | `commit` | {cells(lambda f: 'leak-safe only')} |")

    added = lambda f: {k: v[0] for k, v in f.dated.items()}
    L += ["", H("Object-to-object relations"), "",
          "The relations exist in two forms:", "",
          "- **Static, in the OCEL file** (`object_object`): one row per source, target and qualifier that were ever related. "
          "OCEL 2.0 has no time on these rows, so a removed assignment or request still appears. The leak-safe variant keeps "
          "only relations that hold from the moment their source exists (`created`, `committed_by`).",
          "- **Dated, in the DuckDB file** (`object_to_object`) and in `tables/object-relations-dated.csv` of each variant (in "
          "the leak-safe variant, the history of every relation, including those its OCEL and DuckDB files leave out): one row per addition or removal, "
          "with its time. The same history can be recovered from the OCEL events named below, as was checked entry by entry.", "",
          "The columns of the logs give the pairs in the OCEL file, the dated additions and the dated removals.", "",
          f"| Qualifier | Source → target | Meaning | Added by | Removed by | {' | '.join(lab[n] for n in names)} |",
          f"|---|---|---|---|---|{'|'.join('---' for _ in names)}|"]
    for qq, st, tt in sorted(union(lambda f: f.dated), key=total(added)):
        key = (qq, st) if (qq, st) in O2O else qq   # a meaning of its own for some source types
        _, by, rem = O2O.get(key, ("", "?", "?"))
        dated = lambda f: (f"{f.static.get((qq, st, tt), 0):,} / {f.dated[(qq, st, tt)][0]:,} / {f.dated[(qq, st, tt)][1]:,}"
                           if (qq, st, tt) in f.dated else "none")
        L.append(f"| `{qq}` | `{st}` → `{tt}` | {meaning(O2O, key)} | {by} | {rem} | {cells(dated)} |")
    L.append(f"| `committed_by` | `commit` → `user` | {O2O['committed_by'][0]} | {O2O['committed_by'][1]} | never | "
             f"{cells(lambda f: 'leak-safe only')} |")
    L += ["", "In the full variant a pull request reaches its commits through its `committed` events. In the leak-safe variant a "
          "merged pull request reaches them through the `contains` links of its `merged` event (pull requests never merged have no "
          "commits there). The issue a pull request resolves appears as a `cross-referenced` "
          "event of the issue, from the pull request (`source`).", ""]

    L += [H("Event attributes"), "",
          "Event attributes describe the event when it happened. They are read from the timeline event itself, except "
          "`author_association` (a value at extraction), `author_history` (added by the release), `inferred_from` (from the "
          "item's state at extraction) and the attributes of `pushed` events and the SHAs of matched `head_ref_force_pushed` "
          "events (from the repository activity list). The OCEL SQLite files store these attributes as text. "
          "The columns of the logs give the number of values and of distinct values.", "",
          f"| Attribute | Meaning | Filled on | {' | '.join(f'{lab[n]}: values (distinct)' for n in names)} | "
          + " | ".join(f"Most frequent, {lab[n]}" for n in names) + " |",
          f"|---|---|---|{'|'.join('---' for _ in names)}|{'|'.join('---' for _ in names)}|"]
    for a in union(lambda f: f.filled_on | f.declared_empty):
        on = ticks(sorted({et for f in F.values() for et in f.filled_on.get(a, [])}))
        top = cells(lambda f: "" if a in SHA_ATTRIBUTES + ("title_from", "title_to") else ", ".join(f.top_values.get(a, [])))
        L.append(f"| `{a}` | {meaning(EVENT_ATTRIBUTES, a)} | {on} | {cells(lambda f: f'{f.values[a]:,} ({f.attr_distinct.get(a, 0):,})' if f.values[a] else 'none')} | {top} |")
    for a in union(lambda f: f.declared_empty):
        L += ["", f"PyStack't also declares `{a}` for event types where GitHub gives no value "
              f"({per_log(lambda f: f'{len(f.declared_empty.get(a, [])):,}')})"
              + (f", and some of their OCEL tables carry the empty column ({per_log(lambda f: f'{f.empty_columns.get(a, 0):,}')})."
                 if any(f.empty_columns.get(a) for f in F.values()) else ", and their OCEL tables have no such column.")]
    hist_types = [et for et in HISTORY_EVENTS if any(et in f.hist_types for f in F.values())]
    L += ["", "**`author_history`** (added by the release to both variants, in the DuckDB and the OCEL file) is the "
          "author's standing in the repository as of the event, from earlier events of the variant's log only, so that it "
          "differs between the variants where the leak-safe variant removes events: `maintainer` (acted on "
          "someone else's item with triage or write access before), `contributor` (authored a pull request merged before), "
          "`returning` (opened an issue or pull request before), `first-time`. Unlike `author_association` it shows nothing "
          "of later events. Events of the account `ghost`, which stands for every deleted account, have none. It is on "
          + ", ".join(f"`{et}`" for et in hist_types[:-1]) + f" and `{hist_types[-1]}` events, with these values. "
          + " ".join(f"{lab[n]}: " + ", ".join(f"{k or 'no value'} {v:,}" for k, v in F[n].hist.most_common()) + "." for n in names), ""]

    L += [H("Companion CSV files"), ""]
    for f_, cols in CSV_FILES.items():
        L += [f"`{f_}`", "", "| Column | Meaning |", "|---|---|"] + [f"| `{c_}` | {m} |" for c_, m in cols] + [""]

    L += [H("Training and test logs (`leak-safe/split/`)"), ""] + split_section(F, names, lab)
    L += [H("Native DuckDB tables (Stack't format)"), "",
          "`<log>.duckdb` holds PyStack't's tables in schema `main` (and PyStack't's views in schema `statistics`). The OCEL "
          "file next to it is exported from them, and `pystackt.export_to_ocel2(quack_db, 'main', 'ocel2', sqlite_db)` gives its "
          "rows again with the PyStack't revision named in §2 (0.1.0 writes no initial object rows and no keys, so that PM4Py "
          "then reads only the objects without attributes). The export writes a copy of the log into schema `ocel2` of the "
          "DuckDB file, so run it on a copy if the file should stay as released. The release stores the rows in id order, "
          "which a new export does not.", "",
          "| Table | Holds |", "|---|---|"] + [f"| `{t}` | {m} |" for t, m in NATIVE_TABLES.items()] + [""]

    L += [CARE.replace("## Fields and structures to treat with care", H("Fields to treat with care"))
              .replace("SAME_SECOND", per_log(lambda f: f"{f.same_second:.0%}"))]
    L[L.index(CONTENTS_PLACEHOLDER)] = "Contents: " + " · ".join(f"{i} {t}" for i, t in enumerate(headings, 1))
    out.write_text("\n".join(L) + "\n", encoding="utf-8")


def split_section(F, names, lab):
    """Section on leak-safe/split/: how it was made, its numbers in each log, and what each file holds."""
    S = {n: F[n].split for n in names}
    cut = lambda key: lambda s: f"{s['train_log']['cut'][key]:,} and {s['test_log']['cut'][key]:,}"
    both = lambda key: lambda s: f"{s['train_log'][key]:,} and {s['test_log'][key]:,}"
    listed = lambda d: ", ".join(f"`{k}` {v:,}" for k, v in d.items()) or "none"
    rows = [("Pull requests", lambda s: f"{s['cases_total']:,}"),
            ("Open at the end of data", lambda s: f"{s['open_at_end_of_data']:,}"),
            ("Duration cutoff", lambda s: f"{s['chosen']['duration_cutoff_days']} days"),
            ("Dropped as longer than the cutoff", lambda s: f"{s['dropped_long']:,} ({s['dropped_long'] / s['cases_total']:.1%})"),
            ("End window", lambda s: f"{s['chosen']['end_window_start'][:10]} to {s['chosen']['end_of_data'][:10]}"),
            ("Dropped as starting in the end window", lambda s: f"{s['dropped_end_window']:,}"),
            ("Dropped as open at the end of data, started earlier", lambda s: f"{s['dropped_open']:,}"),
            ("Separation time (UTC)", lambda s: s["chosen"]["separation"][:16].replace("T", " ")),
            ("Training cases", lambda s: f"{s['train_cases']:,}"),
            ("Test cases (started before the separation)", lambda s: f"{s['test_cases']:,} ({s['test_cases_started_before_separation']:,})"),
            ("Events, training and test log", cut("event")),
            ("Event-to-object links, training and test log", cut("event_object")),
            ("Object-to-object relations, training and test log", cut("object_object")),
            ("Objects, training and test log", cut("object")),
            ("Cross-references with pull requests outside the cases, training and test log", both("cross_references_on_other_pull_requests")),
            ("Dated relation rows, training and test log", both("dated_relation_rows")),
            ("Objects timed at their first link in the training log", lambda s: listed(s["train_log"]["objects_timed_at_their_first_link_in_the_cut"])),
            ("Objects timed at their first link in the test log", lambda s: listed(s["test_log"]["objects_timed_at_their_first_link_in_the_cut"])),
            ("Events in the training and the test log", lambda s: listed(s["in_both_logs"]["event_types"])),
            ("Objects in the training and the test log", lambda s: listed(s["in_both_logs"]["objects"]))]
    share = {f"{s['test_share']:.0%}" for s in S.values()}.pop()
    L = ["Made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with the pull requests as "
            "cases, each from its opening to its last closing:", "",
            "1. The longest cases are dropped, at most 5%: of the cutoffs this allows, the one that gives the largest training set.",
            "2. Cases that start in the end window, the last stretch before the end of data as long as the cutoff, are dropped, "
            "since which of them will be complete is not certain. The pull requests still open at the end of data that started "
            "earlier are dropped too.",
            f"3. The separation time is the start of the last {share} of the remaining cases.",
            "4. Training: the pull requests completed before the separation. Test: those still running at the separation or "
            "started after it, with their earlier events in the test log.", "",
            f"| | {' | '.join(lab[n] for n in names)} |", f"|---|{'|'.join('---' for _ in names)}|"]
    L += [f"| {label} | {' | '.join(fn(S[n]) for n in names)} |" for label, fn in rows]
    L += ["",
            "The test log runs to the end of data, so that every label can be computed. As in the paper, only the test prefixes "
            "that end between the separation and the start of the end window are evaluated.", "",
            "Each of the two logs keeps only its own period and its own cases:", "",
            "- **Events.** The training log holds the events before the separation, the test log those up to the end of data. "
            "Both hold the events linked to one of their cases, and the events of issues linked to no other pull request.",
            "- **Event-to-object links** go with their events.",
            "- **Object-to-object relations** are those of the leak-safe log, which hold from the start (`created`, `committed_by`), "
            "kept when their source is one of the log's cases, one of their commits or one of its issues. A pull request outside "
            "the cases appears only in cross-references between it and a case: as the `source` of a case's `cross-referenced` "
            "event, or as the item (`timeline_event`) of a `cross-referenced` event whose source is a case. It has none of its "
            "other events and relations, so take the cases from `train.cases.csv`, not from the pull requests of the log. The "
            "dated history of every relation of its cases and issues up to its end, requests and assignments included, is in "
            "`train.object-relations-dated.csv` and `test.object-relations-dated.csv`.",
            "- **Objects** are those the kept links reach, with their attribute values up to the log's end.",
            "- **Object times.** Every object of the leak-safe log starts at its first link there, which can be an event of an "
            "item the split leaves out (a dropped case, or a training case for the test log): a commit merged first in another "
            "pull request, or an account active first in another item. A pull request outside the cases starts at its opening, "
            "while the log keeps only its cross-references with a case. Each log times every such object at its first link in "
            "the log instead, with the value that each attribute has then, and no dated relation before its two objects.",
            "- **Ids.** Each log numbers its objects anew from 1, by the time of their initial row, then its events, by time, "
            "and its SHA pseudonyms in the order of their first value, so that neither says anything of the rows it leaves out. "
            "`cases.csv` gives the ids of the leak-safe log, and `train.cases.csv` and `test.cases.csv` those of each log. A "
            "log cut with `split.py window` has ids of its own too, so match its cases to `cases.csv` by `number`.",
            "- **Checks.** split.json holds the checks of both cuts and of the two sets against the DuckDB file. The build of "
            "the package fails unless these pass, and unless the leak audit and PM4Py's OCEL 2.0 checks pass on both logs and "
            "both variants.",
            "- **In the training and the test log** (with other ids in each). The events of issues before the separation are in "
            "both, since both start at the beginning of the data, and so is an event that links a training case and a test case, "
            "with the objects these reach.",
            "- **Which cases each set holds.** A case of either log closed within the duration cutoff, so pull requests that stay "
            "open longer, most of them never merged, are in neither log: results on the split describe pull requests that "
            "close within that time.", "",
            "**What shows the test period.** Only `train.*` holds nothing after the separation, apart from the values that "
            "`tables/leaking-fields.csv` marks kept: values at extraction of accounts, teams and the items outside the log that "
            "identify them, and events without an actor "
            "(a closing without one can show that no reopening followed up to the extraction). Everything else shows the test period or its "
            "outcomes: `test.*`, `cases.csv` (closing times and durations), `split.json`, and both whole variants and their "
            "`tables/`. "
            "Test prefixes are cut with `split.py window` at a time, which removes every relation and object row after it (and "
            "gives ids of its own, so cases are matched by `number`). A per-case prefix that only deletes events would leave "
            "objects and relations that start after it, such as commits, which start at their merge.", "",
            "| File | Holds |", "|---|---|"] + [f"| `{f}` | {m} |" for f, m in SPLIT_FILES] + ["",
            "`cases.csv`", "", "| Column | Meaning |", "|---|---|"] + [f"| `{c_}` | {m} |" for c_, m in SPLIT_CASES] + [""]
    return L


def run_examples(out, name, pm_python):
    """The loading examples on the OCEL file of each variant."""
    captured = dict(capture_output=True, encoding="utf-8", errors="replace")   # not the console code page: PM4Py may print other bytes
    checks = {}
    for variant in VARIANTS:
        sqlite = str((out / variant / f"{name}.ocel.sqlite").resolve())
        r = subprocess.run([sys.executable, "-B", str(out / "examples" / "load_sql.py"), sqlite], **captured)
        checks[f"{variant}/load_sql"] = {"exit": r.returncode, "output": r.stdout.strip().splitlines(), "error": r.stderr.strip()[-500:]}
        r = subprocess.run([pm_python, "-B", str(out / "examples" / "load_pm4py.py"), sqlite], **captured, env=env_without_venv())
        checks[f"{variant}/load_pm4py"] = {"exit": r.returncode, "output": r.stdout.strip().splitlines(), "error": r.stderr.strip()[-500:]}
    return checks


def pm4py_checks(out, name, pm_python):
    """PM4Py's OCEL 2.0 relational checks and import (validate.py ocel) on the OCEL file of each variant and of the
    training and test logs."""
    res = {}
    for path in [out / v / f"{name}.ocel.sqlite" for v in VARIANTS] + sorted((out / "leak-safe" / "split").glob("*.ocel.sqlite")):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "validation.json"
            subprocess.run([pm_python, "-B", str(Path(__file__).with_name("validate.py")), "ocel", str(path), "--out", str(report)],
                           check=True, env=env_without_venv())
            v = json.loads(report.read_text(encoding="utf-8"))
        res[path.relative_to(out).as_posix()] = {k: v.get(k) for k in ("pm4py", "passed", "schema_failed", "stored", "objects_without_event_links",
                                                                        "relations_of_objects_without_event_links", "strict_import")}
    return res


def cmd_variants(argv=None):
    p = argparse.ArgumentParser(description="Build the two variants of the release from a finished extraction.")
    p.add_argument("folder", type=Path, help="extraction folder with events.duckdb, ocel.sqlite and manifest.json")
    p.add_argument("--name", required=True, help="file name stem of the package")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--summary", type=Path, required=True)
    a = p.parse_args(argv)
    from record import OPTIONS, pystackt_provenance   # here, not at the top: it loads PyStack't's GitHub extractor
    options = json.loads((a.folder / "manifest.json").read_text(encoding="utf-8"))["options"]
    if options != OPTIONS:   # the leak-safe variant relies on it: open items present, and branch updates instead of git dates
        raise SystemExit(f"{a.folder} was extracted with {options}, but the release needs an extraction with {OPTIONS}")
    for old in ("full", "leak-safe", "tables"):   # a new build: nothing of an earlier one stays (split/ included)
        shutil.rmtree(a.out / old, ignore_errors=True)
    report = {"exported_with": pystackt_provenance()}
    report.update(build_variants(a.folder, a.out, a.name))
    checks = report["checks"]
    full_db = a.out / "full" / f"{a.name}.duckdb"
    for v in VARIANTS:
        (a.out / v / "tables").mkdir(exist_ok=True)
        n, missing = dated_relations(a.out / v / f"{a.name}.duckdb", a.out / v / "tables" / "object-relations-dated.csv",
                                     full=full_db if v == "leak-safe" else None)
        report[v]["dated_relation_rows"] = n
        if v == "leak-safe":   # the full variant's rows are its own
            checks["dated_relations_not_in_the_full_variant"] = missing
    checks["all_passed"] = (checks["commits"]["all_passed"] and checks["before_opening"]["equal"]
                            and checks["renumbering"]["all_passed"]
                            and all(e["equal"] for e in checks["export"].values())
                            and not checks["dated_relations_not_in_the_full_variant"])
    a.summary.parent.mkdir(parents=True, exist_ok=True)
    a.summary.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps(report["checks"], indent=1, default=str))
    if not report["checks"]["all_passed"]:
        raise SystemExit("variant checks failed: see " + str(a.summary))


def cmd_package(argv=None):
    p = argparse.ArgumentParser(description="Complete the release package around the two variants (run `variants` and `split` first).")
    p.add_argument("--name", required=True, help="file name stem of the package")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--variants", type=Path, required=True, help="the summary written by `variants`")
    p.add_argument("--pm-python", required=True, help="Python with PM4Py, for PM4Py's checks and loading example")
    p.add_argument("--check", type=Path, required=True, help="JSON file for the checks")
    a = p.parse_args(argv)
    out, name = a.out, a.name
    full, safe = out / "full", out / "leak-safe"
    report = json.loads(a.variants.read_text(encoding="utf-8"))
    tables = out / "tables"
    tables.mkdir(exist_ok=True)
    leaking_fields(tables / "leaking-fields.csv")
    split_json = safe / "split" / "split.json"
    for needed, step in ((full / "tables" / "object-relations-dated.csv", "variants"),
                         (safe / "tables" / "object-relations-dated.csv", "variants"), (split_json, "split")):
        if not needed.exists():
            raise SystemExit(f"{needed} is missing: run `{step}` first")
    for v in (full, safe):   # keyed to the variant's own ids
        bots(v / f"{name}.duckdb", v / "tables" / "bots.csv")
        dated_event_objects(v / f"{name}.ocel.sqlite", v / "tables" / "event-objects-dated.csv")
    for part in ("train", "test"):
        dated_event_objects(safe / "split" / f"{part}.ocel.sqlite", safe / "split" / f"{part}.event-objects-dated.csv")
    (out / "examples").mkdir(exist_ok=True)
    for example in ("load_pm4py.py", "load_sql.py"):
        shutil.copyfile(Path(__file__).with_name("examples") / example, out / "examples" / example)
    undescribed_keys = undescribed(log_facts(out, name, report))   # the data dictionary (`dictionary`) must describe them
    with (out / "SHA256SUMS").open("w", encoding="utf-8", newline="\n") as f:
        for path in sorted(x for x in out.rglob("*") if x.is_file() and x.name != "SHA256SUMS"):
            with path.open("rb") as s:
                f.write(f"{hashlib.file_digest(s, 'sha256').hexdigest()}  {path.relative_to(out).as_posix()}\n")
    audit_rows = audit(out, name)
    leaks = [r for r in audit_rows if r["result"].startswith("LEAK")]
    checks = {"leak_audit": audit_rows, "leaks_in_leak_safe_files": len(leaks), "examples": run_examples(out, name, a.pm_python),
              "pm4py": pm4py_checks(out, name, a.pm_python)}
    failed = [k for k, v in checks["examples"].items() if v["exit"]]
    pm_failed = [k for k, v in checks["pm4py"].items() if not v.get("passed")]
    checks["dictionary_undescribed"] = undescribed_keys
    # the checks of the earlier steps, which wrote their files before they failed
    checks["earlier_steps_failed"] = ((["variants"] if not report["checks"]["all_passed"] else [])
                                      + failed_checks(json.loads(split_json.read_text(encoding="utf-8"))["checks"], "split."))
    checks["passed"] = not (leaks or failed or pm_failed or undescribed_keys or checks["earlier_steps_failed"])
    a.check.parent.mkdir(parents=True, exist_ok=True)
    a.check.write_text(json.dumps(checks, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"files": sorted(x.relative_to(out).as_posix() for x in out.iterdir()),
                      "leaks_in_leak_safe_files": [f"{r['file']}: {r['check']}" for r in leaks], "example_failures": failed,
                      "pm4py_failures": pm_failed, "dictionary_undescribed": undescribed_keys,
                      "earlier_steps_failed": checks["earlier_steps_failed"]}, indent=1))
    if not checks["passed"]:
        raise SystemExit(f"release checks failed: see {a.check}")


def cmd_dictionary(argv=None):
    p = argparse.ArgumentParser(description="Write the data dictionary of the packages (run `package` on each first).")
    p.add_argument("--log", nargs=4, action="append", required=True, metavar=("NAME", "REPOSITORY", "RELEASE", "VARIANTS"),
                   help="a package: its name, its GitHub repository (owner/name), its folder and the summary written by "
                        "`variants` (once per package)")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    logs = {}
    for name, repo, release, variants in a.log:
        logs[name] = (repo, log_facts(Path(release), name, json.loads(Path(variants).read_text(encoding="utf-8"))))
    write_dictionary(logs, a.out)


COMMANDS = {"variants": cmd_variants, "package": cmd_package, "dictionary": cmd_dictionary}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2:])
