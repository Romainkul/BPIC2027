"""The recording of a live extraction, and the PyStack't helpers that extract.py and release.py use.

`capture` runs PyStack't's get_github_log and records, of every GitHub response that PyStack't reads, the fields its
mapping uses, in source.json.gz: each item's header (number, kind, state, opening, closing and merge times) and issue
fields, the mapped fields of its timeline events (those that PyStack't added past GitHub's limit of 310 listed issue
events or from the review list are marked `completed_from`, and a closing that GitHub has no event for is marked
`inferred_from`), the account profiles, the branches of the pull requests, the releases and the repository activity
list. What PyStack't adds from GraphQL to a batch of items (`_enrich_batch`: event details, command lines, diffs) is
recorded after it is added, with the item's own fields: its command lines, the GitHub App it was opened through and its
diff. Texts themselves are not recorded, only their command lines. Committer e-mail addresses are
replaced by keys, since the mapping uses them only to tell committers apart, and e-mail addresses in commit messages
and git names are removed before PyStack't maps them, so that neither the record nor the log holds one. Items that the
extraction skipped after an error are listed, and so are the links that it could not make after the last item. The
integrity check (release/validate.py) compares every item's events and object type with this record, and logdata.py
reads the item headers from it.
"""
from contextlib import ExitStack
from datetime import datetime, timezone
import gzip
import hashlib
import importlib.metadata
import json
from pathlib import Path
import re
import subprocess
from unittest.mock import patch

from common import github_token
import pystackt
import pystackt.extractors.github as extractor
import pystackt.extractors.github.map_data as mapper
from pystackt.extractors.github.get_data import _get_issue_data as listing_payload

ROOT = Path(__file__).resolve().parents[2]
OPTIONS = {"only_closed": False, "push_records": True}   # every extraction: the items in every state, with branch updates
PROFILE = ("id", "login", "html_url", "type", "created_at")
TEAM = ("id", "name", "slug", "html_url", "privacy")
SOURCE = ("html_url", "number", "title", "state", "created_at", "closed_at")   # the item that made a cross-reference


def pick(data, keys):
    return {key: data[key] for key in keys if key in data}


def item_header(data):
    return dict(pick(data, ("number", "created_at", "closed_at", "state")),
                kind="pr" if data.get("pull_request") else "issue", merged_at=(data.get("pull_request") or {}).get("merged_at"))


EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
REDACTED = "[e-mail address removed]"


def redact(raw):
    """Removes e-mail addresses from a commit's message and its committer's and author's names (some git names are
    addresses), in place. The committer's address itself is replaced by a key in the record (see `event_fields`)."""
    if raw.get("event") != "committed":
        return
    if raw.get("message"):
        raw["message"] = EMAIL.sub(REDACTED, raw["message"])
    for person in (raw.get("committer"), raw.get("author")):
        if person and person.get("name"):
            person["name"] = EMAIL.sub(REDACTED, person["name"])


def event_fields(raw, aliases):
    """The fields of a timeline event that PyStack't's mapping reads, in GitHub's shape."""
    kind = raw.get("event")
    fields = pick(raw, ("event", "created_at", "author_association", "commit_id", "state_reason", "completed_from",
                        "inferred_from", "commands", "details"))
    if raw.get("performed_via_github_app"):
        fields["performed_via_github_app"] = pick(raw["performed_via_github_app"], ("slug",))
    if kind == "committed":
        fields.update(pick(raw, ("sha", "message", "html_url")))
        committer = pick(raw.get("committer") or {}, ("date", "name", "email"))
        if committer.get("email") is not None:
            committer["email"] = aliases.setdefault(committer["email"], f"key-{len(aliases)}")
        fields["committer"] = committer
    if kind == "reviewed":
        fields.update(pick(raw, ("id", "submitted_at", "state")))
        if raw.get("user"):
            fields["user"] = pick(raw["user"], PROFILE)
    for key in ("actor", "assignee", "requested_reviewer"):
        if raw.get(key):
            fields[key] = pick(raw[key], PROFILE)
    if raw.get("requested_team"):
        fields["requested_team"] = pick(raw["requested_team"], TEAM)
    if raw.get("label"):
        fields["label"] = pick(raw["label"], ("name",))
    if raw.get("milestone"):
        fields["milestone"] = pick(raw["milestone"], ("title",))
    if raw.get("rename"):
        fields["rename"] = pick(raw["rename"], ("from", "to"))
    if raw.get("dismissed_review"):
        fields["dismissed_review"] = pick(raw["dismissed_review"], ("review_id", "state"))
    source = (raw.get("source") or {}).get("issue")
    if source:
        kept = pick(source, SOURCE)
        if source.get("user"):
            kept["user"] = pick(source["user"], PROFILE)
        if source.get("pull_request"):
            kept["pull_request"] = pick(source["pull_request"], ("merged_at",))
        if source.get("repository"):
            kept["repository"] = pick(source["repository"], ("full_name",))
        fields["source"] = {"issue": kept}
    return fields


def capture(db, snapshot, repo, limit):
    """Run get_github_log on `repo` (owner/name) and record in `snapshot` the fields of every GitHub response that it
    reads. Returns PyStack't's summary."""
    owner, name = repo.split("/")
    get_issues, get_events, get_profile = extractor._get_issues, extractor._get_events, mapper._get_user_data
    get_heads, get_activity, get_releases = extractor._get_pull_heads, extractor._get_repository_activity, extractor._get_releases
    enrich = extractor._enrich_batch
    data = {"repository": repo, "limit": limit, "started_utc": datetime.now(timezone.utc).isoformat(), "items": [], "profiles": {}}
    by_number, aliases, read = {}, {}, {}

    def issues(repo_object, maximum, only_closed, skipped):
        pages, estimate = get_issues(repo_object, maximum, only_closed, skipped)
        data["estimate"] = estimate

        def stream():
            for issue in pages:
                raw = listing_payload(issue)   # the listing payload: raw_data would request every issue again
                fields = pick(raw, ("number", "title", "timeline_url", "created_at", "author_association"))
                fields["user"] = pick(raw["user"], PROFILE)
                if raw.get("pull_request"):
                    fields["pull_request"] = pick(raw["pull_request"], ("merged_at",))   # makes the item a pull_request object
                by_number[raw["number"]] = item = dict(header=item_header(raw), issue=fields, timeline=[])
                data["items"].append(item)
                yield issue

        return stream(), estimate

    def timeline(issue):
        item = by_number[issue.number]
        item["raw"] = []   # the payloads, recorded after each attempt to add what they lack (see `enriched`)
        for event in get_events(issue):
            redact(event.raw_data)   # before PyStack't maps the event
            item["raw"].append(event.raw_data)
            yield event
        item["timeline_complete"] = True

    def enriched(repo_object, batch):
        """Records the items of the batch after each attempt: an attempt that fails leaves the payloads without any
        addition, and PyStack't then tries item by item and maps an item for which it still fails without them."""
        try:
            enrich(repo_object, batch)
        finally:
            for raw_item, _ in batch:
                item = by_number[raw_item["number"]]
                for key in ("commands", "diff"):
                    item["issue"].pop(key, None)
                item["issue"].update(pick(raw_item, ("commands", "diff")))
                if raw_item.get("performed_via_github_app"):
                    item["issue"]["performed_via_github_app"] = pick(raw_item["performed_via_github_app"], ("slug",))
                item["timeline"] = [event_fields(raw, aliases) for raw in item["raw"]]

    def profile(uid, credential):
        raw = get_profile(uid, credential)
        data["profiles"][str(uid)] = pick(raw, PROFILE) if raw is not None else None
        return raw

    def heads(repo_object):
        read["heads"] = get_heads(repo_object)   # number -> head branch, head repository, opening, closing, read as needed
        return read["heads"]

    def activity(repo_object):
        result = get_activity(repo_object)
        data["activity"] = [dict(record, actor=pick(record["actor"], PROFILE) if record.get("actor") else None) for record in result]
        return result

    def releases(repo_object, merged_since):
        data["releases"] = get_releases(repo_object, merged_since)
        return data["releases"]

    with ExitStack() as stack:
        for module, attribute, wrapper in ((extractor, "_get_issues", issues), (extractor, "_get_events", timeline),
                                           (mapper, "_get_user_data", profile), (extractor, "_get_pull_heads", heads),
                                           (extractor, "_get_repository_activity", activity), (extractor, "_get_releases", releases),
                                           (extractor, "_enrich_batch", enriched)):
            stack.enter_context(patch.object(module, attribute, wrapper))
        summary = pystackt.get_github_log(github_token(), owner, name, limit, save_after_num_issues=10**9, quack_db=str(db), **OPTIONS)

    data["skipped"] = {str(number): error for number, error in summary["skipped"].items()}
    data["links_unresolved"] = summary["links_unresolved"]   # event id and qualifier: the error of the lookup
    data["pull_heads"] = [dict(number=number, **head) for number, head in sorted(read["heads"].items())]   # as far as read
    for item in data["items"]:   # an item whose timeline failed is skipped, and its payloads are not recorded
        item.pop("raw", None)
    unrecorded = {str(i["header"]["number"]) for i in data["items"] if not i.get("timeline_complete")} - set(data["skipped"])
    if not data["items"] or unrecorded:
        raise RuntimeError(f"timelines not recorded to the end although their items were mapped: {sorted(unrecorded)}")
    data["finished_utc"] = datetime.now(timezone.utc).isoformat()
    snapshot.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode(), mtime=0))
    return summary


def read_snapshot(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def export(db, sqlite):
    pystackt.create_statistics_views(str(db), "main", "statistics")
    pystackt.export_to_ocel2(str(db), "main", "ocel2", str(sqlite))


def pystackt_provenance():
    git = lambda *a: subprocess.check_output(["git", "-C", str(ROOT / "repos" / "pystackt"), *a])   # bytes: the diff is UTF-8
    diff = git("diff", "HEAD", "--", "src")
    return {"version": importlib.metadata.version("pystackt"), "commit": git("rev-parse", "HEAD").decode().strip(),
            "branch": git("rev-parse", "--abbrev-ref", "HEAD").decode().strip(),
            "uncommitted_src_changes_sha256": hashlib.sha256(diff).hexdigest() if diff else None}
