# The release: how the logs were extracted, their two variants, and how they were checked

## 1. What is in a package

Each log is released in two variants, and each variant in two formats: a DuckDB file in PyStack't's Stack't format, which PyStack't can load and export again, and the OCEL 2.0 file that PyStack't exported from it. The full variant is PyStack't's output with one added attribute, `author_history` (the author's standing as of each event), and serves discovery and description. The leak-safe variant removes or replaces the fields that show something before it was known, apart from a few that it keeps and lists (§4), numbers its ids anew in time order, and serves prediction and any analysis of what was known when. It also holds `split/`, the training and test logs (§6). [`DATA_DICTIONARY.md`](DATA_DICTIONARY.md) describes every file, type, attribute and qualifier of both packages, and its §2 counts every difference between the variants.

## 2. How the logs were extracted

The logs were extracted live with a changed PyStack't, on branch `extraction-speed-and-richer-events` of [`repos/pystackt`](repos/pystackt) (commit `c9ceaad`). The changes send fewer requests, keep more of each event, handle deleted accounts, keep issues and pull requests apart, complete what GitHub's timeline cuts or leaves out, keep the command lines of texts as first written, and add the releases that contain each merge.

| | Camunda Modeler | Kubernetes enhancements |
|---|---|---|
| Collected | 8 December 2026, 02:40 to 04:45 UTC | 7 December 2026, 22:17 UTC, to 8 December 2026, 02:20 UTC |
| Items | 6,341 (3,556 issues and 2,785 pull requests), 620 of them open | 6,523 (1,568 issues and 4,955 pull requests), 439 of them open |
| Timelines completed past GitHub's limit | none | 74 items, with 8,053 events, and 1,267 commits on 3 pull requests |
| Reviews added from the review list | 1,858 on 498 pull requests | 46,991 on 2,293 pull requests |
| Releases | 153, linked from 2,170 merged pull requests by a `released` event and from 409 by a `prereleased` event | none |

Every item is extracted in any state, including the items that GitHub's issue listing leaves out. GitHub lists at most 310 issue events and 250 commits per item, so PyStack't completes the timeline of every item with at least 200 listed issue events from GraphQL, and the commits of a pull request that lists 250 from the comparison of its base and head. A few items that GitHub shows as closed have a timeline that ends open, and each gets a `closed` event at GitHub's closing time, without an actor (§4). Every GitHub response that PyStack't reads is recorded in `<log>/data/source.json.gz`, which the integrity check compares with every item's events (§5), and `<log>/data/manifest.json` holds the run, the PyStack't commit and PyStack't's summary.

Four limits remain:

- **Branch updates** come from GitHub's repository activity list, which starts on 7 March 2023 for both repositories and covers only the repository's own branches. Of the pull requests opened since then, 1,517 of 1,583 have `pushed` events in the Camunda Modeler and 138 of 2,107 in Kubernetes, and older pull requests have none. The leak-safe variant does not need them, since it links the commits of a merged pull request from its merge.
- **Names at extraction.** Account and team attributes, the titles of projects, the names of issue types and the branch names of pull requests are values at extraction, as GitHub keeps no history of them (§4).
- **Texts are not kept**, apart from the command lines of descriptions, comments and reviews, and the messages of commits. The first version of 458 texts in the Camunda Modeler and 530 in Kubernetes is no longer in GitHub's edit history, so these have no command lines.
- **What GitHub no longer gives.** An event that refers to another item, a project or an issue type lacks it when that was deleted or is no longer visible, which would show the deletion. The leak-safe variant removes such events, and neither log has any.

## 3. What 'leak' means here

A field leaks when it shows, at some time, something that was not known at that time: a value recorded at extraction but stamped earlier, an event or link whose presence depends on what happened later, or an order or id that reflects the item's future. Any analysis that cuts the log at a moment, such as a prediction at 48 hours or a training log ending at a date, inherits such a field as information from the future. The full variant keeps these fields and lists them in `tables/leaking-fields.csv`, and the leak-safe variant removes or replaces each one, apart from the two kinds of values it keeps (end of §4). A log of real work can hold leaks that nobody has found yet, so check a result again whenever it seems too good to be true.

## 4. The leaks, their evidence, and what the leak-safe variant does

The evidence is from the Camunda Modeler log, and for fixes 6 to 8 from both logs. [`DATA_DICTIONARY.md`](DATA_DICTIONARY.md) §2 counts what each fix changes in both logs, by type.

| # | Where | What it shows too early | Evidence | Leak-safe variant |
|---|---|---|---|---|
| 1 | `author_association` on `created`, `commented`, `reviewed` | GitHub's value at extraction: a newcomer whose pull request was merged shows `CONTRIBUTOR` on that pull request | of the pull requests whose author shows `NONE`, 2% were merged, against 32% of first pull requests by their history | removed, while `author_history`, computed from the earlier events, stays |
| 2 | `committed` events and the times of commit objects | git dates: a commit can be dated before the push, and rebases and force-pushes rewrite commits, so a pull request shows its final commits from the start | 2,657 `committed` events on 1,597 pull requests (57% of those with commits) are dated before the pull request was opened, up to 811 days | removed. A merged pull request links its commits from its `merged` event (`contains`), and the git date stays as `committer_date`. The commits of pull requests never merged are only in the full variant |
| 3 | the OCEL `object_object` table | OCEL 2.0 has no time on these relations, so every review request, assignment and cross-reference ever made looks as if it held from the start | 44,137 dated rows become 41,494 undated triples | only `created` and `committed_by`, which hold from the start, stay. The dated history is in the events and in `tables/object-relations-dated.csv` |
| 4 | links from `pushed` (`head`) and `referenced` (`commit`) events to commit objects, and the SHAs in `commit_id`, `before_sha` and `after_sha` | a link exists, and a SHA matches a commit object, only when the commit survived into a final commit list, which tells that the branch was not rewritten later | 1,236 `head` and 1,500 `commit` links, and 30,191 SHA values | links removed, and the SHAs replaced by pseudonyms (`sha-1`, `sha-2`, ...) that keep equal SHAs equal but match no commit object |
| 5 | `external_issue` `title`, `state`, `closed_at`, `merged_at`, a pull request's branch names (`head_branch`, `base_branch`) and diff (`additions`, `deletions`, `changed_files` and its `file` objects), and `inferred_from` on `closed` | values at extraction: GitHub renames a branch in its open pull requests, so a name can show that a pull request was still open, a closed pull request shows its final diff from its opening, and `inferred_from` marks a closing that is always the item's last | the values of 1,892 external issues and 2,785 pull requests | removed |
| 6 | events that link an item before its opening | branch updates count from the branch's creation, an issue made from a draft issue is linked to the draft's earlier events, and an item transferred from another repository keeps its events there: each shows at its time that an item will be opened | 2,041 events in the Camunda Modeler (1,988 of them `pushed`) and 234 in Kubernetes | removed. A transfer opens the item |
| 7 | the account `ghost` (id 10137) | GitHub shows every deleted account as this one account, so the events of an account deleted later link it from their time on, which shows the deletion | 576 events and 10 issues in the Camunda Modeler, 4,177 events, 78 issues and 18 pull requests in Kubernetes | every event that links `ghost` or an object it created removed, with those objects, and the other events of the assignments and review requests that these events start or end |
| 8 | the times of objects | an account is timed at its creation, an item outside the log at its opening, a team or git identity at 1970-01-01 and a transferred item at its opening in the other repository, often long before anything in the log links it, so its presence shows that it will be linked | 6,716 objects in the Camunda Modeler and 24,491 in Kubernetes | every object timed at its first link, and every relation no earlier than its two objects. Each account keeps its creation date as `created_at` |
| 9 | ids and the stored order of rows | PyStack't numbers the rows item by item, so the ids of an item form one block whose size is its whole history | rank correlation 0.965 between the gap to the next item's first event id and the item's number of events | every row numbered anew in time order, and every table stored in that order |

PyStack't records other values as they were known, so they need no fix: titles are dated by their renames, review states are those at submission, branch updates made after a pull request closed are not assigned to it, command lines come from each text as first written, board statuses and target branches are those that GitHub stores with the event, and a `released` or `prereleased` event never comes before the merge. Pull request ids show that no issue of either repository was turned into a pull request, so the item types read at extraction show nothing early. The leak audit and the integrity check (§5) check these values.

Two kinds of values are kept on purpose, in both variants, and `tables/leaking-fields.csv` marks them `kept`:

- **Account and team attributes** (`login`, `type`, `url`, and a team's `name`, `slug`, `privacy`) are current values, and so are the `repository`, `number` and `url` that identify an `external_issue`, the number, title and address of a `project`, the name of an `issue_type`, and the tag and address of a `release`. We found no outcome information in them: none of the 926 GitHub accounts lacks attributes, and the login `Copilot` belongs to two ids.
- **Events without an actor.** A closing added from GitHub's closing time has no actor (2 in the Camunda Modeler, 0 in Kubernetes) and is always the item's last closing. Only a few of GitHub's own closings lack an actor, so a closing without one can tell that the item is not reopened: 2 of 2 are final in the Camunda Modeler and 4 of 5 in Kubernetes, against 97% and 92% of all closings. They are kept, since the items were closed then. Leave them out when predicting reopenings. Events of other types without an actor, perhaps of accounts deleted later, are kept as well, and the leak audit counts them.

**Issue outcomes.** Exclude Camunda Modeler #3330 and Kubernetes enhancements #2279 when deriving open or closed status from the leak-safe timelines. Both were closed at extraction. Modeler #3330 was already closed when it transferred into the repository (fix 6). The closing of Kubernetes #2279 was removed because it linked to a pull request created by a deleted account (fix 7).

## 5. How the claims were checked

| Check | What it proves | Result |
|---|---|---|
| Integrity (`validate.py integrity`) | ids unique and every reference resolved, the OCEL file holds exactly the events, objects and links of the DuckDB file, and every item's events, with what the review list and GraphQL add, match the recorded GitHub payloads | passed |
| Dated history (`validate.py history`) | the dated history of review requests, assignments and cross-references, recovered from the OCEL events, equals the DuckDB history entry by entry | all recovered: 25,692 dated rows in the Camunda Modeler, 51,974 in Kubernetes |
| Commit links (`checks.commits`) | the leak-safe `contains` and `committed_by` links equal the full variant's for the merges kept, and every other event type keeps its events, less those that fixes 6 and 7 remove | passed |
| Renumbering (`checks.renumbering`) | the content, compared without ids, is the same before and after, and no id is above that of a later row | passed |
| Export (`checks.export`) | each OCEL file holds as many events, objects, links, relations and attribute values as the DuckDB file it was exported from | passed |
| Dated relations (`checks.dated_relations_not_in_the_full_variant`) | every dated relation that the leak-safe table recovers is one of the full variant's | passed |
| Leak audit (`leaksafe.py audit`) | one check per leak of §4, and checks for SHAs anywhere else, titles without their history, review states shown as `dismissed`, branch updates made while closed, item numbers out of opening order, closings that differ by whether they are final, and releases before their merge, on every file of the package | 0 findings in the leak-safe files, and every finding in the full variant a listed one |
| Split (the checks in `split.json`) | each log holds only its own period and cases, no object starts before its first link, and each case is in one set, on the right side of the separation | passed |
| PM4Py 2.7.11.12 | the 24 OCEL 2.0 relational checks and a strict import of both variants and both split logs, which must give the stored rows, less the objects that no event links to | all pass |
| Loading examples | the package's SQL and PM4Py examples on both variants | all run |

## 6. The training and test logs

The leak-safe variant's `split/` is made by `scripts/release/split.py split`, following Weytjens and De Weerdt (2022) with pull requests as cases. A case runs from its opening to its last closing, rather than to its last event as in the paper's code, since 99% of the Modeler's pull requests have later events, such as a branch deletion or a cross-reference years later. A pull request still open at the end of the log runs to the log's last event.

| Step | Rule | Camunda Modeler | Kubernetes |
|---|---|---|---|
| 1 | drop the longest cases, at most 5% of them, at the cutoff that gives the largest training set | 91 of 2,785 pull requests (3.3%), open longer than 37.2 days | 233 of 4,937 pull requests (4.7%), open longer than 305.3 days |
| 2 | drop the cases that start in the end window, the last period before the end of data as long as the cutoff, since 'we cannot be 100% certain which cases are completed', and the pull requests still open | 46 (end window from 31 October 2026 to 7 December 2026), and 0 still open (the 29 open at the end of data are among the cases dropped) | 505 (end window from 5 February 2026 to 7 December 2026), and 0 still open (the 117 open at the end of data are among the cases dropped) |
| 3 | separation time: the start of the last 20% of the remaining cases | 26 September 2025, 13:30 UTC | 19 August 2024, 11:59 UTC |
| 4 | training: the cases completed before the separation, test: the cases still running at the separation or started after it, from their start | 2,115 and 533 (3 of them started before the separation) | 3,309 and 890 (50 of them started before the separation) |

Each log holds the events of its own cases within its own period, the training log up to the separation and the test log up to the end of data, so that every outcome can be read from it, and as context the events of issues that link no other pull request. A pull request outside the cases appears only in a link with a case, so take the cases from `train.cases.csv` and `test.cases.csv`. Each log times every object at its first link in that log and numbers its rows anew. As in the paper, only test prefixes that end between the separation and the start of the end window are evaluated. [`DATA_DICTIONARY.md`](DATA_DICTIONARY.md) §11 gives the details and the size of each log.

Three properties of the split matter for its use:

- **Events in both logs.** Both logs start at the beginning of the data, so the events of issues before the separation are in both, and so is a cross-reference between a training case and a test case. Objects used in both periods are in both logs, each with its values up to that log's end (`in_both_logs` in `split.json`).
- **The cases each set holds.** A case of either log closed within the cutoff, so the pull requests that stay open longer, most of them never merged, are in neither log. Results on the split describe pull requests that close within that time.
- **What shows the test period.** Only `train.*` and a `window` cut at the separation hold nothing after it, apart from the values kept on purpose (§4). The test log, `cases.csv`, `split.json` and both whole variants show the test period or its outcomes. Test prefixes are cut with `split.py window`, since deleting events alone would leave objects that start later, such as commits, which start at their merge.

For example, to predict remaining time for Modeler PR #5270 at 00:00 UTC on 1 October 2025, cut the whole leak-safe log at that time.

```bash
python -B scripts/release/split.py window modeler/release/leak-safe --log-name modeler --end 2025-10-01 --out modeler/results/prefix
```

Find #5270 by its PR number in the cut and compute features from that history, including any reviewer workload across open PRs. After predicting, use its `closed` value in `test.cases.csv` to score the remaining time. It closed on 14 October at 11:45:45 UTC.

A forecast of the process as a whole, such as the weekly number of each activity, fits on the whole leak-safe log up to the separation time in `split.json` and is scored on the events from the separation to the end of November 2026, the last full month.

```bash
python -B scripts/release/split.py window modeler/release/leak-safe --log-name modeler --end 2025-09-26T13:30:29 --out modeler/results/forecast --name history
python -B scripts/release/split.py window modeler/release/leak-safe --log-name modeler --end 2026-12-01 --out modeler/results/forecast --name actual
```

Unlike the split, these cuts keep every pull request, including the longest and those that start in the end window. `actual` also holds the history, so score only its events from the separation on, and match objects by `number`, since each cut numbers its ids anew.

## 7. Reproduce

After cloning, run `git submodule update --init --recursive` to obtain PyStack't. The release files were built with `c9ceaad`. This checkout pins `d54997f`, which reproduced the four full and leak-safe OCEL exports [row for row](https://github.com/Romainkul/BPIC2027/commit/cb7c74f).

`scripts/run.py` runs the steps in order: `log` extracts the event log live or takes an extraction as it is, `validate` checks it, `variants` builds the two variants, `split` makes the training and test logs, and `package` completes the package and runs its checks. `release.py dictionary` then writes `DATA_DICTIONARY.md` from both packages.

```bash
# Python 3.12 with requirements.txt and repos/pystackt installed in editable mode, and PM4Py 2.7.11.12 in the Python given to --pm-python
# variants, training and test logs, package and its checks (offline)
python -B scripts/run.py modeler/data --mode existing --name modeler --release modeler/release --results modeler/results --pm-python <python with pm4py>
python -B scripts/run.py kubernetes/data --mode existing --name kubernetes --release kubernetes/release --results kubernetes/results --pm-python <python with pm4py>
python -B scripts/release/release.py dictionary --log modeler camunda/camunda-modeler modeler/release modeler/results/release/variants.json --log kubernetes kubernetes/enhancements kubernetes/release kubernetes/results/release/variants.json --out DATA_DICTIONARY.md
# a new live extraction (needs a GitHub token), followed by the same steps
python -B scripts/run.py <new folder> --mode live --repo camunda/camunda-modeler --name modeler --release <release folder> --results <results folder> --pm-python <python with pm4py>
```
