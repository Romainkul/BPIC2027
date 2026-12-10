"""Shared helpers without third-party imports at module level (usable from the PM4Py environment too): idle priority and
one thread for the current process, a DuckDB connection with one thread and the DuckDB retry, a read-only connection to
an OCEL 2.0 file with SQL for its type tables, event times and initial object rows, SQL lists of names, which accounts
are automated, the GitHub token, and the step runner of run.py.
"""
import ctypes
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from unittest.mock import patch

CURATED = {"CLAassistant": "CLA service", "snyk-bot": "security scanner", "ultrazeebot": "Zeebe automation",
           "bpmn-io-bot": "bpmn-io automation"}
SUSPECTED = {"DevAutomationInf": "automation-like name, unverified"}
ITEM_TYPES = ("issue", "pull_request")   # the object types of the repository's own items
OWN_ITEM = ("timeline_event", "created")   # qualifiers that link an event to the item it is recorded on
# The dated history of relations in the events: the event types that add a relation, those that remove one, and the
# event-to-object qualifier of the related object -> the object-to-object qualifier of the relation
RELATION_ADDS = ("created", "review_requested", "assigned", "cross-referenced")
RELATION_REMOVALS = ("review_request_removed", "unassigned")
RELATION_TARGETS = {"created": "created", "requested_reviewer": "requested_reviewer", "requested_team": "requested_team",
                    "assignee": "assignee", "source": "referenced_by"}
# set by the venv launcher, so that another Python started with them would load the wrong standard library
CLEAN_ENV = ("PYTHONHOME", "UV_INTERNAL__PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")


def background_resources():
    """Idle priority and one thread for the numeric libraries, to be called before importing them."""
    for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "POLARS_MAX_THREADS",
                "NUMEXPR_NUM_THREADS", "ARROW_NUM_THREADS"):
        os.environ[key] = "1"
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        if not kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x40):
            raise ctypes.WinError(ctypes.get_last_error())
    elif hasattr(os, "nice"):
        os.nice(10)


def resilient_duckdb():
    """Patch duckdb.connect: one thread, and retry while another process (e.g. a virus scanner)
    briefly holds a file PyStack't has just closed. Returns a context manager."""
    import duckdb
    connect = duckdb.connect

    def wrapped(*args, **kwargs):
        config = {**kwargs.pop("config", {}), "threads": "1"}
        for attempt in range(12):
            try:
                return connect(*args, config=config, **kwargs)
            except duckdb.IOException as exc:
                if "used by another process" not in str(exc) or attempt == 11:
                    raise
                time.sleep(min(30, 0.5 * 2 ** attempt))
    return patch.object(duckdb, "connect", wrapped)


def connect_duckdb(path=":memory:", read_only=False):
    """A DuckDB connection with one thread."""
    import duckdb
    return duckdb.connect(str(path), read_only=read_only, config={"threads": "1"})


def open_ocel(path):
    """A read-only connection to an OCEL 2.0 SQLite file."""
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def type_tables(s, base):
    """{type: the suffix of its table `<base>_<suffix>`} of an open OCEL 2.0 file, `base` being `event` or `object`."""
    return dict(s.execute(f"select ocel_type, ocel_type_map from {base}_map_type"))


def event_times(maps):
    """SQL: (ocel_id, ocel_time) of every event of an OCEL 2.0 file, from its `event_<type>` tables (`maps`: the suffixes)."""
    return " union all ".join(f"select ocel_id, ocel_time from 'event_{m}'" for m in maps)


def initial_rows(maps):
    """SQL: (ocel_id, ocel_time) of the initial row of every object of an OCEL 2.0 file, from its `object_<type>` tables
    (`maps`: the suffixes)."""
    return " union all ".join(f"select ocel_id, ocel_time from 'object_{m}' where ocel_changed_field is null" for m in maps)


def sql_in(names):
    """SQL list of string literals, for `in`: ('a', 'b')."""
    return "(" + ", ".join("'" + n.replace("'", "''") + "'" for n in names) + ")"


def automated(login, github_type):
    """(flag, reason): flag is 'yes', 'likely', 'suspected' or None for a person."""
    login = login or ""
    if github_type == "Bot":
        return "yes", "GitHub account type Bot"
    if login in CURATED:
        return "yes", "curated: " + CURATED[login]
    if login in SUSPECTED:
        return "suspected", SUSPECTED[login]
    if re.search(r"(\[bot\]|[-_]bot$|[-_]robot$)", login, re.I):
        return "likely", "login pattern"
    return None, None


def github_token():
    """GITHUB_TOKEN, else the token of the GitHub CLI login."""
    return os.environ.get("GITHUB_TOKEN") or subprocess.check_output(
        ["gh", "auth", "token", "--hostname", "github.com"], text=True).strip()


def env_without_venv():
    """This process's environment without CLEAN_ENV, for running another Python."""
    return {k: v for k, v in os.environ.items() if k not in CLEAN_ENV}


def run_steps(steps, log_path, select=None, from_step=None, folder=None):
    """Run (name, [script under `folder` (default scripts/), args...], optional Python) steps in order, one process at a
    time, from the repository's root. Each step's stderr goes to the log. A step with its own Python (PM4Py) runs
    without CLEAN_ENV. `select` (names) or `from_step` (a name) restrict the steps."""
    root = Path(__file__).resolve().parent.parent
    folder = Path(folder or root / "scripts")
    names = [n for n, *_ in steps]
    if from_step:
        steps = steps[names.index(from_step):]
    if select:
        unknown = set(select) - set(names)
        if unknown:
            sys.exit(f"unknown steps {sorted(unknown)}, the steps are {names}")
        steps = [s for s in steps if s[0] in select]
    log_path = Path(log_path)
    if select or from_step:   # a partial run keeps the full run's log
        log_path = log_path.with_name(log_path.stem + "-steps.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8") as out:
        for name, cmd, *python in steps:
            started = datetime.now(timezone.utc)
            out.write(f"== {name} {started:%H:%M:%S}\n")
            out.flush()
            # a fixed hash seed: set iteration order (and so ties, PM4Py's models and drawings) is the same in every run
            env = {**(env_without_venv() if python else os.environ), "PYTHONHASHSEED": "0"}
            r = subprocess.run([python[0] if python else sys.executable, "-B", str(folder / cmd[0]), *map(str, cmd[1:])],
                               cwd=root, stdout=subprocess.DEVNULL, stderr=out, env=env)
            took = (datetime.now(timezone.utc) - started).total_seconds()
            out.write(f"   exit {r.returncode} after {took:.0f} s\n")
            out.flush()
            print(f"{name}: exit {r.returncode} ({took:.0f} s)", flush=True)
            if r.returncode:
                sys.exit(f"step '{name}' failed: see {log_path}")
