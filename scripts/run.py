"""From GitHub to the release package in one command, one process at a time (idle priority, one thread):

  1. log        the event log with PyStack't (repos/pystackt), live into a new folder (--mode live, needs a token),
                or the folder as it is (--mode existing)
  2. validate   integrity (the tables, their OCEL transfer, the log against the recorded payloads) and the history
                check, with the live audit in live mode
  3. variants   the two variants of the log, each a Stack't DuckDB file with its OCEL 2.0 export and its dated
                object-to-object history: full/ (PyStack't's output with author_history) and leak-safe/ (the fields
                that show something before it was known removed or replaced, see release/leaksafe.py), with the checks
                of the commit links, the renumbering and the export
  4. split      the training and test logs made from the leak-safe variant by the unbiased split of Weytjens and De
                Weerdt (2022)
  5. package    tables (dated event-to-object links, leaking fields, bots), loading examples and checksums, followed
                by the leak audit, PM4Py's checks of the four OCEL files, the loading examples and the check that the
                data dictionary describes the log. A leak in a leak-safe file fails the run.

The data dictionary of all packages, DATA_DICTIONARY.md, is written afterwards by `release/release.py dictionary`.

  python -B scripts/run.py modeler/data --mode existing --name modeler --release modeler/release --results modeler/results \\
      --pm-python <python with pm4py==2.7.11.12>
  python -B scripts/run.py <new folder> --repo camunda/camunda-modeler --name modeler ...

The package goes to --release, the check results to --results, and the log of the run to <results>/logs/extraction.log.
A live extraction takes every issue and pull request, in any state, with the branch updates of the repository activity
list. The token is read from GITHUB_TOKEN or the GitHub CLI login and is never written to disk.
"""
import argparse
from pathlib import Path

from common import background_resources, run_steps


def steps(a):
    folder, R = Path(a.folder), Path(a.results)
    log = {"live": [("log", ["extraction/extract.py", a.repo, "--out", folder, "--limit", a.limit])],
           "existing": []}[a.mode]
    safe = Path(a.release) / "leak-safe"
    return log + [
        ("validate", ["release/validate.py", "all", folder, "--out", R / "validation", *([] if a.mode == "live" else ["--offline"])]),
        ("variants", ["release/release.py", "variants", folder, "--out", a.release, "--name", a.name,
                      "--summary", R / "release" / "variants.json"]),
        ("split", ["release/split.py", "split", "--log-dir", safe, "--log-name", a.name, "--out", safe / "split"]),
        ("package", ["release/release.py", "package", "--out", a.release, "--name", a.name,
                     "--variants", R / "release" / "variants.json", "--pm-python", a.pm_python,
                     "--check", R / "release" / "release-check.json"]),
    ]


if __name__ == "__main__":
    background_resources()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", help="extraction folder (new and empty in live mode)")
    p.add_argument("--mode", choices=["live", "existing"], default="live")
    p.add_argument("--repo", help="live mode: owner/name of the repository")
    p.add_argument("--limit", type=int, default=0, help="live mode: the number of most recent items to extract (0 extracts all)")
    p.add_argument("--name", required=True, help="file name stem of the package")
    p.add_argument("--release", required=True, help="the package folder")
    p.add_argument("--results", required=True, help="folder for the check results and the run's log")
    p.add_argument("--pm-python", required=True, help="Python with PM4Py, for PM4Py's checks of the OCEL 2.0 files and the "
                                                      "loading examples")
    p.add_argument("--steps", help="run only these steps (names separated by ';')")
    a = p.parse_args()
    if a.mode == "live" and (not a.repo or (Path(a.folder).exists() and any(Path(a.folder).iterdir()))):
        p.error(f"live mode needs --repo and writes a new extraction, so {a.folder} must be new or empty")
    run_steps(steps(a), Path(a.results) / "logs" / "extraction.log", select=[x.strip() for x in a.steps.split(";")] if a.steps else None)
