# BPI Challenge 2027: data dictionary

What every file, table, column, type, qualifier and relation of the packages means: `modeler/release/` (`camunda/camunda-modeler`) and `kubernetes/release/` (`kubernetes/enhancements`). The packages have the same structure, and `<log>` in a file name stands for the package's name. Counts, value lists and table layouts were read from the packages' files when this dictionary was built: the full variant, unless a passage names the leak-safe one, with one column per log. [RELEASE.md](RELEASE.md) explains how the logs were extracted and checked.

Contents: 1 Files · 2 The two variants · 3 Identifiers · 4 OCEL 2.0 tables · 5 Object types · 6 Event types · 7 Event-to-object qualifiers (OCEL `event_object`) · 8 Object-to-object relations · 9 Event attributes · 10 Companion CSV files · 11 Training and test logs (`leak-safe/split/`) · 12 Native DuckDB tables (Stack't format) · 13 Fields to treat with care

## 1. Files

Paths are relative to the package folder, `<log>/release/`.

| File | Role |
|---|---|
| `full/<log>.duckdb` | PyStack't's native Stack't tables (DuckDB) with `author_history`: everything extracted, with the dated object-to-object history |
| `full/<log>.ocel.sqlite` | its OCEL 2.0 export (relational SQLite) |
| `leak-safe/<log>.duckdb`, `leak-safe/<log>.ocel.sqlite` | the same log with the fields that show something before it was known removed or replaced (apart from those `tables/leaking-fields.csv` marks kept), with ids in time order |
| `<variant>/tables/` | companion tables keyed to that variant's OCEL ids: `bots.csv`, `object-relations-dated.csv` (the dated object-to-object history), `event-objects-dated.csv` (every event-to-object link with its event's time and type) |
| `leak-safe/split/` | training and test logs made from the leak-safe log by the unbiased split of Weytjens and De Weerdt |
| `tables/leaking-fields.csv` | the fields of the full variant that show something before it was known, and what the leak-safe variant does with them |
| `examples/` | loading examples with PM4Py (`load_pm4py.py`) and with Python's `sqlite3` (`load_sql.py`), run on both variants by the build, which fails if one fails |
| `SHA256SUMS` | SHA-256 checksums of every file of the package (`sha256sum -c SHA256SUMS`) |

PM4Py, Ocelot and other OCEL 2.0 tools open the OCEL files. PM4Py's importer leaves out the objects that no event links to, with their object-to-object relations: every `file` object of the full variant (only pull requests link to files, and the leak-safe variant has none), the accounts that only authored items outside the log and, in the leak-safe variant, the git identities of commits (`committed_by`). The SQLite and DuckDB files hold them.

## 2. The two variants

Each package holds its log twice, each time as a DuckDB file in PyStack't's Stack't format (it can be loaded and exported again with PyStack't) and as an OCEL 2.0 file exported from it by PyStack't. The leak-safe variant has fewer events, objects (no commits of pull requests never merged, no account `ghost` and nothing it created), links and relations, other times for objects, and other ids (below). To relate the two, use the objects' own keys (`number`, `sha`, `id`, `url`).

- **`full/`** is PyStack't's output, with one added event attribute, `author_history`. It keeps everything, including fields that show something before it was known (`tables/leaking-fields.csv`, and the last section). Use it for discovery, descriptive analysis and further exports.
- **`leak-safe/`** removes or replaces these fields, so that a model or a time-based analysis cannot use the future through them. It keeps two kinds of values, the account and team values and the events without an actor, which `tables/leaking-fields.csv` marks `kept` with the reason. Use it for prediction and any analysis of what was known when. The training and test logs are made from it.

| | Modeler `full/` | Modeler `leak-safe/` | Kubernetes `full/` | Kubernetes `leak-safe/` |
|---|---:|---:|---:|---:|
| Events | 134,883 | 126,268 | 499,956 | 480,777 |
| Event types | 63 | 62 | 50 | 49 |
| Objects | 18,611 | 13,762 | 44,098 | 34,308 |
| Event-to-object links | 297,742 | 275,861 | 1,074,506 | 1,030,650 |
| Object-to-object relations in the OCEL file (undated) | 41,494 | 12,658 | 74,472 | 27,034 |
| Dated object-to-object rows in the DuckDB file | 44,137 | 12,658 | 75,633 | 27,034 |

The object-to-object relations of the OCEL file have the qualifiers `assignee`, `changed`, `created`, `referenced_by`, `requested_reviewer`, `requested_team` in the full variant and `committed_by`, `created` in the leak-safe variant. In both variants, the OCEL file is `pystackt.export_to_ocel2` of the DuckDB file next to it, with its rows then stored in id order (a new export holds the same rows, not necessarily in that order). Every package was exported with PyStack't 0.1.0, commit `c9ceaad` on branch `extraction-speed-and-richer-events`.

What the leak-safe variant changes:

| Field | Change | Modeler | Kubernetes |
|---|---|---|---|
| `author_association` | values removed, while `author_history` stays, computed from the earlier events that the leak-safe variant keeps | 27,795 values | 159,993 values |
| Commits | `committed` events removed. In their place, `contains` links on the `merged` events, `committed_by` relations and commit objects that start at the earliest merge that lists them, with `committer_date`. The commits of pull requests never merged are left out: a closing can be followed by a reopening, and a commit list shown only at the last closing would tell which closings are final | 5,998 events removed, 4,445 `contains` links, 4,439 `committed_by` relations, 4,439 commits kept, 1,374 commits of the 448 pull requests never merged left out | 14,768 events removed, 9,583 `contains` links, 9,532 `committed_by` relations, 9,532 commits kept, 4,748 commits of the 1,177 pull requests never merged left out, 13 more with the pull requests that `ghost` opened |
| Relations that change over time | removed from the object-to-object tables (dated rows of the DuckDB file). Their dated history is in the events and in `leak-safe/tables/object-relations-dated.csv` | `assignee` 5,657, `changed` 16,551, `referenced_by` 7,140, `requested_reviewer` 4,808, `requested_team` 1,746 | `assignee` 11,001, `changed` 12,506, `referenced_by` 21,455, `requested_reviewer` 12,995 |
| Links that exist only if a commit survived | removed | `commit` 1,497, `head` 391 | `commit` 259, `head` 51 |
| SHAs in event attributes | the values of `commit_id`, `before_sha` and `after_sha` replaced by pseudonyms (`sha-1`, `sha-2`, ..., in the order in which they first appear), which keep equal SHAs equal but match no commit object | 30,191 values of 16,718 SHAs | 90,313 values of 27,102 SHAs |
| Values at extraction | removed | `external_issue.title` 1,892, `external_issue.state` 1,892, `external_issue.closed_at` 1,785, `external_issue.merged_at` 1,229, `pull_request.head_branch` 2,785, `pull_request.base_branch` 3,090, `pull_request.additions` 2,785, `pull_request.deletions` 2,785, `pull_request.changed_files` 2,785, `closed.inferred_from` 2 | `external_issue.title` 11,142, `external_issue.state` 11,142, `external_issue.closed_at` 10,147, `external_issue.merged_at` 5,196, `pull_request.head_branch` 4,937, `pull_request.base_branch` 4,937, `pull_request.additions` 4,937, `pull_request.deletions` 4,937, `pull_request.changed_files` 4,937 |
| Events before the opening of an item they link | removed: branch updates made before their pull request was opened, the events of a draft issue before the issue made from it was opened, and the events of a transferred item and its cross-references before the transfer | `pushed` 1,988, `labeled` 11, `created` 10, `commented` 9, `subscribed` 8, `cross-referenced` 4, `mentioned` 4, `assigned` 2, `closed` 1, `issue_type_added` 1, `pinned` 1, `renamed` 1, `unlabeled` 1 | `pushed` 88, `commented` 37, `subscribed` 37, `mentioned` 32, `labeled` 9, `added_to_project_v2` 8, `assigned` 6, `created` 4, `project_v2_item_status_changed` 4, `unassigned` 3, `cross-referenced` 2, `closed` 1, `reopened` 1, `unlabeled` 1, `unsubscribed` 1 |
| Deleted accounts (`ghost`) | removed: the events that link the account `ghost` or an object it created, the other events of the assignments and review requests these start or end, and these objects | 576 events (`assigned` 338, `commented` 58, `labeled` 47, `referenced` 28, `unlabeled` 27, `cross-referenced` 17, `subscribed` 12, `unassigned` 12, `closed` 11, `created` 10, `mentioned` 6, `milestoned` 4, `renamed` 3, `demilestoned` 2, `reopened` 1), objects: `issue` 10, `external_issue` 2, `user` 1 | 4,177 events (`commented` 999, `subscribed` 945, `mentioned` 590, `labeled` 515, `cross-referenced` 239, `unlabeled` 227, `closed` 110, `created` 96, `milestoned` 95, `assigned` 84, `demilestoned` 59, `reviewed` 48, `review_requested` 37, `project_v2_item_status_changed` 33, `referenced` 28, `reopened` 15, `merged` 13, `added_to_project_v2` 12, `renamed` 10, `unassigned` 10, `unsubscribed` 9, `removed_from_project_v2` 3), objects: `issue` 78, `pull_request` 18, `external_issue` 11, `user` 1 |
| Events without what they refer to | removed: links between items, board events and issue type events whose other item, project or issue type GraphQL no longer gives, since it was deleted or is no longer visible, so that the event would show a later deletion | none | none |
| Objects that nothing links any more | removed with their relations: the commits above that no merge lists, and the accounts, git identities and items outside the log that only removed events, commits or items linked | `file` 3,401, `commit` 1,374, `user` 57, `external_issue` 4, 4 relations | `commit` 4,761, `file` 4,413, `user` 441, `external_issue` 67, 80 relations |
| Object times | every object starts at its first link, with the value that each attribute has then, and each relation at the later of its objects' first links. Every account has `created_at`, its creation date, empty for git identities and accounts whose date GitHub does not give | `commit` 4,439, `external_issue` 1,343, `user` 921, `issue` 10, `team` 3 moved, 1 earlier attribute value left out, 1,353 relations moved, 920 accounts with a creation date and 49 without | `commit` 9,532, `external_issue` 8,488, `user` 6,467, `issue` 4 moved, 0 earlier attribute values left out, 8,492 relations moved, 6,450 accounts with a creation date and 770 without |
| Ids | all rows numbered anew in time order (events by time, ties by a hash of their item's key, objects by the time of their initial row), and every table stored in that order (in the DuckDB and the OCEL file). In the full variant the ids follow the extraction, item by item, so that an item's ids form one block whose size reflects its whole history | 599,362 rows | 2,255,368 rows |

## 3. Identifiers

- In each variant, the OCEL `ocel_id` of an event or object is its DuckDB `events.id` or `objects.id`, written as text. The CSV files of a variant (`<variant>/tables/`) use that variant's ids (`ocel_object_id`, `ocel_source_id`, `ocel_target_id`), and those of `leak-safe/split/` the ids of their log, except `cases.csv`, which uses the leak-safe log's.
- The ids differ between the variants. In the full variant they are PyStack't's, given in the order of extraction, item by item: the ids of an item form one block whose size reflects its whole history, so they must not be used as features. The leak-safe variant numbers all rows anew in time order (events by time, objects by the time of their initial row). The training and test logs number their objects anew from 1 and then their events, each in time order. In every file, every table is stored in id order.
- The DuckDB `objects.description` is a readable key: `#<number>` (issue or pull request), `sha:<SHA>` (commit), `user:<GitHub id>` or `committer:<git name>` (user), `team:<GitHub id>` (team), `external:<owner>/<repo>#<number>` (external_issue). The OCEL file does not carry these keys: the attributes `number`, `sha`, `id` and `url` identify the objects there.
- Issues and pull requests share one number sequence in the repository, and `number` of an `issue` or `pull_request` is that number.
- All times are UTC with second precision.

## 4. OCEL 2.0 tables

`<log>.ocel.sqlite` follows the OCEL 2.0 relational SQLite format, with declared primary and foreign keys:

| Table | Columns | Modeler rows | Kubernetes rows | Holds |
|---|---|---:|---:|---|
| `event` | `ocel_id`, `ocel_type` | 134,883 | 499,956 | every event and its type |
| `object` | `ocel_id`, `ocel_type` | 18,611 | 44,098 | every object and its type |
| `event_object` | `ocel_event_id`, `ocel_object_id`, `ocel_qualifier` | 297,742 | 1,074,506 | event-to-object links (E2O) with qualifier |
| `object_object` | `ocel_source_id`, `ocel_target_id`, `ocel_qualifier` | 41,494 | 74,472 | object-to-object relations (O2O) with qualifier, **without time** |
| `event_map_type` | `ocel_type`, `ocel_type_map` | 63 | 50 | event type → table-name suffix |
| `object_map_type` | `ocel_type`, `ocel_type_map` | 10 | 9 | object type → table-name suffix |
| `event_<type>` | `ocel_id`, `ocel_time`, then the type's attributes in alphabetical order | 63 tables | 50 tables | one row per event of the type |
| `object_<type>` | `ocel_id`, `ocel_time`, `ocel_changed_field`, then the type's attributes in alphabetical order | 10 tables | 9 tables | one initial row per object (`ocel_changed_field` empty), then one row per attribute change |

Rows that change an attribute (`ocel_changed_field` set), by object type. Modeler: `issue` 588, `pull_request` 1,051. Kubernetes: `issue` 534, `pull_request` 1,435.

`<type>` is the `ocel_type_map` value: the type name with characters SQLite table names cannot hold replaced (`cross-referenced` → `event_cross_referenced`, `line-commented` → `event_line_commented`). Times are stored as text `YYYY-MM-DD HH:MM:SS`.

## 5. Object types

| Type | Modeler | Kubernetes | What one object is | `ocel_time` of its row |
|---|---:|---:|---|---|
| `commit` | 5,813 | 14,293 | A commit in the final commit list of one or more pull requests, one object per SHA. The leak-safe variant keeps the commits of merged pull requests only. | in the full variant the committer date from the commit's metadata, which can predate the push, and in the leak-safe variant the earliest merge that brought it in |
| `external_issue` | 1,894 | 11,153 | An issue or pull request outside the log (in another repository, or one of this repository that is not in the log) that mentions an item of the log (GitHub cross-reference). Only the referencing side is in the log, not its own timeline. | in the full variant its opening time (`opened_at`), and in the leak-safe variant its first link |
| `user` | 1,027 | 7,662 | Either a GitHub account (key `user:<id>`: a person, a bot or an organisation, attribute `type`) or a git identity that committed a commit (key `committer:<name>`, see below). | in the full variant the account creation date for a GitHub account, with current attribute values, and 1970-01-01 for a git identity, and in the leak-safe variant its first link (the creation date is the attribute `created_at`) |
| `file` | 3,401 | 4,413 | Full variant: a file that one or more pull requests changed, key its path, linked from them (relation `changed`). The changed files are those of each pull request's diff at extraction. | the opening of the first pull request that changed it |
| `pull_request` | 2,785 | 4,955 | A pull request of the repository, in any state. GitHub's REST API gives a pull request as an issue with a `pull_request` field, so the two share one sequence of numbers. | opening time (equals the time of its `created` event), and in the training and test logs, for a pull request outside the cases, its first link there |
| `issue` | 3,556 | 1,568 | An issue of the repository, in any state. Issues and pull requests share one sequence of numbers. | opening time (equals the time of its `created` event), and in the leak-safe variant, for an issue transferred from another repository, the transfer |
| `release` | 127 | 0 | A published release of the repository, key its tag, linked from the `released` or `prereleased` events of the pull requests whose merge commit it was the first release of its kind to contain. | its publication |
| `project` | 1 | 52 | A GitHub project (board) that a board event refers to, key its address. | the first event that links it |
| `issue_type` | 4 | 2 | An issue type that an issue type event sets, changes or removes, key its name. | the first event that links it |
| `team` | 3 | 0 | A GitHub team of the repository's organisation that was asked to review. | in the full variant not known (1970-01-01), and in the leak-safe variant its first link |

- The `user` objects with a key `committer:<name>` (Modeler 101 with 94 distinct names, Kubernetes 1,171 with 1,044 distinct names) are git identities, not GitHub accounts: PyStack't makes one per committer e-mail found in commit metadata (the e-mail is not stored) and links them only through `committer` (full) or `committed_by` (leak-safe). In the full variant they have no attributes, so their OCEL row has time 1970-01-01 and empty values. In the leak-safe variant their row is timed at the first merge of one of their commits, with an empty `created_at`. The same person usually also has a `user:<id>` object, and the two are not linked. `committer:GitHub` (Modeler 1,060 commits, Kubernetes 2,318 commits) is GitHub's own identity for commits made in the web interface (for example applied review suggestions or merges with the button 'Update branch').
- GitHub accounts with different ids share the login `Copilot` (Modeler 2, Kubernetes 2): use `id` to tell accounts apart.
- Commits that belong to more than one pull request (Modeler 103, Kubernetes 443) are one object with several `committed` events, and in the leak-safe variant have one `contains` link per merged pull request.

Object attributes, with the number of values and of distinct values in each log:

| Type | Attribute | Type of value | Modeler: values (distinct) | Kubernetes: values (distinct) | Meaning |
|---|---|---|---|---|---|
| `commit` | `commit_message` | varchar | 5,813 (5,223) | 14,293 (12,540) | full commit message |
| `commit` | `sha` | varchar | 5,813 (5,813) | 14,293 (14,293) | commit SHA |
| `commit` | `url` | varchar | 5,813 (5,813) | 14,293 (14,293) | web address of the commit |
| `external_issue` | `closed_at` | timestamp | 1,787 (1,768) | 10,157 (10,062) | when it was closed, as at extraction (full variant) |
| `external_issue` | `kind` | varchar | 1,894 (2) | 11,153 (2) | `issue` or `pull_request` |
| `external_issue` | `merged_at` | timestamp | 1,229 (1,229) | 5,198 (5,195) | when it was merged, as at extraction (full variant) |
| `external_issue` | `number` | integer | 1,894 (1,050) | 11,153 (9,722) | its number there |
| `external_issue` | `opened_at` | timestamp | 1,894 (1,894) | 11,153 (11,153) | when it was opened |
| `external_issue` | `repository` | varchar | 1,894 (126) | 11,153 (1,141) | `owner/name` of the other repository |
| `external_issue` | `state` | varchar | 1,894 (2) | 11,153 (2) | `open` or `closed` at extraction (full variant) |
| `external_issue` | `title` | varchar | 1,894 (1,837) | 11,153 (10,901) | its title at extraction (full variant) |
| `external_issue` | `url` | varchar | 1,894 (1,894) | 11,153 (11,153) | web address |
| `file` | `path` | varchar | 3,401 (3,401) | 4,413 (4,413) | path of the file in the repository |
| `issue` | `number` | integer | 3,556 (3,556) | 1,568 (1,568) | number in the repository (`#number` on GitHub) |
| `issue` | `timeline_url` | varchar | 3,556 (3,556) | 1,568 (1,568) | API address of the item's timeline |
| `issue` | `title` | varchar | 4,145 (4,119) | 2,102 (2,077) | title, dated: the title at opening, then one change row per rename |
| `issue_type` | `name` | varchar | 4 (4) | 2 (2) | the type's name at extraction |
| `project` | `number` | integer | 1 (1) | 52 (51) | the project's number among its owner's projects |
| `project` | `title` | varchar | 1 (1) | 52 (51) | its title at extraction |
| `project` | `url` | varchar | 1 (1) | 52 (52) | web address of the project |
| `pull_request` | `additions` | integer | 2,785 (663) | 4,955 (986) | full variant: lines added by its diff at extraction (the final diff of a closed pull request) |
| `pull_request` | `base_branch` | varchar | 3,090 (58) | 4,955 (4) | full variant: the target branch, dated: at opening, then one change row per change of the target, as named at extraction |
| `pull_request` | `changed_files` | integer | 2,785 (73) | 4,955 (54) | full variant: files changed by its diff at extraction (GitHub lists at most 3,000 of them as `file` objects) |
| `pull_request` | `deletions` | integer | 2,785 (471) | 4,955 (293) | full variant: lines removed by its diff at extraction |
| `pull_request` | `from_fork` | varchar | 2,785 (2) | 4,935 (2) | `true` if its branch is in a fork, `false` if in the repository itself (known at its opening) |
| `pull_request` | `head_branch` | varchar | 2,785 (2,135) | 4,955 (4,095) | full variant: the branch it was opened from, as named at extraction |
| `pull_request` | `number` | integer | 2,785 (2,785) | 4,955 (4,955) | number in the repository (`#number` on GitHub) |
| `pull_request` | `timeline_url` | varchar | 2,785 (2,785) | 4,955 (4,955) | API address of the item's timeline |
| `pull_request` | `title` | varchar | 3,531 (3,353) | 6,390 (6,226) | title, dated: the title at opening, then one change row per rename |
| `release` | `prerelease` | varchar | 127 (2) | none | whether the release is a prerelease, such as an alpha or a release candidate (`true` or `false`) |
| `release` | `tag` | varchar | 127 (127) | none | the release's tag |
| `release` | `url` | varchar | 127 (127) | none | web address of the release |
| `team` | `id` | integer | 3 (3) | none | GitHub team id |
| `team` | `name` | varchar | 3 (3) | none | team name |
| `team` | `privacy` | varchar | 3 (1) | none | team visibility |
| `team` | `slug` | varchar | 3 (3) | none | team slug (`@<organisation>/<slug>`) |
| `team` | `url` | varchar | 3 (3) | none | web page of the team |
| `user` | `id` | integer | 926 (926) | 6,491 (6,491) | GitHub account id (stable when the login changes) |
| `user` | `login` | varchar | 926 (925) | 6,491 (6,490) | login at extraction time |
| `user` | `type` | varchar | 926 (3) | 6,491 (3) | `User`, `Bot` or `Organization` (`tables/bots.csv` in each variant also flags automation accounts typed `User`) |
| `user` | `url` | varchar | 926 (926) | 6,491 (6,491) | web address of the account |
| `commit` | `committer_date` | timestamp | leak-safe only | leak-safe only | leak-safe variant: the commit's git committer date (the earliest over its pull requests), which the full variant gives its `committed` event |
| `user` | `created_at` | timestamp | leak-safe only | leak-safe only | leak-safe variant: the account's creation date, which the full variant gives as the time of the account's row (empty for git identities and for accounts whose date GitHub does not give) |

## 6. Event types

Every event links to its item (`timeline_event`) and, where GitHub names one, to the account that did it (`actor`). The columns of the logs give the number of events with the months of the first and the last, *Links* every link of the type with its count in each log (Modeler / Kubernetes), and *Attributes* the attributes with values.

### Opening and closing

| Event type | Meaning | Modeler | Kubernetes | Links | Attributes |
|---|---|---|---|---|---|
| `created` | the item was opened (made from the item itself, since the timeline has no such event) | 6,341 (2015-09 to 2026-12) | 6,523 (2016-05 to 2026-12) | `created`→`user` 6,341 / 6,523, `created`→`pull_request` 2,785 / 4,955, `created`→`issue` 3,556 / 1,568 | `author_association`, `author_history`, `commands`, `via_app` |
| `closed` | closed, for a merged pull request in the same second as `merged` | 6,075 (2015-10 to 2026-12) | 6,661 (2016-05 to 2026-12) | `actor`→`user` 6,071 / 6,646, `timeline_event`→`pull_request` 2,773 / 4,967, `timeline_event`→`issue` 3,302 / 1,694, `closer`→`pull_request` 696 / 82, `closer`→`external_issue` 37 / 39, `duplicate_of`→`issue` 22 / 1 | `commit_id`, `inferred_from`, `state_reason` |
| `merged` | pull request merged | 2,334 (2017-09 to 2026-12) | 3,772 (2016-05 to 2026-12) | `actor`→`user` 2,334 / 3,772, `timeline_event`→`pull_request` 2,334 / 3,772 | `commit_id` |
| `reopened` | reopened | 209 (2015-11 to 2026-10) | 566 (2016-07 to 2026-11) | `actor`→`user` 209 / 565, `timeline_event`→`issue` 192 / 438, `timeline_event`→`pull_request` 17 / 128 | `state_reason` |
| `ready_for_review` | draft pull request marked ready for review | 476 (2019-04 to 2026-12) | 231 (2019-06 to 2026-12) | `actor`→`user` 476 / 231, `timeline_event`→`pull_request` 476 / 231 | none |
| `convert_to_draft` | pull request turned back into a draft | 153 (2020-06 to 2026-12) | 78 (2020-07 to 2026-11) | `actor`→`user` 153 / 78, `timeline_event`→`pull_request` 153 / 78 | none |
| `transferred` | issue moved here from another repository | 10 (2022-12 to 2026-03) | 4 (2020-08 to 2025-05) | `actor`→`user` 10 / 4, `timeline_event`→`issue` 10 / 4 | none |
| `locked` | conversation locked | 9 (2018-08 to 2024-02) | none | `actor`→`user` 9 / 0, `timeline_event`→`issue` 6 / 0, `timeline_event`→`pull_request` 3 / 0 | none |
| `pinned` | issue pinned | 4 (2019-06 to 2023-09) | 3 (2020-08 to 2025-11) | `actor`→`user` 4 / 3, `timeline_event`→`issue` 4 / 3 | none |
| `unpinned` | issue unpinned | 3 (2019-06 to 2019-08) | 3 (2020-08 to 2025-11) | `actor`→`user` 3 / 3, `timeline_event`→`issue` 3 / 3 | none |
| `unlocked` | conversation unlocked | 1 (2018-08 to 2018-08) | none | `actor`→`user` 1 / 0, `timeline_event`→`issue` 1 / 0 | none |

### Conversation

| Event type | Meaning | Modeler | Kubernetes | Links | Attributes |
|---|---|---|---|---|---|
| `commented` | a comment was posted | 15,958 (2015-10 to 2026-12) | 84,816 (2016-05 to 2026-12) | `actor`→`user` 15,958 / 84,816, `timeline_event`→`issue` 10,832 / 47,512, `timeline_event`→`pull_request` 5,126 / 37,304 | `author_association`, `author_history`, `commands`, `via_app` |
| `subscribed` | an account subscribed to notifications (the `actor` is that account) | 4,526 (2015-11 to 2026-12) | 86,057 (2016-05 to 2026-12) | `actor`→`user` 4,514 / 85,740, `timeline_event`→`issue` 2,964 / 48,186, `timeline_event`→`pull_request` 1,562 / 37,871 | none |
| `mentioned` | an account was @mentioned (the `actor` is the account mentioned) | 4,304 (2015-11 to 2026-12) | 70,139 (2016-05 to 2026-12) | `actor`→`user` 4,292 / 69,937, `timeline_event`→`issue` 2,807 / 37,998, `timeline_event`→`pull_request` 1,497 / 32,141 | none |
| `renamed` | the title changed | 1,335 (2015-10 to 2026-12) | 1,969 (2016-06 to 2026-12) | `actor`→`user` 1,335 / 1,962, `timeline_event`→`pull_request` 746 / 1,435, `timeline_event`→`issue` 589 / 534 | `title_from`, `title_to` |
| `unsubscribed` | an account unsubscribed | 33 (2018-12 to 2026-11) | 1,449 (2016-08 to 2026-12) | `actor`→`user` 33 / 1,447, `timeline_event`→`issue` 21 / 910, `timeline_event`→`pull_request` 12 / 539 | none |
| `comment_deleted` | a comment was deleted | 17 (2017-12 to 2025-10) | 38 (2019-03 to 2026-06) | `actor`→`user` 17 / 38, `timeline_event`→`issue` 3 / 25, `timeline_event`→`pull_request` 14 / 13 | none |
| `issue_comment_pinned` | a comment was pinned above the conversation | none | 1 (2026-06 to 2026-06) | `actor`→`user` 0 / 1, `timeline_event`→`issue` 0 / 1 | none |
| `issue_comment_unpinned` | a pinned comment was unpinned | none | 1 (2026-06 to 2026-06) | `actor`→`user` 0 / 1, `timeline_event`→`issue` 0 / 1 | none |

### Review

| Event type | Meaning | Modeler | Kubernetes | Links | Attributes |
|---|---|---|---|---|---|
| `reviewed` | a review was submitted (`review_state`) | 5,496 (2018-08 to 2026-12) | 68,633 (2016-12 to 2026-12) | `timeline_event`→`pull_request` 5,496 / 68,633, `actor`→`user` 5,496 / 68,613 | `author_association`, `author_history`, `commands`, `commit_id`, `review_id`, `review_state` |
| `review_requested` | a review was asked of an account or a team | 5,627 (2017-06 to 2026-12) | 12,817 (2016-12 to 2026-12) | `actor`→`user` 5,627 / 12,817, `timeline_event`→`pull_request` 5,627 / 12,817, `requested_reviewer`→`user` 4,668 / 12,817, `requested_team`→`team` 959 / 0 | none |
| `review_request_removed` | a review request was withdrawn | 927 (2018-02 to 2026-08) | 178 (2017-02 to 2026-11) | `actor`→`user` 927 / 178, `timeline_event`→`pull_request` 927 / 178, `requested_team`→`team` 787 / 0, `requested_reviewer`→`user` 140 / 178 | none |
| `review_dismissed` | a review was dismissed | 16 (2018-11 to 2026-10) | 9 (2016-12 to 2025-06) | `actor`→`user` 16 / 9, `timeline_event`→`pull_request` 16 / 9 | `review_id` |
| `line-commented` | a comment on a line of the pull request's diff (one event per comment, with its author) | none | 21 (2016-05 to 2016-07) | `actor`→`user` 0 / 21, `timeline_event`→`pull_request` 0 / 21 | `author_association`, `author_history` |

### Triage, assignment and planning

| Event type | Meaning | Modeler | Kubernetes | Links | Attributes |
|---|---|---|---|---|---|
| `labeled` | a label was added (`label`) | 20,415 (2015-09 to 2026-12) | 49,700 (2016-06 to 2026-12) | `actor`→`user` 20,038 / 49,655, `timeline_event`→`pull_request` 4,569 / 36,142, `timeline_event`→`issue` 15,846 / 13,558 | `label`, `via_app` |
| `unlabeled` | a label was removed (`label`) | 12,045 (2015-10 to 2026-12) | 15,675 (2016-07 to 2026-12) | `actor`→`user` 11,383 / 15,673, `timeline_event`→`issue` 8,355 / 9,280, `timeline_event`→`pull_request` 3,690 / 6,395 | `label`, `via_app` |
| `assigned` | an account was assigned | 4,636 (2015-09 to 2026-12) | 10,571 (2016-05 to 2026-12) | `actor`→`user` 4,636 / 10,571, `assignee`→`user` 4,636 / 10,556, `timeline_event`→`pull_request` 1,609 / 8,858, `timeline_event`→`issue` 3,027 / 1,713 | none |
| `milestoned` | added to a milestone (`milestone`) | 4,104 (2016-02 to 2026-12) | 6,672 (2016-05 to 2026-12) | `actor`→`user` 4,103 / 6,632, `timeline_event`→`issue` 2,957 / 3,347, `timeline_event`→`pull_request` 1,147 / 3,325 | `milestone` |
| `project_v2_item_status_changed` | its status in a GitHub project changed | none | 10,232 (2022-03 to 2026-12) | `actor`→`user` 0 / 10,232, `project`→`project` 0 / 10,232, `timeline_event`→`issue` 0 / 9,077, `timeline_event`→`pull_request` 0 / 1,155 | `automated`, `status_from`, `status_to` |
| `demilestoned` | removed from a milestone (`milestone`) | 966 (2016-02 to 2026-12) | 2,875 (2016-06 to 2026-12) | `actor`→`user` 965 / 2,857, `timeline_event`→`issue` 900 / 2,780, `timeline_event`→`pull_request` 66 / 95 | `milestone` |
| `added_to_project_v2` | added to a GitHub project | 1 (2025-02 to 2025-02) | 3,776 (2022-03 to 2026-12) | `actor`→`user` 1 / 3,776, `project`→`project` 1 / 3,776, `timeline_event`→`issue` 1 / 3,278, `timeline_event`→`pull_request` 0 / 498 | `automated` |
| `unassigned` | an account was unassigned | 1,021 (2015-10 to 2026-11) | 449 (2016-06 to 2026-11) | `actor`→`user` 1,021 / 449, `assignee`→`user` 1,021 / 445, `timeline_event`→`issue` 982 / 279, `timeline_event`→`pull_request` 39 / 170 | none |
| `removed_from_project_v2` | removed from a GitHub project | 1 (2025-03 to 2025-03) | 579 (2022-04 to 2026-11) | `actor`→`user` 1 / 579, `project`→`project` 1 / 579, `timeline_event`→`issue` 1 / 529, `timeline_event`→`pull_request` 0 / 50 | `automated` |
| `parent_issue_added` | made a sub-issue of another issue | 42 (2025-02 to 2026-09) | 1 (2026-06 to 2026-06) | `actor`→`user` 42 / 1, `timeline_event`→`issue` 42 / 1, `parent`→`issue` 27 / 1, `parent`→`external_issue` 15 / 0 | none |
| `issue_type_added` | issue type set | 38 (2025-02 to 2026-11) | 4 (2026-07 to 2026-09) | `actor`→`user` 38 / 4, `issue_type`→`issue_type` 38 / 4, `timeline_event`→`issue` 38 / 4 | none |
| `connected` | linked to an issue or pull request in the Development sidebar | 25 (2022-07 to 2026-10) | 14 (2021-04 to 2022-09) | `actor`→`user` 25 / 14, `timeline_event`→`issue` 16 / 7, `linked`→`issue` 9 / 7, `linked`→`pull_request` 9 / 7, `timeline_event`→`pull_request` 9 / 7, `linked`→`external_issue` 7 / 0 | none |
| `marked_as_duplicate` | marked as a duplicate | 36 (2019-03 to 2026-08) | 1 (2026-02 to 2026-02) | `actor`→`user` 36 / 1, `timeline_event`→`issue` 35 / 1, `duplicate`→`issue` 31 / 1, `duplicate`→`external_issue` 4 / 0, `duplicate`→`pull_request` 1 / 0, `timeline_event`→`pull_request` 1 / 0 | none |
| `sub_issue_added` | a sub-issue was added | 30 (2025-06 to 2026-06) | 1 (2026-06 to 2026-06) | `actor`→`user` 30 / 1, `timeline_event`→`issue` 30 / 1, `sub_issue`→`issue` 27 / 1, `sub_issue`→`external_issue` 3 / 0 | none |
| `parent_issue_removed` | parent issue removed | 8 (2025-10 to 2026-09) | 1 (2026-08 to 2026-08) | `actor`→`user` 8 / 1, `timeline_event`→`issue` 8 / 1, `parent`→`issue` 4 / 1, `parent`→`external_issue` 4 / 0 | none |
| `sub_issue_removed` | a sub-issue was removed | 4 (2025-10 to 2026-03) | 1 (2026-08 to 2026-08) | `actor`→`user` 4 / 1, `sub_issue`→`issue` 4 / 1, `timeline_event`→`issue` 4 / 1 | none |
| `blocked_by_added` | marked as blocked by another issue | 4 (2026-07 to 2026-11) | none | `actor`→`user` 4 / 0, `blocked_by`→`external_issue` 4 / 0, `timeline_event`→`issue` 4 / 0 | none |
| `converted_from_draft` | created from a draft issue in a GitHub project | none | 4 (2024-08 to 2024-09) | `actor`→`user` 0 / 4, `project`→`project` 0 / 4, `timeline_event`→`issue` 0 / 4 | `automated` |
| `issue_type_changed` | issue type changed | 4 (2025-09 to 2025-09) | none | `actor`→`user` 4 / 0, `issue_type`→`issue_type` 4 / 0, `previous_issue_type`→`issue_type` 4 / 0, `timeline_event`→`issue` 4 / 0 | none |
| `issue_type_removed` | issue type removed | 4 (2025-09 to 2026-02) | none | `actor`→`user` 4 / 0, `issue_type`→`issue_type` 4 / 0, `timeline_event`→`issue` 4 / 0 | none |
| `disconnected` | that link removed | 1 (2026-10 to 2026-10) | 2 (2022-09 to 2022-09) | `actor`→`user` 1 / 2, `timeline_event`→`issue` 1 / 1, `linked`→`external_issue` 1 / 0, `linked`→`issue` 0 / 1, `linked`→`pull_request` 0 / 1, `timeline_event`→`pull_request` 0 / 1 | none |
| `blocking_added` | marked as blocking another issue | 2 (2026-04 to 2026-04) | none | `actor`→`user` 2 / 0, `blocking`→`external_issue` 2 / 0, `timeline_event`→`issue` 2 / 0 | none |
| `unmarked_as_duplicate` | duplicate mark removed | 2 (2022-06 to 2026-04) | none | `actor`→`user` 2 / 0, `canonical`→`issue` 2 / 0, `timeline_event`→`issue` 2 / 0 | none |
| `blocking_removed` | no longer marked as blocking another issue | 1 (2026-04 to 2026-04) | none | `actor`→`user` 1 / 0, `blocking`→`external_issue` 1 / 0, `timeline_event`→`issue` 1 / 0 | none |
| `issue_field_added` | a value set in a custom issue field | 1 (2026-08 to 2026-08) | none | `actor`→`user` 1 / 0, `timeline_event`→`issue` 1 / 0 | none |

### Code

| Event type | Meaning | Modeler | Kubernetes | Links | Attributes |
|---|---|---|---|---|---|
| `committed` | full variant: a commit of the pull request's final commit list (timed by the commit's metadata, which can predate the push) | 5,998 (2016-03 to 2026-12) | 14,768 (2016-05 to 2026-12) | `committer`→`user` 5,998 / 14,768, `timeline_event`→`commit` 5,998 / 14,768, `timeline_event`→`pull_request` 5,998 / 14,768 | none |
| `head_ref_force_pushed` | the pull request's branch was force-pushed | 4,173 (2018-04 to 2026-12) | 13,561 (2016-06 to 2026-12) | `actor`→`user` 4,173 / 13,561, `timeline_event`→`pull_request` 4,173 / 13,561 | `after_sha`, `before_sha`, `commit_id` |
| `head_ref_deleted` | the pull request's branch was deleted | 2,582 (2016-06 to 2026-12) | 1,178 (2016-06 to 2026-12) | `actor`→`user` 2,582 / 1,178, `timeline_event`→`pull_request` 2,582 / 1,178 | none |
| `pushed` | the pull request's branch was updated, at GitHub's time, from the repository activity list (branches of the repository itself, from the date the list starts). Updates count from the branch's creation, so some come before the pull request was opened (the leak-safe variant leaves these out), and updates made after it closed are left out. A force-push that the timeline already has stays `head_ref_force_pushed` | 2,961 (2023-03 to 2026-12) | 140 (2023-03 to 2026-09) | `actor`→`user` 2,961 / 140, `timeline_event`→`pull_request` 2,961 / 140, `head`→`commit` 1,236 / 135 | `after_sha`, `before_sha`, `branch`, `push_type` |
| `released` | the first full release (not a prerelease) that contains the pull request's merge commit (`release`), at its publication | 2,170 (2018-08 to 2026-11) | none | `release`→`release` 2,170 / 0, `timeline_event`→`pull_request` 2,170 / 0 | none |
| `prereleased` | the first release that contains the pull request's merge commit, when that is a prerelease (`release`), at its publication | 409 (2018-08 to 2022-04) | none | `release`→`release` 409 / 0, `timeline_event`→`pull_request` 409 / 0 | none |
| `base_ref_changed` | the target branch was changed | 282 (2018-10 to 2026-12) | none | `actor`→`user` 282 / 0, `timeline_event`→`pull_request` 282 / 0 | `base_from`, `base_to` |
| `base_ref_force_pushed` | the target branch was force-pushed | 158 (2018-01 to 2026-12) | none | `actor`→`user` 158 / 0, `timeline_event`→`pull_request` 158 / 0 | `commit_id` |
| `automatic_base_change_succeeded` | GitHub retargeted the pull request after its base branch was merged | 23 (2021-11 to 2026-11) | none | `actor`→`user` 23 / 0, `timeline_event`→`pull_request` 23 / 0 | `base_from`, `base_to` |
| `head_ref_restored` | the branch was restored | 7 (2019-12 to 2025-12) | 11 (2017-06 to 2024-02) | `actor`→`user` 7 / 11, `timeline_event`→`pull_request` 7 / 11 | none |
| `auto_rebase_enabled` | auto-rebase turned on | 15 (2026-10 to 2026-12) | none | `actor`→`user` 15 / 0, `timeline_event`→`pull_request` 15 / 0 | none |
| `added_to_stack` | added to a stack of dependent pull requests | 7 (2026-10 to 2026-12) | none | `actor`→`user` 7 / 0, `timeline_event`→`pull_request` 7 / 0 | none |
| `auto_merge_disabled` | auto-merge turned off | 4 (2026-10 to 2026-11) | none | `actor`→`user` 4 / 0, `timeline_event`→`pull_request` 4 / 0 | none |
| `auto_squash_enabled` | auto-merge with squash turned on | 2 (2026-10 to 2026-11) | none | `actor`→`user` 2 / 0, `timeline_event`→`pull_request` 2 / 0 | none |
| `base_ref_deleted` | the target branch was deleted | none | 1 (2023-02 to 2023-02) | `actor`→`user` 0 / 1, `timeline_event`→`pull_request` 0 / 1 | none |

### Links between items

| Event type | Meaning | Modeler | Kubernetes | Links | Attributes |
|---|---|---|---|---|---|
| `cross-referenced` | another issue or pull request mentioned the item (`source` link) | 7,140 (2015-10 to 2026-12) | 21,455 (2016-05 to 2026-12) | `actor`→`user` 7,139 / 21,366, `timeline_event`→`issue` 5,623 / 12,715, `source`→`external_issue` 2,095 / 13,448, `timeline_event`→`pull_request` 1,517 / 8,740, `source`→`pull_request` 2,248 / 4,751, `source`→`issue` 2,797 / 3,256 | none |
| `referenced` | a commit that mentions the item was pushed (`commit_id`) | 11,026 (2015-10 to 2026-12) | 4,303 (2016-05 to 2026-12) | `actor`→`user` 11,025 / 4,303, `timeline_event`→`issue` 10,834 / 2,863, `commit`→`commit` 1,500 / 260, `timeline_event`→`pull_request` 192 / 1,440 | `commit_id` |

### Copilot

| Event type | Meaning | Modeler | Kubernetes | Links | Attributes |
|---|---|---|---|---|---|
| `copilot_work_started` | an AI review or coding session started on the pull request. The `via_app` value identifies the reviewer (`copilot-pull-request-reviewer`) or coding agent (`copilot-swe-agent` or `anthropic-code-agent`). The actor, if any, is the person who asked | 569 (2025-06 to 2026-12) | 9 (2025-07 to 2026-10) | `actor`→`user` 569 / 9, `timeline_event`→`pull_request` 569 / 9 | `via_app` |
| `copilot_work_finished` | an AI review or coding session finished (`via_app` as above) | 110 (2025-06 to 2026-10) | 3 (2025-07 to 2025-11) | `actor`→`user` 110 / 3, `timeline_event`→`pull_request` 110 / 3 | `via_app` |
| `copilot_work_finished_failure` | an AI review or coding session stopped with a failure (`via_app` as above) | 2 (2026-05 to 2026-06) | none | `actor`→`user` 2 / 0, `timeline_event`→`pull_request` 2 / 0 | `via_app` |

`created` and `committed` events carry the author or committer under their own qualifier instead of `actor`. GitHub's payload names no account for the events below, which therefore have no `actor` link. Modeler: 2,170 `released`, 662 `unlabeled`, 409 `prereleased`, 377 `labeled`, 12 `mentioned`, 12 `subscribed`, 2 `closed`, 1 `referenced`, 1 `cross-referenced`, 1 `milestoned`, 1 `demilestoned`. Kubernetes: 317 `subscribed`, 202 `mentioned`, 89 `cross-referenced`, 45 `labeled`, 40 `milestoned`, 20 `reviewed`, 18 `demilestoned`, 15 `closed`, 7 `renamed`, 2 `unsubscribed`, 2 `unlabeled`, 1 `reopened`. The closings added from the item's state at extraction (`inferred_from`: Modeler 2, Kubernetes 0) have no `actor` link either.

## 7. Event-to-object qualifiers (OCEL `event_object`)

An event-to-object link has no time of its own: it holds at its event's time (`ocel_time` in the event's table). `tables/event-objects-dated.csv` in each variant lists every link with that time. A log cut to a period keeps the links of the events in that period and no others.

An event is linked to every item it involves. An item's own events are those linked to it with `timeline_event` (and its opening with `created`), while `source`, `closer`, `duplicate_of`, `linked`, `sub_issue`, `parent`, `blocked_by`, `blocking`, `canonical` and `duplicate` link an event of one item to another item. GitHub often records one action on both items: a sub-issue added to a parent is a `sub_issue_added` event of the parent and a `parent_issue_added` event of the sub-issue, a `connected` link and a duplicate mark appear on both items, and an issue's closing comes with the merge of the pull request that closed it. A log flattened on one object type with every link therefore shows such an action twice in an item's trace. For an item's own trace, keep the `timeline_event` and `created` links.

| Qualifier | Meaning | Object types | Modeler links | Kubernetes links |
|---|---|---|---:|---:|
| `timeline_event` | the item whose timeline holds the event (an `issue` or `pull_request` object), and on `committed` events also the commit | `commit`, `issue`, `pull_request` | 134,540 | 508,201 |
| `actor` | the account that did it (on `mentioned` and `subscribed`, the account that was mentioned or subscribed) | `user` | 118,894 | 477,907 |
| `source` | on `cross-referenced` events: the item that mentioned this one, inside the log (`issue` or `pull_request`) or outside it (`external_issue`) | `external_issue`, `issue`, `pull_request` | 7,140 | 21,455 |
| `created` | on `created` events: the item itself and its author | `issue`, `pull_request`, `user` | 12,682 | 13,046 |
| `committer` | on `committed` events: the git identity that committed the commit (a `committer:<name>` user object, not a GitHub account) | `user` | 5,998 | 14,768 |
| `requested_reviewer` | on `review_requested` and `review_request_removed` events: the account asked to review | `user` | 4,808 | 12,995 |
| `assignee` | on `assigned` and `unassigned` events: the account assigned or unassigned | `user` | 5,657 | 11,001 |
| `project` | on `added_to_project_v2`, `removed_from_project_v2`, `project_v2_item_status_changed` and `converted_from_draft`: the project | `project` | 2 | 14,591 |
| `release` | on `released` and `prereleased` events: the release | `release` | 2,579 | 0 |
| `commit` | full variant, on `referenced` events: the commit that made the reference, when it is an extracted commit | `commit` | 1,500 | 260 |
| `requested_team` | on `review_requested` and `review_request_removed` events: the team asked to review | `team` | 1,746 | 0 |
| `head` | full variant, on `pushed` events: the commit at the branch head after the update, when it is an extracted commit | `commit` | 1,236 | 135 |
| `closer` | on `closed` of an issue: the pull request whose merge closed it | `external_issue`, `pull_request` | 733 | 121 |
| `parent` | on `parent_issue_added` and `parent_issue_removed`: the parent issue | `external_issue`, `issue` | 50 | 2 |
| `issue_type` | on `issue_type_added`, `issue_type_changed` and `issue_type_removed`: the type set, or removed | `issue_type` | 46 | 4 |
| `linked` | on `connected` and `disconnected`: the other item (inside the log, or an `external_issue`, as for all the links to items below) | `external_issue`, `issue`, `pull_request` | 26 | 16 |
| `duplicate` | on those events of the original: the duplicate | `external_issue`, `issue`, `pull_request` | 36 | 1 |
| `sub_issue` | on `sub_issue_added` and `sub_issue_removed`: the sub-issue | `external_issue`, `issue` | 34 | 2 |
| `duplicate_of` | on `closed` of an issue closed as a duplicate: the original | `issue` | 22 | 1 |
| `blocked_by` | on `blocked_by_added` and `blocked_by_removed`: the issue that blocks this one | `external_issue` | 4 | 0 |
| `previous_issue_type` | on `issue_type_changed`: the type before | `issue_type` | 4 | 0 |
| `blocking` | on `blocking_added` and `blocking_removed`: the issue that this one blocks | `external_issue` | 3 | 0 |
| `canonical` | on `marked_as_duplicate` and `unmarked_as_duplicate` of the duplicate: the original | `issue` | 2 | 0 |
| `contains` | leak-safe variant, on `merged` events: the commits in the final commit list of the pull request the event merges | `commit` | leak-safe only | leak-safe only |

## 8. Object-to-object relations

The relations exist in two forms:

- **Static, in the OCEL file** (`object_object`): one row per source, target and qualifier that were ever related. OCEL 2.0 has no time on these rows, so a removed assignment or request still appears. The leak-safe variant keeps only relations that hold from the moment their source exists (`created`, `committed_by`).
- **Dated, in the DuckDB file** (`object_to_object`) and in `tables/object-relations-dated.csv` of each variant (in the leak-safe variant, the history of every relation, including those its OCEL and DuckDB files leave out): one row per addition or removal, with its time. The same history can be recovered from the OCEL events named below, as was checked entry by entry.

The columns of the logs give the pairs in the OCEL file, the dated additions and the dated removals.

| Qualifier | Source → target | Meaning | Added by | Removed by | Modeler | Kubernetes |
|---|---|---|---|---|---|---|
| `changed` | `pull_request` → `file` | full variant: a file that the pull request's diff at extraction changes | the pull request's opening | never | 16,551 / 16,551 / 0 | 12,499 / 12,506 / 0 |
| `requested_reviewer` | `pull_request` → `user` | account asked to review the pull request | `review_requested` | `review_request_removed`, while a request answered by a review ends without a row (GitHub logs no event for it), so pair the request with the reviewer's `reviewed` event | 4,236 / 4,668 / 140 | 12,346 / 12,817 / 178 |
| `created` | `external_issue` → `user` | author of the item in the other repository | its opening there (no event of the log) | never | 1,894 / 1,894 / 0 | 11,153 / 11,153 / 0 |
| `referenced_by` | `issue` → `external_issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 1,890 / 1,890 / 0 | 8,938 / 8,938 / 0 |
| `assignee` | `pull_request` → `user` | account assigned to the item | `assigned` | `unassigned` | 1,604 / 1,609 / 39 | 8,822 / 8,857 / 170 |
| `created` | `pull_request` → `user` | author of the item | the item's `created` event | never | 2,785 / 2,785 / 0 | 4,955 / 4,955 / 0 |
| `created` | `issue` → `user` | author of the item | the item's `created` event | never | 3,556 / 3,556 / 0 | 1,568 / 1,568 / 0 |
| `referenced_by` | `issue` → `pull_request` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 1,778 / 1,778 / 0 | 3,184 / 3,184 / 0 |
| `assignee` | `issue` → `user` | account assigned to the item | `assigned` | `unassigned` | 2,785 / 3,027 / 982 | 1,674 / 1,699 / 275 |
| `referenced_by` | `pull_request` → `external_issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 205 / 205 / 0 | 4,510 / 4,510 / 0 |
| `referenced_by` | `pull_request` → `issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 842 / 842 / 0 | 2,663 / 2,663 / 0 |
| `referenced_by` | `issue` → `issue` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 1,955 / 1,955 / 0 | 593 / 593 / 0 |
| `referenced_by` | `pull_request` → `pull_request` | the target mentioned the source item (the source is an item of the log, the target the mentioning item) | `cross-referenced` | never | 470 / 470 / 0 | 1,567 / 1,567 / 0 |
| `requested_team` | `pull_request` → `team` | team asked to review the pull request | `review_requested` | `review_request_removed` | 943 / 959 / 787 | none |
| `committed_by` | `commit` → `user` | leak-safe variant: the git identity that committed the commit (the source is the commit) | the earliest merge among the pull requests that list the commit (in the training and test logs, the earliest in that log) | never | leak-safe only | leak-safe only |

In the full variant a pull request reaches its commits through its `committed` events. In the leak-safe variant a merged pull request reaches them through the `contains` links of its `merged` event (pull requests never merged have no commits there). The issue a pull request resolves appears as a `cross-referenced` event of the issue, from the pull request (`source`).

## 9. Event attributes

Event attributes describe the event when it happened. They are read from the timeline event itself, except `author_association` (a value at extraction), `author_history` (added by the release), `inferred_from` (from the item's state at extraction) and the attributes of `pushed` events and the SHAs of matched `head_ref_force_pushed` events (from the repository activity list). The OCEL SQLite files store these attributes as text. The columns of the logs give the number of values and of distinct values.

| Attribute | Meaning | Filled on | Modeler: values (distinct) | Kubernetes: values (distinct) | Most frequent, Modeler | Most frequent, Kubernetes |
|---|---|---|---|---|---|---|
| `after_sha` | on `pushed`, and on `head_ref_force_pushed` when matched: the branch head after (in the leak-safe variant a pseudonym) | `head_ref_force_pushed`, `pushed` | 5,280 (5,229) | 144 (144) |  |  |
| `author_association` | the author's relation to the repository (`MEMBER`, `COLLABORATOR`, `CONTRIBUTOR`, `NONE`, ...) at extraction time, not at the event | `commented`, `created`, `line-commented`, `reviewed` | 27,795 (4) | 159,993 (3) | CONTRIBUTOR (10,334), MEMBER (8,332), COLLABORATOR (5,591), NONE (3,538) | MEMBER (67,838), CONTRIBUTOR (64,701), NONE (27,454) |
| `author_history` | the author's standing as of the event, from earlier events of the log only (added by the release, described below) | `commented`, `created`, `line-commented`, `reviewed` | 27,764 (4) | 159,699 (4) | maintainer (22,928), returning (2,101), first-time (1,671), contributor (1,064) | maintainer (78,454), contributor (40,941), first-time (22,171), returning (18,133) |
| `automated` | on board events: `true` if the project's own automation made the change | `added_to_project_v2`, `converted_from_draft`, `project_v2_item_status_changed`, `removed_from_project_v2` | 2 (1) | 14,591 (1) | false (2) | false (14,591) |
| `base_from` | on `base_ref_changed` and `automatic_base_change_succeeded`: the target branch before | `automatic_base_change_succeeded`, `base_ref_changed` | 305 (37) | none | develop (238), master (16), main (12), deployment-tool-as-a-plugin (3), 2731-rollout-cloud-templates (2) |  |
| `base_to` | on `base_ref_changed` and `automatic_base_change_succeeded`: the target branch after | `automatic_base_change_succeeded`, `base_ref_changed` | 305 (13) | none | main (124), master (110), develop (58), 4972_connection-manager-feature-branch (3), builder-experience-89 (2) |  |
| `before_sha` | on `pushed`, and on `head_ref_force_pushed` when matched to the repository activity list: the branch head before (in the leak-safe variant a pseudonym) | `head_ref_force_pushed`, `pushed` | 5,280 (3,752) | 144 (7) |  |  |
| `branch` | on `pushed`: the branch updated (`refs/heads/...`) | `pushed` | 2,961 (1,062) | 140 (138) | refs/heads/renovate/camunda-infra-global-github-actions-digest (197), refs/heads/renovate/npm-nodemailer-vulnerability (115), refs/heads/renovate/peter-evans-create-or-update-comment-digest (85), refs/heads/barmac-patch-2 (37), refs/heads/copilot/register-custom-callback-protocol (36) | refs/heads/pacoxu-patch-1 (2), refs/heads/copilot/fix-9bbc0e47-ef75-43bc-968e-058e9fd3d12f (2), refs/heads/dependabot/go_modules/github.com/go-git/go-git/v5-5.16.5 (1), refs/heads/dependabot/go_modules/github.com/go-git/go-git/v5-5.11.0 (1), refs/heads/aojea-patch-1 (1) |
| `commands` | on `created`, `commented` and `reviewed`: the command lines of the description, comment or review as first written, one per line, each cut at 100 characters: lines that start with /word, such as `/lgtm` or `/assign @someone`, which Prow carries out in Kubernetes (a later edit of the text does not change them) | `commented`, `created`, `reviewed` | 23 (16) | 32,493 (4,568) | /cc @andreasgeier (4), /CC @andreasgeier (3), /cc @christian-konrad (2), /cc @MaxTru (2), /CC @andreasgeier @philippfromme (1) | /lifecycle stale (3,668), /lgtm (2,689), /lgtm ↵ /approve (1,924), /remove-lifecycle stale (1,643), /lifecycle rotten (1,500) |
| `commit_id` | SHA of the commit: on `referenced` the commit that mentions the item, on `merged` and `closed` the merge commit, on `reviewed` the commit reviewed (in the leak-safe variant a pseudonym, see below) | `base_ref_force_pushed`, `closed`, `head_ref_force_pushed`, `merged`, `referenced`, `reviewed` | 23,636 (15,708) | 90,290 (27,106) |  |  |
| `inferred_from` | full variant, on `closed`: `closed_at` for a closing that GitHub has no event for, added at the item's closing time without an actor | `closed` | 2 (1) | none | closed_at (2) |  |
| `label` | name of the label added or removed | `labeled`, `unlabeled` | 32,460 (115) | 65,375 (166) | needs review (9,558), in progress (5,629), ready (4,145), backlog (2,968), bug (1,613) | lifecycle/stale (7,104), lgtm (6,045), cncf-cla: yes (5,017), kind/kep (4,169), approved (3,831) |
| `milestone` | title of the milestone | `demilestoned`, `milestoned` | 5,070 (161) | 9,547 (44) | Backlog (407), M100 (152), M99 (100), M26 (96), M87 (90) | v1.21 (429), v1.37 (396), v1.36 (385), v1.35 (381), v1.27 (372) |
| `push_type` | on `pushed`: `push`, `force_push`, `branch_creation` (the branch's first push), or `pr_merge` and `merge_queue_merge` (another pull request merged into this branch, directly or through the merge queue) | `pushed` | 2,961 (4) | 140 (2) | branch_creation (1,492), push (1,051), force_push (404), pr_merge (14) | branch_creation (138), push (2) |
| `review_id` | GitHub's id of the review, on `reviewed` and on the `review_dismissed` event that dismissed it | `review_dismissed`, `reviewed` | 5,512 (5,496) | 68,642 (68,633) | 170597005 (2), 168417348 (2), 1426788744 (2), 1717224513 (2), 172012662 (2) | 12525373 (2), 12569002 (2), 194381881 (2), 196570875 (2), 194382092 (2) |
| `review_state` | the state the review was submitted with: `approved`, `commented` or `changes_requested` (a later dismissal is its own `review_dismissed` event) | `reviewed` | 5,496 (3) | 68,633 (3) | commented (3,508), approved (1,768), changes_requested (220) | commented (66,245), approved (1,865), changes_requested (523) |
| `state_reason` | why an issue was closed or reopened: `completed`, `not_planned`, `reopened`, ... | `closed`, `reopened` | 274 (3) | 621 (3) | not_planned (166), reopened (83), duplicate (25) | not_planned (352), reopened (268), duplicate (1) |
| `status_from` | on `project_v2_item_status_changed`: the status before (none for the first) | `project_v2_item_status_changed` | none | 7,021 (110) |  | Tracked for enhancements freeze (562), Triage (553), Needs Triage (498), At risk for code freeze (426), At risk for enhancements freeze (415) |
| `status_to` | on `project_v2_item_status_changed`: the status after | `project_v2_item_status_changed` | none | 10,177 (135) |  | Triage (699), Done (639), Needs Triage (595), Tracked for enhancements freeze (496), Tracked for code freeze (469) |
| `title_from` | on `renamed`: the title before | `renamed` | 1,335 (1,300) | 1,969 (1,924) |  |  |
| `title_to` | on `renamed`: the title after | `renamed` | 1,335 (1,308) | 1,969 (1,935) |  |  |
| `via_app` | the GitHub App through which the event was made, such as `kubernetes-prow`, `copilot-pull-request-reviewer` (an AI review) or `copilot-swe-agent` (the coding agent) | `commented`, `copilot_work_finished`, `copilot_work_finished_failure`, `copilot_work_started`, `created`, `labeled`, `unlabeled` | 3,426 (9) | 845 (5) | bpmn-io-tasks (2,353), copilot-pull-request-reviewer (481), github-actions (259), copilot-swe-agent (237), renovate (72) | kubernetes-prow (641), dependabot (111), linux-foundation-easycla (81), copilot-pull-request-reviewer (10), copilot-swe-agent (2) |

PyStack't also declares `author_association` for event types where GitHub gives no value (Modeler 60, Kubernetes 46), and their OCEL tables have no such column.

**`author_history`** (added by the release to both variants, in the DuckDB and the OCEL file) is the author's standing in the repository as of the event, from earlier events of the variant's log only, so that it differs between the variants where the leak-safe variant removes events: `maintainer` (acted on someone else's item with triage or write access before), `contributor` (authored a pull request merged before), `returning` (opened an issue or pull request before), `first-time`. Unlike `author_association` it shows nothing of later events. Events of the account `ghost`, which stands for every deleted account, have none. It is on `created`, `commented`, `reviewed` and `line-commented` events, with these values. Modeler: maintainer 22,928, returning 2,101, first-time 1,671, contributor 1,064, no value 31. Kubernetes: maintainer 78,454, contributor 40,941, first-time 22,171, returning 18,133, no value 294.

## 10. Companion CSV files

`<variant>/tables/bots.csv`

| Column | Meaning |
|---|---|
| `ocel_object_id` | OCEL id of the `user` object |
| `login` | login |
| `github_type` | GitHub account type |
| `automated` | `yes` (type Bot or a listed automation account), `likely` (login pattern) or `suspected` |
| `reason` | why it is listed |

`<variant>/tables/event-objects-dated.csv`

| Column | Meaning |
|---|---|
| `ocel_event_id` | OCEL id of the event |
| `ocel_activity` | its event type |
| `ocel_time` | its time, which is the time of the link (UTC, `YYYY-MM-DD HH:MM:SS`) |
| `ocel_object_id` | OCEL id of the object |
| `ocel_object_type` | its object type |
| `ocel_qualifier` | the link's qualifier, as in OCEL `event_object` |

`<variant>/tables/object-relations-dated.csv`

| Column | Meaning |
|---|---|
| `ocel_source_id` | OCEL id of the source object (an `issue` or `pull_request`, a `commit` for `committed_by`, an `external_issue` for its `created`) |
| `ocel_target_id` | OCEL id of the target object (`user`, `team`, `issue`, `pull_request` or `external_issue`) |
| `ocel_qualifier` | relation, as in OCEL `object_object` (the leak-safe table also has the relations its `object_object` leaves out) |
| `ocel_time` | when it was added or removed (UTC, `YYYY-MM-DD HH:MM:SS`) |
| `change` | `added` or `removed` |

`tables/leaking-fields.csv`

| Column | Meaning |
|---|---|
| `where` | table, event type or object type |
| `field` | the field |
| `shown_before_it_was_known` | what the full variant shows before it was known |
| `leak_safe_variant` | what the leak-safe variant does with it |

## 11. Training and test logs (`leak-safe/split/`)

Made from the leak-safe log by the unbiased split of Weytjens and De Weerdt (2022), with the pull requests as cases, each from its opening to its last closing:

1. The longest cases are dropped, at most 5%: of the cutoffs this allows, the one that gives the largest training set.
2. Cases that start in the end window, the last stretch before the end of data as long as the cutoff, are dropped, since which of them will be complete is not certain. The pull requests still open at the end of data that started earlier are dropped too.
3. The separation time is the start of the last 20% of the remaining cases.
4. Training: the pull requests completed before the separation. Test: those still running at the separation or started after it, with their earlier events in the test log.

| | Modeler | Kubernetes |
|---|---|---|
| Pull requests | 2,785 | 4,937 |
| Open at the end of data | 29 | 117 |
| Duration cutoff | 37.2 days | 305.3 days |
| Dropped as longer than the cutoff | 91 (3.3%) | 233 (4.7%) |
| End window | 2026-10-31 to 2026-12-07 | 2026-02-05 to 2026-12-07 |
| Dropped as starting in the end window | 46 | 505 |
| Dropped as open at the end of data, started earlier | 0 | 0 |
| Separation time (UTC) | 2025-09-26 13:30 | 2024-08-19 11:59 |
| Training cases | 2,115 | 3,309 |
| Test cases (started before the separation) | 533 (3) | 890 (50) |
| Events, training and test log | 97,088 and 83,691 | 295,686 and 246,045 |
| Event-to-object links, training and test log | 211,817 and 178,140 | 629,647 and 525,506 |
| Object-to-object relations, training and test log | 8,520 and 5,023 | 10,723 and 4,321 |
| Objects, training and test log | 10,849 and 7,685 | 21,520 and 17,570 |
| Cross-references with pull requests outside the cases, training and test log | 10 and 18 | 91 and 44 |
| Dated relation rows, training and test log | 23,228 and 15,104 | 38,703 and 22,246 |
| Objects timed at their first link in the training log | `pull_request` 18, `user` 11, `external_issue` 2 | `user` 296, `pull_request` 86, `external_issue` 35 |
| Objects timed at their first link in the test log | `user` 50, `pull_request` 16, `external_issue` 5, `team` 3 | `user` 870, `external_issue` 210, `pull_request` 69 |
| Events in the training and the test log | `labeled` 13,458, `commented` 9,391, `referenced` 7,593, `unlabeled` 7,034, `cross-referenced` 3,121, `created` 3,082, `closed` 2,817, `subscribed` 2,613, `assigned` 2,513, `mentioned` 2,498, `milestoned` 2,484, `unassigned` 865, `demilestoned` 806, `renamed` 498, `reopened` 158, `marked_as_duplicate` 16, `unsubscribed` 14, `issue_type_added` 13, `transferred` 8, `locked` 6, `parent_issue_added` 5, `sub_issue_added` 4, `issue_type_changed` 4, `comment_deleted` 3, `pinned` 3, `unpinned` 3, `connected` 2, `unlocked` 1, `unmarked_as_duplicate` 1, `added_to_project_v2` 1, `removed_from_project_v2` 1, `issue_type_removed` 1 | `subscribed` 32,613, `commented` 31,522, `mentioned` 24,935, `labeled` 9,254, `unlabeled` 5,939, `cross-referenced` 5,780, `milestoned` 2,452, `project_v2_item_status_changed` 2,162, `demilestoned` 2,009, `referenced` 1,867, `added_to_project_v2` 1,397, `assigned` 1,251, `closed` 1,168, `created` 1,115, `removed_from_project_v2` 434, `renamed` 345, `reopened` 284, `unassigned` 193, `unsubscribed` 142, `comment_deleted` 8, `transferred` 3, `pinned` 1, `unpinned` 1 |
| Objects in the training and the test log | `issue` 3,090, `external_issue` 1,308, `user` 737, `pull_request` 4, `issue_type` 4, `team` 3, `project` 1 | `external_issue` 5,072, `user` 2,794, `issue` 1,118, `pull_request` 38, `project` 27 |

The test log runs to the end of data, so that every label can be computed. As in the paper, only the test prefixes that end between the separation and the start of the end window are evaluated.

Each of the two logs keeps only its own period and its own cases:

- **Events.** The training log holds the events before the separation, the test log those up to the end of data. Both hold the events linked to one of their cases, and the events of issues linked to no other pull request.
- **Event-to-object links** go with their events.
- **Object-to-object relations** are those of the leak-safe log, which hold from the start (`created`, `committed_by`), kept when their source is one of the log's cases, one of their commits or one of its issues. A pull request outside the cases appears only in cross-references between it and a case: as the `source` of a case's `cross-referenced` event, or as the item (`timeline_event`) of a `cross-referenced` event whose source is a case. It has none of its other events and relations, so take the cases from `train.cases.csv`, not from the pull requests of the log. The dated history of every relation of its cases and issues up to its end, requests and assignments included, is in `train.object-relations-dated.csv` and `test.object-relations-dated.csv`.
- **Objects** are those the kept links reach, with their attribute values up to the log's end.
- **Object times.** Every object of the leak-safe log starts at its first link there, which can be an event of an item the split leaves out (a dropped case, or a training case for the test log): a commit merged first in another pull request, or an account active first in another item. A pull request outside the cases starts at its opening, while the log keeps only its cross-references with a case. Each log times every such object at its first link in the log instead, with the value that each attribute has then, and no dated relation before its two objects.
- **Ids.** Each log numbers its objects anew from 1, by the time of their initial row, then its events, by time, and its SHA pseudonyms in the order of their first value, so that neither says anything of the rows it leaves out. `cases.csv` gives the ids of the leak-safe log, and `train.cases.csv` and `test.cases.csv` those of each log. A log cut with `split.py window` has ids of its own too, so match its cases to `cases.csv` by `number`.
- **Checks.** split.json holds the checks of both cuts and of the two sets against the DuckDB file. The build of the package fails unless these pass, and unless the leak audit and PM4Py's OCEL 2.0 checks pass on both logs and both variants.
- **In the training and the test log** (with other ids in each). The events of issues before the separation are in both, since both start at the beginning of the data, and so is an event that links a training case and a test case, with the objects these reach.
- **Which cases each set holds.** A case of either log closed within the duration cutoff, so pull requests that stay open longer, most of them never merged, are in neither log: results on the split describe pull requests that close within that time.

**What shows the test period.** Only `train.*` holds nothing after the separation, apart from the values that `tables/leaking-fields.csv` marks kept: values at extraction of accounts, teams and the items outside the log that identify them, and events without an actor (a closing without one can show that no reopening followed up to the extraction). Everything else shows the test period or its outcomes: `test.*`, `cases.csv` (closing times and durations), `split.json`, and both whole variants and their `tables/`. Test prefixes are cut with `split.py window` at a time, which removes every relation and object row after it (and gives ids of its own, so cases are matched by `number`). A per-case prefix that only deletes events would leave objects and relations that start after it, such as commits, which start at their merge.

| File | Holds |
|---|---|
| `train.ocel.sqlite, test.ocel.sqlite` | the training and test logs in OCEL 2.0, with the schema of the leak-safe log less the event types, object types and attributes without data in the log (a log's schema names nothing that first occurs after its end) |
| `train.object-relations-dated.csv, test.object-relations-dated.csv` | the dated history, up to each log's end, of every relation whose source is one of its cases, their commits or its issues: requests, assignments, cross-references, authors and committers |
| `train.event-objects-dated.csv, test.event-objects-dated.csv` | each log's event-to-object links with their events' times |
| `train.window.json, test.window.json` | the period of each log, its row counts and its checks (the counts of the whole log, and the types it lacks because they first occur later, are in split.json only) |
| `cases.csv` | every candidate case and the set it went to, or why it was left out (it shows the test cases' outcomes) |
| `train.cases.csv, test.cases.csv` | the cases of each log, with their ids in that log (the training cases hold nothing after the separation time) |
| `split.json` | the parameters of the split (with the training set size for each number of longest cases dropped), counts and the checks of both cuts |

`cases.csv`

| Column | Meaning |
|---|---|
| `ocel_object_id` | OCEL id of the case (a `pull_request` object) in the leak-safe log, and in `train.cases.csv` and `test.cases.csv` its id in that log |
| `number` | its number |
| `opened` | opening time (UTC) |
| `closed` | last closing time (UTC), empty if open at the end of the data |
| `duration_days` | closed − opened, in days (to the end of the log if open) |
| `set` | `train`, `test`, `dropped: longer than the duration cutoff`, `dropped: starts in the end window` or `dropped: open at the end of data` |

## 12. Native DuckDB tables (Stack't format)

`<log>.duckdb` holds PyStack't's tables in schema `main` (and PyStack't's views in schema `statistics`). The OCEL file next to it is exported from them, and `pystackt.export_to_ocel2(quack_db, 'main', 'ocel2', sqlite_db)` gives its rows again with the PyStack't revision named in §2 (0.1.0 writes no initial object rows and no keys, so that PM4Py then reads only the objects without attributes). The export writes a copy of the log into schema `ocel2` of the DuckDB file, so run it on a copy if the file should stay as released. The release stores the rows in id order, which a new export does not.

| Table | Holds |
|---|---|
| `events` | one row per event: `id`, `event_type_id`, `timestamp` (UTC), `description` |
| `event_types` | event type names |
| `event_attributes` | attribute names per event type (`event_type_id`, `description`, `datatype`) |
| `event_attribute_values` | attribute values of events |
| `objects` | one row per object: `id`, `object_type_id`, `description` (a readable key, see Identifiers) |
| `object_types` | object type names |
| `object_attributes` | attribute names per object type |
| `object_attribute_values` | attribute values of objects, with a `timestamp` (the object's `ocel_time`) |
| `event_to_object` | event-to-object links with `qualifier_id` |
| `object_to_object` | dated object-to-object relations: `timestamp`, and `qualifier_value` NULL when the relation was removed |
| `relation_qualifiers` | qualifier names for both link tables |
| `event_to_object_attribute_value` | links from events to attribute values (PyStack't writes none) |

## 13. Fields to treat with care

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
  second with another event of the same item (Modeler 34%, Kubernetes 46% of all events).
- `pushed` events cover the branches of the repository itself (not forks), from the date the repository activity list
  starts, which is the time of the first `pushed` event.

