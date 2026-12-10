# BPI Challenge 2027: Humans, bots and AI in open-source development

## The challenge

Many process miners have drawn a BPMN diagram in the Camunda Modeler. This year's challenge turns the lens around: participants mine the process that builds the modeler.

The main dataset is an object-centric event log of the public GitHub repository [`camunda/camunda-modeler`](https://github.com/camunda/camunda-modeler), the open-source desktop modeler for BPMN, DMN and Forms, over more than eleven years, from September 2015 to December 2026. A second log, built the same way, covers [`kubernetes/enhancements`](https://github.com/kubernetes/enhancements), where new features of Kubernetes are proposed and followed through its releases, over more than ten years, from May 2016 to December 2026. In both repositories the work is shared among people, bots and, mostly in the Camunda Modeler, an AI reviewer. The second log lets participants compare the two and test whether what they find in one project holds in another.

Both logs were extracted with [PyStack't](https://lienbosmans.github.io/pystackt/) and are delivered in OCEL 2.0, with the PyStack't DuckDB file that each was exported from.

Participants choose what a case is: an issue, a pull request, a commit, a person, a release or any other object type, on which the log can be flattened for tools that take one case notion. Some questions also need the objects that connect cases, such as a reviewer who is waited on in several pull requests at once.

## The data

Each log holds every issue and pull request of its repository in any state, with its full GitHub timeline and the updates of pull request branches, and both logs have the same structure.

| | Camunda Modeler | Kubernetes enhancements |
|---|---|---|
| Collected | 8 December 2026 | 7 December 2026 |
| Items | 6,341: 3,556 issues and 2,785 pull requests, 620 of them open | 6,523: 1,568 issues and 4,955 pull requests, 439 of them open |
| Created | 18 September 2015 to 7 December 2026 | 2 May 2016 to 7 December 2026 |
| Events | 134,883 of 63 types | 499,956 of 50 types |
| Objects | 5,813 `commit`, 3,556 `issue`, 3,401 `file`, 2,785 `pull_request`, 1,894 `external_issue`, 1,027 `user`, 127 `release`, 4 `issue_type`, 3 `team`, 1 `project` | 14,293 `commit`, 11,153 `external_issue`, 7,662 `user`, 4,955 `pull_request`, 4,413 `file`, 1,568 `issue`, 52 `project`, 2 `issue_type` |
| Event-to-object links | 297,742 | 1,074,506 |

### Camunda Modeler

Most issues are bug reports and feature requests. Work moves across a task board kept in labels (`backlog`, `ready`, `in progress`, `needs review`), and a merged pull request is linked to the releases that contain it (`released` and `prereleased` events, for the releases published on GitHub since July 2018).

### Kubernetes enhancements

Each new feature of Kubernetes is described by a Kubernetes Enhancement Proposal (KEP), and its issue in this repository follows the feature across releases, with labels for its stage and for the special interest group that owns it. Pull requests add or change the proposal documents. A bot, Prow, carries out the commands that people write, such as `/lgtm` and `/approve` (the `commands` attribute), and merges. The features themselves are built in other repositories, mostly `kubernetes/kubernetes`. Until 2018 the pull requests here mostly drafted the notes and schedule of each release. The proposal documents moved here from `kubernetes/community` on 1 December 2018 ([#638](https://github.com/kubernetes/enhancements/pull/638)), so pull requests before and after that date do different work.

### Files

Each log comes as one package, `modeler/release/` and `kubernetes/release/`, which holds the log in two variants:

- `full/` keeps everything that was extracted, including the fields that show something before it was known. Use it for discovery and description.
- `leak-safe/` removes or replaces those fields, and holds in `split/` a training and a test log made by the unbiased split of Weytjens and De Weerdt (2022), with pull requests as cases. Use it for forecasting, prediction and any analysis of what was known when.

Each variant has an OCEL 2.0 file, the DuckDB file it was exported from, and CSV tables (`tables/`): the automated accounts, the dated history of object-to-object relations, and every event-to-object link with its time. [`DATA_DICTIONARY.md`](DATA_DICTIONARY.md) describes every file, table, type, attribute and qualifier, and lists the fields to treat with care (§13). [`RELEASE.md`](RELEASE.md) gives how the logs were extracted and checked, and what they lack (§2). Read both sections before analysing.

## Questions

The goal is to gain knowledge from the two logs: how these projects work, who does what, and how that changes. The questions below guide the analysis and the report, from description to discovery, conformance and forecasting. Participants are free to go beyond them, answer some on one log or on both, and try what the questions do not name. Findings that hold in both repositories, or hold in one and fail in the other, are especially welcome. Questions that look ahead, such as forecasting and prediction, should use the leak-safe variant: fit on the training log of `leak-safe/split/` and evaluate on its test log. The test log also holds the history before the separation time, 26 September 2025, 13:30 UTC in the Camunda Modeler and 19 August 2024, 11:59 UTC in Kubernetes, and only prefixes that end between that time and the start of the end window are evaluated ([`RELEASE.md`](RELEASE.md) §6). This split takes pull requests as cases. A forecast or prediction with another case, such as the issue, can split the leak-safe log the same way, and should report how. To forecast the process as a whole, such as how much work arrives each week, do not use this split, which leaves out the longest pull requests and those that start in the end window: fit on the whole leak-safe log up to the separation time and evaluate on what follows ([`RELEASE.md`](RELEASE.md) §6).

**1. Descriptive analysis.** What happens in the two repositories, who does it, and how much of the work do people, bots and the AI reviewer do? How is review organised, where does the time go, what and whom does the work wait for, and how is the load shared?

**2. Process discovery.** What process do issues, pull requests and the other objects follow, and how do they connect? Discovery on one case notion, such as the pull request or the issue, and object-centric discovery are both welcome, and so is a comparison: what does each view show that the other misses?

**3. Conformance.** How closely does the work follow the way each project says it works, and what do the deviations tell?

**4. Concept drift (time and change).** What rhythms does the work follow, over the day, the week and the release cycle? How, when and why did the two processes change over the years? Was a change gradual or sudden, and did it change what is done, who does it or how long it takes? What did the arrival of an AI reviewer change?

**5. Process model forecasting.** How will the process as a whole look in the coming months: how much work arrives, which paths it takes, and how the load on reviewers develops? Which parts can be forecast, how far ahead, and do forecasts hold when the process itself changes?

**6. Predictive process monitoring.** What can be predicted about running cases, such as their outcome, their remaining time or their next step, and does information from other objects help?

**7. Other analyses.** Any other insight into how these projects work is welcome.
