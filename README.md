# BPI Challenge 2027: object-centric event logs of Camunda Modeler and Kubernetes

This repository contains the datasets of the BPI Challenge 2027 and the code that builds them: object-centric event logs of the public GitHub repositories [`camunda/camunda-modeler`](https://github.com/camunda/camunda-modeler) and [`kubernetes/enhancements`](https://github.com/kubernetes/enhancements), extracted with (an extension of) the tool [PyStack't](https://lienbosmans.github.io/pystackt/) and delivered in OCEL 2.0 and DuckDB tables.

- [`CHALLENGE_DRAFT.md`](CHALLENGE_DRAFT.md): information related to the BPI Challenge, including a short description of the data and the questions of the challenge.
- [`DATA_DICTIONARY.md`](DATA_DICTIONARY.md): detailed description of the data covering every file, table, type, attribute and qualifier of both packages, along with their counts.
- [`RELEASE.md`](RELEASE.md): how the logs were extracted and how we created two variants of each log: a full log, and a leak-safe log with separate training and test logs. The leak-safe variant removes or replaces known sources of leakage, and [§4](RELEASE.md#4-the-leaks-their-evidence-and-what-the-leak-safe-variant-does) documents the remaining exceptions.

| Path | Contents |
|---|---|
| `modeler/release/`, `kubernetes/release/` | The packages: `full/` and `leak-safe/` (each an OCEL 2.0 file and the DuckDB file it was exported from), the training and test logs in `leak-safe/split/`, `tables/`, `examples/` and `SHA256SUMS`. |
| `<log>/data/` | The extraction that the package is built from, with the GitHub payloads that PyStack't read. |
| `scripts/` | The code used to build the packages from GitHub data ([RELEASE.md §7](RELEASE.md#7-reproduce)). |
| `repos/pystackt/` | PyStack't as a Git submodule: branch `extraction-speed-and-richer-events` of [`Romainkul/pystackt`](https://github.com/Romainkul/pystackt/tree/extraction-speed-and-richer-events). |

The data files are stored with Git LFS, so run `git lfs install` once before cloning. To load a log and check a package:

```
pip install pm4py
python modeler/release/examples/load_pm4py.py modeler/release/leak-safe/modeler.ocel.sqlite
python modeler/release/examples/load_sql.py modeler/release/full/modeler.ocel.sqlite
cd modeler/release && sha256sum -c SHA256SUMS
```

The data describe public activity on GitHub and include public account logins and commit messages. GitHub's terms govern their reuse, including the [Acceptable Use Policies](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies) on information usage.
