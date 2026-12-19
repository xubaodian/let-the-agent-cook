"""Follow only listing commits created by this host. No credentials in the queue."""
import asyncio
import json
import re
import time

import httpx

from .providers import listing_status, request

PENDING = {"pending", "merged"}
MAX_AGE = 24 * 3600


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS gallery_checks(
        pr TEXT PRIMARY KEY, repo TEXT, account TEXT, slug TEXT, revision TEXT,
        number INTEGER, branch TEXT, base TEXT, head TEXT, paths TEXT,
        state TEXT, created INTEGER, checked INTEGER DEFAULT 0, detail TEXT)""")


def track(db, target, slug, revision, result):
    provenance = result.pop("_created", None)
    if result["status"] != "pending":
        return
    pr = result["pr"]
    if provenance:
        number, branch, base, head, paths = provenance
        if (pr == f"https://github.com/{target.repo}/pull/{number}" and re.fullmatch("[0-9a-f]{40}", head)
                and isinstance(number, int) and number > 0):
            db.execute("""INSERT OR IGNORE INTO gallery_checks
                (pr,repo,account,slug,revision,number,branch,base,head,paths,state,created)
                VALUES(?,?,?,?,?,?,?,?,?,?, 'pending',?)""",
                       (pr, target.repo, target.account, slug, revision, number, branch, base, head,
                        json.dumps(sorted(paths)), int(time.time())))
    # A branch that predates this confirmation is never trusted by name alone.
    row = db.execute("SELECT state FROM gallery_checks WHERE pr=? AND repo=? AND account=? AND slug=? AND revision=?",
                     (pr, target.repo, target.account, slug, revision)).fetchone()
    result["automatic"] = bool(row)
    if row:
        result["status"] = row["state"]


def live(db, receipt):
    if receipt.get("automatic"):
        row = db.execute("SELECT state,detail FROM gallery_checks WHERE pr=? AND revision=?",
                         (receipt["pr"], receipt["revision"])).fetchone()
        if row:
            return {**receipt, "status": row["state"], "detail": row["detail"]}
    return receipt


def matches(pr, job):
    return (pr["head"]["sha"] == job["head"] and pr["head"]["ref"] == job["branch"]
            and pr["base"]["ref"] == job["base"]
            and all(pr[key]["repo"]["full_name"].lower() == job["repo"].lower() for key in ("base", "head")))


async def advance(client, job, token):
    """Return a new state only after validating the exact PR, site workflow and other checks."""
    root = "https://api.github.com/repos/" + job["repo"]
    path = "/pulls/" + str(job["number"])
    sha = job["head"]

    async def get(endpoint, **params):
        return await request(client, "GET", root + endpoint, token, params=params)

    pr = await get(path)
    if not matches(pr, job):
        return "changed"
    if pr.get("merged"):
        return "merged"
    if pr["state"] != "open" or pr.get("draft") or pr["commits"] != 1:
        return "changed"
    paths = json.loads(job["paths"])
    if pr["changed_files"] != len(paths):
        return "changed"
    files = await get(path + "/files")
    if sorted(f["filename"] for f in files) != paths or any("previous_filename" in f for f in files):
        return "changed"

    workflows = await get("/actions/runs", head_sha=sha, event="pull_request", per_page=100)
    runs = workflows["workflow_runs"]
    if workflows["total_count"] != len(runs):
        return "blocked"
    if not any(r["path"] == ".github/workflows/site.yml" and r["head_sha"] == sha
               and r["head_branch"] == job["branch"] and r["event"] == "pull_request"
               and r.get("head_repository", {}).get("full_name", "").lower() == job["repo"].lower()
               and r["conclusion"] == "success" for r in runs):
        return "ci_failed" if any(r["conclusion"] not in (None, "success", "skipped") for r in runs) else "pending"
    if any(r["status"] != "completed" for r in runs):
        return "pending"
    if any(r["conclusion"] not in ("success", "skipped") for r in runs):
        return "ci_failed"

    checks = await get(f"/commits/{sha}/check-runs", per_page=100)
    rows = checks["check_runs"]
    if checks["total_count"] != len(rows):
        return "blocked"
    if not rows or any(r["status"] != "completed" for r in rows):
        return "pending"
    if any(r["conclusion"] not in ("success", "skipped", "neutral") for r in rows):
        return "ci_failed"
    if not any(r["name"] == "build" and r["app"]["slug"] == "github-actions"
               and r["conclusion"] == "success" and r["head_sha"] == sha for r in rows):
        return "pending"
    statuses = await get(f"/commits/{sha}/status")
    if statuses["total_count"] and statuses["state"] != "success":
        return "pending" if statuses["state"] == "pending" else "ci_failed"
    current = await get(path)
    if (not matches(current, job) or current["state"] != "open" or current.get("draft")
            or current["base"]["sha"] != pr["base"]["sha"]):
        return "changed"
    if current["mergeable"] is None or current["mergeable_state"] == "unknown":
        return "pending"
    if not current["mergeable"] or current["mergeable_state"] != "clean":
        return "blocked"
    merged = await request(client, "PUT", root + path + "/merge", token, json={"sha": sha})
    return "merged" if merged.get("merged") else "blocked"


async def step(publisher, job, token):
    """Recheck one approved job. A stale/replaced release cannot initiate a merge."""
    state = job["state"]
    detail = None
    if state not in PENDING:
        return state
    if job["created"] + (MAX_AGE if state == "pending" else MAX_AGE + 1800) < time.time():
        state = "expired" if state == "pending" else "pages_pending"
    elif publisher.history(job["account"], job["slug"])["current"] != job["revision"]:
        state = "changed"
    else:
        try:
            async with httpx.AsyncClient(transport=publisher.transport, trust_env=False, timeout=12) as client:
                if state == "merged":
                    page = await listing_status(client, job["repo"], job["slug"], job["revision"])
                    state, detail = page["status"], page.get("detail")
                    if state == "merged" and time.time() - job["created"] > 1800:
                        state = "pages_pending"
                else:
                    state = await advance(client, job, token)
        except httpx.HTTPError:
            pass  # Transient network failure. A later pass first checks whether the PR was merged.
        except (ValueError, KeyError, TypeError, AttributeError):
            state = "blocked"
    with publisher.db() as db:
        db.execute("UPDATE gallery_checks SET state=?,checked=?,detail=? WHERE pr=? AND state=?",
                   (state, int(time.time()), detail, job["pr"], job["state"]))
    return state


async def follow(publisher, target, receipt):
    """CLI runs in the foreground. A retry of the same submission can resume tracking."""
    while receipt.get("automatic") and receipt["status"] == "pending":
        with publisher.db() as db:
            job = db.execute("SELECT * FROM gallery_checks WHERE pr=?", (receipt["pr"],)).fetchone()
        receipt["status"] = await step(publisher, job, target.github)
        if receipt["status"] == "pending":
            await asyncio.sleep(15)
    return receipt
